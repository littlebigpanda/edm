"""Personal tracking and explicit in-app reminders bound to fixed content."""
from datetime import timedelta
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Case, Q, Prefetch, OuterRef, Subquery, Value, When
from django.utils import timezone
from .models import Approval,Document,FlowReminder,DrawingApprovalDeadline
from .access import can,visible_iteration,visible_documents,actions_for
from .services import require,audit,Conflict,Forbidden,independent_publisher
from .configuration import text
from .transfers import lock_creation
from edm.engineering.models import ChangeSet
from edm.engineering import workflow
from edm.engineering.access import read_permissions
from . import flow_assignments as assignments
from . import reminder_targets as targets

ACTIVE={'REVIEW','APPROVAL','APPROVED'}
LABELS={'REVIEW':'待审核','APPROVAL':'待批准','APPROVED':'待发布','REJECTED':'已驳回','CANCELLED':'已撤回','RELEASED':'已发布','COMPLETED':'已完成'}
ACTION={'REVIEW':'review','APPROVAL':'approve','APPROVED':'publish'}
COOLDOWN=timedelta(minutes=10)
DEADLINE_BUCKETS=('today','next7','overdue','no_due')


def load(kind,identity,lock=False):
    if kind=='document':
        if lock:
            doc_id=Approval.objects.values_list('snapshot__iteration__revision__document_id',flat=True).get(pk=identity)
            Document.objects.select_for_update().get(pk=doc_id)
        query=Approval.objects.select_for_update(of=('self',)) if lock else Approval.objects
        obj=query.select_related('snapshot__iteration__revision__document','reviewer','approver').get(pk=identity)
        if hasattr(obj,'change_binding'):raise Conflict('此图纸属于配套审批，请从工程变更整体处理')
    elif kind=='change':
        identity=UUID(str(identity))
        query=ChangeSet.objects.select_for_update(of=('self',)) if lock else ChangeSet.objects
        obj=query.select_related('reviewer','approver').get(pk=identity)
        if not hasattr(obj,'snapshot'):raise Conflict('工程变更尚未送审')
    else:raise ValueError('流程类型无效')
    return obj


def initiator(kind,obj):
    return obj.snapshot.manifest['workflow']['submitted_by'] if kind=='document' else obj.created_by_id


def permission_checker(context):
    if context is None:return can
    def check(user,action,doc):
        key=(user.pk,action)
        if key not in context['permissions']:
            context['permissions'][key]=set(visible_documents(user,action).filter(pk__in=context['documents']).values_list('pk',flat=True))
        return doc.pk in context['permissions'][key]
    return check


def readable(user,kind,obj,context=None):
    if kind=='document':
        iteration=obj.snapshot.iteration;check=permission_checker(context)
        if not visible_iteration(user,iteration,permission_check=check) or not check(user,'preview',iteration.revision.document):raise Forbidden()
    else:
        workflow.permitted(user,obj)
        workflow.read_snapshot(user,obj.snapshot)
        from .models import Iteration
        for iteration in Iteration.objects.filter(pk__in=[row['iteration_id'] for row in obj.snapshot.manifest['referenced_documents']]).select_related('revision__document'):
            if not can(user,'preview',iteration.revision.document):raise Forbidden()


def eligible(user,kind,obj,action,context=None):
    if not user.is_active or action not in actions_for(user):return False
    try:
        readable(user,kind,obj,context)
        if kind=='document':
            if not permission_checker(context)(user,action,obj.snapshot.iteration.revision.document):raise Forbidden()
        else:workflow.permitted(user,obj,action)
        if action=='publish' and not (independent_publisher(user,obj) if kind=='document' else workflow.independent_publisher(user,obj)):return False
        return True
    except (Forbidden,Conflict):return False


def state(kind,obj):
    if kind=='document' and hasattr(obj.snapshot,'release'):return 'RELEASED'
    return obj.status


def assignees(kind,obj,current,publishers,context=None):
    if current in {'REVIEW','APPROVAL'}:return [assignments.actors(kind,obj)[0 if current=='REVIEW' else 1]]
    if current=='APPROVED':return [user for user in publishers if eligible(user,kind,obj,'publish',context)]
    return []


