"""Identity, intake and processing slots. Never accept a client supplied blob or vault path."""
import hashlib
from pathlib import Path
import uuid

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction

from .. import access
from ..configuration import text
from ..document_bundles import actor
from ..models import Attachment, Document, Scope, TitleCapture, TitleLayout
from ..services import Conflict, Forbidden, active_revision, audit
from ..storage import store, validate_path, verify
from .schema import DEFAULT_CONFIG, SUPPORTED, configuration, number

EDIT={'edit','view','preview'}
CREATE=EDIT|{'create'}
FILE_RELS=('blob','iteration__revision__document__scope')
JOB_RELS=('source','preview','intake_scope','requested_by','attachment__iteration__revision__document__scope')
LIMIT=30*1024**2


def identifier(value):
    try:return uuid.UUID(str(value))
    except (ValueError,AttributeError,TypeError):raise ValueError('请求标识无效，请刷新') from None


def clean_text(value,label,limit,blank=False):
    v=text(value,label,limit,empty=blank)
    if any(ord(c)<32 or 0xd800<=ord(c)<=0xdfff for c in v):
        raise ValueError(label+'含无效字符')
    return v


def object_data(data):
    if not isinstance(data,dict):raise ValueError('请检查请求参数')
    return data


def editor(user):
    user=actor(user)
    if not EDIT<=access.actions_for(user) or access.role(user)=='production':
        raise Forbidden()
    return user


def intake_scopes(user):
    company=user.profile.company_id
    if not company:return {}
    scopes={s.pk:s for s in Scope.objects.all()}
    rights=access.scope_permissions(user,CREATE,scopes=scopes)
    return {i:scopes[i] for i,actions in rights.items()
            if CREATE<=actions and scopes[i].company_id in (None,company)}


def authorize_file(user,file,*,current=True):
    iteration=file.iteration
    rev=iteration.revision
    doc=rev.document
    if (doc.verification in ('IMPORT_RETRACTED','DRAFT_WITHDRAWN') or
            not EDIT<=access.document_actions(user,doc) or not access.visible_iteration(user,iteration)):
        raise Forbidden()
    if current and (rev.status!='DRAFT' or rev.head_id!=iteration.pk or active_revision(doc).pk!=rev.pk):
        raise Conflict('当前版本不再是活动草稿，请重新打开图纸')
    return doc


def authorize(user,job,*,current=True,internal=False):
    if job.batch_source_id:
        if not internal:raise Forbidden()
        from .sets import authorize_capture
        return authorize_capture(user,job)
    if job.attachment_id:
        if job.source_id!=job.attachment.blob_id or job.filename!=job.attachment.name:
            raise Forbidden()
        authorize_file(user,job.attachment,current=current)
    elif job.requested_by_id!=user.pk or job.intake_scope_id not in intake_scopes(user):
        raise Forbidden()
    if job.status in ('ACCEPTED','DISMISSED'):
        raise Conflict('该建档任务已结束，请刷新列表')
    if job.source_hash!=job.source.sha256:
        raise Conflict('原件摘要不一致，请联系管理员')
    return job


def get_job(user,pk,*,lock=False,current=True):
    query=TitleCapture.objects.select_related(*JOB_RELS)
    if lock:query=query.select_for_update(of=('self',))
    job=query.get(pk=pk)
    return authorize(editor(user),job,current=current)


def file_limit(name):
    suffix=Path(name).suffix.lower()
    if suffix not in SUPPORTED:return 0
    return min(settings.MAX_FILE_BYTES,20*1024**2 if suffix in ('.pdf','.dxf','.dwg') else LIMIT)


def validate_file(name,size):
    limit=file_limit(name)
    if not limit:raise ValueError('请选择 PDF、二维 DWG、DXF、PNG、JPEG、TIFF 或 WebP 文件')
    if not 0<size<=limit:raise ValueError('标题栏识别支持 PDF、DWG、DXF 各 20 MiB 以内或扫描图 30 MiB 以内')


def slot(user,file,page=1):
    return TitleCapture.objects.get_or_create(attachment=file,page=page,defaults={
        'requested_by':user,'source':file.blob,'source_hash':file.blob.sha256,
        'filename':file.name,'config':DEFAULT_CONFIG.copy()})


def schedule_checkin(user,iteration):
    """Only create lightweight slots on check-in. Parsing runs in a worker."""
    if not settings.EDM_TITLE_BLOCK_AUTO:return
    files=[f for f in iteration.attachments.select_related('blob')
           if 0<f.blob.size<=file_limit(f.name) and f.role!='reference']
    if not files or not EDIT<=access.document_actions(user,iteration.revision.document):return
    TitleCapture.objects.bulk_create([
        TitleCapture(attachment=f,source=f.blob,source_hash=f.blob.sha256,filename=f.name,
                     requested_by=user,config=DEFAULT_CONFIG.copy()) for f in files])


def receipt(job):
    return {'id':str(job.pk),'page':job.page,'generation':str(job.generation),'status':job.status}


