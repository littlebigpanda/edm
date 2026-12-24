"""Controlled history restoration and comparison against the submitted baseline."""
from copy import deepcopy
from pathlib import Path
import uuid
from django.db import transaction
from django.utils import timezone
from .access import visible_iteration
from .models import Document,Iteration,Attachment,PreviewJob,Approval,Release
from .services import require,expected,active_revision,new_revision,checkout,audit,Conflict,Forbidden
from .storage import verify,validate_path


@transaction.atomic
def restore(user,doc_id,source_id,version,reason,token=None):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    for action in ['view','history','download','edit']:require(user,action,doc)
    expected(doc,version)
    source=Iteration.objects.select_related('revision').get(pk=uuid.UUID(str(source_id)),revision__document=doc)
    if not visible_iteration(user,source):raise Forbidden()
    if not reason.strip():raise ValueError('请填写恢复依据与变更原因')
    revision=active_revision(doc)
    if revision.status in {'RELEASED','VOID'}:
        if doc.lock_owner_id:raise Conflict('请先处理已有检出')
        new_revision(user,doc.pk,doc.version,reason)
        doc.refresh_from_db();doc=checkout(user,doc.pk,doc.version);revision=active_revision(doc)
    elif revision.status=='DRAFT':
        if doc.lock_owner_id!=user.pk or str(doc.lock_token)!=str(token) or not doc.lock_until or doc.lock_until<=timezone.now():
            raise Conflict('请先检出当前草稿；过期或他人的凭据不能恢复历史')
    else:raise Conflict('审批期间不能恢复；请先撤回流程或等待当前修订完成')
    attachments=list(source.attachments.select_related('blob','preview__output').order_by('path'))
    if not attachments:raise ValueError('此历史迭代没有可恢复的文件')
    for attachment in attachments:
        validate_path(attachment.path);verify(attachment.blob)
        job=getattr(attachment,'preview',None)
        if job and job.status=='SUCCESS':
            if not job.output_id or job.source_hash!=attachment.blob.sha256:raise Conflict('历史预览与原件校验值不一致，恢复已停止')
            verify(job.output)
    metadata=deepcopy(source.metadata)
    metadata['restored_from']={'iteration_id':str(source.pk),'revision':source.revision.label,'iteration':source.number}
    iteration=Iteration.objects.create(revision=revision,number=revision.head.number+1 if revision.head_id else 1,
                                      author=user,reason=reason[:500],metadata=metadata)
    for original in attachments:
        attachment=Attachment.objects.create(iteration=iteration,blob=original.blob,name=original.name,path=original.path,
                                             role=original.role,pairing_note=original.pairing_note)
        if Path(original.path).suffix.lower() in {'.step','.stp'}:
            old=getattr(original,'preview',None)
            from .services import STEP_CONVERTER
            from .worker import reusable_result
            ready=reusable_result(old,user,doc,original.blob,STEP_CONVERTER)
            PreviewJob.objects.create(attachment=attachment,requested_by=user,source_hash=original.blob.sha256,
                converter=STEP_CONVERTER,reused=ready,finished_at=timezone.now() if ready else None,
                status='SUCCESS' if ready else 'PENDING',output=old.output if ready else None,
                tree=deepcopy(old.tree) if ready else {})
    revision.head=iteration;revision.save(update_fields=['head'])
    doc.title=metadata.get('title',doc.title);doc.category=metadata.get('category',doc.category)
    doc.lock_owner=None;doc.lock_token=None;doc.lock_until=None;doc.version+=1;doc.save()
    audit(user,'iteration.restore',doc.pk,source_iteration=str(source.pk),iteration=str(iteration.pk),
          revision=revision.label,reason=reason[:500])
    return {'version':doc.version,'iteration_id':str(iteration.pk),'revision':revision.label}


def file_content(file):
    if file is None:return None
    result={key:file.get(key) for key in ['name','path','role','sha256','size','pairing_note']}
    if file.get('preview'):
        result['preview']={key:file['preview'].get(key) for key in ['sha256','source_hash','converter','tree']}
    return result


