"""Optional named review endorsements and time-limited mandates on independent snapshots."""
from datetime import timedelta
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection,transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from . import flow_assignments as assignments,flow_tracking as flow
from .configuration import text
from .document_bundles import actor as fresh
from .models import Approval,ApprovalSignRequirement,ApprovalEndorsement,ApprovalDelegation,AuditEvent
from .services import Conflict,Forbidden,audit

OPEN={'REVIEW','APPROVAL'}
ACTIONS={'REVIEW':'review','APPROVAL':'approve'}


def users():
    return User.objects.select_related('profile')


def actual(user_id):
    return users().get(pk=user_id)


def hold_active_posts(ids):
    """Keep participants' active posts fixed through the enclosing decision transaction."""
    if not settings.EDM_ROLE_PILOT_ENABLED:return
    from .role_pilot import POST_LOCK_NAMESPACE
    with connection.cursor() as cursor:
        for pk in sorted(set(ids)):
            cursor.execute('SELECT pg_try_advisory_xact_lock_shared(%s,%s)',[POST_LOCK_NAMESPACE,pk])
            if not cursor.fetchone()[0]:raise Conflict('参与人正在切换活动岗位，请重新核对后再办理')


def operative(user,obj,action):
    return (user.is_active and hasattr(user,'profile') and not user.profile.must_change_password and
            flow.eligible(user,'document',obj,action))


def participant_ids(obj):
    return (set(obj.sign_requirements.values_list('signer_id',flat=True))|
            set(obj.delegations.exclude(delegate_id=None).values_list('delegate_id',flat=True)))


def basic_participants(obj):
    it=obj.snapshot.iteration
    return assignments.participants('document',obj)|{flow.initiator('document',obj),it.author_id,it.revision.document.created_by_id}


def blocked(obj, *, signer):
    fixed=basic_participants(obj)|set(obj.sign_requirements.values_list('signer_id',flat=True))
    history=obj.delegations.exclude(delegate_id=None)
    if not signer:history=history.exclude(stage=obj.status)
    return fixed|set(history.values_list('delegate_id',flat=True))


def status(obj):
    ids=assignments.actor_ids('document',obj)
    stage=obj.status
    who=ids[0 if stage=='REVIEW' else 1] if stage in OPEN else None
    moves=assignments.history('document',obj)
    generation=moves[-1].sequence if moves else 0
    last=obj.delegations.filter(stage=stage,assignment_version=generation,principal_id=who).order_by('-pk').first() if who else None
    return who,generation,last


def can_delegate(user,obj,mandate,now=None):
    if mandate is None or mandate.delegate_id!=user.pk or mandate.snapshot_hash!=obj.snapshot.sha256:return False
    now=now or timezone.now()
    return (mandate.starts_at<=now<mandate.ends_at and operative(user,obj,ACTIONS[obj.status])
            and operative(actual(mandate.principal_id),obj,ACTIONS[obj.status]))


def delegation_stage(user,obj,identity):
    if obj.status not in OPEN:raise Conflict('委托节点已结束')
    _,_,m=status(obj)
    if m:hold_active_posts([user.pk,m.principal_id])
    if not m or m.pk!=identity or not can_delegate(fresh(user),obj,m):raise Forbidden()
    return ACTIONS[obj.status],m


def gate(obj):
    required=list(obj.sign_requirements.select_related('vote','signer__profile'))
    ids=[r.signer_id for r in required]
    hold_active_posts(ids)
    current=users().in_bulk(ids) if settings.EDM_ROLE_PILOT_ENABLED else {}
    for req in required:
        if (req.snapshot_hash!=obj.snapshot.sha256 or not hasattr(req,'vote') or req.vote.result!='APPROVE'
                or req.vote.actor_id!=req.signer_id or not operative(current.get(req.signer_id,req.signer),obj,'review')):
            raise Conflict('须全部具名会签通过且人员仍具备权限；如无法继续，可撤回后重新送审')


def publish_gate(obj):
    decisions=list(obj.decisions.select_related('actor__profile'))
    hold_active_posts([obj.approver_id,obj.reviewer_id,*assignments.actor_ids('document',obj),*[d.actor_id for d in decisions]])
    gate(obj)
    current=users().in_bulk([d.actor_id for d in decisions]) if settings.EDM_ROLE_PILOT_ENABLED else {}
    for decision in decisions:
        if not operative(current.get(decision.actor_id,decision.actor),obj,decision.stage):
            raise Conflict('实际办理人账号或快照权限已变化，需重新送审')


def available(obj):
    return obj.sign_requirements.exists() or obj.delegations.exists()


def moment(value):
    if not isinstance(value,str):raise ValueError('委托有效期须包含时区')
    dt=parse_datetime(value)
    if dt is None or timezone.is_naive(dt):raise ValueError('委托有效期须包含时区')
    return dt