@transaction.atomic
def queue(user,data):
    user=editor(user)
    file_id=identifier(object_data(data).get('attachment'))
    page=number(data.get('page',1),1,300,'识别页码')
    # Serialize with draft edits before claiming a slot.
    owner=Attachment.objects.values_list('iteration__revision__document_id',flat=True).get(pk=file_id)
    Document.objects.select_for_update().get(pk=owner)
    file=Attachment.objects.select_related(*FILE_RELS).get(pk=file_id)
    authorize_file(user,file)
    validate_file(file.name,file.blob.size)
    if page>1 and Path(file.name).suffix.lower() not in ('.pdf','.tif','.tiff','.dwg'):
        raise ValueError('该格式只支持单页')
    job,created=slot(user,file,page)
    if created:audit(user,'title.queue',job.pk,file=str(file.pk),page=page)
    return receipt(get_job(user,job.pk))


@transaction.atomic
def intake(user,data,upload):
    user=editor(user)
    key=identifier(data.get('key'))
    scope=number(data.get('scope'),1,2147483647,'资料区')
    if scope not in intake_scopes(user):raise Forbidden()
    if upload is None:raise ValueError('请上传一份图纸')
    name=validate_path(upload.name)
    if '/' in name:raise ValueError('建档须使用原文件名')
    validate_file(name,upload.size)
    User.objects.select_for_update().get(pk=user.pk)
    prior=TitleCapture.objects.filter(requested_by=user,intake_key=key).first()
    if prior:
        if prior.batch_source_id:raise Forbidden()
        digest=hashlib.sha256()
        for b in upload.chunks():digest.update(b)
        if (prior.filename,prior.source_hash,prior.intake_scope_id)!=(name,digest.hexdigest(),scope):
            raise Conflict('上传回执与当前文件或资料区不一致')
        return receipt(get_job(user,prior.pk))
    source=store(upload,max_bytes=file_limit(name))
    job=TitleCapture.objects.create(source=source,source_hash=source.sha256,filename=name,
        requested_by=user,intake_key=key,intake_scope_id=scope,config=DEFAULT_CONFIG.copy())
    audit(user,'title.intake',job.pk,scope=scope,sha256=source.sha256)
    return receipt(get_job(user,job.pk))


def current_generation(job,data):
    if str(job.generation)!=str(object_data(data).get('generation')):
        raise Conflict('这次识别已经更新，请重新核对图面')


@transaction.atomic
def reread(user,pk,data):
    job=get_job(user,pk,lock=True)
    current_generation(job,data)
    if job.status=='RUNNING':raise Conflict('正在读图，请稍后重试')
    if data.get('dismiss') is True:
        if job.attachment_id:raise ValueError('只能放弃尚未建档的任务')
        job.status='DISMISSED'
        job.due_at=None
        job.save()
        audit(user,'title.dismiss',pk,sha256=job.source_hash)
        return receipt(job)
    if 'template' in data:
        from .standards import resolve
        if 'config' in data:raise ValueError('企业模板与自定义选区不能同时提交')
        scope=job.intake_scope_id or job.attachment.iteration.revision.document.scope_id
        template=object_data(data['template'])
        if template.get('kind')=='panel':
            from .panels import choice
            if number(data.get('page',job.page),1,300,'页码')!=job.page:
                raise Conflict('只能在原页面选择标题栏')
            config=choice(job,template)
        else:config=resolve(user,scope,template,allow_match=template.get('kind')=='smart')
    else:
        config=configuration(data.get('config',{}))
    if config['method']=='ocr' and (not settings.EDM_OCR_ENABLED or job.filename.lower().endswith(('.dxf','.dwg'))):
        raise ValueError('当前文件或服务不支持强制 OCR')
    verify(job.source)
    page=number(data.get('page',job.page),1,300,'页码')
    if page!=job.page and job.attachment_id:
        raise ValueError('请为另一个页码单独创建任务')
    if page!=job.page and job.result and page>job.result['pages']:
        raise ValueError('页码超出原件范围')
    if page>1 and Path(job.filename).suffix.lower() not in ('.pdf','.tif','.tiff','.dwg'):
        raise ValueError('该格式只支持单页')
    job.page=page
    job.config=config
    job.generation=uuid.uuid4()
    job.requested_by=user
    job.status='PENDING'
    job.result={}
    job.engine=job.failure=''
    job.preview=None
    job.attempts=0
    job.due_at=None
    job.save()
    audit(user,'title.reread',pk,generation=str(job.generation),page=page,method=config['method'])
    return receipt(get_job(user,pk))


def layouts(user):
    return list(TitleLayout.objects.filter(owner=user).order_by('-updated').values('id','name','version','config'))


@transaction.atomic
def save_layout(user,data):
    user=editor(user)
    User.objects.select_for_update().get(pk=user.pk)
    query=TitleLayout.objects.filter(owner=user)
    if object_data(data).get('id'):
        entry=query.select_for_update().get(pk=identifier(data['id']))
        if entry.version!=data.get('version'):raise Conflict('模板已变更，请重新核对')
        entry.version+=1
    else:
        if data.get('delete') is True:raise ValueError('请选择模板')
        if query.count()>=30:raise ValueError('个人模板最多保存 30 份')
        entry=TitleLayout(owner=user)
    if data.get('delete') is True:
        audit(user,'title.layout.remove',entry.pk)
        entry.delete()
        saved=''
    else:
        entry.name=clean_text(data.get('name'),'模板名',60)
        entry.config=configuration(data.get('config'),layout=True)
        if query.exclude(pk=entry.pk).filter(name=entry.name).exists():raise Conflict('已有同名个人模板')
        entry.save()
        saved=str(entry.pk)
        audit(user,'title.layout.save',entry.pk,version=entry.version)
    return {'layouts':layouts(editor(user)),'saved':saved}
