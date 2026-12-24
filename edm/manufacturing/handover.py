"""Manufacturing assignment evidence, preserving original fixed participants."""
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Prefetch,Q,F,Func,Value,BigIntegerField
from django.utils import timezone
from edm.core.access import actions_for,role
from edm.core.services import Conflict,Forbidden,audit
from edm.core.transfers import lock_creation
from edm.engineering.access import require,read_permissions
from edm.engineering.catalog import text
from .models import Plan,PlanReview,ReworkRequest,StopRequest,WorkflowHandover,BuildBaseline
from . import services as s,rework

KINDS={'manufacturing':'review','rework':'rework','manufacturing_stop':'stop'}
NAMES={'manufacturing':'制造方案审批','rework':'返工审批','manufacturing_stop':'制造发布撤销'}
DB_KINDS={'manufacturing':'plan','rework':'rework','manufacturing_stop':'stop'}
MODELS={'manufacturing':PlanReview,'rework':ReworkRequest,'manufacturing_stop':StopRequest}
ACTIVE={'REVIEW','APPROVAL','APPROVED'}
ACTIONS={'REVIEW':'review','APPROVAL':'approve','APPROVED':'publish'}
LABELS={'REVIEW':'待审核','APPROVAL':'待批准','APPROVED':'待发布','REJECTED':'已驳回','CANCELLED':'已撤回','RELEASED':'已发布','COMPLETED':'已完成'}


def history(obj):return sorted(obj.handovers.all(),key=lambda row:row.sequence)


def actor_ids(obj):
    reviewer,approver=getattr(obj,'reviewer_id',None),obj.approver_id
    for row in history(obj):
        if row.stage=='REVIEW':reviewer=row.to_user_id
        else:approver=row.to_user_id
    return reviewer,approver


def actors(obj):
    ids=actor_ids(obj);people=User.objects.filter(pk__in=[pk for pk in ids if pk]).select_related('profile').in_bulk()
    return people.get(ids[0]),people[ids[1]]


def initiator(kind,obj):
    return obj.manifest['submitted_by'] if kind=='manufacturing' else obj.actor_id if kind=='rework' else obj.requester_id


def plan_for(kind,obj):
    return obj.iteration.plan if kind=='manufacturing' else obj.baseline.plan if kind=='rework' else obj.release.review.iteration.plan


def state(kind,obj):
    if kind=='manufacturing':return 'REVIEW' if obj.status=='REVIEWING' else obj.status
    if kind=='rework':
        current=rework.state(obj);return 'REVIEW' if current=='REVIEWING' else current
    return ('COMPLETED' if obj.decision.approve else 'REJECTED') if hasattr(obj,'decision') else 'APPROVAL'


def load(kind,identity,lock=False):
    if kind not in KINDS:raise ValueError('制造流程类型无效')
    identity=UUID(str(identity))
    query=MODELS[kind].objects
    if lock:
        field={'manufacturing':'iteration__plan_id','rework':'baseline__plan_id','manufacturing_stop':'release__review__iteration__plan_id'}[kind]
        plan_id=query.values_list(field,flat=True).get(pk=identity)
        Plan.objects.select_for_update().get(pk=plan_id)
        if kind=='rework':
            baseline_id=query.values_list('baseline_id',flat=True).get(pk=identity)
            BuildBaseline.objects.select_for_update().get(pk=baseline_id)
        query=query.select_for_update()
    return query.get(pk=identity)


def check(user,kind,obj,strict=False):
    if role(user)=='production':raise Forbidden()
    plan=plan_for(kind,obj);require(user,'view',plan.item)
    if kind=='manufacturing':
        if plan.head_id!=obj.iteration_id:require(user,'history',plan.item)
        s.check_review(user,obj,strict)
    elif kind=='rework':rework.check(user,obj,strict)
    else:
        s.release_access(user,obj.release,strict=False)
        if s.digest(obj.manifest)!=obj.sha256:raise Conflict('撤销来源快照不一致')


def participant_ids(kind,obj):
    ids={initiator(kind,obj),getattr(obj,'reviewer_id',None),obj.approver_id}
    if kind=='manufacturing':ids.update((obj.iteration.author_id,obj.iteration.plan.created_by_id))
    for row in history(obj):ids.update((row.from_user_id,row.to_user_id))
    return ids


def independent(user,kind,obj):return user.pk not in participant_ids(kind,obj)


def entry(user,kind,obj):
    if user and role(user)=='production':return None
    records=history(obj)
    return {'kind':kind,'id':str(obj.pk),'status':state(kind,obj),'snapshot_hash':obj.sha256,
        'assignment_version':records[-1].sequence if records else 0,'handover_count':len(records),
        'can_transfer':bool(user and len(records)<20 and can_transfer(user,kind,obj))}


def eligible(user,kind,obj,action):
    if not user.is_active or action not in actions_for(user):return False
    try:
        require(user,action,plan_for(kind,obj).item);check(user,kind,obj,strict=True)
        if action=='publish' and not independent(user,kind,obj):return False
        return True
    except (Forbidden,Conflict):return False


