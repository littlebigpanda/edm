"""Permission-scoped work queue for viewers and drawing owners.

Only current selected iterations are listed. No conversion tokens, infrastructure
addresses or low-level error messages leave the server.
"""
from datetime import timedelta
import hashlib
from pathlib import Path
import uuid

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Case, When, Count, Exists, F, OuterRef, Q, Subquery, Value, CharField
from django.utils import timezone

from edm.processing import ATTEMPT_LIMIT, MESSAGES
from . import access, document_queries, indexed_search
from .document_bundles import actor
from .models import Attachment, Document, PreviewJob, Snapshot, TextIndexFile
from .ocr_batches import reset_failed_pages
from .query_tools import number, text
from .services import Conflict, Forbidden, audit, canonical
from .storage import verify

STATES=('WAITING','RUNNING','RETRY','ATTENTION','READY')
KINDS=('all','step','pdf','ocr','office')
PAGE_SIZE=25
STEP=Q(name__iendswith='.step')|Q(name__iendswith='.stp')
PDF=Q(name__iendswith='.pdf')
SALT='edm.processing.retry.v1'


def _when(d):
    return d.isoformat() if d else None


def preview_data(job):
    return {'id':job.pk,'status':job.status,'error':MESSAGES.get(job.failure_code,
                '未能生成预览，请核对原件与服务状态。' if job.status=='FAILED' else ''),
            'failure_code':job.failure_code if job.failure_code in MESSAGES else '',
            'tree':job.tree if job.status=='SUCCESS' else {},'converter':job.converter,
            'source_hash':job.source_hash,'attempts':job.attempts,'attempt_limit':ATTEMPT_LIMIT,
            'retry_at':_when(job.next_attempt),'started_at':_when(job.started_at),
            'finished_at':_when(job.finished_at),'reused':job.reused}


def _files(user,basis,params=None):
    params=params or {}
    docs,mode=document_queries.query(user,{'basis':basis})
    allowed=access.visible_documents(user,'preview').order_by().values('pk')
    docs=docs.filter(pk__in=Subquery(allowed)).order_by()
    files=Attachment.objects.filter(STEP|indexed_search.extension(),
        iteration_id__in=Subquery(docs.values('active_head')))
    keyword=text(params.get('q',''),'图号、名称或文件名',100)
    if keyword:
        matches=docs.filter(Q(code__icontains=keyword)|Q(legacy_code__icontains=keyword)|
                            Q(display_title__icontains=keyword))
        files=files.filter(Q(name__icontains=keyword)|Q(iteration_id__in=Subquery(matches.values('active_head'))))
    if params.get('mine','') not in ('','1'):raise ValueError('个人范围无效')
    if params.get('mine'):files=files.filter(iteration__author=user)
    kind=params.get('kind','all')
    if kind not in KINDS:raise ValueError('任务类型无效')
    if kind=='step':files=files.filter(STEP)
    if kind=='pdf':files=files.filter(PDF)
    if kind=='ocr':files=files.filter(PDF,indexed_search.current_index('pdf'),text_index__progress__scan_count__gt=0)
    if kind=='office':files=files.exclude(STEP|PDF)
    current=indexed_search.current_index()
    state=Case(
        When(STEP & Q(preview__status='SUCCESS',preview__source_hash=F('blob__sha256'),
                      preview__output__isnull=False),then=Value('READY')),
        When(STEP & Q(preview__status='PENDING',preview__next_attempt__isnull=False),then=Value('RETRY')),
        When(STEP & Q(preview__status='PENDING'),then=Value('WAITING')),
        When(STEP & Q(preview__status='RUNNING'),then=Value('RUNNING')),
        When(STEP,then=Value('ATTENTION')),
        When(~current,then=Value('WAITING')),
        When(text_index__status='PROCESSING',then=Value('RUNNING')),
        When(text_index__status='FAILED',text_index__next_attempt__isnull=False,then=Value('RETRY')),
        When(text_index__status='PENDING',then=Value('WAITING')),
        When(text_index__status='READY',then=Value('READY')),
        default=Value('ATTENTION'),output_field=CharField())
    frozen=Snapshot.objects.filter(iteration_id=OuterRef('iteration_id'))
    return files.annotate(state=state,has_index=current,frozen=Exists(frozen)),mode


def _related(files):
    return files.select_related('preview','text_index','blob','iteration__author',
        'iteration__revision__document__scope','iteration__revision__document__current_release__snapshot')


