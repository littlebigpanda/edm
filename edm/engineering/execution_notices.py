"""Transactional task updates and bounded daily due notices, never a new access grant."""
from uuid import UUID
from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import OuterRef,Subquery,Exists,Value,CharField,DateField
from django.db.models.functions import Coalesce
from django.utils import timezone
from edm.core.document_bundles import actor
from edm.core.services import Forbidden,Conflict,audit
from edm.core.query_tools import number
from edm.core.gate import gate
from .models import ChangeSet,ChangeExecutionTask as Task,ChangeExecutionEvent as Event,ExecutionNotice as Notice
from . import change_execution as tasks

def publish(task,event=None):
    origin=event.actor_id if event else task.created_by_id
    assigned=event.assignee_id if event else task.assignee_id
    for recipient in User.objects.filter(pk__in={task.created_by_id,assigned}-{origin},is_active=True):
        try:tasks.access(recipient,task)
        except Forbidden:continue
        Notice.objects.get_or_create(task=task,kind='UPDATE',sequence=event.sequence if event else 0,recipient=recipient,
            defaults={'event':event,'state':event.state if event else 'OPEN','due_on':event.due_on if event else task.due_on})

def allowed(user,notice,current=None):
    user,current,control=current or tasks.access(user,notice.task)
    if notice.kind=='DUE':
        target=current['assignee_id'] if current['state']=='OPEN' else notice.task.created_by_id
        if current['state']!=notice.state or current['due_on']!=notice.due_on or target!=user.pk or not tasks.source_current(notice.task.snapshot):raise Forbidden()
        if notice.task.events.filter(sequence__gt=notice.sequence).exclude(action='COMMENT').exists():raise Forbidden()
        if current['state']=='READY' and not control:raise Forbidden()
        if not tasks.technical(user):raise Forbidden()
    return current

def visible(user,*,unread_only=False,upper=None):
    user=actor(user);result=[];cache={}
    qs=Notice.objects.filter(recipient=user).select_related('task__snapshot__change','task__created_by','event__actor').order_by('-pk')
    if unread_only:qs=qs.filter(read_at=None)
    if upper is not None:qs=qs.filter(pk__lte=upper)
    for notice in qs:
        if notice.task_id not in cache:
            try:cache[notice.task_id]=tasks.access(user,notice.task)
            except Forbidden:cache[notice.task_id]=None
        if cache[notice.task_id] is None:continue
        try:current=allowed(user,notice,cache[notice.task_id])
        except Forbidden:continue
        result.append((notice,current))
    return result

def unread(user):return {'unread':len(visible(user,unread_only=True))}

def feed(user,query):
    if set(query)-{'box','page','upper'}:raise ValueError('落实动态筛选无效')
    if hasattr(query,'getlist') and any(len(query.getlist(k))!=1 for k in query):raise ValueError('筛选条件不能重复')
    box=query.get('box','unread')
    if box not in {'unread','all'}:raise ValueError('落实动态范围无效')
    page=number(query.get('page','1'),'页码',maximum=10000)
    upper=number(query['upper'],'动态上界',minimum=0,maximum=9223372036854775807) if 'upper' in query else None
    items=visible(user,unread_only=box=='unread',upper=upper)
    if upper is None:upper=max((n.pk for n,_ in items),default=0)
    items=[(n,s) for n,s in items if n.pk<=upper and (box=='all' or n.read_at is None)];rows=[]
    for notice,current in items[(page-1)*25:page*25]:
        task=notice.task;event=notice.event
        rows.append({'id':notice.pk,'task_id':str(task.pk),'change_id':str(task.snapshot.change_id),'sequence':notice.sequence,'kind':notice.kind,
            'action':'DUE' if notice.kind=='DUE' else event.action if event else 'CREATED','title':task.title,'change_title':task.snapshot.manifest['title'],
            'text':('任务办理期限为 '+notice.due_on.isoformat()+'，请核对当前待办。') if notice.kind=='DUE' else event.text if event else task.instructions,
            'state':notice.state,'due_on':notice.due_on,'actor':None if notice.kind=='DUE' else tasks.serialize_actor(event.actor if event else task.created_by),
            'created_at':notice.created_at,'read_at':notice.read_at,'current_state':current['state'],'source_current':tasks.source_current(task.snapshot)})
    return {'items':rows,'total':len(items),'page':page,'page_size':25,'upper':upper,'box':box}