def summary(user,kind,obj,publishers,diagnose=True,context=None):
    from .flow_handover import allowed,LIMIT
    readable(user,kind,obj,context);current=state(kind,obj);snap=obj.snapshot
    people=assignees(kind,obj,current,publishers,context) if diagnose else []
    decisions=list((obj.decisions if kind=='document' else snap.decisions).select_related('actor').order_by('created_at','pk'))
    since=decisions[-1].created_at if decisions else snap.created_at
    blockers=[]
    reviewers=assignments.actors(kind,obj) if diagnose and current in ACTIVE else (None,None)
    for actor,action in ([(reviewers[0],'review'),(reviewers[1],'approve')] if diagnose and current in ACTIVE else []):
        label='审核人' if action=='review' else '批准人'
        if not actor.is_active:blockers.append(label+'账号已停用；未完成节点可由有权发起人转办，已完成节点需恢复身份或撤回重新送审')
        elif not eligible(actor,kind,obj,action,context):blockers.append(label+'当前权限或固定版本访问已失效，需处理授权或重新送审')
    if diagnose and current=='APPROVED' and not people:blockers.append('暂无具备整套资料权限的独立文控，请维护岗位及授权')
    can_remind=diagnose and initiator(kind,obj)==user.pk and current in ACTIVE and eligible(user,kind,obj,'submit',context)
    available=[{'id':actor.pk,'name':actor.first_name or actor.username} for actor in people if eligible(actor,kind,obj,ACTION[current],context)] if current in ACTIVE else []
    last=decisions[-1] if decisions else None
    transfers=assignments.history(kind,obj)
    result={'kind':kind,'id':str(obj.pk),'status':current,'status_label':LABELS.get(current,current),
        'snapshot_id':str(snap.pk),'snapshot_hash':snap.sha256,'submitted_at':snap.created_at,'stage_started_at':since,
        'waiting_seconds':max(0,int((timezone.now()-since).total_seconds())) if current in ACTIVE else 0,
        'assignees':[{'id':actor.pk,'name':actor.first_name or actor.username,'active':actor.is_active} for actor in people],
        'recipients':available if can_remind else [],'blockers':blockers,'can_remind':can_remind and bool(available),
        'assignment_version':transfers[-1].sequence if transfers else 0,'handover_count':len(transfers),
        'can_transfer':diagnose and len(transfers)<LIMIT and allowed(user,kind,obj,context),
        'last_decision':{'actor':last.actor.first_name or last.actor.username,'stage':last.stage,'result':last.result,'comment':last.comment,'at':last.created_at} if last else None}
    if kind=='document':
        iteration=snap.iteration;doc=iteration.revision.document
        if current in {'REVIEW','APPROVAL'}:
            if hasattr(obj,'stage_due_on'):
                result['current_due_on']=obj.stage_due_on
            else:
                result['current_due_on']=obj.deadline_events.filter(stage=current).order_by('-pk').values_list('due_on',flat=True).first()
        result.update(title=iteration.metadata.get('title',doc.title),code=doc.code,namespace=doc.namespace,
            document_id=str(doc.pk),iteration_id=str(iteration.pk),approval_id=obj.pk,revision=iteration.revision.label+'.'+str(iteration.number))
    else:result.update(title=snap.manifest['title'],code='',change_id=str(obj.pk))
    return result


def controller_users():
    return [user for user in User.objects.filter(is_active=True,profile__isnull=False).select_related('profile') if 'publish' in actions_for(user)]


def filters(params):
    if set(params)-{'view','status','q','waiting_hours','kind','page','due','sort'}:raise ValueError('流程筛选条件无效')
    if hasattr(params,'getlist') and any(len(params.getlist(key))!=1 for key in params):raise ValueError('流程筛选条件不能重复')
    mode=params.get('view','assigned');status=params.get('status','active');query=params.get('q','').strip()
    waiting=int(params.get('waiting_hours',0))
    if waiting not in {0,24,72,168}:raise ValueError('等待时间筛选无效')
    if mode not in {'assigned','started'} or status not in {'active','all',*LABELS}:raise ValueError('流程筛选无效')
    if len(query)>100:raise ValueError('关键词限 100 字符')
    kind=params.get('kind','')
    if kind and kind not in targets.FIELDS:raise ValueError('流程类型无效')
    due=params.get('due','')
    if due not in ('',*DEADLINE_BUCKETS):raise ValueError('图纸审批期限筛选无效')
    sort=params.get('sort','stage')
    if sort not in ('stage','due_asc','due_desc'):raise ValueError('审批排序方式无效')
    if due or sort!='stage':
        if kind and kind!='document':raise ValueError('办理期限筛选与排序仅适用于单图审批')
        kind='document'
    return {'view':mode,'status':status,'q':query,'waiting_hours':waiting,'kind':kind,'due':due,'sort':sort,'page':max(1,int(params.get('page',1)))}