def _info(file,user,mode):
    it=file.iteration
    rev=it.revision
    doc=rev.document
    kind=Path(file.name).suffix.lower()[1:]
    step=kind in {'step','stp'}
    job=getattr(file,'preview' if step else 'text_index',None) if step or file.has_index else None
    state=file.state
    status=job.status if job else 'PENDING'
    editable=(status in ('FAILED','CANCELLED') and access.role(user)!='production' and access.can(user,'edit',doc))
    code=job.failure_code if job and job.failure_code in MESSAGES else ''
    note=MESSAGES.get(code,'')
    retry=job.next_attempt if job and (step or status=='FAILED') else None
    progress=job.progress if job and not step else {}
    if step:
        eligible=bool(editable and job and status in ('FAILED','CANCELLED') and not file.frozen and
            rev.status=='DRAFT' and rev.head_id==it.id and file.blob.size<=settings.MAX_FILE_BYTES and
            job.source_hash==file.blob.sha256 and not retry)
        if job and job.reused:note='已核对并沿用本图同内容的三维预览。'
        if state=='ATTENTION' and not note:
            note='未生成可用的三维预览，请核对原件和配套资料。'
    else:
        eligible=bool(editable and status=='FAILED' and not retry and not job.lease)
        if not note:
            note={'ENCRYPTED':'文件已加密，无法读取正文。','LIMIT':'超出正文处理范围，请拆分文件后重新检入。',
                  'NO_TEXT':'未提取到文字。','UNSUPPORTED':'文件格式暂不支持。',
                  'FAILED':'正文提取失败，请核对文件。'}.get(status,'')
        if status=='NO_TEXT' and kind=='pdf' and not settings.EDM_OCR_ENABLED:
            note='未找到文字层，本地扫描识别未开启。'
        if status=='READY' and progress.get('reused'):note='原件及识别配置未变，已沿用本图完整扫描文字。'
        if status=='READY' and progress.get('blank'):
            note=f"有 {len(progress['blank'])} 页未识别到文字，请核对原图。"
    title=it.metadata.get('title')
    if not title and mode=='released' and doc.current_release_id:
        title=doc.current_release.snapshot.manifest.get('document',{}).get('title')
    if not title:title=doc.title if mode=='active' else doc.code
    return {'id':str(file.pk),'document_id':str(doc.pk),'iteration_id':str(it.pk),
            'code':doc.code,'namespace':doc.namespace,'title':title,'name':file.name,
            'revision':rev.label,'iteration':it.number,'scope':doc.scope.name,'format':kind.upper(),
            'kind':'step' if step else 'ocr' if progress.get('scan_count') else 'pdf' if kind=='pdf' else 'office',
            'state':state,'attempts':job.attempts if job else 0,'retry_at':_when(retry),
            'checked_at':_when(it.created_at),'author':it.author.first_name or it.author.username,
            'started_at':_when(job.started_at) if job else None,
            'finished_at':_when(job.finished_at if step else job.updated) if job and state in ('READY','ATTENTION') else None,
            'note':note,'failure_code':code,'can_retry':eligible,'reused':bool(job and (job.reused if step else progress.get('reused'))),
            'progress':{key:progress[key] for key in ('page_count','scan_count','recognized','completed') if key in progress},
            'error_pages':sorted(map(int,progress.get('failed',{}))),
            'reduced_pages':progress.get('reduced',[]),'units':job.units if job and not step else 0}


