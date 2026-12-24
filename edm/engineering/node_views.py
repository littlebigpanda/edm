import json
import tempfile,zipfile
from datetime import timedelta
from django.conf import settings
from django.utils import timezone
from django.http import FileResponse
from django.db import transaction
from django.views.decorators.csrf import csrf_exempt
from edm.core.views import api,body
from edm.core.services import require,audit,Forbidden,Conflict
from edm.core.storage import path_for,verify
from .models import CADNode,CADTask
from .cad_nodes import create_node,authenticate_node,create_task,claim,leased,complete,source_allowed
from . import cad_packages,cad_renditions

@api(('GET','POST'))
def nodes(request):
    require(request.user,'manage')
    if request.method=='POST':
        data=body(request)
        if data.get('operation')=='revoke':
            with transaction.atomic():
                node=CADNode.objects.select_for_update().get(pk=data['id']);node.active=False;node.save(update_fields=['active'])
                cancelled=CADTask.objects.filter(node=node,status__in=['PENDING','RUNNING']).update(status='CANCELLED',token=None,lease_until=None,error='节点凭据已撤销')
                audit(request.user,'cad.node.revoke',node.pk,cancelled_tasks=cancelled)
            return {'ok':True,'cancelled_tasks':cancelled}
        node,key=create_node(request.user,data.get('name'),data.get('capabilities'));return {'id':str(node.pk),'key':key,'display_once':True}
    return {'items':list(CADNode.objects.values('id','name','capabilities','active','created_at'))}

@api(('GET','POST'))
def tasks(request):
    if request.method=='POST':return {'id':str(create_task(request.user,body(request)).pk)}
    result=[]
    for task in CADTask.objects.order_by('-created_at'):
        try:source_allowed_for_view(request.user,task)
        except (Forbidden,Conflict):continue
        result.append({'id':str(task.pk),'node':task.node.name,'attachment_id':str(task.attachment_id),'filename':task.attachment.name,
            'document_id':str(task.attachment.iteration.revision.document_id),'source_iteration_id':str(task.attachment.iteration_id),
            'input_sha256':task.input_sha256,'input_dependency_id':str(task.input_dependency_id) if task.input_dependency_id else None,
            'input_files':len(cad_packages.manifest(task)['entries']),
            'output_hash':task.output.sha256 if task.output_id else None,
            'verification':verification_data(task),
            'source_hash':task.source_hash,'configuration':task.configuration,'operation':task.operation,'status':task.status,'attempts':task.attempts,
            'requested_by_id':task.requested_by_id,
            'result':task.result,'error':task.error,'has_output':bool(task.output_id)})
        if len(result)>=200:break
    return {'items':result,'nodes':list(CADNode.objects.filter(active=True).values('id','name','capabilities'))}

def source_allowed_for_view(user,task):
    from .dependencies import attachment_for
    attachment_for(user,task.attachment_id);cad_packages.authorize(user,task)

def verification_data(task):
    if not hasattr(task,'verification'):return None
    value=task.verification
    return {'id':str(value.pk),'actor_id':value.actor_id,'evidence':value.evidence,'created_at':value.created_at,
        'recalled':hasattr(value,'recall'),'recall_reason':value.recall.reason if hasattr(value,'recall') else None}

@api(('POST',))
def candidate_command(request,task_id,action):
    data=body(request)
    if action=='adopt-properties':
        from .cad_properties import adopt
        entry=adopt(request.user,task_id,data)
        return {'id':str(entry.pk),'iteration_id':str(entry.iteration_id)}
    if action=='verify':entry=cad_renditions.record(request.user,task_id,data);return {'id':str(entry.pk)}
    if action=='recall':entry=cad_renditions.recall(request.user,task_id,data.get('reason'));return {'id':str(entry.pk)}
    if action=='adopt':
        entry=cad_renditions.adopt(request.user,task_id,data)
        return {'id':str(entry.pk),'iteration_id':str(entry.iteration_id)}
    raise ValueError('未知 CAD 候选操作')

@api()
def property_context(request,task_id):
    from .cad_properties import context
    return context(request.user,task_id)

@api()
def reference_options(request):
    from .cad_reference_drafts import options
    return options(request.user,request.GET['item_id'])

@api(('GET','POST'))
def reference_draft(request,task_id):
    from .cad_reference_drafts import draft,save
    if request.method=='POST':
        data=body(request);value=save(request.user,data['item_id'],task_id,data)
        return {'id':str(value.pk),'sha256':value.sha256}
    return draft(request.user,request.GET['item_id'],task_id)

@api()
def candidate_options(request):
    from edm.core.models import Attachment
    from edm.core.access import visible_iteration,can
    result=[]
    for file in Attachment.objects.filter(pk=request.GET['attachment_id']).select_related('iteration__revision__document'):
        if request.GET.get('baseline'):
            from edm.manufacturing.context import authorize_file
            authorize_file(request.user,file,request.GET['baseline'],request.GET.get('rework'))
        elif request.GET.get('rework') or not visible_iteration(request.user,file.iteration):raise Forbidden()
        require(request.user,'preview',file.iteration.revision.document)
        for task in CADTask.objects.filter(attachment=file,operation='EXPORT_PDF',status='SUCCESS',verification__isnull=False).order_by('-created_at'):
            try:cad_renditions.authorize_preview(request.user,task,request.GET.get('baseline'),request.GET.get('rework'))
            except (Forbidden,Conflict):continue
            result.append({'id':str(task.pk),'configuration':task.configuration,'source_hash':task.source_hash,'output_hash':task.output.sha256,'verification':verification_data(task)})
    return {'items':result}