def tracking_order(row, sort):
    stage_order = (row['stage_started_at'], row['kind'], row['id'])
    if sort == 'stage':
        return stage_order
    due_on = row.get('current_due_on')
    if due_on is None:
        return (1, 0, *stage_order)
    day = due_on.toordinal()
    return (0, day if sort == 'due_asc' else -day, *stage_order)


def deadline_bucket(today):
    """Classify the latest deadline on the current independent drawing stage."""
    return Case(
        When(~Q(status__in=['REVIEW', 'APPROVAL']) | Q(snapshot__release__isnull=False), then=Value('')),
        When(stage_due_on__isnull=True, then=Value('no_due')),
        When(stage_due_on__lt=today, then=Value('overdue')),
        When(stage_due_on=today, then=Value('today')),
        When(stage_due_on__lte=today + timedelta(days=7), then=Value('next7')),
        default=Value(''),
    )


@read_permissions()
def listing(user,params,*,as_of=None,all_rows=False,max_items=None):
    from .approval_deadlines import BEIJING, STAGES, may_manage
    params=filters(params);mode=params['view'];status=params['status'];query=params['q'];waiting=params['waiting_hours']
    selected_kind=params['kind'];page=params['page'];limit=30;items=[];publishers=controller_users();as_of=as_of or timezone.now()
    today=as_of.astimezone(BEIJING).date()
    documents=assignments.annotated(Approval.objects.filter(change_binding__isnull=True),'document').select_related('change_binding','snapshot__iteration__revision__document__scope','snapshot__release','reviewer__profile','approver__profile').prefetch_related(Prefetch('handovers',queryset=assignments.handover_queryset()))
    latest_due=DrawingApprovalDeadline.objects.filter(approval_id=OuterRef('pk'),stage=OuterRef('status')).order_by('-pk')
    documents=documents.annotate(stage_due_on=Subquery(latest_due.values('due_on')[:1])).annotate(due_bucket=deadline_bucket(today))
    selecting_deadlines = not all_rows and mode == 'started' and selected_kind in ('', 'document')
    if selecting_deadlines:
        documents = documents.annotate(stage_due_version=Subquery(latest_due.values('pk')[:1]))
    if params['due']:
        documents=documents.filter(status__in=['REVIEW','APPROVAL'],snapshot__release__isnull=True)
        # The interactive overview needs sibling buckets. An export needs only
        # its selected rows, including during the final permission recheck.
        if all_rows:
            documents=documents.filter(due_bucket=params['due'])
    changes=assignments.annotated(ChangeSet.objects.filter(snapshot__isnull=False),'change').select_related('snapshot','reviewer','approver').prefetch_related(Prefetch('handovers',queryset=assignments.handover_queryset()))
    if mode=='started':
        documents=documents.filter(snapshot__manifest__workflow__submitted_by=user.pk);changes=changes.filter(created_by=user)
    else:
        condition=Q(status='REVIEW',effective_reviewer_id=user.pk)|Q(status='APPROVAL',effective_approver_id=user.pk)
        if 'publish' in actions_for(user):condition|=Q(status='APPROVED')
        documents=documents.filter(condition);changes=changes.filter(condition)
    if mode=='assigned' or status=='active':
        documents=documents.filter(snapshot__release__isnull=True,status__in=ACTIVE);changes=changes.filter(status__in=ACTIVE)
    documents=list(documents) if selected_kind in ('','document') else []
    context={'documents':{obj.snapshot.iteration.revision.document_id for obj in documents},'permissions':{}}
    for kind,collection in [('document',documents),('change',changes)]:
        if selected_kind and selected_kind!=kind:continue
        for obj in collection:
            current=state(kind,obj)
            if (status=='active' and current not in ACTIVE) or (status in LABELS and current!=status):continue
            if mode=='assigned' and (current not in ACTIVE or not eligible(user,kind,obj,ACTION[current],context)):continue
            matched=(kind!='document' or not params['due'] or obj.due_bucket==params['due'])
            try:row=summary(user,kind,obj,publishers,diagnose=matched,context=context)
            except (Forbidden,Conflict):continue
            if query and query.casefold() not in (row['title']+' '+row['code']).casefold():continue
            if kind=='document':
                row['due_bucket']=obj.due_bucket
                if (selecting_deadlines and matched and current in STAGES
                        and (obj.stage_due_on is not None or params['due'] == 'no_due') and may_manage(user, obj, context)):
                    row['deadline_version'] = obj.stage_due_version or 0
            items.append(row)
    from edm.manufacturing import handover as manufacturing_handover
    nested={**params,'waiting_hours':0}
    if not selected_kind or selected_kind in manufacturing_handover.KINDS:
        items.extend(manufacturing_handover.listing(user,nested,publishers))
    from . import void_flows
    if not selected_kind or selected_kind in void_flows.KINDS:items.extend(void_flows.listing(user,nested))
    for row in items:
        row['waiting_seconds']=max(0,int((as_of-row['stage_started_at']).total_seconds())) if row['status'] in ACTIVE else 0
        if row['kind']=='document':
            due_on=row.get('current_due_on')
            row['overdue_days']=max(0,(today-due_on).days) if due_on is not None else None
    items=[row for row in items if (not selected_kind or row['kind']==selected_kind) and
           (not waiting or (row['status'] in ACTIVE and row['waiting_seconds']>=waiting*3600))]
    overview=None
    if not all_rows and selected_kind in ('','document'):
        overview=dict.fromkeys(DEADLINE_BUCKETS,0)
        for row in items:
            bucket=row.get('due_bucket')
            if bucket:
                overview[bucket]+=1
        if params['due']:
            items=[row for row in items if row.get('due_bucket')==params['due']]
    if max_items is not None and len(items)>max_items:raise ValueError(f'一次最多导出 {max_items} 条审批，请缩小筛选范围')
    items.sort(key=lambda row:tracking_order(row,params['sort']))
    counts={key:sum(row['status']==key for row in items) for key in LABELS}
    return {'items':items if all_rows else items[(page-1)*limit:page*limit],'total':len(items),'page':page,'page_size':limit,
        'counts':counts,'labels':LABELS,'kinds':targets.LABELS,'view':mode,'status':status,'waiting_hours':waiting,'kind':selected_kind,
        'due':params['due'],'sort':params['sort'],'deadline_overview':overview,'statistics_on':today,'as_of':as_of}


