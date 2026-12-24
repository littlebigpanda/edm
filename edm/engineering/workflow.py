"""One immutable, permission-checked engineering snapshot and one DB commit."""
import hashlib,io
from django.contrib.auth.models import User
from django.db import transaction
from edm.core import services as documents
from edm.core.access import can as doc_can,visible_iteration as doc_visible
from edm.core.models import Revision as DocumentRevision,Release as DocumentRelease,Document
from edm.core.storage import store
from edm.core.services import canonical,audit,Conflict,Forbidden
from .models import (Item,ItemRevision,ItemIteration,BOM,BOMRevision,BOMIteration,ChangeSet,ChangeMember,
    EngineeringSnapshot,FrozenMember,ChangeDocument,EngineeringDecision,EngineeringRelease)
from .access import require,visible_iteration
from .catalog import text,expected
from .bom import walk
from .dependencies import check_manifest


def selected(change):
    result={'items':[],'boms':[],'documents':[]}
    for member in change.members.select_related('item_revision__item','item_revision__head',
            'bom_revision__bom','bom_revision__head','document_revision__document','document_revision__head'):
        for field,key in [('item_revision','items'),('bom_revision','boms'),('document_revision','documents')]:
            if getattr(member,field+'_id'):result[key].append(getattr(member,field))
    for values in result.values():values.sort(key=lambda revision:str(revision.pk))
    return result


def permitted(user,change,action='view'):
    members=selected(change)
    if not any(members.values()):
        if change.created_by_id!=user.pk:raise Forbidden()
    for rev in members['items']:require(user,action,rev.item)
    for rev in members['boms']:require(user,action,rev.bom)
    for rev in members['documents']:documents.require(user,action,rev.document)
    return members


@transaction.atomic
def create_change(user,data):
    change=ChangeSet.objects.create(title=text(data.get('title'),'变更标题',200),reason=text(data.get('reason'),'变更原因',1000),
        created_by=user,test_only=data.get('test_only',True) is not False)
    replace_members(user,change,data)
    audit(user,'change.create',change.pk,test_only=change.test_only)
    return change


def replace_members(user,change,data):
    targets=[('items',ItemRevision,'item_revision'),('boms',BOMRevision,'bom_revision'),('documents',DocumentRevision,'document_revision')]
    count=0
    for key,model,field in targets:
        ids=data.get(key,[])
        if not isinstance(ids,list) or len(ids)>200 or len(set(ids))!=len(ids):raise ValueError('变更成员列表无效或重复')
        for pk in ids:
            rev=model.objects.get(pk=pk)
            if key=='documents':documents.require(user,'submit',rev.document)
            else:require(user,'submit',rev.bom if key=='boms' else rev.item)
            latest=(rev.document if key=='documents' else rev.bom if key=='boms' else rev.item).revisions.order_by('-number').first()
            if rev.status!='DRAFT' or latest.pk!=rev.pk or not rev.head_id:raise Conflict('变更只能纳入已完成建档的当前草稿修订')
            ChangeMember.objects.create(change=change,**{field:rev});count+=1
    if not 1<=count<=200:raise ValueError('变更集合需 1—200 个修订')


@transaction.atomic
def edit_change(user,change_id,version,data):
    change=ChangeSet.objects.select_for_update().get(pk=change_id);permitted(user,change,'submit');expected(change,version)
    if change.status!='DRAFT' or change.created_by_id!=user.pk:raise Conflict('只有编制人可修改未送审的变更集合')
    from edm.core.issue_change_drafts import preserve_document
    preserve_document(change,data)
    change.members.all().delete();replace_members(user,change,data)
    change.title=text(data.get('title'),'变更标题',200);change.reason=text(data.get('reason'),'变更原因',1000)
    change.test_only=data.get('test_only',True) is not False;change.version+=1;change.save()
    audit(user,'change.edit',change.pk);return change


