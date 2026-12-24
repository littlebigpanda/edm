"""Published-baseline implementation tasks, independent confirmation and immutable history."""
import hashlib,re
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction,connection
from django.utils import timezone
from edm.core.access import role,actions_for
from edm.core.document_bundles import actor
from edm.core.drawing_issues import deadline,person
from edm.core.configuration import text
from edm.core.services import canonical,Conflict,Forbidden,audit
from edm.core.models import Iteration as DocumentIteration,Document
from .models import ChangeSet,EngineeringSnapshot,EngineeringRelease,Item,BOM,ChangeExecutionTask as Task,ChangeExecutionEvent as Event
from .workflow import read_snapshot,permitted

MAX_TASKS=25
MAX_EVENTS=200
STATES={'OPEN','READY','ACCEPTED','CANCELLED'}

def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def day(value):return value.isoformat() if value else None
def serialize_actor(user):return person(user)

def technical(user):
    return role(user)!='production' and bool(actions_for(user)&{'edit','review','approve','publish'})

def read(user,snapshot):
    user=actor(user)
    if not technical(user) and role(user)!='auditor':raise Forbidden()
    read_snapshot(user,snapshot)
    if not EngineeringRelease.objects.filter(snapshot=snapshot).exists():raise Conflict('落实任务必须绑定已正式发布的工程快照')
    return user

def manager(user,snapshot):
    if not technical(user):return False
    try:permitted(user,snapshot.change,'publish')
    except Forbidden:return False
    return True

def source_current(snapshot):
    for member in snapshot.members.select_related('item_iteration__revision__item','bom_iteration__revision__bom'):
        it=member.item_iteration if member.item_iteration_id else member.bom_iteration
        rev=it.revision;obj=rev.item if member.item_iteration_id else rev.bom
        if obj.current_revision_id!=rev.pk or rev.status!='RELEASED' or rev.head_id!=it.pk:return False
    ids=[row['iteration_id'] for row in snapshot.manifest['referenced_documents']]
    for it in DocumentIteration.objects.filter(pk__in=ids).select_related('revision__document__current_release__snapshot'):
        release=it.revision.document.current_release
        if it.revision.status!='RELEASED' or not release or release.snapshot.iteration_id!=it.pk:return False
    return True

def lock_source(snapshot):
    # Same model/identity order as engineering publication, including referenced objects.
    members=list(snapshot.members.select_related('item_iteration__revision','bom_iteration__revision'))
    ids=[row['iteration_id'] for row in snapshot.manifest['referenced_documents']]
    for model,keys in [(Item,[m.item_iteration.revision.item_id for m in members if m.item_iteration_id]),
            (BOM,[m.bom_iteration.revision.bom_id for m in members if m.bom_iteration_id]),
            (Document,list(DocumentIteration.objects.filter(pk__in=ids).values_list('revision__document_id',flat=True)))]:
        list(model.objects.select_for_update().filter(pk__in=keys).order_by('pk'))

def state(task):
    event=task.events.order_by('-sequence').first()
    return {'sequence':event.sequence if event else 0,'state':event.state if event else 'OPEN',
        'assignee_id':event.assignee_id if event else task.assignee_id,'due_on':event.due_on if event else task.due_on}

def access(user,task):
    user=read(user,task.snapshot);current=state(task);control=manager(user,task.snapshot)
    if not control and role(user)!='auditor' and user.pk not in {task.created_by_id,current['assignee_id']}:raise Forbidden()
    return user,current,control

def abilities(user,task,current,control,fresh):
    editable=technical(user);status=current['state'];assigned=user.pk==current['assignee_id'];independent=control and not assigned
    return {'comment':editable and status!='CANCELLED','complete':editable and assigned and status=='OPEN' and fresh,
        'accept':independent and status=='READY' and fresh,'reopen':independent and status in {'READY','ACCEPTED'},
        'cancel':control and status in {'OPEN','READY'},'assign':control and status=='OPEN'}