def reminder_data(user,row,publishers):
    kind,obj=targets.accessible(user,row);flow=targets.descriptor(kind,obj)
    return {'id':row.pk,'flow':flow,'comment':row.comment,'stage':row.stage,'stage_label':LABELS[row.stage],
        'sender':row.sender.first_name or row.sender.username,'recipient':row.recipient.first_name or row.recipient.username,
        'created_at':row.created_at,'read_at':row.read_at,'assignment_version':row.assignment_version,'current':targets.current(row,kind,obj),
        'can_mark_read':row.recipient_id==user.pk and not row.read_at}


@read_permissions()
def reminders(user,params):
    box=params.get('box','received');unread=params.get('unread','0')=='1'
    if box not in {'received','sent'}:raise ValueError('催办列表无效')
    kind=params.get('kind','')
    if kind and kind not in targets.FIELDS:raise ValueError('催办流程类型无效')
    rows=FlowReminder.objects.filter(**{'recipient' if box=='received' else 'sender':user}).select_related('sender','recipient').order_by('-pk')
    if kind:rows=rows.filter(**{targets.FIELDS[kind]+'__isnull':False})
    if unread:rows=rows.filter(read_at__isnull=True)
    page=max(1,int(params.get('page',1)));visible=[]
    for row in rows:
        try:targets.accessible(user,row)
        except (Forbidden,Conflict):continue
        visible.append(row)
    items=[reminder_data(user,row,[]) for row in visible[(page-1)*30:page*30]]
    return {'items':items,'total':len(visible),'unread':sum(not row.read_at for row in visible),'page':page,'page_size':30,'kinds':targets.LABELS}