def closure(user,change,members=None):
    """Check the entire fixed graph, even when rendering/exporting an old baseline."""
    members=members or permitted(user,change)
    chosen_items={rev.head_id for rev in members['items']};chosen_boms={rev.head_id for rev in members['boms']}
    chosen_docs={rev.head_id for rev in members['documents']}
    items={};boms={};docs={};dependencies={};assembly_ids=[]
    def document(iteration):
        if not doc_visible(user,iteration):raise Forbidden('关联图纸包含未授权版本')
        if iteration.pk not in chosen_docs and not (iteration.revision.status in {'RELEASED','SUPERSEDED'} and DocumentRelease.objects.filter(snapshot__iteration=iteration).exists()):
            raise Conflict('关联图纸必须已正式发布，或纳入同一变更集合')
        docs[str(iteration.pk)]=iteration
    def item(iteration):
        if str(iteration.pk) in items:return
        if not visible_iteration(user,iteration):raise Forbidden('物料包含未授权版本')
        if iteration.pk not in chosen_items and not (iteration.revision.status in {'RELEASED','SUPERSEDED'} and iteration.revision.head_id==iteration.pk):
            raise Conflict('子物料必须是已发布内容，或纳入同一变更集合')
        items[str(iteration.pk)]=iteration
        for link in iteration.documents.select_related('document_iteration__revision__document'):document(link.document_iteration)
        if hasattr(iteration,'dependency'):
            manifest=iteration.dependency;validation=check_manifest(user,manifest)
            from .cad_reference_drafts import check_origin
            check_origin(manifest,for_release=True)
            if not validation or validation.result!='VERIFIED':raise Conflict('装配依赖尚未完成洁净目录重开核验')
            if validation.test_only and not change.test_only:raise Conflict('测试重开证据只能用于测试发布集合')
            dependencies[str(manifest.pk)]={'id':str(manifest.pk),'iteration_id':str(iteration.pk),'sha256':manifest.sha256,
                'content':manifest.content,'validation':{'id':validation.pk,'actor_id':validation.actor_id,'result':validation.result,
                    'software':validation.software,'evidence':validation.evidence,'test_only':validation.test_only}}
            from edm.core.models import Attachment
            for entry in manifest.content['entries']:
                if entry.get('attachment_id'):document(Attachment.objects.select_related('iteration__revision__document').get(pk=entry['attachment_id']).iteration)
            assembly_ids.append(str(manifest.root_attachment_id))
    def bom(iteration):
        if str(iteration.pk) in boms:return
        walk(user,iteration)
        if iteration.pk not in chosen_boms and not (iteration.revision.status in {'RELEASED','SUPERSEDED'} and iteration.revision.head_id==iteration.pk):
            raise Conflict('子 BOM 必须已发布，或纳入同一变更集合')
        boms[str(iteration.pk)]=iteration;item(iteration.parent_iteration)
        for line in iteration.lines.select_related('child_iteration__revision__item','child_bom_iteration__revision__bom'):
            item(line.child_iteration)
            if line.child_bom_iteration_id:bom(line.child_bom_iteration)
    for rev in members['items']:item(rev.head)
    for rev in members['boms']:bom(rev.head)
    for rev in members['documents']:document(rev.head)
    # Each native assembly in the closure has its own verified manifest.
    for iteration in docs.values():
        for attachment in iteration.attachments.all():
            if attachment.name.lower().endswith('.sldasm') and str(attachment.pk) not in assembly_ids:
                raise Conflict('配套图纸中的每个原生装配都需绑定物料与已验证依赖清单')
    return {'items':items,'boms':boms,'documents':docs,'dependencies':dependencies,'assembly_ids':sorted(assembly_ids)}


def lock_objects(members):
    # Stable lock order also serializes two distinct changes targeting the same object.
    for model,ids in [(Item,[r.item_id for r in members['items']]),(BOM,[r.bom_id for r in members['boms']]),
                      (Document,[r.document_id for r in members['documents']])]:
        list(model.objects.select_for_update().filter(pk__in=ids).order_by('pk'))