def candidates(user,snapshot):
    if not manager(user,snapshot):return []
    result=[]
    for target in User.objects.filter(is_active=True).order_by('username'):
        if target.pk==user.pk or not technical(target):continue
        try:read(target,snapshot)
        except Forbidden:continue
        result.append(serialize_actor(target))
    return result

def describe(user,task,detail=False,as_of=None):
    user,current,control=access(user,task);fresh=source_current(task.snapshot)
    result={'id':str(task.pk),'change_id':str(task.snapshot.change_id),'change_title':task.snapshot.manifest['title'],
        'snapshot_id':str(task.snapshot_id),'snapshot_sha256':task.snapshot_sha256,'title':task.title,'instructions':task.instructions,
        'creator':serialize_actor(task.created_by),'assignee':serialize_actor(User.objects.get(pk=current['assignee_id'])),
        'sequence':current['sequence'],'state':current['state'],'due_on':current['due_on'],'created_at':task.created_at,
        'source_current':fresh,'overdue':bool(current['due_on'] and current['due_on']<(as_of or timezone.localdate()) and current['state'] in {'OPEN','READY'}),
        'actions':abilities(user,task,current,control,fresh)}
    if detail:
        result['events']=[{'id':e.pk,'sequence':e.sequence,'action':e.action,'state':e.state,'actor':serialize_actor(e.actor),
            'assignee':serialize_actor(e.assignee),'due_on':e.due_on,'text':e.text,'created_at':e.created_at} for e in task.events.select_related('actor','assignee').order_by('sequence')]
        result['assignees']=[row for row in candidates(user,task.snapshot) if row['id']!=task.created_by_id] if result['actions']['assign'] else []
    return result

def actor_lock(user):
    with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock(%s,%s)',[741043,user.pk])

