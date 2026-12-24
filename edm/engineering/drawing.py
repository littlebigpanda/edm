import io,json,os,shutil,uuid,zipfile
from datetime import timedelta
from urllib.parse import quote
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from edm.core.models import Attachment,Document
from edm.core.access import visible_iteration,can
from edm.core.services import audit,Forbidden,Conflict
from edm.core.storage import verify,path_for,store
from edm.core.gate import gate
from edm.core.worker import run_local_conversion
from .models import DrawingJob
from .catalog import text

def require_source(user,attachment,write=False):
    # Long conversions must not reuse cached lifecycle or current-release state.
    fresh=Attachment.objects.select_related('iteration__revision__document__current_release__snapshot').get(pk=attachment.pk)
    doc=fresh.iteration.revision.document
    if write and doc.verification=='IMPORT_RETRACTED':raise Conflict('已撤销导入不能创建制图或 CAD 任务')
    if not visible_iteration(user,fresh.iteration) or not can(user,'preview',doc) or (write and not can(user,'edit',doc)):raise Forbidden()
    return doc

@transaction.atomic
def request_drawing(user,attachment_id,layout='Model'):
    Document.objects.select_for_update().get(pk=Attachment.objects.values_list('iteration__revision__document_id',flat=True).get(pk=attachment_id))
    file=Attachment.objects.select_related('iteration__revision__document').get(pk=attachment_id);require_source(user,file,True)
    if not file.name.lower().endswith('.dxf'):raise ValueError('当前直接二维预览支持 DXF；DWG 请使用配套 PDF')
    if file.blob.size>20*1024*1024:raise ValueError('DXF 限 20 MB')
    job,created=DrawingJob.objects.get_or_create(attachment=file,layout=text(layout,'布局',100),converter='ezdxf-1.4.4-svg-v1',
        defaults={'source_hash':file.blob.sha256,'requested_by':user})
    if created:audit(user,'drawing.request',file.iteration.revision.document_id,job=str(job.pk),source_hash=job.source_hash,layout=job.layout)
    return job

@transaction.atomic
def retry_drawing(user,job_id):
    job=DrawingJob.objects.select_for_update().get(pk=job_id);require_source(user,job.attachment,True)
    if job.status!='FAILED':raise Conflict('此二维任务无需重试')
    previous=job.requested_by_id;job.requested_by=user;job.status='PENDING';job.attempts=0;job.error='';job.token=None;job.lease_until=None;job.save()
    audit(user,'drawing.retry',job.pk,source_hash=job.source_hash,previous_requester=previous);return job

def process_drawing():
    with gate():
        if (settings.RUNTIME/'maintenance.lock').exists():return False
        with transaction.atomic():
            job=DrawingJob.objects.select_for_update(skip_locked=True).filter(Q(status='PENDING')|Q(status='RUNNING',lease_until__lt=timezone.now())).order_by('created_at').first()
            if not job:return False
            if job.attempts>=3:job.status='FAILED';job.error='超过重试次数';job.save();return True
            job.status='RUNNING';job.token=uuid.uuid4();job.attempts+=1;job.lease_until=timezone.now()+timedelta(seconds=180);job.save()
            token=job.token
        work=settings.RUNTIME/'drawing-conversion'/str(token)
        try:
            doc=require_source(job.requested_by,job.attachment,True);verify(job.attachment.blob)
            if job.source_hash!=job.attachment.blob.sha256:raise Conflict('二维源版本不一致')
            work.mkdir(parents=True);source=work/'source.dxf';shutil.copyfile(path_for(job.attachment.blob),source);output=work/'preview.svg';metadata=work/'tree.json'
            remote=os.environ.get('EDM_CONVERTER_URL')
            if remote:
                import urllib.request
                request=urllib.request.Request(remote+'/convert-dxf',data=source.read_bytes(),headers={'Authorization':'Bearer '+os.environ['EDM_CONVERTER_TOKEN'],
                    'Content-Type':'application/dxf','X-DXF-Layout':quote(job.layout)},method='POST')
                with urllib.request.urlopen(request,timeout=130) as response:payload=response.read(32*1024*1024+1)
                if len(payload)>32*1024*1024:raise ValueError('DXF 返回超限')
                with zipfile.ZipFile(io.BytesIO(payload)) as packet:
                    if set(packet.namelist())!={'preview.svg','tree.json'} or sum(entry.file_size for entry in packet.infolist())>32*1024*1024:raise ValueError('DXF 返回清单无效')
                    output.write_bytes(packet.read('preview.svg'));metadata.write_bytes(packet.read('tree.json'))
            else:run_local_conversion(work,source,output,metadata,'convert_dxf.py',(job.layout,))
            from defusedxml import ElementTree
            root=ElementTree.fromstring(output.read_bytes())
            if root.tag!='{http://www.w3.org/2000/svg}svg':raise ValueError('二维转换结果无效')
            with transaction.atomic():
                locked=DrawingJob.objects.select_for_update().get(pk=job.pk)
                if locked.token!=token or locked.status!='RUNNING':return True
                job.requested_by.refresh_from_db();require_source(job.requested_by,job.attachment,True)
                with output.open('rb') as stream:locked.output=store(stream)
                locked.metadata=json.loads(metadata.read_text(encoding='utf-8'));locked.status='SUCCESS';locked.error='';locked.lease_until=None;locked.save()
                audit(job.requested_by,'drawing.success',doc.pk,job=str(job.pk),source_hash=job.source_hash,output_hash=locked.output.sha256)
        except Exception as error:
            with transaction.atomic():
                locked=DrawingJob.objects.select_for_update().get(pk=job.pk)
                if locked.token==token and locked.status=='RUNNING':
                    locked.status='FAILED';locked.error=str(error)[:1000];locked.lease_until=None;locked.save();audit(job.requested_by,'drawing.failed',job.pk,error=str(error)[:300])
        return True