def manifest_for(change,members,graph):
    result={'schema':'rt.engineering-change/1','change_id':str(change.pk),'title':change.title,'reason':change.reason,
        'test_only':change.test_only,'reviewer_id':change.reviewer_id,'approver_id':change.approver_id,'submitted_by':change.created_by_id,
        'items':[],'boms':[],'documents':[],'dependencies':[graph['dependencies'][key] for key in sorted(graph['dependencies'])]}
    for iteration in sorted(graph['items'].values(),key=lambda value:str(value.pk)):
        revision=iteration.revision;obj=revision.item
        result['items'].append({'id':str(iteration.pk),'revision_id':str(revision.pk),'revision':revision.label,'iteration':iteration.number,
            'item_id':str(obj.pk),'namespace':obj.namespace,'code':obj.code,'legacy_code':obj.legacy_code,'unit':obj.unit,'kind':obj.kind,
            'scope_id':obj.scope_id,'owner_id':obj.owner_id,'configuration':revision.configuration,'content':iteration.content,
            'documents':list(iteration.documents.order_by('id').values('document_iteration_id','role','configuration'))})
    for iteration in sorted(graph['boms'].values(),key=lambda value:str(value.pk)):
        revision=iteration.revision
        result['boms'].append({'id':str(iteration.pk),'bom_id':str(revision.bom_id),'revision_id':str(revision.pk),'revision':revision.label,
            'parent_iteration_id':str(iteration.parent_iteration_id),'usage':revision.bom.usage,'configuration':revision.bom.configuration,
            'base_quantity':format(iteration.base_quantity,'f'),'lines':[{'position':line.position,'child_iteration_id':str(line.child_iteration_id),
                'child_bom_iteration_id':str(line.child_bom_iteration_id) if line.child_bom_iteration_id else None,'quantity':format(line.quantity,'f'),
                'unit':line.unit,'refdes':line.refdes,'notes':line.notes} for line in iteration.lines.order_by('position')]})
    for binding in change.document_approvals.select_related('approval__snapshot'):
        snap=binding.approval.snapshot
        result['documents'].append({'approval_id':binding.approval_id,'snapshot_id':str(snap.pk),'sha256':snap.sha256,'manifest':snap.manifest})
    result['documents'].sort(key=lambda value:value['approval_id'])
    result['referenced_documents']=[{'iteration_id':str(iteration.pk),'document_id':str(iteration.revision.document_id),
        'files':[{'id':str(file.pk),'path':file.path,'sha256':file.blob.sha256,'size':file.blob.size} for file in iteration.attachments.select_related('blob').order_by('path')]}
        for iteration in sorted(graph['documents'].values(),key=lambda value:str(value.pk))]
    result['expected']={'items':{str(rev.item_id):str(rev.item.current_revision_id) if rev.item.current_revision_id else None for rev in members['items']},
                        'boms':{str(rev.bom_id):str(rev.bom.current_revision_id) if rev.bom.current_revision_id else None for rev in members['boms']}}
    # Normalize UUIDs returned by values() before hashing or storing JSON.
    import json
    from django.core.serializers.json import DjangoJSONEncoder
    return json.loads(json.dumps(result,cls=DjangoJSONEncoder))


