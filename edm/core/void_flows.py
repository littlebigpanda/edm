"""Fixed-version void review, current assignees, and append-only handovers."""
import hashlib
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import OuterRef,Subquery,F,IntegerField
from django.db.models.functions import Coalesce
from django.utils import timezone
from . import access
from .models import Document,VoidRequest,VoidHandover,DocumentVoidDecision
from .services import Conflict,Forbidden,audit,canonical
from .configuration import text
from .transfers import lock_creation
from edm.engineering.models import EngineeringVoid,Item,ItemIteration,BOM,BOMIteration,VoidDecision
from edm.engineering import access as engineering_access

KINDS={'document_void':'图纸作废','engineering_void':'物料 / BOM 作废'}
LIMIT=20

def target(kind,obj):
    if kind=='document_void':return obj.release.revision.document
    rev=obj.item_revision if obj.item_revision_id else obj.bom_revision
    return rev.item if obj.item_revision_id else rev.bom

def source(kind,obj):return obj.release.snapshot.sha256 if kind=='document_void' else obj.sha256
def initiator(kind,obj):return obj.requester_id if kind=='document_void' else obj.requested_by_id
def history(obj):return list(obj.handovers.select_related('from_user','to_user','actor').order_by('sequence'))
def assignee(obj):
    rows=history(obj)
    return rows[-1].to_user if rows else obj.approver
def assignment_version(obj):
    rows=history(obj)
    return rows[-1].sequence if rows else 0
def state(obj):
    return 'APPROVAL' if obj.status in {'PENDING','REQUESTED'} else 'REJECTED' if obj.status=='REJECTED' else 'COMPLETED'
def current(kind,obj):
    master=target(kind,obj)
    if kind=='document_void':return master.current_release_id==obj.release_id and obj.release.revision.status=='RELEASED'
    rev=obj.item_revision if obj.item_revision_id else obj.bom_revision
    return master.current_revision_id==rev.pk and rev.status=='RELEASED'

def annotated(query,kind):
    field='document_request' if kind=='document_void' else 'engineering_request'
    last=VoidHandover.objects.filter(**{field:OuterRef('pk')}).order_by('-sequence').values('to_user_id')[:1]
    return query.annotate(effective_approver_id=Coalesce(Subquery(last),F('approver_id'),output_field=IntegerField()))

def load(kind,identity,lock=False):
    if kind=='document_void':
        identity=int(identity);query=VoidRequest.objects.select_related('release__snapshot__iteration__revision__document','release__revision__document','approver','requester')
    elif kind=='engineering_void':
        identity=UUID(str(identity));query=EngineeringVoid.objects.select_related('item_revision__item','bom_revision__bom__item','approver','requested_by')
    else:raise ValueError('作废流程类型无效')
    obj=query.get(pk=identity)
    if lock:
        # All decisions/handovers use master -> request; publication locks the same master.
        master=target(kind,obj);type(master).objects.select_for_update().get(pk=master.pk)
        obj=query.select_for_update(of=('self',)).get(pk=identity)
    return obj

def readable(user,kind,obj):
    if access.role(user)=='production':raise Forbidden('作废审批记录需要研发或文控身份')
    master=target(kind,obj)
    if kind=='document_void':
        iteration=obj.release.snapshot.iteration
        if not access.visible_iteration(user,iteration) or not access.can(user,'preview',master):raise Forbidden()
        if hashlib.sha256(canonical(obj.release.snapshot.manifest)).hexdigest()!=source(kind,obj):raise Conflict('作废来源快照校验失败')
    else:
        rev=obj.item_revision if obj.item_revision_id else obj.bom_revision
        if not rev.head_id or not engineering_access.visible_iteration(user,rev.head):raise Forbidden()
        if hashlib.sha256(canonical(obj.impact)).hexdigest()!=obj.sha256:raise Conflict('作废影响快照校验失败')
        check_target(user,rev.head)
        for entry in obj.impact['affected']:
            if entry.get('relationship')=='manufacturing':
                from edm.manufacturing.models import PlanIteration
                from edm.manufacturing.services import references
                references(user,PlanIteration.objects.get(pk=entry['manufacturing_iteration_id']),strict=False)
            elif entry.get('bom_iteration_id'):
                iteration=BOMIteration.objects.get(pk=entry['bom_iteration_id'])
                if not engineering_access.visible_iteration(user,iteration):raise Forbidden()
            else:engineering_access.require(user,'view',BOM.objects.get(pk=entry['bom_id']))
        from edm.engineering.lifecycle import impact
        impact(user,master)