def read(user,ident):
    obj=flow.load('document',ident);user=fresh(user);flow.readable(user,'document',obj)
    doc=obj.snapshot.iteration.revision.document
    who,generation,latest=status(obj);on=settings.ENTERPRISE_APPROVALS_ENABLED
    signs=list(obj.sign_requirements.select_related('signer','vote','assigned_by').order_by('pk'))
    manage=on and obj.status=='REVIEW' and not signs and flow.initiator('document',obj)==user.pk and operative(user,obj,'submit')
    principal=(who==user.pk and operative(user,obj,ACTIONS[obj.status])) if who else False
    signable=obj.status=='REVIEW' and any(r.signer_id==user.pk and not hasattr(r,'vote') for r in signs) and operative(user,obj,'review')
    candidates=[]
    if manage or principal and on:
        # Distinct lists also exclude an actor's past participation in the opposite role.
        no_sign=blocked(obj,signer=True);no_delegate=blocked(obj,signer=False)
        for u in users().filter(is_active=True).order_by('username'):
            sign=manage and u.pk not in no_sign and operative(u,obj,'review')
            delegate=on and principal and u.pk not in no_delegate and operative(u,obj,ACTIONS[obj.status])
            if sign or delegate:candidates.append({'id':u.pk,'name':u.first_name or u.username,'sign':sign,'delegate':delegate})
    mandates=[{'id':m.pk,'stage':m.stage,'principal':m.principal.username,'delegate':m.delegate.username if m.delegate else None,
               'starts_at':m.starts_at,'ends_at':m.ends_at,'reason':m.reason,'at':m.created_at,'assignment_version':m.assignment_version}
              for m in obj.delegations.select_related('principal','delegate').order_by('-pk')]
    delegated=[{'mandate':a.detail['mandate'],'principal_id':a.detail['principal'],'actor':a.actor.username,
                'stage':a.detail['stage'],'result':a.detail['result'],'comment':a.detail['comment'],'at':a.created_at}
               for a in AuditEvent.objects.filter(action='approval.policy.delegated_decision',object_id=str(doc.pk),
                                                  detail__approval=obj.pk).select_related('actor').order_by('-pk')]
    return {'enabled':on,'stage':obj.status,'snapshot_hash':obj.snapshot.sha256,'version':doc.version,'generation':generation,
            'can_assign':manage,'can_grant':on and principal,'can_cancel':principal and bool(latest and latest.delegate_id),
            'can_sign':signable,'can_act':bool(who and can_delegate(user,obj,latest)),'mandate_id':latest.pk if latest else None,
            'signs':[{'id':r.pk,'name':r.signer.username,'assigned_by':r.assigned_by.username,'reason':r.reason,'at':r.created_at,
                      'result':r.vote.result if hasattr(r,'vote') else None,'comment':r.vote.comment if hasattr(r,'vote') else '',
                      'signed_at':r.vote.created_at if hasattr(r,'vote') else None} for r in signs],
            'candidates':candidates,'delegations':mandates,'delegated_decisions':delegated}


