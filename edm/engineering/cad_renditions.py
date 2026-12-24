"""Human-verified CAD candidates, exact-source previews and explicit draft adoption."""
from pathlib import Path
from django.db import transaction
from edm.core.models import Document,Attachment
from edm.core.access import can,visible_iteration,role
from edm.core.services import require,Conflict,Forbidden,audit,expected,active_revision,checkin
from edm.core.storage import verify,validate_path
from .models import CADTask,CADVerification,CADVerificationRecall,CADAdoption
from .catalog import text
from .drawing import require_source
from .cad_packages import authorize

def live(verification):
    task=verification.task
    if task.status!='SUCCESS' or not task.output_id or verification.source_hash!=task.source_hash or verification.output_hash!=task.output.sha256 or verification.configuration!=task.configuration:
        raise Conflict('CAD 核验与固定候选内容不一致')
    if hasattr(verification,'recall'):raise Conflict('CAD 候选核验已撤回，请使用其他已核验配套文件')
    if task.result.get('test_only',True):raise Conflict('测试协议结果不能作为正式 CAD 核验依据')
    verify(task.output)
    return task

@transaction.atomic
def record(user,task_id,data):
    identity=CADTask.objects.values_list('attachment__iteration__revision__document_id',flat=True).get(pk=task_id)
    doc=Document.objects.select_for_update().get(pk=identity);require(user,'review',doc)
    task=CADTask.objects.select_related('output','attachment__blob').get(pk=task_id)
    require_source(user,task.attachment);authorize(user,task,True)
    if task.status!='SUCCESS' or not task.output_id or task.result.get('test_only',True):raise Conflict('仅可核验实际 CAD 软件成功生成的候选；测试协议结果不能放行')
    if task.requested_by_id==user.pk:raise ValueError('CAD 核验人与任务发起人须分离')
    if data.get('source_hash')!=task.source_hash or data.get('output_hash')!=task.output.sha256:raise Conflict('核验页面内容已变化，请重新打开')
    checks=data.get('checks')
    if not isinstance(checks,dict) or any(checks.get(key) is not True for key in ['opened_in_native_cad','configuration_checked','geometry_units_layout_checked']):
        raise ValueError('须确认源 CAD 重开、配置以及几何/单位/布局核对')
    evidence=text(data.get('evidence'),'CAD 对照核验依据',1000)
    old=CADVerification.objects.filter(task=task).first()
    if old:live(old);return old
    verify(task.output)
    verification=CADVerification.objects.create(task=task,actor=user,source_hash=task.source_hash,output_hash=task.output.sha256,
        configuration=task.configuration,evidence=evidence,checks={key:True for key in ['opened_in_native_cad','configuration_checked','geometry_units_layout_checked']})
    audit(user,'cad.candidate.verified',doc.pk,task=str(task.pk),verification=str(verification.pk),source_hash=task.source_hash,output_hash=task.output.sha256)
    return verification

@transaction.atomic
def recall(user,task_id,reason):
    identity=CADTask.objects.values_list('attachment__iteration__revision__document_id',flat=True).get(pk=task_id)
    doc=Document.objects.select_for_update().get(pk=identity);require(user,'void',doc);require(user,'view',doc)
    verification=CADVerification.objects.get(task_id=task_id)
    if not hasattr(verification,'recall'):
        CADVerificationRecall.objects.create(verification=verification,actor=user,reason=text(reason,'撤回核验依据',500))
        audit(user,'cad.candidate.recalled',doc.pk,task=str(task_id),verification=str(verification.pk))
    return verification

def authorize_preview(user,task,baseline_id=None,rework_id=None,*,record_access=True):
    if task.operation!='EXPORT_PDF' or not hasattr(task,'verification'):raise Conflict('该源文件暂无已核验的 CAD PDF 预览')
    live(task.verification)
    doc=task.attachment.iteration.revision.document
    if role(user)=='production' and not visible_iteration(user,task.attachment.iteration):raise Forbidden()
    if baseline_id:
        from edm.manufacturing.context import authorize_file
        authorize_file(user,task.attachment,baseline_id,rework_id,record_access=record_access)
    elif rework_id or not visible_iteration(user,task.attachment.iteration):raise Forbidden()
    require(user,'preview',doc)
    # Every dependency remains a permission boundary, without granting CAD source download.
    from .cad_packages import manifest
    if task.input_dependency_id:
        from .access import visible_iteration as engineering_visible
        if not engineering_visible(user,task.input_dependency.iteration,bound=True):raise Forbidden()
    for row in manifest(task)['entries']:
        if not row.get('attachment_id'):continue
        file=Attachment.objects.select_related('iteration__revision__document','blob').get(pk=row['attachment_id'])
        if role(user)=='production' and not visible_iteration(user,file.iteration):raise Forbidden()
        if not can(user,'view',file.iteration.revision.document) or not can(user,'preview',file.iteration.revision.document):raise Forbidden()
        if file.blob.sha256!=row['sha256'] or file.iteration.revision.status=='VOID':raise Conflict('CAD 配套源文件失效')
        if file.iteration_id!=task.attachment.iteration_id and file.iteration.revision.status not in {'RELEASED','SUPERSEDED'}:
            if not visible_iteration(user,file.iteration):raise Forbidden()
    return task.output

