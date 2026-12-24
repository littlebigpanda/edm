"""Declared CAD references and immutable human validation evidence; never parses native CAD."""
import hashlib
from pathlib import Path
from django.db import transaction
from edm.core.models import Attachment,Document
from edm.core.access import visible_iteration as doc_visible,can as doc_can
from edm.core.storage import validate_path,verify
from edm.core.services import canonical,audit,Conflict,Forbidden
from .models import Item,ItemIteration,DependencyManifest,DependencyValidation,FrozenMember
from .access import require,visible_iteration
from .catalog import text,expected

def attachment_for(user,ident):
    file=Attachment.objects.select_related('blob','iteration__revision__document').get(pk=ident)
    if file.iteration.revision.document.verification=='IMPORT_RETRACTED':raise Conflict('已撤销导入不能用于装配或 CAD 任务')
    if not doc_visible(user,file.iteration) or not doc_can(user,'download',file.iteration.revision.document):raise Forbidden('装配包包含未授权原件')
    verify(file.blob);return file

def validate_content(user,root_id,configuration,rows,edges):
    if not isinstance(rows,list) or not 1<=len(rows)<=2000:raise ValueError('依赖清单需 1—2000 个条目')
    root=attachment_for(user,root_id);seen=set();paths=set();entries=[]
    if Path(root.name).suffix.lower() not in {'.sldasm','.step','.stp'}:raise ValueError('装配主文件须为 SLDASM 或 STEP/STP')
    for row in rows:
        path=validate_path(text(row.get('path',''),'原相对路径',240));key=path.casefold()
        if key in seen:raise ValueError('依赖路径存在大小写冲突：'+path)
        seen.add(key);paths.add(path)
        kind=row.get('reference_type','file')
        if kind not in {'file','virtual','suppressed','external'}:raise ValueError('参照类型无效')
        entry={'path':path,'configuration':text(row.get('configuration',configuration),'配置',100),'reference_type':kind,
               'original_reference':text(row.get('original_reference',''),'原参照说明',500,False)}
        if kind in {'file','external'}:
            if not row.get('attachment_id'):raise ValueError('缺少文件的固定版本：'+path)
            file=attachment_for(user,row['attachment_id'])
            if Path(path).name!=file.name:raise ValueError('依赖包不能重命名原生文件：'+path)
            entry.update(attachment_id=str(file.pk),iteration_id=str(file.iteration_id),sha256=file.blob.sha256,size=file.blob.size)
        elif kind=='virtual':
            entry['embedded_in']=validate_path(text(row.get('embedded_in',''),'虚拟件宿主路径',240))
            entry['evidence']=text(row.get('evidence',''),'虚拟件核验说明',500)
        else:entry['evidence']=text(row.get('evidence',''),'被压缩件/未启用配置说明',500)
        entries.append(entry)
    roots=[entry for entry in entries if entry.get('attachment_id')==str(root.pk)]
    if len(roots)!=1:raise ValueError('依赖清单须且仅须包含一次装配主文件')
    for entry in entries:
        if entry['reference_type']=='virtual' and entry['embedded_in'] not in paths:raise ValueError('虚拟件宿主不在清单中')
        if entry['path'].casefold().startswith('_edm/'):raise ValueError('_edm 为系统清单保留目录')
    if not isinstance(edges,list) or len(edges)>4000:raise ValueError('依赖边列表无效或过大')
    graph={path:[] for path in paths};clean_edges=[]
    for edge in edges:
        if not isinstance(edge,dict) or edge.get('from') not in paths or edge.get('to') not in paths:raise ValueError('依赖边存在未声明/缺失文件')
        if edge['from']==edge['to']:raise ValueError('CAD 依赖不能引用自身')
        graph[edge['from']].append(edge['to']);clean_edges.append({'from':edge['from'],'to':edge['to']})
    visited=set()
    def visit(path,stack=()):
        if path in stack:raise ValueError('CAD 依赖存在循环')
        if len(stack)>64:raise ValueError('CAD 依赖超过 64 层')
        if path in visited:return
        for child in graph[path]:visit(child,(*stack,path))
        visited.add(path)
    visit(roots[0]['path'])
    if visited!=paths:raise ValueError('存在未连接到装配主文件的依赖条目')
    return root,{'schema':'rt.cad-dependencies/1','root_path':roots[0]['path'],'configuration':configuration,'entries':entries,'edges':clean_edges,
                 'basis':'declared references; native CAD extraction/opening requires a human or separately validated connector'}

