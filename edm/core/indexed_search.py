"""Persistent, rebuildable indexes. Only the worker extracts uploaded documents."""
import hashlib
import uuid
import unicodedata
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from edm.processing import ATTEMPT_LIMIT, MESSAGES, ProcessingError, backoff
from . import ocr_batches
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.utils import timezone

from . import access, content_search, document_queries
from .document_bundles import actor
from .gate import gate
from .models import Attachment, TextIndexFile, TextIndexUnit
from .query_tools import number
from .services import Conflict, Forbidden, audit, canonical
from .storage import verify


def formats(kind='all'):
    if not isinstance(kind,str) or kind not in content_search.FORMATS:
        raise ValueError('不支持的正文格式')
    return sorted(content_search.FORMATS-{'all'}) if kind=='all' else [kind]


def extension(kind='all'):
    query=Q()
    for k in formats(kind): query |= Q(name__iendswith='.'+k)
    return query


def current_index(kind='all'):
    query=Q()
    for k in formats(kind):
        query |= Q(name__iendswith='.'+k,text_index__extractor=content_search.extractor_id(k))
    return query & Q(text_index__sha256=F('blob__sha256'))


def claim(pk=None):
    now=timezone.now()
    with transaction.atomic():
        jobs=Attachment.objects.filter(extension()).filter(
            Q(text_index__isnull=True)|~current_index()|
            Q(text_index__status='PENDING')|
            Q(text_index__status__in=['FAILED','PROCESSING'],text_index__next_attempt__lte=now)
        ).select_for_update(of=('self',),skip_locked=True).select_related('blob').order_by(
            F('text_index__updated').asc(nulls_first=True),'pk')
        file=(jobs if pk is None else jobs.filter(pk=pk)).first()
        if not file:return None
        kind=Path(file.name).suffix.lower()[1:]
        version=content_search.extractor_id(kind)
        row,created=TextIndexFile.objects.select_for_update().get_or_create(attachment=file,
             defaults={'extractor':version,'sha256':file.blob.sha256,'status':'PENDING'})
        changed=row.extractor!=version or row.sha256!=file.blob.sha256
        due=row.status in {'PROCESSING','FAILED'} and row.next_attempt and row.next_attempt<=now
        if not (created or changed or due or row.status=='PENDING'):return None
        if changed:
            row.locations.all().delete()
            row.units=0
            row.omissions={}
            row.progress={}
            row.failure_code=''
            row.attempts=0
        row.extractor=version
        row.sha256=file.blob.sha256
        row.status='PROCESSING'
        row.started_at=now
        row.lease=uuid.uuid4()
        row.attempts+=1
        row.next_attempt=now+timedelta(seconds=settings.EDM_PROCESSING.index_lease)
        row.save()
        return file,kind,row.lease


def _fail(row,code):
    row.status='FAILED'
    row.failure_code=code if code in MESSAGES else 'text_failed'
    row.lease=None
    row.next_attempt=(timezone.now()+timedelta(seconds=backoff(row.attempts))
                      if row.attempts<ATTEMPT_LIMIT else None)
    row.save()


def _commit(row,kind,value):
    if value['status']=='FAILED' and not value.get('progress'):
        _fail(row,value.get('failure_code','text_failed'))
        return
    units=value.get('units',[])
    if kind=='pdf':
        ocr=set(value.get('ocr_pages',[]))
        units=[{'location':{'kind':'page','page':i,**({'ocr':True} if i in ocr else {})},'text':s}
               for i,s in enumerate(value.get('pages',[]),1)]
    row.locations.all().delete()
    TextIndexUnit.objects.bulk_create([TextIndexUnit(file=row,position=i,location=u['location'],
          text=u['text'],folded=u['text'].casefold()) for i,u in enumerate(units)],batch_size=200)
    row.status=value['status']
    row.omissions=value.get('omissions',{})
    row.units=len(units)
    row.lease=None
    row.next_attempt=None
    row.progress=value.get('progress',{})
    row.failure_code=value.get('failure_code','')
    if row.status=='PENDING':
        row.attempts=0
    elif row.status=='FAILED':
        retry=value.get('retry_round')
        row.attempts=max(1,retry) if retry is not None else ATTEMPT_LIMIT
        if retry is not None:
            row.next_attempt=timezone.now()+timedelta(seconds=backoff(row.attempts))
    row.save()