def check_target(user,iteration):
    """Inspect fixed item/document references; never substitute current heads."""
    if isinstance(iteration,BOMIteration):
        from edm.engineering.bom import walk,flatten
        ids={row['iteration_id'] for row in flatten(walk(user,iteration))}
        ids.add(str(iteration.parent_iteration_id))
        items=ItemIteration.objects.filter(pk__in=ids)
    else:items=[iteration]
    for item in items:
        for link in item.documents.select_related('document_iteration__revision__document'):
            fixed=link.document_iteration
            if not access.visible_iteration(user,fixed) or not access.can(user,'preview',fixed.revision.document):raise Forbidden('作废对象关联图纸无访问权限')
        if hasattr(item,'dependency'):
            from .models import Attachment
            for entry in item.dependency.content['entries']:
                if entry.get('attachment_id'):
                    fixed=Attachment.objects.select_related('iteration__revision__document').get(pk=entry['attachment_id']).iteration
                    if not access.visible_iteration(user,fixed) or not access.can(user,'preview',fixed.revision.document):raise Forbidden('作废对象装配参照无访问权限')

def eligible(user,kind,obj,action):
    if not user.is_active:return False
    try:
        readable(user,kind,obj)
        return (access.can if kind=='document_void' else engineering_access.can)(user,action,target(kind,obj))
    except (Forbidden,Conflict):return False

def allowed(user,kind,obj):
    return state(obj)=='APPROVAL' and ((user.pk==initiator(kind,obj) and eligible(user,kind,obj,'void')) or
        (user.pk==assignee(obj).pk and eligible(user,kind,obj,'approve')))

def decision(obj):
    if isinstance(obj,VoidRequest):return DocumentVoidDecision.objects.filter(request=obj).select_related('actor').first()
    return VoidDecision.objects.filter(request=obj).select_related('actor').first()

def summary(user,kind,obj):
    readable(user,kind,obj);master=target(kind,obj);stage=state(obj);actor=assignee(obj);last=decision(obj)
    actionable=stage=='APPROVAL';is_current=current(kind,obj);blockers=[]
    if actionable:
        if not is_current:blockers.append('申请所指正式版已改变，只能驳回本次申请；当前版本须重新申请')
        if not actor.is_active:blockers.append('批准人账号已停用，有权发起人可转办接续')
        elif not eligible(actor,kind,obj,'approve'):blockers.append('批准人已不具备完整资料和批准权限')
        creator=obj.requester if kind=='document_void' else obj.requested_by
        if not eligible(creator,kind,obj,'void'):blockers.append('发起人作废权限已失效，恢复授权前不能批准；仍可驳回')
    rev=obj.release.revision if kind=='document_void' else obj.item_revision if obj.item_revision_id else obj.bom_revision
    title=obj.release.snapshot.iteration.metadata.get('title',master.title) if kind=='document_void' else (rev.head.content.get('name',master.code) if obj.item_revision_id else 'BOM '+master.item.code)
    code=master.code if kind=='document_void' or obj.item_revision_id else master.item.code
    seq=assignment_version(obj)
    can_decide=actionable and user.pk==actor.pk and eligible(user,kind,obj,'approve')
    from .reminder_targets import candidates
    recipients=candidates(user,kind,obj,[actor])
    return {'kind':kind,'kind_label':KINDS[kind],'id':str(obj.pk),'title':title,'code':code,'revision':rev.label,
        'status':stage,'status_label':{'APPROVAL':'待批准作废','REJECTED':'已驳回作废','COMPLETED':'已作废'}[stage],
        'snapshot_hash':source(kind,obj),'submitted_at':obj.created_at,'stage_started_at':obj.created_at,
        'waiting_seconds':max(0,int((timezone.now()-obj.created_at).total_seconds())) if actionable else 0,
        'assignees':[{'id':actor.pk,'name':actor.first_name or actor.username,'active':actor.is_active}] if actionable else [],
        'blockers':blockers,'recipients':recipients,'can_remind':bool(recipients),'can_transfer':seq<LIMIT and allowed(user,kind,obj),
        'assignment_version':seq,'handover_count':seq,'handover_endpoint':'void-flows/handovers',
        'can_decide':can_decide,'can_approve':can_decide and is_current and eligible(obj.requester if kind=='document_void' else obj.requested_by,kind,obj,'void'),
        'reason':obj.reason,'approver_id':actor.pk,'original_approver_id':obj.approver_id,
        'requester':(obj.requester if kind=='document_void' else obj.requested_by).get_username(),
        'last_decision':{'actor':last.actor.first_name or last.actor.username,'stage':'APPROVAL','result':'APPROVE' if last.approve else 'REJECT','comment':last.comment,'at':last.created_at} if last else None,
        'legacy_decision':not actionable and not last,
        'fixed_target':{'section':'documents' if kind=='document_void' else 'items' if obj.item_revision_id else 'boms','id':str(master.pk),
            'iteration_id':str(obj.release.snapshot.iteration_id if kind=='document_void' else rev.head_id)},
        'release_id':str(obj.release_id) if kind=='document_void' else None,
        'impact':obj.impact if kind=='engineering_void' else None}

@engineering_access.read_permissions()
def detail(user,kind,identity):return summary(user,kind,load(kind,identity))