@transaction.atomic
def submit_change(user,change_id,version,reviewer_id,approver_id):
    change=ChangeSet.objects.select_for_update().get(pk=change_id);members=permitted(user,change,'submit');expected(change,version)
    if change.status!='DRAFT' or change.created_by_id!=user.pk:raise Conflict('变更集合已冻结或不是当前编制人')
    lock_objects(members);members=selected(change)
    for key in ['items','boms']:
        for rev in members[key]:
            if rev.status!='DRAFT' or FrozenMember.objects.filter(**{'item_iteration' if key=='items' else 'bom_iteration':rev.head}).exists():
                raise Conflict('该内容已送审，退回后必须形成新工作版本')
    graph=closure(user,change,members)
    reviewer=User.objects.get(pk=reviewer_id);approver=User.objects.get(pk=approver_id)
    authors={user.pk,change.created_by_id}|{it.author_id for it in graph['items'].values()}|{it.author_id for it in graph['boms'].values()}
    if reviewer.pk==approver.pk or approver.pk in authors:raise ValueError('编制人不能最终自审，审核人与批准人须分离')
    for actor,action in [(reviewer,'review'),(approver,'approve')]:
        permitted(actor,change,action);closure(actor,change,members)
    change.reviewer=reviewer;change.approver=approver;change.save(update_fields=['reviewer','approver'])
    context={'change_id':str(change.pk),'assembly_ids':graph['assembly_ids'],'test_only':change.test_only}
    for rev in members['documents']:
        approval=documents.submit(user,rev.document_id,rev.document.version,reviewer.pk,approver.pk,engineering=context)
        ChangeDocument.objects.create(change=change,approval=approval)
    manifest=manifest_for(change,members,graph)
    snap=EngineeringSnapshot.objects.create(change=change,manifest=manifest,sha256=hashlib.sha256(canonical(manifest)).hexdigest())
    for it in graph['items'].values():FrozenMember.objects.create(snapshot=snap,item_iteration=it)
    for it in graph['boms'].values():FrozenMember.objects.create(snapshot=snap,bom_iteration=it)
    for key in ['items','boms']:
        for rev in members[key]:rev.status='REVIEW';rev.save(update_fields=['status'])
    change.status='REVIEW';change.version+=1;change.save(update_fields=['status','version'])
    audit(user,'change.submit',change.pk,snapshot=str(snap.pk),sha256=snap.sha256);return change


def check_frozen(user,change,members):
    graph=closure(user,change,members);snap=change.snapshot
    if snap.sha256!=hashlib.sha256(canonical(snap.manifest)).hexdigest():raise Conflict('变更快照摘要不一致')
    if manifest_for(change,members,graph)!=snap.manifest:raise Conflict('固定内容、验证证据或生效基线已改变，需重新送审')
    return graph


@transaction.atomic
def decide_change(user,change_id,result,comment):
    change=ChangeSet.objects.select_for_update().get(pk=change_id)
    from edm.core.flow_assignments import actor_ids
    reviewer_id,approver_id=actor_ids('change',change)
    stage='review' if reviewer_id==user.pk else 'approve' if approver_id==user.pk else ''
    if not stage:raise Forbidden()
    members=permitted(user,change,stage);lock_objects(members);members=selected(change);check_frozen(user,change,members)
    old=change.snapshot.decisions.filter(stage=stage).first()
    if old:
        if old.result==result:return change
        raise Conflict('审批证据不可改写')
    if result not in {'APPROVE','REJECT'}:raise ValueError('审批结果无效')
    if change.status!=('REVIEW' if stage=='review' else 'APPROVAL'):raise Conflict('未轮到此节点或流程已结束')
    if result=='REJECT':text(comment,'驳回原因',500)
    for binding in change.document_approvals.all():documents.decide(user,binding.approval_id,result,comment,change_id=change.pk)
    EngineeringDecision.objects.create(snapshot=change.snapshot,stage=stage,result=result,actor=user,comment=text(comment,'意见',500,False))
    change.status='REJECTED' if result=='REJECT' else 'APPROVAL' if stage=='review' else 'APPROVED'
    for key in ['items','boms']:
        for rev in members[key]:
            rev.status='DRAFT' if result=='REJECT' else 'REVIEW' if stage=='review' else 'APPROVED';rev.save(update_fields=['status'])
    change.version+=1;change.save(update_fields=['status','version']);audit(user,'change.decide',change.pk,stage=stage,decision=result);return change