def can_transfer(user,kind,obj):
    stage=state(kind,obj)
    if stage not in {'REVIEW','APPROVAL'}:return False
    ids=actor_ids(obj)
    return ((user.pk==initiator(kind,obj) and eligible(user,kind,obj,'void' if kind=='manufacturing_stop' else 'submit')) or
        (user.pk==ids[0 if stage=='REVIEW' else 1] and eligible(user,kind,obj,ACTIONS[stage])))


def excluded(kind,obj,stage):
    ids=actor_ids(obj);other='APPROVAL' if stage=='REVIEW' else 'REVIEW'
    blocked={ids[0 if stage=='REVIEW' else 1],obj.approver_id if stage=='REVIEW' else getattr(obj,'reviewer_id',None)}
    for row in history(obj):
        if row.stage==other:blocked.update((row.from_user_id,row.to_user_id))
    if stage=='APPROVAL' or kind=='rework':blocked.add(initiator(kind,obj))
    if kind=='manufacturing' and stage=='APPROVAL':blocked.update((obj.iteration.author_id,obj.iteration.plan.created_by_id))
    return blocked


@read_permissions()
def detail(user,kind,identity):
    obj=load(kind,identity);check(user,kind,obj);records=history(obj);stage=state(kind,obj)
    allowed=len(records)<20 and can_transfer(user,kind,obj);candidates=[]
    if allowed:
        blocked=excluded(kind,obj,stage)-{None}
        for actor in User.objects.filter(is_active=True,profile__isnull=False).exclude(pk__in=blocked).select_related('profile').order_by('username'):
            if eligible(actor,kind,obj,ACTIONS[stage]):candidates.append({'id':actor.pk,'name':actor.first_name or actor.username})
    reviewer=getattr(obj,'reviewer',None)
    return {'kind':kind,'id':str(obj.pk),'stage':stage,'snapshot_hash':obj.sha256,'assignment_version':records[-1].sequence if records else 0,
        'can_transfer':allowed,'candidates':candidates,'original_reviewer':reviewer.first_name or reviewer.username if reviewer else '此流程无审核节点',
        'original_approver':obj.approver.first_name or obj.approver.username,'limit':20,
        'history':[{'id':r.pk,'sequence':r.sequence,'stage':r.stage,'from':r.from_user.first_name or r.from_user.username,
            'to':r.to_user.first_name or r.to_user.username,'actor':r.actor.first_name or r.actor.username,'reason':r.reason,'at':r.created_at} for r in records]}


@transaction.atomic
def transfer(user,data):
    kind=data.get('kind');identity=data.get('id');key=text(data.get('key'),'请求标识',100)
    reason=text(data.get('reason'),'转办原因',500);version=int(data['assignment_version']);target=int(data['to_user_id'])
    if kind not in KINDS:raise ValueError('制造流程类型无效')
    lock_creation(user,'manufacturing-handover',key)
    old=WorkflowHandover.objects.filter(actor=user,key=key).first()
    if old:
        if (str(getattr(old,KINDS[kind]+'_id'))!=str(identity) or old.sequence!=version+1 or old.reason!=reason or old.to_user_id!=target
            or old.stage!=data.get('stage') or old.source_hash!=data.get('snapshot_hash')):raise Conflict('此请求标识已用于其他转办')
        check(user,kind,load(kind,identity));return old
    obj=load(kind,identity,True);check(user,kind,obj)
    if not can_transfer(user,kind,obj):raise Forbidden()
    records=history(obj);actual=records[-1].sequence if records else 0;stage=state(kind,obj)
    if version!=actual or stage!=data.get('stage') or obj.sha256!=data.get('snapshot_hash'):raise Conflict('流程节点或处理人已变化，请刷新后核对')
    if actual>=20:raise Conflict('同一流程最多转办 20 次')
    candidate=User.objects.select_related('profile').get(pk=target)
    if target in excluded(kind,obj,stage) or not eligible(candidate,kind,obj,ACTIONS[stage]):raise Conflict('接收人缺少固定资料权限、当前岗位权限或不满足人员分离要求')
    ids=actor_ids(obj)
    row=WorkflowHandover.objects.create(**{KINDS[kind]:obj},sequence=actual+1,stage=stage,source_hash=obj.sha256,
        from_user_id=ids[0 if stage=='REVIEW' else 1],to_user=candidate,actor=user,key=key,reason=reason)
    plan=plan_for(kind,obj);plan.version+=1;plan.save(update_fields=['version'])
    audit(user,'manufacturing.handover',row.pk,kind=kind,target=str(obj.pk),stage=stage,source_hash=obj.sha256,
        sequence=row.sequence,from_user=row.from_user_id,to_user=row.to_user_id,reason=reason)
    return row


