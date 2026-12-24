"""Job-scoped pull protocol. Results are evidence candidates, never formal CAD truth."""
import hashlib,hmac,io,json,secrets,uuid
from datetime import timedelta
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from edm.core.services import audit,Forbidden,Conflict,canonical,require as core_require
from edm.core.models import Attachment,Document
from edm.core.storage import verify,path_for,store,validate_path
from .models import CADNode,CADTask,DependencyManifest
from . import cad_packages
from .drawing import require_source
from .dependencies import attachment_for
from .catalog import text

OPERATIONS={'EXTRACT_REFERENCES','EXTRACT_PROPERTIES','EXPORT_STEP','EXPORT_PDF'}

@transaction.atomic
def create_node(user,name,capabilities):
    core_require(user,'manage')
    if not isinstance(capabilities,list) or not capabilities or not set(capabilities)<=OPERATIONS:raise ValueError('节点能力无效')
    secret=secrets.token_urlsafe(40);node=CADNode.objects.create(name=text(name,'节点名称',100),capabilities=capabilities,
        secret_hash=hashlib.sha256(secret.encode()).hexdigest(),created_by=user)
    audit(user,'cad.node.create',node.pk,capabilities=capabilities)
    return node,str(node.pk)+'.'+secret

def authenticate_node(header):
    try:
        if not header.startswith('Bearer '):raise Forbidden()
        credential=header.removeprefix('Bearer ');ident,secret=credential.split('.',1)
        node=CADNode.objects.get(pk=ident,active=True)
        if not hmac.compare_digest(node.secret_hash,hashlib.sha256(secret.encode()).hexdigest()):raise Forbidden()
        return node
    except (ValueError,CADNode.DoesNotExist):raise Forbidden()

@transaction.atomic
def create_task(user,data):
    Document.objects.select_for_update().get(pk=Attachment.objects.values_list('iteration__revision__document_id',flat=True).get(pk=data['attachment_id']))
    file=attachment_for(user,data['attachment_id']);require_source(user,file,True)
    node=CADNode.objects.get(pk=data['node_id'],active=True);operation=data.get('operation')
    if operation not in OPERATIONS or operation not in node.capabilities:raise ValueError('节点未声明该能力')
    configuration=text(data.get('configuration','Default'),'配置',100)
    dependency=DependencyManifest.objects.get(pk=data['dependency_id']) if data.get('dependency_id') else None
    manifest=cad_packages.freeze(user,file,configuration,dependency)
    task=CADTask.objects.create(node=node,attachment=file,source_hash=file.blob.sha256,configuration=text(data.get('configuration','Default'),'配置',100),
        operation=operation,requested_by=user,input_dependency=dependency,input_manifest=manifest,input_sha256=cad_packages.digest(manifest))
    audit(user,'cad.task.create',file.iteration.revision.document_id,node=str(node.pk),task=str(task.pk),source_hash=task.source_hash,operation=operation)
    return task

def source_allowed(task):
    task.requested_by.refresh_from_db();attachment_for(task.requested_by,task.attachment_id);require_source(task.requested_by,task.attachment,True)
    if task.source_hash!=task.attachment.blob.sha256:raise Conflict('节点任务源版本已不一致')
    cad_packages.authorize(task.requested_by,task)

@transaction.atomic
def claim(node):
    node.refresh_from_db()
    if not node.active:raise Forbidden()
    task=CADTask.objects.select_for_update(skip_locked=True).filter(node=node,operation__in=node.capabilities).filter(Q(status='PENDING')|Q(status='RUNNING',lease_until__lt=timezone.now())).order_by('created_at').first()
    if not task:return None
    if task.attempts>=3:task.status='FAILED';task.error='节点租约超时达到三次';task.save();return None
    try:source_allowed(task)
    except (Forbidden,Conflict):
        task.status='CANCELLED';task.error='发起人已失去源资料权限';task.save();audit(task.requested_by,'cad.task.cancelled',task.pk,node=str(node.pk));return None
    task.status='RUNNING';task.token=uuid.uuid4();task.lease_until=timezone.now()+timedelta(minutes=5);task.attempts+=1;task.save()
    audit(task.requested_by,'cad.task.claim',task.pk,node=str(node.pk),attempt=task.attempts)
    manifest=cad_packages.manifest(task)
    return {'id':str(task.pk),'protocol_version':2,'token':str(task.token),'lease_until':task.lease_until.isoformat(),'source_hash':task.source_hash,
        'input_manifest':manifest,'input_sha256':cad_packages.digest(manifest),'package_url':f'/api/engineering/node/tasks/{task.pk}/package',
        'source_attachment_id':str(task.attachment_id),'source_iteration_id':str(task.attachment.iteration_id),'filename':task.attachment.name,
        'operation':task.operation,'configuration':task.configuration,'source_url':f'/api/engineering/node/tasks/{task.pk}/source'}