def check_provenance(iteration):
    attachments=list(iteration.attachments.select_related('blob'))
    for entry in iteration.metadata.get('cad_sources',[]):
        task=CADTask.objects.get(pk=entry['task_id']);verification=CADVerification.objects.get(pk=entry['verification_id'],task=task)
        live(verification)
        if entry['source_hash']!=task.source_hash or entry['output_hash']!=verification.output_hash:raise Conflict('CAD 来源追溯不一致')
        if not any(file.path==entry['path'] and file.blob.sha256==entry['output_hash'] for file in attachments):raise Conflict('CAD 候选来源与本迭代附件不一致')
        # Reusing a paired output after changing its native source requires regeneration.
        from .cad_packages import manifest
        native={'.dwg','.dxf','.sldprt','.sldasm','.slddrw','.step','.stp'}
        for row in manifest(task)['entries']:
            if not row.get('attachment_id') or Path(row['path']).suffix.lower() not in native:continue
            source=Attachment.objects.select_related('iteration__revision').get(pk=row['attachment_id'])
            if source.iteration.revision.document_id==iteration.revision.document_id and not any(file.blob.sha256==row['sha256'] for file in attachments):
                raise Conflict('原生 CAD 已变化，不能沿用旧候选，请重新生成并核验配套文件')

def retained_sources(doc,prepared):
    """A normal re-checkin cannot erase provenance of an already adopted output."""
    hashes={blob.sha256 for blob,_,_,_ in prepared};known={}
    for adoption in CADAdoption.objects.filter(iteration__revision__document=doc,task__output__sha256__in=hashes).select_related('task__output','task__verification').order_by('-created_at'):
        task=adoption.task
        known.setdefault(task.output.sha256,{'task_id':str(task.pk),'verification_id':str(task.verification.pk),
            'source_hash':task.source_hash,'output_hash':task.output.sha256,'configuration':task.configuration})
    return [{**known[blob.sha256],'path':path} for blob,path,_,_ in prepared if blob.sha256 in known]

@transaction.atomic
def adopt(user,task_id,data):
    task=CADTask.objects.select_related('attachment__iteration__revision','output').get(pk=task_id)
    doc=Document.objects.select_for_update().get(pk=task.attachment.iteration.revision.document_id)
    require(user,'edit',doc);require(user,'download',doc)
    key=text(data.get('key'),'采纳操作标识',100);path=validate_path(data.get('path',''));reason=text(data.get('reason'),'候选采纳及检入依据',500)
    old=CADAdoption.objects.filter(actor=user,key=key).first()
    if old:
        if old.task_id!=task.pk or old.path!=path:raise Conflict('同一采纳标识不能用于其他候选或路径')
        return old
    require_source(user,task.attachment,True);authorize(user,task,True)
    if not hasattr(task,'verification'):raise Conflict('请先由独立审核人核验 CAD 候选')
    live(task.verification)
    if task.operation not in {'EXPORT_STEP','EXPORT_PDF'}:raise ValueError('引用提取候选需在装配清单中人工映射，不能作为文件直接采纳')
    suffix='.step' if task.operation=='EXPORT_STEP' else '.pdf'
    if Path(path).suffix.lower() not in ({'.step','.stp'} if suffix=='.step' else {'.pdf'}):raise ValueError('新附件路径与候选格式不匹配')
    expected(doc,data.get('version'));revision=active_revision(doc)
    if revision.status!='DRAFT' or revision.head_id!=task.attachment.iteration_id:raise Conflict('源工作头已变化；不能把过期候选混入新版本，请基于当前内容重新处理')
    files=list(revision.head.attachments.select_related('blob').order_by('path'))
    if len(files)>=20 or any(file.path.casefold()==path.casefold() for file in files):raise Conflict('新附件路径与原件冲突或附件已满；采纳只追加配套文件，不替换已有文件')
    note=text(data.get('pairing_note'),'原件/配置对应说明',300)
    prepared=[(file.blob,file.path,file.role,file.pairing_note) for file in files]
    prepared.append((task.output,path,'step' if suffix=='.step' else 'pdf',note))
    if sum(blob.size for blob,_,_,_ in prepared)>4*1024**3:raise ValueError('采纳后的完整附件集超过 4 GB')
    provenance=[*revision.head.metadata.get('cad_sources',[]),{'task_id':str(task.pk),'verification_id':str(task.verification.pk),
        'source_hash':task.source_hash,'output_hash':task.output.sha256,'configuration':task.configuration,'path':path}]
    checkin(user,doc.pk,doc.version,data.get('token'),prepared,reason,metadata={'attributes':revision.head.metadata.get('attributes',{})},cad_sources=provenance)
    doc.refresh_from_db();iteration=active_revision(doc).head
    adoption=CADAdoption.objects.create(task=task,iteration=iteration,actor=user,key=key,path=path)
    audit(user,'cad.candidate.adopted',doc.pk,task=str(task.pk),iteration=str(iteration.pk),verification=str(task.verification.pk),path=path)
    return adoption