@transaction.atomic
def withdraw_change(user,change_id,reason):
    change=ChangeSet.objects.select_for_update().get(pk=change_id);members=permitted(user,change,'submit')
    if change.created_by_id!=user.pk or change.status not in {'REVIEW','APPROVAL','APPROVED'}:raise Conflict('此变更不可撤回')
    reason=text(reason,'撤回原因',500);lock_objects(members)
    for binding in change.document_approvals.all():documents.withdraw(user,binding.approval_id,reason,change_id=change.pk)
    for key in ['items','boms']:
        for rev in members[key]:rev.status='DRAFT';rev.save(update_fields=['status'])
    change.status='CANCELLED';change.version+=1;change.save(update_fields=['status','version']);audit(user,'change.withdraw',change.pk,reason=reason);return change


def independent_publisher(user,change):
    from edm.core.flow_assignments import participants
    authors=participants('change',change)|{change.created_by_id}
    for member in change.snapshot.members.select_related('item_iteration','bom_iteration'):
        authors.add((member.item_iteration if member.item_iteration_id else member.bom_iteration).author_id)
    for binding in change.document_approvals.select_related('approval__snapshot__iteration__revision__document'):
        if not documents.independent_publisher(user,binding.approval):return False
    return user.pk not in authors


@transaction.atomic
def publish_change(user,change_id):
    change=ChangeSet.objects.select_for_update().get(pk=change_id);members=permitted(user,change,'publish');lock_objects(members);members=selected(change)
    existing=EngineeringRelease.objects.filter(snapshot__change=change).first()
    if existing:read_snapshot(user,existing.snapshot);return existing
    if not independent_publisher(user,change):raise Conflict('编制、审核或批准人员不能发布自己参与的工程快照，请由独立文控处理')
    if change.status!='APPROVED':raise Conflict('必须完成整个变更快照的两级审批')
    check_frozen(user,change,members)
    from edm.core.flow_assignments import actors
    reviewer,approver=actors('change',change)
    for actor,action in [(reviewer,'review'),(approver,'approve')]:
        permitted(actor,change,action);closure(actor,change,members)
    for key in ['items','boms']:
        for rev in members[key]:
            if rev.status!='APPROVED':raise Conflict('配套修订状态不一致')
    # Blob writes precede the commit; an interrupted transaction leaves only
    # unreferenced immutable bytes, never half a published engineering set.
    blob=store(io.BytesIO(canonical({'snapshot_id':str(change.snapshot.pk),'sha256':change.snapshot.sha256,'content':change.snapshot.manifest})))
    for binding in change.document_approvals.all():documents.publish(user,binding.approval_id,change_id=change.pk)
    for key in ['items','boms']:
        for rev in members[key]:
            obj=rev.item if key=='items' else rev.bom
            if obj.current_revision and obj.current_revision.status=='RELEASED':
                previous=obj.current_revision;previous.status='SUPERSEDED';previous.save(update_fields=['status'])
            rev.status='RELEASED';rev.save(update_fields=['status']);obj.current_revision=rev;obj.version+=1;obj.save(update_fields=['current_revision','version'])
    release=EngineeringRelease.objects.create(snapshot=change.snapshot,actor=user,manifest_blob=blob)
    change.status='RELEASED';change.version+=1;change.save(update_fields=['status','version'])
    audit(user,'change.publish',change.pk,release=str(release.pk),sha256=change.snapshot.sha256,test_only=change.test_only);return release


def read_snapshot(user,snapshot):
    """Authorize the fixed snapshot, without substituting today's draft heads."""
    from edm.core.models import Iteration as DocumentIteration
    if hashlib.sha256(canonical(snapshot.manifest)).hexdigest()!=snapshot.sha256:raise Conflict('快照校验失败')
    for member in snapshot.members.select_related('item_iteration__revision__item','bom_iteration__revision__bom'):
        iteration=member.item_iteration if member.item_iteration_id else member.bom_iteration
        if not visible_iteration(user,iteration):raise Forbidden('快照含未授权的固定版本')
        if member.bom_iteration_id:walk(user,iteration)
    for entry in snapshot.manifest['referenced_documents']:
        iteration=DocumentIteration.objects.select_related('revision__document').get(pk=entry['iteration_id'])
        if not doc_visible(user,iteration):raise Forbidden('快照含未授权图纸版本')
    return snapshot.manifest