@engineering_access.read_permissions()
def handover_detail(user,kind,identity):
    obj=load(kind,identity);readable(user,kind,obj);rows=history(obj);can_transfer=len(rows)<LIMIT and allowed(user,kind,obj)
    candidates=[]
    if can_transfer:
        for actor in User.objects.filter(is_active=True,profile__isnull=False).exclude(pk__in={initiator(kind,obj),assignee(obj).pk}).select_related('profile').order_by('username'):
            if eligible(actor,kind,obj,'approve'):candidates.append({'id':actor.pk,'name':actor.first_name or actor.username})
    return {'kind':kind,'id':str(obj.pk),'stage':state(obj),'snapshot_hash':source(kind,obj),'assignment_version':len(rows),
        'can_transfer':can_transfer,'candidates':candidates,'original_reviewer':'不适用（单节点作废批准）','original_approver':obj.approver.first_name or obj.approver.username,
        'history':[{'id':r.pk,'sequence':r.sequence,'stage':'APPROVAL','from':r.from_user.first_name or r.from_user.username,
            'to':r.to_user.first_name or r.to_user.username,'actor':r.actor.first_name or r.actor.username,'reason':r.reason,'at':r.created_at} for r in rows], 'limit':LIMIT}

@transaction.atomic
def transfer(user,data):
    kind=data.get('kind');identity=data.get('id');key=text(data.get('key',''),'请求标识',100);reason=text(data.get('reason',''),'转办原因',500)
    version=int(data['assignment_version']);to_id=int(data['to_user_id']);lock_creation(user,'void-handover',key)
    old=VoidHandover.objects.filter(actor=user,key=key).first()
    if old:
        if (kind!=('document_void' if old.document_request_id else 'engineering_void') or str(identity)!=str(old.document_request_id or old.engineering_request_id)
            or reason!=old.reason or to_id!=old.to_user_id or version!=old.sequence-1 or data.get('stage')!='APPROVAL' or data.get('snapshot_hash')!=old.source_hash):raise Conflict('此请求标识已用于另一条转办')
        readable(user,kind,load(kind,identity));return old
    obj=load(kind,identity,True);readable(user,kind,obj)
    if not allowed(user,kind,obj):raise Forbidden('仅有权发起人或当前批准人可转办未完成申请')
    if data.get('stage')!='APPROVAL' or data.get('snapshot_hash')!=source(kind,obj) or version!=assignment_version(obj):raise Conflict('流程或批准人已变化，请刷新后核对')
    if version>=LIMIT:raise Conflict('本申请转办已达到 20 次上限')
    actor=assignee(obj);candidate=User.objects.get(pk=to_id)
    if candidate.pk in {actor.pk,initiator(kind,obj)} or not eligible(candidate,kind,obj,'approve'):raise Conflict('接收人须具备完整资料和批准权限，且不能是申请人')
    row=VoidHandover.objects.create(**{'document_request' if kind=='document_void' else 'engineering_request':obj},sequence=version+1,
        source_hash=source(kind,obj),from_user=actor,to_user=candidate,actor=user,reason=reason,key=key)
    master=target(kind,obj);master.version+=1;master.save(update_fields=['version'])
    audit(user,'void.handover',row.pk,kind=kind,target=str(obj.pk),source_hash=row.source_hash,sequence=row.sequence,from_user=actor.pk,to_user=candidate.pk,reason=reason)
    return row

@transaction.atomic
def decide(user,data):
    kind=data.get('kind');obj=load(kind,data.get('id'),True);readable(user,kind,obj)
    if data.get('snapshot_hash')!=source(kind,obj) or int(data['assignment_version'])!=assignment_version(obj):raise Conflict('固定申请或批准人已变化，请刷新后核对')
    from .services import decide_void
    from edm.engineering.lifecycle import decide_void as decide_engineering
    return (decide_void if kind=='document_void' else decide_engineering)(user,obj.pk,data.get('approve'),data.get('comment',''))

@engineering_access.read_permissions()
def listing(user,params):
    if access.role(user)=='production':return []
    mode=params.get('view','assigned');status=params.get('status','active');query=params.get('q','').strip().casefold();waiting=int(params.get('waiting_hours',0));items=[]
    for kind,model in [('document_void',VoidRequest),('engineering_void',EngineeringVoid)]:
        rows=annotated(model.objects.all(),kind)
        if mode=='started':rows=rows.filter(**{'requester' if kind=='document_void' else 'requested_by':user})
        else:rows=rows.filter(effective_approver_id=user.pk,status__in=['PENDING','REQUESTED'])
        for obj in rows:
            stage=state(obj)
            if status=='active' and stage!='APPROVAL' or status not in {'active','all'} and status!=stage:continue
            if mode=='assigned' and not eligible(user,kind,obj,'approve'):continue
            try:row=summary(user,kind,obj)
            except (Forbidden,Conflict):continue
            if query and query not in (row['title']+' '+row['code']+' '+row['reason']).casefold():continue
            if waiting and (stage!='APPROVAL' or row['waiting_seconds']<waiting*3600):continue
            items.append(row)
    return items