@transaction.atomic
def mark_read(user,ids):
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(n)!=int or not 1<=n<=9223372036854775807 for n in ids) or len(ids)!=len(set(ids)):raise ValueError('请选择 1—100 条不同的落实动态')
    user=actor(user)
    qs=Notice.objects.filter(pk__in=ids,recipient=user)
    if qs.count()!=len(ids):raise Forbidden()
    changes=qs.values_list('task__snapshot__change_id',flat=True)
    list(ChangeSet.objects.select_for_update().filter(pk__in=changes).order_by('pk'))
    rows=list(qs.select_for_update(of=('self',)).select_related('task__snapshot__change','task__created_by').order_by('pk'))
    for row in rows:allowed(user,row)
    updated=Notice.objects.filter(pk__in=ids,recipient=user,read_at=None).update(read_at=timezone.now())
    for row in rows:allowed(actor(user),row)
    if updated:audit(user,'change.execution.notices.read','execution-notices',ids=sorted(ids),updated=updated)
    return {'updated':updated}

def due_target(task,today):
    current=tasks.state(task)
    if current['state'] not in {'OPEN','READY'} or not current['due_on'] or current['due_on']>today or not tasks.source_current(task.snapshot):return None
    who=current['assignee_id'] if current['state']=='OPEN' else task.created_by_id
    target=User.objects.get(pk=who)
    try:
        target,state,control=tasks.access(target,task)
        if not tasks.technical(target) or current['state']=='READY' and not control:return None
    except Forbidden:return None
    return current,target

@transaction.atomic
def due_one(task_id,stamp):
    identity=Task.objects.values('snapshot__change_id').get(pk=task_id)
    if not ChangeSet.objects.select_for_update(skip_locked=True).filter(pk=identity['snapshot__change_id']).first():return 0
    task=Task.objects.select_for_update(of=('self',)).select_related('snapshot__change','created_by').get(pk=task_id)
    today=timezone.localtime(stamp).date()
    if Notice.objects.filter(task=task,kind='DUE',reminder_on=today).exists():return 0
    tasks.lock_source(task.snapshot);candidate=due_target(task,today)
    if not candidate:return 0
    current,target=candidate;event=task.events.order_by('-sequence').first()
    if (event.created_at if event else task.created_at)>stamp:return 0
    Notice.objects.create(task=task,event=event,sequence=current['sequence'],kind='DUE',recipient=target,state=current['state'],
        due_on=current['due_on'],reminder_on=today,created_at=stamp)
    final=due_target(task,today)
    if not final or final[0]!=current or final[1].pk!=target.pk:raise Conflict('提醒目标在核对期间已变化')
    return 1

def run_due(*,limit=100,after=None,as_of=None):
    if type(limit)!=int or not 1<=limit<=100:raise ValueError('每批扫描范围须为 1—100')
    if after:after=UUID(str(after))
    stamp=as_of or timezone.now();today=timezone.localtime(stamp).date()
    result={'enabled':settings.EXECUTION_REMINDERS_ENABLED,'date':today.isoformat(),'scanned':0,'created':0,'next_cursor':None,'errors':[],'maintenance':False}
    if not settings.EXECUTION_REMINDERS_ENABLED:return result
    with gate():
        if (settings.RUNTIME/'maintenance.lock').exists():result['maintenance']=True;return result
        latest=Event.objects.filter(task_id=OuterRef('pk')).order_by('-sequence')
        # A changed deadline or assignment receives an immediate UPDATE; daily DUE remains at most once per task/date.
        qs=Task.objects.annotate(current_state=Coalesce(Subquery(latest.values('state')[:1]),Value('OPEN'),output_field=CharField()),
            current_due=Subquery(latest.values('due_on')[:1]),has_event=Exists(latest),
            already=Exists(Notice.objects.filter(task_id=OuterRef('pk'),kind='DUE',reminder_on=today)))
        from django.db.models import Case,When,F
        qs=qs.annotate(effective_due=Case(When(has_event=True,then=F('current_due')),default=F('due_on'),output_field=DateField()))
        qs=qs.filter(current_state__in=['OPEN','READY'],effective_due__lte=today,already=False)
        if after:qs=qs.filter(pk__gt=after)
        ids=list(qs.order_by('pk').values_list('pk',flat=True)[:limit])
        for pk in ids:
            result['scanned']+=1
            try:result['created']+=due_one(pk,stamp)
            except (Forbidden,Conflict):pass
            except Exception as error:result['errors'].append({'task_id':str(pk),'error':type(error).__name__})
        if len(ids)==limit:result['next_cursor']=str(ids[-1])
    return result