def summary(user,kind,obj,publishers):
    check(user,kind,obj);stage=state(kind,obj);plan=plan_for(kind,obj);people=[];blockers=[]
    if stage in {'REVIEW','APPROVAL'}:people=[actors(obj)[0 if stage=='REVIEW' else 1]]
    elif stage=='APPROVED':people=[actor for actor in publishers if eligible(actor,kind,obj,'publish')]
    for actor in people:
        if not eligible(actor,kind,obj,ACTIONS[stage]):blockers.append('当前处理人账号、岗位或固定资料访问失效，可核对授权或转办未完成节点')
    if stage=='APPROVED' and not people:blockers.append('暂无具备整套权限的独立文控')
    if stage in ACTIVE:
        required=[(User.objects.get(pk=initiator(kind,obj)),'void' if kind=='manufacturing_stop' else 'submit')]
        if kind!='manufacturing_stop':required.extend(zip(actors(obj),('review','approve')))
        for actor,action in required:
            if not eligible(actor,kind,obj,action):blockers.append(('发起人' if action in {'void','submit'} else '审核人' if action=='review' else '批准人')+'当前身份或固定资料权限失效，转办仅能处理未完成的审批节点')
    if kind=='manufacturing_stop':decisions=[obj.decision] if hasattr(obj,'decision') else []
    else:decisions=list(obj.decisions.select_related('actor').order_by('created_at','pk'))
    last=decisions[-1] if decisions else None;since=last.created_at if last else obj.created_at;records=history(obj)
    iteration=obj.iteration if kind=='manufacturing' else obj.target.release.review.iteration if kind=='rework' else obj.release.review.iteration
    target={'plan_id':str(plan.pk),'iteration_id':str(iteration.pk),'review_id':str(obj.pk) if kind=='manufacturing' else None,
        'rework_id':str(obj.pk) if kind=='rework' else None,'stop_id':str(obj.pk) if kind=='manufacturing_stop' else None,'source_hash':obj.sha256}
    from edm.core.reminder_targets import candidates
    recipients=candidates(user,kind,obj,people)
    return {'kind':kind,'kind_label':NAMES[kind],'id':str(obj.pk),'title':iteration.content['title'],'code':plan.code,'revision':str(iteration.number),
        'status':stage,'status_label':LABELS[stage],'snapshot_hash':obj.sha256,'submitted_at':obj.created_at,'stage_started_at':since,
        'waiting_seconds':max(0,int((timezone.now()-since).total_seconds())) if stage in ACTIVE else 0,
        'assignees':[{'id':a.pk,'name':a.first_name or a.username,'active':a.is_active} for a in people],
        'can_remind':bool(recipients),'recipients':recipients,'blockers':blockers,'assignment_version':records[-1].sequence if records else 0,
        'handover_count':len(records),'can_transfer':len(records)<20 and can_transfer(user,kind,obj),
        'handover_endpoint':'manufacturing/handovers','manufacturing_target':target,
        'last_decision':{'actor':last.actor.first_name or last.actor.username,'stage':getattr(last,'stage','approve'),
            'result':'APPROVE' if last.approve else 'REJECT','comment':last.comment,'at':last.created_at} if last else None}


@read_permissions()
def listing(user,params,publishers):
    mode=params.get('view','assigned');status=params.get('status','active');query=params.get('q','').strip().casefold();waiting=int(params.get('waiting_hours',0));result=[]
    if role(user)=='production':return result
    for kind,model in MODELS.items():
        rows=model.objects.all().prefetch_related(Prefetch('handovers',queryset=WorkflowHandover.objects.select_related('from_user','to_user','actor').order_by('sequence')))
        if mode=='started':rows=rows.filter(**{('manifest__submitted_by' if kind=='manufacturing' else 'actor_id' if kind=='rework' else 'requester_id'):user.pk})
        else:
            rows=rows.annotate(effective_reviewer=Func(Value(DB_KINDS[kind]),F('pk'),Value('REVIEW'),function='rt_mfg_actor',output_field=BigIntegerField()),
                effective_approver=Func(Value(DB_KINDS[kind]),F('pk'),Value('APPROVAL'),function='rt_mfg_actor',output_field=BigIntegerField()))
            if 'publish' not in actions_for(user):rows=rows.filter(Q(effective_reviewer=user.pk)|Q(effective_approver=user.pk))
        for obj in rows:
            stage=state(kind,obj)
            if (mode=='assigned' or status=='active') and stage not in ACTIVE:continue
            if status not in {'active','all'} and stage!=status:continue
            if mode=='assigned':
                ids=actor_ids(obj)
                if stage in {'REVIEW','APPROVAL'} and user.pk!=ids[0 if stage=='REVIEW' else 1]:continue
                if not eligible(user,kind,obj,ACTIONS[stage]):continue
            try:row=summary(user,kind,obj,publishers)
            except (Forbidden,Conflict):continue
            if query and query not in (row['title']+' '+row['code']).casefold():continue
            if waiting and (stage not in ACTIVE or row['waiting_seconds']<waiting*3600):continue
            result.append(row)
    return result
