"""Explicit, permission-checked handover of the current undecided node."""
from django.contrib.auth.models import User
from django.db import transaction
from . import flow_assignments as assignments,flow_tracking as flows
from .configuration import text
from .models import FlowHandover
from .services import Conflict,Forbidden,audit
from .transfers import lock_creation

LIMIT=20


def current_version(kind,obj):
    rows=assignments.history(kind,obj)
    return rows[-1].sequence if rows else 0


def allowed(user,kind,obj,context=None):
    current=flows.state(kind,obj)
    if current not in {'REVIEW','APPROVAL'}:return False
    ids=assignments.actor_ids(kind,obj);current_id=ids[0 if current=='REVIEW' else 1]
    return ((user.pk==flows.initiator(kind,obj) and flows.eligible(user,kind,obj,'submit',context)) or
        (user.pk==current_id and flows.eligible(user,kind,obj,flows.ACTION[current],context)))


def excluded(kind,obj,stage):
    rows=assignments.history(kind,obj)
    # Keep the two roles separate across all assignments, even after a role change.
    other='APPROVAL' if stage=='REVIEW' else 'REVIEW'
    result={obj.approver_id if stage=='REVIEW' else obj.reviewer_id}
    if kind=='document':
        result.update(obj.sign_requirements.values_list('signer_id',flat=True))
        result.update(obj.delegations.exclude(stage=stage).exclude(delegate_id=None).values_list('delegate_id',flat=True))
    for row in rows:
        if row.stage==other:result.update((row.from_user_id,row.to_user_id))
    if stage=='APPROVAL':
        result.add(flows.initiator(kind,obj))
        approvals=[obj] if kind=='document' else [row.approval for row in obj.document_approvals.select_related('approval__snapshot__iteration__revision__document')]
        for approval in approvals:
            iteration=approval.snapshot.iteration
            result.update((iteration.author_id,iteration.revision.document.created_by_id,approval.snapshot.manifest['workflow']['submitted_by']))
        if kind=='change':
            for member in obj.snapshot.members.select_related('item_iteration','bom_iteration'):
                result.add((member.item_iteration if member.item_iteration_id else member.bom_iteration).author_id)
    ids=assignments.actor_ids(kind,obj);result.add(ids[0 if stage=='REVIEW' else 1])
    return result


def detail(user,kind,identity):
    obj=flows.load(kind,identity);flows.readable(user,kind,obj)
    rows=assignments.history(kind,obj);stage=flows.state(kind,obj)
    can_transfer=allowed(user,kind,obj) and len(rows)<LIMIT
    candidates=[]
    if can_transfer:
        blocked=excluded(kind,obj,stage)
        for actor in User.objects.filter(is_active=True,profile__isnull=False).exclude(pk__in=blocked).select_related('profile').order_by('username'):
            if flows.eligible(actor,kind,obj,flows.ACTION[stage]):candidates.append({'id':actor.pk,'name':actor.first_name or actor.username})
    return {'kind':kind,'id':str(obj.pk),'stage':stage,'snapshot_hash':obj.snapshot.sha256,
        'assignment_version':rows[-1].sequence if rows else 0,'can_transfer':can_transfer,'candidates':candidates,
        'original_reviewer':obj.reviewer.first_name or obj.reviewer.username,'original_approver':obj.approver.first_name or obj.approver.username,
        'history':[{'id':row.pk,'sequence':row.sequence,'stage':row.stage,'from':row.from_user.first_name or row.from_user.username,
            'to':row.to_user.first_name or row.to_user.username,'actor':row.actor.first_name or row.actor.username,'reason':row.reason,'at':row.created_at} for row in rows],
        'limit':LIMIT}


@transaction.atomic
def transfer(user,data):
    kind=data.get('kind');identity=data.get('id');key=text(data.get('key',''),'请求标识',100)
    reason=text(data.get('reason',''),'转办原因',500);version=int(data['assignment_version']);to_id=int(data['to_user_id'])
    lock_creation(user,'flow-handover',key)
    existing=FlowHandover.objects.filter(actor=user,key=key).first()
    if existing:
        if (kind!=('document' if existing.approval_id else 'change') or str(existing.approval_id or existing.change_id)!=str(identity)
            or reason!=existing.reason or version!=existing.sequence-1 or to_id!=existing.to_user_id or data.get('stage')!=existing.stage
            or data.get('snapshot_hash')!=existing.source_hash):raise Conflict('此请求标识已用于另一条转办')
        flows.readable(user,kind,flows.load(kind,identity));return existing
    obj=flows.load(kind,identity,True);flows.readable(user,kind,obj)
    if not allowed(user,kind,obj):raise Forbidden('仅有权处理的当前审批人或发起人可转办未完成节点')
    stage=flows.state(kind,obj)
    if stage!=data.get('stage') or obj.snapshot.sha256!=data.get('snapshot_hash') or version!=current_version(kind,obj):
        raise Conflict('流程节点或处理人已变化，请刷新后核对')
    if version>=LIMIT:raise Conflict('同一流程最多转办 20 次，请评估后撤回重新送审')
    if kind=='change':
        from edm.engineering import workflow
        members=workflow.selected(obj);workflow.lock_objects(members);workflow.check_frozen(user,obj,members)
    candidate=User.objects.select_related('profile').get(pk=to_id)
    if candidate.pk in excluded(kind,obj,stage) or not flows.eligible(candidate,kind,obj,flows.ACTION[stage]):
        raise Conflict('接收人须具有整套固定资料及当前节点权限，并满足审核、批准和编制人员分离要求')
    ids=assignments.actor_ids(kind,obj)
    row=FlowHandover.objects.create(**({'approval':obj} if kind=='document' else {'change':obj}),
        sequence=version+1,stage=stage,source_hash=obj.snapshot.sha256,from_user_id=ids[0 if stage=='REVIEW' else 1],
        to_user=candidate,actor=user,reason=reason,key=key)
    versioned=obj.snapshot.iteration.revision.document if kind=='document' else obj
    versioned.version+=1;versioned.save(update_fields=['version'])
    audit(user,'flow.handover',row.pk,kind=kind,target=str(obj.pk),stage=stage,snapshot_hash=row.source_hash,
        sequence=row.sequence,from_user=row.from_user_id,to_user=row.to_user_id,reason=reason)
    return row