def leased(node,task_id,token,allow_success=False):
    node.refresh_from_db()
    if not node.active:raise Forbidden()
    task=CADTask.objects.get(pk=task_id,node=node)
    if str(task.token)!=str(token) or not (task.status=='RUNNING' or allow_success and task.status=='SUCCESS'):raise Conflict('节点任务凭据已过期或不匹配')
    if task.status!='SUCCESS' and (not task.lease_until or task.lease_until<=timezone.now()):raise Conflict('节点租约已过期；请保留本地结果并重新领取')
    source_allowed(task);return task

@transaction.atomic
def complete(node,task_id,token,data,upload=None):
    list(CADTask.objects.select_for_update().filter(pk=task_id,node=node))
    task=leased(node,task_id,token,True)
    if data.get('source_hash')!=task.source_hash or data.get('configuration')!=task.configuration:raise Conflict('回传源版本或配置不匹配')
    if task.input_sha256 and data.get('input_sha256')!=task.input_sha256:raise Conflict('回传任务包摘要不匹配')
    software=text(data.get('software'),'原生 CAD 软件、版本与适配器',150);evidence=text(data.get('evidence'),'处理证据',1000)
    if data.get('result')=='FAILED':
        if task.status=='SUCCESS':raise Conflict('成功结果不能改写')
        task.status='FAILED';task.error=evidence;task.lease_until=None;task.save();audit(task.requested_by,'cad.task.failed',task.pk,node=str(node.pk),error=evidence);return task
    if data.get('result')!='SUCCESS':raise ValueError('节点结果无效')
    result={'software':software,'evidence':evidence,'source_hash':task.source_hash,'configuration':task.configuration,
        'test_only':data.get('test_only',True) is not False,'requires_manual_verification':True}
    if task.input_sha256:result['input_sha256']=task.input_sha256
    if 'details' in data:
        if not isinstance(data['details'],dict) or len(canonical(data['details']))>65536:raise ValueError('CAD 处理明细无效或过大')
        result['details']=data['details']
    if task.operation=='EXTRACT_REFERENCES':
        references=data.get('references')
        if not isinstance(references,list) or len(references)>2000:raise ValueError('节点引用清单无效或超限')
        clean=[]
        for entry in references:
            clean.append({'path':validate_path(text(entry.get('path'),'参照原路径',240)),'configuration':text(entry.get('configuration','Default'),'参照配置',100),
                'missing':entry.get('missing') is True,'reference_type':text(entry.get('reference_type','file'),'参照类型',30)})
            if clean[-1]['reference_type'] not in {'file','virtual','suppressed','external'}:raise ValueError('CAD 参照类型无效')
            if entry.get('parent_path'):clean[-1]['parent_path']=validate_path(text(entry['parent_path'],'上级参照原路径',240))
        result['references']=clean;content=canonical(result)
    elif task.operation=='EXTRACT_PROPERTIES':
        from .cad_properties import clean_properties
        result['properties']=clean_properties(data.get('properties'));content=canonical(result)
    else:
        if not upload or upload.size>100*1024*1024:raise ValueError('请提供限额内的转换原始输出')
        content=upload.read()
        if task.operation=='EXPORT_STEP' and not content.lstrip().startswith(b'ISO-10303-21;'):raise ValueError('回传内容不是 STEP 交换文件')
        if task.operation=='EXPORT_PDF':
            from pypdf import PdfReader
            try:
                reader=PdfReader(io.BytesIO(content),strict=True)
                if reader.is_encrypted or not 1<=len(reader.pages)<=200:raise ValueError()
            except Exception:raise ValueError('回传 PDF 损坏、加密、空白或超过页数限额') from None
    digest=hashlib.sha256(content).hexdigest()
    if data.get('sha256') and data['sha256']!=digest:raise ValueError('节点回传 SHA-256 错误')
    if task.status=='SUCCESS':
        if task.output.sha256==digest and task.result==result:return task
        raise Conflict('节点成功结果不可覆盖')
    task.output=store(io.BytesIO(content));task.result=result;task.status='SUCCESS';task.error='';task.lease_until=None;task.save()
    audit(task.requested_by,'cad.task.complete',task.pk,node=str(node.pk),sha256=digest,test_only=result['test_only']);return task

@transaction.atomic
def retry_task(user,task_id):
    task=CADTask.objects.select_for_update().get(pk=task_id);attachment_for(user,task.attachment_id);require_source(user,task.attachment,True)
    if task.status not in {'FAILED','CANCELLED'}:raise Conflict('此原生 CAD 任务无需重试')
    if not task.node.active:raise Conflict('原节点已撤销，请创建新任务并选择有效节点')
    source_allowed(task)
    task.status='PENDING';task.token=None;task.lease_until=None;task.attempts=0;task.error='';task.save()
    audit(user,'cad.task.retry',task.pk,node=str(task.node_id),source_hash=task.source_hash);return task