def _same_scan(file,generation):
    """Copy a complete page index only for an unchanged immutable file of this drawing."""
    if generation.units or generation.progress or generation.attempts!=1:
        return None
    previous=TextIndexFile.objects.filter(
        attachment__blob_id=file.blob_id,attachment__path=file.path,
        attachment__iteration__revision__document_id=file.iteration.revision.document_id,
        sha256=file.blob.sha256,extractor=generation.extractor,
        status='READY',failure_code='',omissions={},lease__isnull=True,
        units__gt=0,progress__scan_count__gt=0,
    ).exclude(pk=file.pk).order_by('-updated').first()
    if not previous:return None
    state=previous.progress
    count=state.get('page_count')
    if (count!=previous.units or count>300 or count!=state.get('completed') or state.get('failed')
            or state.get('blank') or state.get('remaining') or state.get('reduced')):
        return None
    pages=[]
    recognized=[]
    for expected,unit in enumerate(previous.locations.order_by('position'),1):
        if (unit.position!=expected-1 or unit.location.get('kind')!='page' or
                unit.location.get('page')!=expected or not unit.text.strip() or
                unit.folded!=unit.text.casefold()):
            return None
        pages.append(unit.text)
        if unit.location.get('ocr'):recognized.append(expected)
    if (len(pages)!=count or len(recognized)!=state.get('scan_count') or
            len(recognized)!=state.get('recognized')):
        return None
    return {'status':'READY','pages':pages,'ocr_pages':recognized,
            'progress':{**state,'reused':True}}


def process_one(pk=None):
    with gate():
        if (settings.RUNTIME/'maintenance.lock').exists():return False
        job=claim(pk)
    if not job:return False
    file,kind,lease=job
    generation=TextIndexFile.objects.filter(pk=file.pk,lease=lease).first()
    if generation is None:return True
    # Expensive, read-only computation does not hold the backup barrier or a
    # database transaction. The persisted lease fences the final write.
    try:
        if generation.attempts>ATTEMPT_LIMIT:
            raise ProcessingError('text_lease')
        if kind=='pdf' and settings.EDM_OCR_ENABLED:
            value=_same_scan(file,generation) or ocr_batches.resume(file,generation)
        else:
            value=content_search.index(file,[1])
        verify(file.blob)
    except ProcessingError as exc:
        value={'status':'FAILED','failure_code':exc.code}
    except (OSError,ValueError):
        value={'status':'FAILED','failure_code':'text_source'}
    with gate(),transaction.atomic():
        row=TextIndexFile.objects.select_for_update().filter(pk=file.pk,lease=lease,status='PROCESSING').first()
        if not row:return True
        if not row.next_attempt or row.next_attempt<=timezone.now():
            _fail(row,'text_lease')
        elif row.sha256!=file.blob.sha256 or row.extractor!=content_search.extractor_id(kind):
            _fail(row,'text_source')
        else:
            _commit(row,kind,value)
    return True


def allowed_files(user,params):
    options={k:v for k,v in params.items() if k not in {'q','format','page','document_q','document_format'}}
    if params.get('document_q'):options['q']=params['document_q']
    if params.get('document_format'):options['format']=params['document_format']
    docs,basis=document_queries.query(user,options)
    for_preview=access.visible_documents(user,'preview').order_by().values('pk')
    docs=docs.filter(pk__in=Subquery(for_preview)).order_by()
    files=Attachment.objects.filter(extension(params.get('format','all')),
                                    iteration_id__in=Subquery(docs.values('active_head')))
    # For a working head which is VOID, document_queries retains only explicit historical access.
    # A production basis is forced to released by that same query.
    doc_link=OuterRef('iteration__revision__document_id')
    return files.annotate(downloadable=Exists(access.visible_documents(user,'download').filter(pk=doc_link)),
        pdf_downloadable=Exists(access.visible_documents(user,'download_pdf').filter(pk=doc_link)),
        indexed=current_index(params.get('format','all'))),basis


def identity(file,basis):
    rev=file.iteration.revision;doc=rev.document
    return {'document_id':str(doc.pk),'attachment_id':str(file.pk),'iteration_id':str(file.iteration_id),
        'code':doc.code,'title':file.iteration.metadata.get('title') or doc.code,'revision':rev.label,
        'iteration':file.iteration.number,'name':file.name,'path':file.path,'sha256':file.blob.sha256,
        'size':file.blob.size,'basis':basis,'file_type':Path(file.name).suffix.lower()[1:],
        'can_download':file.downloadable or (file.name.lower().endswith('.pdf') and file.pdf_downloadable)}


def coverage(files,basis,details=True):
    """Fingerprint all authorized metadata, return a bounded list; never load all source binaries."""
    digest=hashlib.sha256()
    rows=[];counts={};incomplete=False
    # Iterations and file identities are immutable. Mutable index, permissions and code are fingerprinted.
    keys=('pk','iteration_id','iteration__revision__document__code','blob__sha256',
          'downloadable','pdf_downloadable','indexed','text_index__status','text_index__updated',
          'text_index__omissions')
    ordered=files.order_by('iteration__revision__document__namespace','iteration__revision__document__code','path','pk')
    for pk,it,code,sha,can,pdf,valid,status,updated,omissions in ordered.values_list(*keys).iterator():
        status=(status or 'PENDING') if valid else 'PENDING'
        counts[status]=counts.get(status,0)+1
        digest.update(canonical([str(pk),str(it),code,sha,can,pdf,status,str(updated),omissions]))
        incomplete |= status not in {'READY','NO_TEXT'} or bool(omissions)
    for f in (ordered.select_related('text_index','blob','iteration__revision__document')[:100] if details else ()):
        row=f.text_index if f.indexed else None
        rows.append({**identity(f,basis),'status':row.status if row else 'PENDING',
                     'units':row.units if row else 0,'omissions':row.omissions if row else {},
                     'failure_code':row.failure_code if row and row.failure_code in MESSAGES else '',
                     'ocr_pages':row.progress.get('recognized',0) if row else 0})
    return digest.digest(),rows,counts,incomplete