@api(('GET','HEAD'))
def candidate_preview(request,task_id):
    task=CADTask.objects.select_related('attachment__iteration__revision__document','output').get(pk=task_id)
    blob=cad_renditions.authorize_preview(request.user,task,request.GET.get('baseline'),request.GET.get('rework'))
    audit(request.user,'cad.candidate.preview',task.attachment.iteration.revision.document_id,task=str(task.pk),sha256=blob.sha256)
    response=FileResponse(path_for(blob).open('rb'),content_type='application/pdf')
    response['Content-Disposition']='inline; filename="verified-cad-preview.pdf"';response['X-Content-SHA256']=blob.sha256
    return response

@api()
def task_output(request,task_id):
    task=CADTask.objects.get(pk=task_id);source_allowed_for_view(request.user,task)
    if task.status!='SUCCESS' or not task.output_id:raise ValueError('节点尚未成功处理')
    verify(task.output);suffix='.json' if task.operation in {'EXTRACT_REFERENCES','EXTRACT_PROPERTIES'} else '.step' if task.operation=='EXPORT_STEP' else '.pdf'
    audit(request.user,'cad.task.output',task.pk,sha256=task.output.sha256)
    return FileResponse(path_for(task.output).open('rb'),as_attachment=True,filename='candidate-'+str(task.pk)+suffix)

@api(('POST',))
def task_retry(request,task_id):
    from .cad_nodes import retry_task
    return {'id':str(retry_task(request.user,task_id).pk)}

@csrf_exempt
@api(('POST',),auth=False)
def node_claim(request):
    node=authenticate_node(request.headers.get('Authorization',''));return {'task':claim(node)}

@csrf_exempt
@api(('GET',),auth=False)
def node_source(request,task_id):
    node=authenticate_node(request.headers.get('Authorization',''));task=leased(node,task_id,request.headers.get('X-Task-Token',''))
    audit(task.requested_by,'cad.task.source',task.pk,node=str(node.pk),sha256=task.source_hash)
    response=FileResponse(path_for(task.attachment.blob).open('rb'),as_attachment=True,filename=task.attachment.name);response['X-Content-SHA256']=task.source_hash;return response

@csrf_exempt
@api(('GET',),auth=False)
def node_package(request,task_id):
    node=authenticate_node(request.headers.get('Authorization',''));task=leased(node,task_id,request.headers.get('X-Task-Token',''))
    manifest,files=cad_packages.authorize(task.requested_by,task,True)
    packet=tempfile.SpooledTemporaryFile(max_size=8*1024*1024,mode='w+b',dir=settings.RUNTIME/'tmp')
    try:
        with zipfile.ZipFile(packet,'w',zipfile.ZIP_STORED,allowZip64=True) as archive:
            for entry,file in files:archive.write(path_for(file.blob),entry['path'])
        source_allowed(task);packet.seek(0)
        response=FileResponse(packet,as_attachment=True,filename='fixed-cad-input.zip')
        response['X-Input-SHA256']=cad_packages.digest(manifest)
        audit(task.requested_by,'cad.task.package',task.pk,input_sha256=cad_packages.digest(manifest),files=len(files))
        return response
    except Exception:packet.close();raise

@csrf_exempt
@api(('POST',),auth=False)
def node_heartbeat(request,task_id):
    node=authenticate_node(request.headers.get('Authorization',''))
    with transaction.atomic():
        CADTask.objects.select_for_update().get(pk=task_id,node=node)
        task=leased(node,task_id,request.headers.get('X-Task-Token',''))
        from edm.core.models import AuditEvent
        started=AuditEvent.objects.filter(action='cad.task.claim',object_id=str(task.pk)).order_by('-pk').first()
        if not started or timezone.now()>started.created_at+timedelta(minutes=20):raise Conflict('本次 CAD 执行已超过 20 分钟，请保留工作目录并重新处理')
        task.lease_until=timezone.now()+timedelta(minutes=5);task.save(update_fields=['lease_until'])
        return {'lease_until':task.lease_until.isoformat()}

@api()
def input_options(request):
    from .dependencies import attachment_for,check_manifest
    from .models import DependencyManifest
    file=attachment_for(request.user,request.GET['attachment_id']);result=[]
    for dependency in DependencyManifest.objects.filter(root_attachment=file).select_related('iteration__revision__item')[:100]:
        try:check_manifest(request.user,dependency)
        except (Forbidden,Conflict):continue
        result.append({'id':str(dependency.pk),'configuration':dependency.configuration,'sha256':dependency.sha256,
            'label':dependency.iteration.revision.item.code+' · '+dependency.iteration.revision.label+' · '+dependency.configuration})
    return {'items':result}

@csrf_exempt
@api(('POST',),auth=False)
def node_complete(request,task_id):
    node=authenticate_node(request.headers.get('Authorization',''))
    data=json.loads(request.POST.get('metadata','{}')) if request.content_type=='multipart/form-data' else body(request)
    task=complete(node,task_id,request.headers.get('X-Task-Token',''),data,request.FILES.get('output'));return {'id':str(task.pk),'status':task.status}