@transaction.atomic
def create_manifest(user,item_id,version,data,candidate_source=None):
    item=Item.objects.select_for_update().get(pk=item_id);require(user,'edit',item);expected(item,version)
    revision=item.revisions.order_by('-number').first();iteration=revision.head
    if revision.status!='DRAFT' or FrozenMember.objects.filter(item_iteration=iteration).exists():raise Conflict('已冻结的物料内容不能新增依赖，请保存新工作版本')
    if item.kind!='assembly':raise ValueError('装配依赖清单仅用于装配类物料')
    if hasattr(iteration,'dependency'):raise Conflict('此工作版本已有依赖清单；修改须保存新物料工作版本')
    configuration=text(data.get('configuration',revision.configuration),'装配配置',100)
    if configuration!=revision.configuration:raise ValueError('装配依赖配置须与物料修订配置一致')
    entries=data['entries']
    if not isinstance(entries,list) or not 1<=len(entries)<=2000 or any(not isinstance(row,dict) for row in entries):raise ValueError('依赖清单需 1—2000 个条目')
    identities=[data['root_attachment_id']]+[row['attachment_id'] for row in entries if row.get('attachment_id')]
    documents=Attachment.objects.filter(pk__in=identities).values_list('iteration__revision__document_id',flat=True)
    list(Document.objects.select_for_update().filter(pk__in=documents).order_by('pk'))
    root,content=validate_content(user,data['root_attachment_id'],configuration,data['entries'],data.get('edges',[]))
    if candidate_source is not None:content['candidate_source']=candidate_source
    if not iteration.documents.filter(document_iteration_id=root.iteration_id).exists():raise ValueError('装配主文件须关联到此物料的固定文档版本')
    manifest=DependencyManifest.objects.create(iteration=iteration,root_attachment=root,configuration=configuration,
        content=content,sha256=hashlib.sha256(canonical(content)).hexdigest(),created_by=user)
    item.version+=1;item.save(update_fields=['version']);audit(user,'cad.manifest',item.pk,manifest=str(manifest.pk),hash=manifest.sha256)
    return manifest

def check_manifest(user,manifest):
    if not visible_iteration(user,manifest.iteration):raise Forbidden()
    if hashlib.sha256(canonical(manifest.content)).hexdigest()!=manifest.sha256:raise Conflict('依赖清单摘要不一致')
    from .cad_reference_drafts import check_origin
    check_origin(manifest)
    for entry in manifest.content['entries']:
        if entry.get('attachment_id'):
            file=attachment_for(user,entry['attachment_id'])
            if file.blob.sha256!=entry['sha256'] or file.blob.size!=entry['size']:raise Conflict('依赖文件与固定校验值不一致')
    return manifest.validations.order_by('-pk').first()

@transaction.atomic
def record_validation(user,manifest_id,data):
    manifest=DependencyManifest.objects.select_related('iteration__revision__item').get(pk=manifest_id)
    item=Item.objects.select_for_update().get(pk=manifest.iteration.revision.item_id);require(user,'edit',item)
    if FrozenMember.objects.filter(item_iteration=manifest.iteration).exists():raise Conflict('已送审清单的验证记录已冻结；修改须建立新工作版本')
    check_manifest(user,manifest)
    result=data.get('result')
    if result not in {'VERIFIED','FAILED'}:raise ValueError('验证结果无效')
    if result=='VERIFIED' and (data.get('clean_workspace_confirmed') is not True or data.get('opened_successfully') is not True):
        raise ValueError('通过记录须明确确认干净工作目录及在 CAD 中成功打开；演练流程须标记为测试')
    hashes=data.get('checked_hashes',{})
    expected_hashes={entry['path']:entry['sha256'] for entry in manifest.content['entries'] if entry.get('sha256')}
    if result=='VERIFIED' and hashes!=expected_hashes:raise ValueError('人工核对文件清单与固定哈希不完整或不一致')
    validation=DependencyValidation.objects.create(manifest=manifest,actor=user,result=result,
        software=text(data.get('software',''),'CAD 软件与版本',150),evidence=text(data.get('evidence',''),'验证依据',1000),test_only=data.get('test_only',True) is not False)
    audit(user,'cad.validation',item.pk,manifest=str(manifest.pk),validation=validation.pk,result=result,test_only=validation.test_only)
    return validation
