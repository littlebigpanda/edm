"""Bring verified native reference candidates into explicit M2 mappings, never an automatic BOM."""
from django.db import transaction
from django.db.models import Q
from edm.core.services import audit,Conflict,Forbidden,canonical
from edm.core.models import Document
from .models import CADTask,Item,DependencyManifest
from .access import require
from .catalog import text
from .cad_packages import authorize,manifest,digest
from .cad_renditions import live
from .dependencies import create_manifest

def item_head(user,item):
    require(user,'view',item);require(user,'edit',item)
    revision=item.revisions.order_by('-number').first()
    if item.kind!='assembly' or revision.status!='DRAFT':raise Conflict('请使用装配类物料的当前草稿')
    return revision

def permitted_task(user,item,task):
    revision=item_head(user,item)
    if task.operation!='EXTRACT_REFERENCES' or not hasattr(task,'verification'):raise Conflict('请选择已独立核验的引用提取候选')
    live(task.verification);authorize(user,task,True)
    if task.configuration!=revision.configuration or not revision.head.documents.filter(document_iteration_id=task.attachment.iteration_id).exists():
        raise Conflict('候选源迭代与配置必须是当前物料明确关联的固定版本')
    return revision

def options(user,item_id):
    item=Item.objects.get(pk=item_id);revision=item_head(user,item);rows=[]
    sources=revision.head.documents.values_list('document_iteration_id',flat=True)
    tasks=CADTask.objects.filter(operation='EXTRACT_REFERENCES',status='SUCCESS',verification__isnull=False,
        attachment__iteration_id__in=sources,configuration=revision.configuration).filter(
            Q(attachment__name__iendswith='.sldasm')|Q(attachment__name__iendswith='.step')|Q(attachment__name__iendswith='.stp')
        ).select_related('attachment__blob','output','verification').order_by('-created_at')
    for task in tasks:
        try:permitted_task(user,item,task)
        except (Forbidden,Conflict):continue
        rows.append({'id':str(task.pk),'filename':task.attachment.name,'configuration':task.configuration,
            'source_hash':task.source_hash,'created_at':task.created_at})
        if len(rows)==100:break
    return {'items':rows}

def draft(user,item_id,task_id):
    item=Item.objects.get(pk=item_id);task=CADTask.objects.select_related('attachment__blob','verification','output').get(pk=task_id)
    permitted_task(user,item,task);packet=manifest(task);root_path=packet['root_path']
    known={row['path']:row for row in packet['entries'] if row.get('attachment_id')}
    rows={root_path:{'path':root_path,'attachment_id':str(task.attachment_id),'reference_type':'file',
        'configuration':task.configuration,'original_reference':'固定源装配文件','evidence':'','embedded_in':''}}
    edges=[];missing_parents=[]
    for candidate in task.result.get('references',[]):
        path=candidate['path'];bound=known.get(path)
        if path==root_path:raise Conflict('候选含装配自引用，请回原生 CAD 修正后重新提取')
        if path in rows and rows[path]['configuration']!=candidate['configuration']:raise Conflict('同一路径有多个配置，请人工拆分并明确配置映射')
        rows.setdefault(path,{'path':path,'attachment_id':bound['attachment_id'] if bound and bound['configuration']==candidate['configuration'] else '',
            'reference_type':candidate['reference_type'],'configuration':candidate['configuration'],
            'original_reference':'CAD 候选 '+str(task.pk),'evidence':'','embedded_in':''})
        parent=candidate.get('parent_path')
        if parent:edges.append({'from':parent,'to':path})
        else:missing_parents.append(path)
    if len(rows)>2000:raise ValueError('带主文件的映射草稿超过 2000 项')
    unique_edges=list({(row['from'],row['to']):row for row in edges}.values())
    fixed_files=[{'id':row['attachment_id'],'iteration_id':row['iteration_id'],'path':row['path'],
        'sha256':row['sha256'],'label':'固定包 / '+row['path']+' / '+row['sha256'][:12]} for row in known.values()]
    return {'task_id':str(task.pk),'item_id':str(item.pk),'version':item.version,'root_attachment_id':str(task.attachment_id),
        'configuration':task.configuration,'entries':list(rows.values()),'edges':unique_edges,'source_hash':task.source_hash,
        'missing_parent_paths':missing_parents,'requires_manual_mapping':True,'fixed_files':fixed_files}

@transaction.atomic
def save(user,item_id,task_id,data):
    item=Item.objects.select_for_update().get(pk=item_id);require(user,'edit',item)
    task=CADTask.objects.select_related('attachment__iteration__revision','verification','output').get(pk=task_id)
    # Same order as normal dependency saving: item first, documents in stable order.
    identities=[task.attachment_id]+[row.get('attachment_id') for row in data.get('entries',[]) if isinstance(row,dict) and row.get('attachment_id')]
    from edm.core.models import Attachment
    documents=Attachment.objects.filter(pk__in=identities).values_list('iteration__revision__document_id',flat=True)
    list(Document.objects.select_for_update().filter(pk__in=documents).order_by('pk'))
    permitted_task(user,item,task)
    key=text(data.get('key'),'候选映射操作标识',100);reason=text(data.get('reason'),'候选映射与人工修订依据',1000)
    if data.get('confirmed') is not True:raise ValueError('请逐项确认固定文件、配置与父子路径；候选不会自动视为依赖已验证')
    if str(data.get('root_attachment_id'))!=str(task.attachment_id) or data.get('configuration')!=task.configuration:
        raise Conflict('候选主文件或配置不匹配')
    signature=digest({field:data.get(field) for field in ['root_attachment_id','configuration','entries','edges']})
    old=DependencyManifest.objects.filter(iteration__revision__item=item,content__candidate_source__key=key,
        content__candidate_source__actor_id=user.pk).first()
    if old:
        origin=old.content['candidate_source']
        if origin['task_id']!=str(task.pk) or origin['mapping_hash']!=signature:raise Conflict('同一映射标识已用于其他候选或内容')
        return old
    origin={'task_id':str(task.pk),'verification_id':str(task.verification.pk),'source_hash':task.source_hash,
        'output_hash':task.output.sha256,'input_sha256':task.input_sha256,'key':key,'actor_id':user.pk,'reason':reason,'mapping_hash':signature}
    value=create_manifest(user,item.pk,data.get('version'),data,candidate_source=origin)
    audit(user,'cad.references.mapped',item.pk,task=str(task.pk),manifest=str(value.pk),reason=reason)
    return value

def check_origin(value,for_release=False):
    origin=value.content.get('candidate_source')
    if not origin:return
    task=CADTask.objects.select_related('output','verification').get(pk=origin['task_id'])
    if for_release:
        # Serialize source recall with a new engineering approval/publication.
        Document.objects.select_for_update().get(pk=task.attachment.iteration.revision.document_id)
    if (task.operation!='EXTRACT_REFERENCES' or task.status!='SUCCESS' or task.source_hash!=origin['source_hash']
        or task.output.sha256!=origin['output_hash'] or str(task.verification.pk)!=origin['verification_id']
        or task.attachment_id!=value.root_attachment_id or task.configuration!=value.configuration
        or task.input_sha256!=origin['input_sha256']):raise Conflict('装配候选来源绑定不一致')
    if for_release:live(task.verification)