def excerpt(unit,term):
    """Use the matching range in the case-folded index but show original case, even for ß → ss."""
    start=unit.folded.index(term)
    end=start+len(term)
    if len(unit.text)!=len(unit.folded):
        folded_offset=0
        for i,char in enumerate(unit.text):
            next_offset=folded_offset+len(char.casefold())
            if folded_offset<=start<next_offset:start=i
            if next_offset>=end:
                end=i+1
                break
            folded_offset=next_offset
    left=unit.text[max(0,start-60):start]
    hit=unit.text[start:end]
    right=unit.text[end:end+100]
    return {'snippet':left+hit+right,'highlight':[left,hit,right]}


def search(user,params):
    keys=document_queries.SEARCH_KEYS|{'page','document_q','document_format'}
    if set(params)-keys or hasattr(params,'getlist') and any(len(params.getlist(k))!=1 for k in params):
        raise ValueError('正文检索条件无效或重复')
    raw=params.get('q','')
    if not isinstance(raw,str):raise ValueError('请输入正文检索词')
    term=' '.join(unicodedata.normalize('NFKC',raw).split()).casefold()
    if not 2<=len(term)<=100 or '\x00' in term:raise ValueError('正文检索词须为 2—100 字')
    page=number(params.get('page','1'),'页码',maximum=1000000)
    user=actor(user);files,basis=allowed_files(user,params)
    before,rows,counts,incomplete=coverage(files,basis)
    # Partly recognized PDFs keep their verified native and completed pages.
    # Their coverage remains visibly incomplete until all pages finish.
    searchable=files.filter(indexed=True).filter(
        Q(text_index__status='READY')|Q(name__iendswith='.pdf',text_index__units__gt=0,
        text_index__status__in=['FAILED','PENDING','PROCESSING'],text_index__progress__has_key='page_count'))
    matching=TextIndexUnit.objects.filter(file_id__in=Subquery(searchable.values('pk')),
                     folded__contains=term).order_by('file__attachment__iteration__revision__document__namespace',
                     'file__attachment__iteration__revision__document__code','file__attachment__path','file_id','position')
    total=matching.count();units=list(matching[(page-1)*25:page*25])
    selected={f.pk:f for f in searchable.filter(pk__in={u.file_id for u in units}).select_related('blob','text_index','iteration__revision__document')}
    output=[]
    for f in selected.values():verify(f.blob)
    for u in units:
        f=selected.get(u.file_id)
        if not f:raise Conflict('资料或权限已变化，请重新查询')
        output.append({**identity(f,basis),'position':u.position,'page':u.location.get('page'),'location':u.location,
                       'indexed_at':f.text_index.updated.isoformat(),'index_state':f.text_index.status,**excerpt(u,term)})
    final,end_basis=allowed_files(actor(user),params)
    if end_basis!=basis or coverage(final,end_basis,False)[0]!=before:raise Conflict('索引、资料或权限已变化，请重新查询')
    actor(user)
    return {'items':output,'total':total,'coverage':rows,'coverage_counts':counts,'coverage_total':sum(counts.values()),
            'incomplete':incomplete,'page':page,'page_size':25,'basis':basis,'format':params.get('format','all')}


def office(user,pk,page):
    page=number(page,'页码',maximum=10000)
    def load():
        u=actor(user)
        f=Attachment.objects.select_related('blob','iteration__revision__document__current_release__snapshot',
                                           'text_index').get(pk=pk)
        kind=Path(f.name).suffix.lower()[1:]
        if kind not in content_search.TEXT_FORMATS or not access.visible_iteration(u,f.iteration) or not access.can(u,'preview',f.iteration.revision.document):
            raise Forbidden()
        row=getattr(f,'text_index',None)
        if row and (row.extractor!=content_search.extractor_id(kind) or row.sha256!=f.blob.sha256):row=None
        return f,row
    f,row=load();stamp=row.updated if row else None
    ready=row and row.status=='READY'
    verify(f.blob)
    units=list(row.locations.order_by('position').values('position','location','text')[(page-1)*25:page*25]) if ready else []
    _,end=load()
    if (end.updated if end else None)!=stamp:raise Conflict('索引已更新，请刷新预览')
    if ready:audit(user,'file.text.preview',f.pk,iteration=str(f.iteration_id),page=page)
    return {'attachment_id':str(f.pk),'iteration_id':str(f.iteration_id),'name':f.name,'sha256':f.blob.sha256,
            'status':row.status if row else 'PENDING','items':units,'total':row.units if ready else 0,
            'indexed_at':stamp.isoformat() if stamp else None,'omissions':row.omissions if row else {},'page':page,'page_size':25}