@read_permissions()
def unread_count(user):
    count=0
    for row in FlowReminder.objects.filter(recipient=user,read_at__isnull=True):
        try:targets.accessible(user,row)
        except (Forbidden,Conflict):continue
        count+=1
    return {'unread':count}


@transaction.atomic
def remind(user,data):
    key=text(data.get('key',''),'请求标识',100);comment=text(data.get('comment',''),'催办说明',500)
    kind=data.get('kind');identity=data.get('id');recipient_id=int(data['recipient_id'])
    targets.backend(kind)
    requested_version=data.get('assignment_version',0)
    if isinstance(requested_version,bool) or not isinstance(requested_version,int) or not 0<=requested_version<=20:raise ValueError('指派版本无效，请刷新流程')
    lock_creation(user,'flow-reminder',key)
    existing=FlowReminder.objects.filter(sender=user,key=key).first()
    if existing:
        if (targets.identity(existing)!=(kind,str(identity)) or requested_version!=existing.assignment_version
            or existing.comment!=comment or existing.recipient_id!=recipient_id or existing.stage!=data.get('stage') or existing.source_hash!=data.get('snapshot_hash')):
            raise Conflict('此请求标识已用于另一条催办')
        targets.accessible(user,existing);return existing
    obj=targets.load(kind,identity,True);targets.readable(user,kind,obj)
    if user.pk!=targets.initiator(kind,obj) or not targets.eligible(user,kind,obj,targets.sender_action(kind)):raise Forbidden()
    current=targets.state(kind,obj);version=targets.version(kind,obj)
    if current not in ACTIVE or current!=data.get('stage') or targets.source(kind,obj)!=data.get('snapshot_hash') or requested_version!=version:
        raise Conflict('流程节点已变化或指派已更新，请刷新后再催办')
    recipient=User.objects.get(pk=recipient_id)
    if recipient.pk not in {actor.pk for actor in targets.people(kind,obj,controller_users() if current=='APPROVED' else [])} or not targets.eligible(recipient,kind,obj,ACTION[current]):
        raise Conflict('接收人已不具备当前节点的有效身份或整套资料权限')
    if recipient.pk==user.pk:raise ValueError('无需向自己发送催办')
    target={targets.FIELDS[kind]:obj}
    if FlowReminder.objects.filter(**target,sender=user,recipient=recipient,stage=current,created_at__gt=timezone.now()-COOLDOWN).exists():
        raise Conflict('此节点已在 10 分钟内催办，请稍后再试')
    row=FlowReminder.objects.create(**target,sender=user,recipient=recipient,key=key,comment=comment,stage=current,source_hash=targets.source(kind,obj),assignment_version=version)
    audit(user,'flow.remind',row.pk,kind=kind,target=str(obj.pk),recipient=recipient.pk,stage=current,snapshot_hash=row.source_hash)
    return row


@transaction.atomic
def mark_read(user,identity):
    row=FlowReminder.objects.select_for_update().get(pk=identity)
    if row.recipient_id!=user.pk:raise Forbidden()
    targets.accessible(user,row)
    if not row.read_at:
        row.read_at=timezone.now();row.save(update_fields=['read_at']);audit(user,'flow.reminder.read',row.pk)
    return row


@transaction.atomic
def mark_many(user,identities):
    if not isinstance(identities,list) or not 1<=len(identities)<=30 or any(type(pk) is not int or pk<1 for pk in identities) or len(set(identities))!=len(identities):raise ValueError('每次需明确选择 1—30 条不同催办')
    rows=list(FlowReminder.objects.select_for_update().filter(pk__in=identities).order_by('pk'))
    if len(rows)!=len(identities):raise Forbidden()
    for row in rows:
        if row.recipient_id!=user.pk:raise Forbidden()
        targets.accessible(user,row)
    count=0
    for row in rows:
        if not row.read_at:
            row.read_at=timezone.now();row.save(update_fields=['read_at']);audit(user,'flow.reminder.read',row.pk);count+=1
    return {'marked':count,'ids':[row.pk for row in rows]}