def create_payload(data):
    fields={'key','snapshot_id','snapshot_sha256','title','instructions','assignee_id','due_on'}
    if not isinstance(data,dict) or set(data)!=fields:raise ValueError('落实任务字段无效')
    if type(data['assignee_id'])!=int:raise ValueError('请选择落实负责人')
    if not isinstance(data['snapshot_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',data['snapshot_sha256']):raise ValueError('快照摘要无效')
    return UUID(str(data['key'])),{'snapshot_id':str(UUID(str(data['snapshot_id']))),'snapshot_sha256':data['snapshot_sha256'],
        'title':text(data['title'],'落实任务标题',160),'instructions':text(data['instructions'],'落实要求',2000),
        'assignee_id':data['assignee_id'],'due_on':day(deadline(data['due_on']))}

def validate_assignee(user,snapshot,assignee_id,creator_id=None):
    target=User.objects.get(pk=assignee_id)
    if target.pk in {user.pk,creator_id} or not technical(target):raise Forbidden('负责人须为另一名已有整套权限的技术人员')
    read(target,snapshot);return target

def final_check(user,task,action):
    fresh,current,control=access(actor(user),Task.objects.select_related('snapshot__change','created_by').get(pk=task.pk))
    if not technical(fresh):raise Forbidden()
    if action=='CREATE' and not control:raise Forbidden()
    if action in {'CREATE','ASSIGN'}:validate_assignee(fresh,task.snapshot,current['assignee_id'],task.created_by_id)
    if action in {'CREATE','COMPLETE','ACCEPT'} and not source_current(task.snapshot):raise Conflict('落实依据已被替代或作废，请核对新变更并处理原任务')
    if action in {'ACCEPT','REOPEN','CANCEL','ASSIGN'} and not control:raise Forbidden()
    if action=='COMPLETE' and fresh.pk!=current['assignee_id']:raise Forbidden()
    if action in {'ACCEPT','REOPEN'} and fresh.pk==current['assignee_id']:raise Forbidden()

@transaction.atomic
def create(user,change_id,data):
    user=actor(user);key,payload=create_payload(data);actor_lock(user)
    change=ChangeSet.objects.select_for_update().get(pk=change_id)
    snapshot=EngineeringSnapshot.objects.select_related('change').get(change=change)
    user=read(user,snapshot)
    if not manager(user,snapshot):raise Forbidden()
    sha=digest({'change_id':str(change.pk),**payload})
    old=Task.objects.filter(created_by=user,key=key).first()
    if old:
        if old.request_sha256!=sha:raise Conflict('同一请求标识不能用于不同的落实任务')
        return describe(user,old,True)
    lock_source(snapshot)
    if payload['snapshot_id']!=str(snapshot.pk) or payload['snapshot_sha256']!=snapshot.sha256:raise Conflict('工程快照已不匹配，请重新核对')
    if not source_current(snapshot):raise Conflict('该工程快照的内容已被替代或作废，不能新建落实任务')
    if snapshot.execution_tasks.count()>=MAX_TASKS:raise Conflict('每个发布快照累计最多 25 个落实任务，含取消记录')
    target=validate_assignee(user,snapshot,payload['assignee_id'])
    task=Task.objects.create(snapshot=snapshot,snapshot_sha256=snapshot.sha256,title=payload['title'],instructions=payload['instructions'],
        created_by=user,assignee=target,due_on=deadline(payload['due_on']),key=key,request_sha256=sha)
    final_check(user,task,'CREATE')
    from .execution_notices import publish as publish_notice
    publish_notice(task);final_check(user,task,'CREATE')
    audit(user,'change.execution.create',change.pk,task=str(task.pk),snapshot=str(snapshot.pk),assignee=target.pk)
    return describe(user,task,True)

def event_payload(data):
    if not isinstance(data,dict):raise ValueError('落实操作字段无效')
    fields={'key','sequence','action','text'}|({'assignee_id','due_on'} if data.get('action')=='ASSIGN' else set())
    if set(data)!=fields or data.get('action') not in {'COMMENT','COMPLETE','ACCEPT','REOPEN','CANCEL','ASSIGN'}:raise ValueError('落实操作无效')
    if type(data['sequence'])!=int:raise ValueError('请提供当前任务序号')
    result={'sequence':data['sequence'],'action':data['action'],'text':text(data['text'],'落实说明',2000)}
    if data['action']=='ASSIGN':
        if type(data['assignee_id'])!=int:raise ValueError('负责人无效')
        result.update(assignee_id=data['assignee_id'],due_on=day(deadline(data['due_on'])))
    return UUID(str(data['key'])),result

@transaction.atomic
def act(user,task_id,data):
    user=actor(user);key,payload=event_payload(data);actor_lock(user)
    identity=Task.objects.values('snapshot__change_id').get(pk=task_id)
    ChangeSet.objects.select_for_update().get(pk=identity['snapshot__change_id'])
    task=Task.objects.select_for_update(of=('self',)).select_related('snapshot__change','created_by').get(pk=task_id)
    user,current,control=access(user,task);sha=digest({'task_id':str(task.pk),**payload})
    old=Event.objects.filter(actor=user,key=key).first()
    if old:
        if old.task_id!=task.pk or old.request_sha256!=sha:raise Conflict('同一请求标识不能用于不同的落实记录')
        return describe(user,task,True)
    if payload['sequence']!=current['sequence']:raise Conflict('任务已有新记录，请刷新后操作')
    if current['sequence']>=MAX_EVENTS:raise Conflict('单个落实任务最多 200 次追加记录')
    action=payload['action']
    if action in {'COMPLETE','ACCEPT'}:lock_source(task.snapshot)
    fresh=source_current(task.snapshot)
    if action in {'COMPLETE','ACCEPT'} and not fresh:raise Conflict('落实依据已被替代或作废，不能继续提交完成或确认')
    if not abilities(user,task,current,control,fresh)[action.lower()]:raise Forbidden()
    if action=='ASSIGN':
        validate_assignee(user,task.snapshot,payload['assignee_id'],task.created_by_id)
        current.update(assignee_id=payload['assignee_id'],due_on=deadline(payload['due_on']))
    result={'COMPLETE':'READY','ACCEPT':'ACCEPTED','REOPEN':'OPEN','CANCEL':'CANCELLED'}.get(action,current['state'])
    event=Event.objects.create(task=task,sequence=current['sequence']+1,action=action,state=result,actor=user,assignee_id=current['assignee_id'],
        due_on=current['due_on'],text=payload['text'],key=key,request_sha256=sha)
    final_check(user,task,action)
    from .execution_notices import publish as publish_notice
    publish_notice(task,event);final_check(user,task,action)
    audit(user,'change.execution.'+action.lower(),task.snapshot.change_id,task=str(task.pk),sequence=current['sequence']+1)
    return describe(user,task,True)

def context(user,change_id):
    user=actor(user);snapshot=EngineeringSnapshot.objects.select_related('change').get(change_id=change_id);read(user,snapshot)
    rows=[]
    for task in snapshot.execution_tasks.select_related('snapshot__change','created_by').order_by('created_at','pk'):
        try:rows.append(describe(user,task))
        except Forbidden:continue
    control=manager(user,snapshot);fresh=source_current(snapshot)
    return {'change_id':str(change_id),'snapshot_id':str(snapshot.pk),'snapshot_sha256':snapshot.sha256,'items':rows,
        'source_current':fresh,'can_create':control and fresh and snapshot.execution_tasks.count()<MAX_TASKS,
        'assignees':candidates(user,snapshot) if control and fresh else [],'limit':MAX_TASKS}

def listing(user,query,*,all_rows=False,as_of=None,max_items=1000):
    from django.db.models import Case,When,F,Value,OuterRef,Subquery,IntegerField,CharField,DateField
    from django.db.models.functions import Coalesce
    user=actor(user)
    if not technical(user) and role(user)!='auditor':raise Forbidden()
    if set(query)-{'box','state','overdue','page'}:raise ValueError('落实筛选条件无效')
    if hasattr(query,'getlist') and any(len(query.getlist(k))!=1 for k in query):raise ValueError('落实筛选条件重复')
    box=query.get('box','assigned');status=query.get('state','active');overdue=query.get('overdue','')
    if box not in {'assigned','created','all'} or status not in STATES|{'active',''} or overdue not in {'','1'}:raise ValueError('落实筛选条件无效')
    if not re.fullmatch('[1-9][0-9]{0,5}',str(query.get('page','1'))):raise ValueError('页码无效')
    page=int(query.get('page','1'));rows=[];as_of=as_of or timezone.localdate()
    latest=Event.objects.filter(task_id=OuterRef('pk')).order_by('-sequence')
    candidates=Task.objects.alias(
        _execution_sequence=Coalesce(Subquery(latest.values('sequence')[:1]),Value(0),output_field=IntegerField()),
        _execution_assignee=Coalesce(Subquery(latest.values('assignee_id')[:1]),F('assignee_id'),output_field=IntegerField()),
        _execution_state=Coalesce(Subquery(latest.values('state')[:1]),Value('OPEN'),output_field=CharField()),
    ).alias(_execution_due=Case(
        When(_execution_sequence=0,then=F('due_on')),
        default=Subquery(latest.values('due_on')[:1]),output_field=DateField()))
    # A null deadline on an event means explicitly cleared, not the original date.
    if box=='assigned':candidates=candidates.filter(_execution_assignee=user.pk)
    elif box=='created':candidates=candidates.filter(created_by=user)
    if status=='active':candidates=candidates.filter(_execution_state__in=['OPEN','READY'])
    elif status in STATES:candidates=candidates.filter(_execution_state=status)
    if overdue:candidates=candidates.filter(_execution_due__lt=as_of,_execution_state__in=['OPEN','READY'])
    for task in candidates.select_related('snapshot__change','created_by').order_by('-created_at','pk'):
        try:row=describe(user,task,as_of=as_of)
        except Forbidden:continue
        # Recheck live state after authorization; a task may change since selection.
        if box=='assigned' and row['assignee']['id']!=user.pk or box=='created' and task.created_by_id!=user.pk:continue
        if status=='active' and row['state'] not in {'OPEN','READY'} or status in STATES and row['state']!=status:continue
        if overdue and not row['overdue']:continue
        rows.append(row)
        if all_rows and len(rows)>max_items:raise ValueError('一次最多导出 1000 个落实任务，请缩小范围')
    return {'items':rows if all_rows else rows[(page-1)*25:page*25],'total':len(rows),'page':page,'page_size':25}