def _list(user,params):
    page=number(params.get('page','1'),'页码')
    state=params.get('state','all')
    if state not in ('all',*STATES):raise ValueError('处理状态无效')
    files,mode=_files(user,params.get('basis','active'),params)
    counts=dict.fromkeys(STATES,0)
    for row in files.order_by().values('state').annotate(total=Count('pk')):
        counts[row['state']]=row['total']
    counts['all']=sum(counts.values())
    if state!='all':files=files.filter(state=state)
    rows=_related(files).order_by('-iteration__created_at','path','pk')[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
    return {'items':[_info(f,user,mode) for f in rows],'page':page,'page_size':PAGE_SIZE,'total':counts[state],
            'counts':counts,'basis':mode,'attempt_limit':ATTEMPT_LIMIT,'ocr_enabled':settings.EDM_OCR_ENABLED}


def listing(user,params):
    allowed={'page','q','mine','kind','state','basis'}
    if set(params)-allowed or (hasattr(params,'getlist') and any(len(params.getlist(k))!=1 for k in params)):
        raise ValueError('查询条件无效或重复')
    who=actor(user)
    data=_list(who,params)
    if _list(actor(who),params)!=data or len(data['items'])!=max(0,min(PAGE_SIZE,data['total']-(data['page']-1)*PAGE_SIZE)):
        raise Conflict('处理进度或资料权限发生变化，请刷新。')
    return data


def _selected(user,basis,ids):
    files,mode=_files(user,basis)
    selected=list(_related(files.filter(pk__in=ids)).order_by('pk'))
    if len(selected)!=len(ids):raise Forbidden()
    items=[_info(file,user,mode) for file in selected]
    if any(not item['can_retry'] for item in items):
        raise Conflict('部分资料的权限、当前版本或处理状态已变化，请重新核对。')
    keys=[]
    for file,item in zip(selected,items):
        j=file.preview if item['kind']=='step' else file.text_index
        state=_when(j.finished_at) if item['kind']=='step' else _when(j.updated)
        keys.append([item,file.blob.sha256,j.status,state,str(j.pk),file.iteration.revision.document.version])
    return selected,items,hashlib.sha256(canonical(keys)).hexdigest()


def reset_preview(job,user):
    job.status='PENDING'
    job.requested_by=user
    job.error=''
    job.failure_code=''
    job.attempts=0
    job.next_attempt=None
    job.lease_until=None
    job.token=None
    job.started_at=None
    job.finished_at=None
    job.save()


@transaction.atomic
def requeue(user,params):
    if not isinstance(params,dict) or set(params)-{'ids','basis','operation','token','reason'}:
        raise ValueError('请核对选择的任务')
    ids=params.get('ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=PAGE_SIZE or not all(isinstance(k,str) for k in ids):
        raise ValueError('请选择本页 1—25 项任务')
    try:ids=sorted(uuid.UUID(key) for key in ids)
    except ValueError:raise ValueError('任务标识无效') from None
    if len(set(ids))!=len(ids):raise ValueError('不能重复选择同一项')
    op=params.get('operation')
    if op not in ('preview','confirm'):raise ValueError('请核对操作')
    reason=text(params.get('reason',''),'原因',300)
    if not reason:raise ValueError('请填写重试原因')
    who=actor(user)
    if access.role(who)=='production' or 'edit' not in access.actions_for(who):raise Forbidden()
    basis=params.get('basis','active')
    files,items,key=_selected(who,basis,ids)
    proof={'user':who.pk,'role':access.role(who),'basis':basis,'items':key,
           'reason':hashlib.sha256(reason.encode()).hexdigest()}
    if op=='preview':
        if _selected(actor(who),basis,ids)[2]!=key:raise Conflict('任务已变化，请刷新')
        return {'items':items,'token':signing.dumps(proof,salt=SALT)}
    token=params.get('token')
    if not isinstance(token,str) or len(token)>2048:raise Conflict('核对凭据无效')
    try:signed=signing.loads(token,salt=SALT,max_age=900)
    except signing.BadSignature:raise Conflict('核对凭据已失效，请重试') from None
    if signed!=proof:raise Conflict('所选任务已变化，请重新核对')
    doc_ids={item['document_id'] for item in items}
    list(Document.objects.select_for_update().filter(pk__in=doc_ids).order_by('pk'))
    list(Attachment.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    list(PreviewJob.objects.select_for_update().filter(attachment_id__in=ids).order_by('pk'))
    list(TextIndexFile.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    fresh=actor(who)
    files,items,checked=_selected(fresh,basis,ids)
    if checked!=key:raise Conflict('资料已变化，请重新核对')
    now=timezone.now()
    for f,item in zip(files,items):
        verify(f.blob)
        if item['kind']=='step':
            reset_preview(f.preview,fresh)
        else:
            row=f.text_index
            reset_failed_pages(row)
            row.attempts=0
            row.next_attempt=now if row.progress else max(now,row.updated+timedelta(seconds=31))
            row.save()
        audit(fresh,'drawing.processing.retry',item['document_id'],attachment=item['id'],
              iteration=item['iteration_id'],kind=item['kind'],code=item['failure_code'],
              previous_attempts=item['attempts'],batch=key,reason=reason)
    fresh=actor(fresh)
    final,_=_files(fresh,basis)
    if (final.filter(pk__in=ids).count()!=len(ids)
            or access.visible_documents(fresh,'edit').filter(pk__in=doc_ids).count()!=len(doc_ids)):
        raise Forbidden()
    return {'queued':len(items)}
