"""Authorized, fixed-file drawing service endpoints."""
import unicodedata

from . import access, content_search, drawing_jobs, indexed_search
from .document_bundles import actor
from .models import Attachment
from .query_tools import number, text
from .services import audit, Forbidden, Conflict
from .storage import verify
from .views import api,body
from django.conf import settings
from edm.processing import MESSAGES


def _preview_status(user,attachment_id):
    from .models import PreviewJob,Snapshot
    job=PreviewJob.objects.select_related('attachment__blob',
        'attachment__iteration__revision__document__current_release__snapshot').get(attachment_id=attachment_id)
    it=job.attachment.iteration
    doc=it.revision.document
    if not access.visible_iteration(user,it) or not access.can(user,'preview',doc):
        raise Forbidden()
    if job.source_hash!=job.attachment.blob.sha256:raise Conflict('文件摘要已变化，请重新打开')
    data=drawing_jobs.preview_data(job)
    data.pop('tree',None)
    data['attachment_id']=str(attachment_id)
    data['iteration_id']=str(it.pk)
    data['can_retry']=(job.status in ('FAILED','CANCELLED') and it.revision.status=='DRAFT'
        and access.can(user,'edit',doc) and it.revision.head_id==it.pk
        and job.attachment.blob.size<=settings.MAX_FILE_BYTES and not Snapshot.objects.filter(iteration=it).exists())
    return data


@api()
def preview_status(request,attachment_id):
    who=actor(request.user)
    result=_preview_status(who,attachment_id)
    if _preview_status(actor(who),attachment_id)!=result:
        raise Conflict('处理进度已变化，请刷新')
    return result


@api()
def jobs(request):
    return drawing_jobs.listing(request.user,request.GET)


@api(('POST',))
def retry(request):
    return drawing_jobs.requeue(request.user,body(request))


def _load(user,attachment_id):
    u=actor(user)
    f=Attachment.objects.select_related('blob','text_index','iteration__revision__document__current_release__snapshot').get(pk=attachment_id)
    doc=f.iteration.revision.document
    if (not f.name.lower().endswith('.pdf') or not access.visible_iteration(u,f.iteration)
            or not access.can(u,'preview',doc)):
        raise Forbidden()
    row=getattr(f,'text_index',None)
    if row and (row.extractor!=content_search.extractor_id('pdf') or row.sha256!=f.blob.sha256):row=None
    return f,row


def _stamp(file,row):
    return (file.iteration_id,file.blob_id,file.blob.sha256,row.updated if row else None)


@api()
def page_text(request,attachment_id):
    params=request.GET
    if set(params)-{'page','q','chunk'} or any(len(params.getlist(k))!=1 for k in params):
        raise ValueError('请核对页码与查找文字')
    page=number(params.get('page',1),'页码',maximum=300)
    chunk=number(params.get('chunk',1),'片段',maximum=125)
    term=' '.join(unicodedata.normalize('NFKC',text(params.get('q',''),'查找文字',100)).split()).casefold()
    if term and (not 2<=len(term)<=100 or '\x00' in term):
        raise ValueError('查找文字须为 2—100 字')
    who=actor(request.user)
    f,row=_load(who,attachment_id)
    stamp=_stamp(f,row)
    verify(f.blob)
    status=row.status if row else 'PENDING'
    progress=row.progress if row else {}
    unit=row.locations.filter(position=page-1).first() if row else None
    if unit and unit.location.get('page')!=page:raise Conflict('页码信息已变化，请刷新预览')
    results=[]
    if term and row:
        results=[{'page':u.position+1,'ocr':bool(u.location.get('ocr')),
                  'highlight':indexed_search.excerpt(u,term)['highlight']}
                 for u in row.locations.filter(folded__contains=term).order_by('position')]
    value=unit.text if unit else ''
    source='ocr' if unit and unit.location.get('ocr') else 'native' if value else 'none'
    if page in progress.get('remaining',[]):source='waiting'
    if str(page) in progress.get('failed',{}):source='failed'
    if page in progress.get('blank',[]):source='blank'
    failure=MESSAGES.get(row.failure_code,'') if row else ''
    start=(chunk-1)*8000
    chunks=max(1,(len(value)+7999)//8000)
    if chunk>chunks:raise ValueError('本页没有该段文字')
    if _stamp(*_load(who,attachment_id))!=stamp:
        raise Conflict('索引、原件或查阅权限已变化，请重新读取')
    audit(who,'drawing.page_text.read',f.pk,iteration=str(f.iteration_id),page=page,
          chunk=chunk,source=source,search=bool(term),state=status)
    return {'attachment_id':str(f.pk),'iteration_id':str(f.iteration_id),'page':page,
            'source':source,'text':value[start:start+8000],'chunk':chunk,'chunks':chunks,
            'matches':results,'status':status,'note':failure,'ocr_enabled':settings.EDM_OCR_ENABLED,
            'reduced':page in progress.get('reduced',[]),'ocr_pages':progress.get('recognized',0),
            'page_count':row.units if row else 0,'index_updated':row.updated if row else None,
            'incomplete':status not in ('READY','NO_TEXT') or bool(row and row.omissions)}