@transaction.atomic
def act(user,ident,data):
    user=fresh(user);obj=flow.load('document',ident,True);flow.readable(user,'document',obj)
    doc=obj.snapshot.iteration.revision.document
    if data.get('snapshot_hash')!=obj.snapshot.sha256:raise Conflict('固定快照已变化')
    op=data.get('operation')
    if op=='decide' and type(data.get('mandate_id'))==int:
        receipt=AuditEvent.objects.filter(action='approval.policy.delegated_decision',actor=user,object_id=str(doc.pk),
                                         detail__approval=obj.pk,detail__mandate=data['mandate_id']).first()
        if receipt:
            stage=receipt.detail['stage']
            if not operative(user,obj,stage):raise Forbidden()
            if (receipt.detail['snapshot']!=str(obj.snapshot_id) or receipt.detail['result']!=data.get('result')
                    or receipt.detail['comment']!=data.get('comment') or ACTIONS.get(data.get('stage'))!=stage):
                raise Conflict('该委托的办理决定已记录，不能改写')
            return {'status':obj.status}
    if op=='sign':
        req=obj.sign_requirements.filter(signer=user).select_related('vote').first()
        if not req or not operative(user,obj,'review'):raise Forbidden()
        if hasattr(req,'vote'):
            if req.vote.result==data.get('result') and req.vote.comment==data.get('comment'):return {'status':obj.status}
            raise Conflict('已签意见不能改写')
    # Serial changes to this snapshot's policy share the standard document and approval locks.
    if type(data.get('version'))!=int or (op!='sign' and data['version']!=doc.version) or data.get('stage')!=obj.status or obj.status not in OPEN:
        raise Conflict('审批状态或设置已变化，请重新核对')
    who,generation,latest=status(obj);reason=text(data.get('comment',''),'办理依据',500)
    if op=='assign':
        if not settings.ENTERPRISE_APPROVALS_ENABLED:raise Conflict('未启用单图企业审批')
        if obj.status!='REVIEW' or user.pk!=flow.initiator('document',obj) or not operative(user,obj,'submit'):raise Forbidden()
        if obj.sign_requirements.exists():raise Conflict('已固定的会签名单不能改写')
        ids=data.get('signers')
        if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(type(i)!=int for i in ids) or len(set(ids))!=len(ids):
            raise ValueError('请选择 1—12 位不同的具名会签人')
        rejected=blocked(obj,signer=True)
        hold_active_posts(ids)
        for i in ids:
            if i in rejected or not operative(actual(i),obj,'review'):raise Forbidden()
        for i in ids:ApprovalSignRequirement.objects.create(approval=obj,signer_id=i,assigned_by=user,snapshot_hash=obj.snapshot.sha256,reason=reason)
    elif op=='sign':
        if obj.status!='REVIEW' or data.get('result') not in {'APPROVE','REJECT'}:raise Conflict('当前无法会签')
        ApprovalEndorsement.objects.create(requirement=req,actor=user,result=data['result'],comment=reason)
        if data['result']=='REJECT':
            obj.status='REJECTED';obj.save(update_fields=['status'])
            rev=obj.snapshot.iteration.revision;rev.status='DRAFT';rev.save(update_fields=['status'])
    elif op in {'grant','cancel'}:
        if user.pk!=who or not operative(user,obj,ACTIONS[obj.status]):raise Forbidden()
        if op=='grant':
            if not settings.ENTERPRISE_APPROVALS_ENABLED:raise Conflict('未启用单图企业审批')
            if obj.delegations.exclude(delegate=None).count()>=50:raise Conflict('本次审批已登记 50 次委托，可撤销或撤回后重新送审')
            delegate=actual(data['delegate_id']);start=moment(data['start']);end=moment(data['end'])
            hold_active_posts([delegate.pk,who])
            if end<=timezone.now() or end<=start or end-start>timedelta(days=90):raise ValueError('委托须设置有效起止时间，每次最多 90 天')
            if delegate.pk in blocked(obj,signer=False) or not operative(delegate,obj,ACTIONS[obj.status]):raise Forbidden()
        else:
            if not latest or not latest.delegate_id:raise Conflict('没有当前委托')
            delegate=start=end=None
        ApprovalDelegation.objects.create(approval=obj,stage=obj.status,assignment_version=generation,principal=user,delegate=delegate,
            starts_at=start,ends_at=end,reason=reason,snapshot_hash=obj.snapshot.sha256)
    elif op=='decide':
        from .services import decide
        if type(data.get('mandate_id'))!=int:raise ValueError('须选择当前有效委托记录')
        out=decide(user,obj.pk,data.get('result'),reason,delegation_id=data.get('mandate_id'))
        return {'status':out.status}
    else:raise ValueError('未知审批制度操作')
    current=fresh(user)
    if op=='assign' and (not operative(current,obj,'submit') or any(not operative(actual(i),obj,'review') for i in ids)):
        raise Conflict('会签登记期间人员或资料权限发生变化')
    if op=='sign' and not operative(current,obj,'review'):raise Conflict('会签期间人员或资料权限发生变化')
    if op in {'grant','cancel'} and (not operative(current,obj,ACTIONS[obj.status]) or
            op=='grant' and not operative(actual(delegate.pk),obj,ACTIONS[obj.status])):
        raise Conflict('委托登记期间办理权限发生变化')
    doc.version+=1;doc.save(update_fields=['version'])
    audit(fresh(user),'approval.policy.'+op,doc.pk,approval=obj.pk,snapshot=str(obj.snapshot_id),hash=obj.snapshot.sha256,reason=reason)
    return {'status':obj.status}


def inbox(user,before=None):
    user=fresh(user)
    sign=ApprovalSignRequirement.objects.filter(signer=user,vote__isnull=True,approval__status='REVIEW').values_list('approval_id',flat=True)
    grants=ApprovalDelegation.objects.filter(delegate=user,starts_at__lte=timezone.now(),ends_at__gt=timezone.now(),approval__status__in=OPEN).values_list('approval_id',flat=True)
    rows=[]
    items=Approval.objects.filter(pk__in=sign.union(grants))
    if before is not None:
        if not str(before).isascii() or not str(before).isdecimal() or not 0<int(before)<2**63:raise ValueError('待办分页位置无效')
        items=items.filter(pk__lt=int(before))
    for obj in items.select_related('snapshot__iteration__revision__document').order_by('-pk'):
        try:flow.readable(user,'document',obj)
        except (Conflict,Forbidden):continue
        who,_,m=status(obj)
        signable=obj.status=='REVIEW' and obj.sign_requirements.filter(signer=user,vote__isnull=True).exists() and operative(user,obj,'review')
        proxy=who and can_delegate(user,obj,m)
        if signable or proxy:
            rows.append({'id':obj.pk,'code':obj.snapshot.manifest['document']['code'],'stage':obj.status,
                         'document_id':str(obj.snapshot.iteration.revision.document_id),'iteration_id':str(obj.snapshot.iteration_id),
                         'kind':'sign' if signable else 'delegate','hash':obj.snapshot.sha256})
            if len(rows)==101:break
    return {'items':rows[:100],'more':len(rows)>100,'before':rows[99]['id'] if len(rows)>100 else None}