def _iteration_pair(user,doc_id,identities):
    """Only expose two revisions that are independently readable on this document."""
    from .access import role,document_actions
    from .detail_history import visible
    from django.db.models import Prefetch
    doc=Document.objects.select_related('scope__parent','current_release__snapshot','current_release__revision').get(pk=doc_id)
    actions=document_actions(user,doc)
    if role(user)=='production' or not {'view','preview'}<=actions:
        raise Forbidden()
    allowed,_=visible(doc,actions,False,active_revision(doc))
    attachments=Attachment.objects.select_related('blob').order_by('path','pk')
    iterations=allowed.filter(pk__in=identities).select_related('revision','author').prefetch_related(
        Prefetch('attachments',queryset=attachments,to_attr='originals'))
    by_id={i.pk:i for i in iterations}
    if set(by_id)!=set(identities):raise Forbidden()
    def entry(item):
        label=f'{item.revision.label}.{item.number}'
        files=[{'name':a.name,'path':a.path,'role':a.role,'pairing_note':a.pairing_note,
                'sha256':a.blob.sha256,'size':a.blob.size} for a in item.originals]
        pdfs=[{'id':str(a.pk),'label':label+' · '+a.path} for a in item.originals if a.name.lower().endswith('.pdf')]
        return {'metadata':item.metadata,'files':files,
                'summary':{'id':str(item.pk),'label':label,'author':item.author.first_name or item.author.username,
                           'created_at':item.created_at.isoformat(),'reason':item.reason,'pdfs':pdfs,
                           'cad':[{'id':str(a.pk),'name':a.path,'sha256':a.blob.sha256} for a in item.originals
                                  if a.name.lower().endswith(('.dwg','.dxf'))]}}
    return [entry(by_id[key]) for key in identities]


def compare_iterations(user,doc_id,before,after):
    from .document_bundles import actor
    try:ids=(uuid.UUID(str(before)),uuid.UUID(str(after)))
    except ValueError:raise ValueError('版本标识无效') from None
    if ids[0]==ids[1]:raise ValueError('请选择两个不同的迭代')
    left,right=_iteration_pair(user,doc_id,ids)
    result=difference(left,right)
    result.update(before=left['summary'],after=right['summary'])
    fresh=actor(user)
    if [left,right]!=_iteration_pair(fresh,doc_id,ids):
        raise Conflict('版本或权限发生变化，请重新核对')
    audit(fresh,'iteration.compare',doc_id,before=str(ids[0]),after=str(ids[1]),file_counts=result['file_counts'])
    return result


def difference(before,after):
    old={file['path']:file for file in before.get('files',[])};new={file['path']:file for file in after.get('files',[])}
    files=[];counts={status:0 for status in ['added','removed','changed','unchanged']}
    for path in sorted(set(old)|set(new)):
        a=file_content(old.get(path));b=file_content(new.get(path))
        status='added' if a is None else 'removed' if b is None else 'unchanged' if a==b else 'changed'
        files.append({'path':path,'status':status,'before':a,'after':b});counts[status]+=1
    a=before.get('metadata',{});b=after.get('metadata',{})
    labels={field['key']:field['label'] for metadata in [a,b] for field in metadata.get('attribute_template',{}).get('fields',[])}
    aa=a.get('attributes',{});bb=b.get('attributes',{})
    attributes=[{'key':key,'label':labels.get(key,key),'before':aa.get(key),'after':bb.get(key)}
                for key in sorted(set(aa)|set(bb)) if aa.get(key)!=bb.get(key)]
    metadata=[{'key':key,'before':a.get(key),'after':b.get(key)} for key in ['title','category','attribute_template','restored_from']
              if a.get(key)!=b.get(key)]
    return {'files':files,'file_counts':counts,'attributes':attributes,'metadata':metadata}


def comparison(user,approval_id):
    approval=Approval.objects.select_related('snapshot__iteration__revision__document').get(pk=approval_id)
    snapshot=approval.snapshot;iteration=snapshot.iteration;doc=iteration.revision.document
    if not visible_iteration(user,iteration):raise Forbidden()
    candidate={'snapshot_id':str(snapshot.pk),'sha256':snapshot.sha256,'iteration_id':str(iteration.pk),
               'revision':iteration.revision.label,'iteration':iteration.number}
    base_id=snapshot.manifest.get('expected_current_release')
    result={'candidate':candidate,'baseline':None,'available':True,'first_release':not bool(base_id)}
    before={}
    if base_id:
        baseline=Release.objects.select_related('snapshot__iteration__revision').filter(pk=base_id,revision__document=doc).first()
        if not baseline or not visible_iteration(user,baseline.snapshot.iteration):
            result.update(available=False,reason='比较基线不可访问；请由有权人员核对历史版本',files=[],file_counts={},attributes=[],metadata=[])
        else:
            base=baseline.snapshot.iteration
            result['baseline']={'release_id':str(baseline.pk),'snapshot_id':str(baseline.snapshot_id),'sha256':baseline.snapshot.sha256,
                                'iteration_id':str(base.pk),'revision':base.revision.label,'iteration':base.number}
            before=baseline.snapshot.manifest['items'][0]
    if result['available']:result.update(difference(before,snapshot.manifest['items'][0]))
    audit(user,'snapshot.compare',doc.pk,snapshot=str(snapshot.pk),baseline_available=result['available'])
    return result
