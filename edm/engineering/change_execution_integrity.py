from .models import ChangeExecutionTask
from .change_execution import digest,day,MAX_TASKS,MAX_EVENTS

def inspect():
    result={'tasks':0,'events':0,'errors':[]}
    def demand(value,message):
        if not value:raise ValueError(message)
    for task in ChangeExecutionTask.objects.select_related('snapshot__change'):
        result['tasks']+=1
        try:
            original={'snapshot_id':str(task.snapshot_id),'snapshot_sha256':task.snapshot_sha256,'title':task.title,
                'instructions':task.instructions,'assignee_id':task.assignee_id,'due_on':day(task.due_on)}
            demand(task.snapshot_sha256==task.snapshot.sha256,'execution snapshot mismatch')
            demand(task.snapshot.engineeringrelease.created_at<=task.created_at,'task predates release')
            demand(task.created_by_id!=task.assignee_id and task.title.strip() and task.instructions.strip(),'invalid execution origin')
            demand(task.request_sha256==digest({'change_id':str(task.snapshot.change_id),**original}),'execution origin hash mismatch')
            demand(task.snapshot.execution_tasks.count()<=MAX_TASKS,'too many execution tasks')
            seq=0;status='OPEN';assigned=task.assignee_id;due=task.due_on;at=task.created_at
            for event in task.events.order_by('sequence'):
                result['events']+=1
                demand(event.sequence==seq+1 and event.sequence<=MAX_EVENTS and event.created_at>=at and event.text.strip(),'invalid execution event sequence')
                payload={'sequence':seq,'action':event.action,'text':event.text}
                if event.action=='ASSIGN':
                    demand(status=='OPEN' and event.assignee_id not in {event.actor_id,task.created_by_id},'invalid assignment')
                    payload.update(assignee_id=event.assignee_id,due_on=day(event.due_on));assigned=event.assignee_id;due=event.due_on
                else:demand((event.assignee_id,event.due_on)==(assigned,due),'unrecorded assignment change')
                if event.action=='COMPLETE':demand(status=='OPEN' and event.actor_id==assigned,'invalid completion')
                if event.action in {'ACCEPT','REOPEN'}:demand(event.actor_id!=assigned and status in ({'READY'} if event.action=='ACCEPT' else {'READY','ACCEPTED'}),'invalid confirmation')
                if event.action=='CANCEL':demand(status in {'OPEN','READY'},'invalid cancellation')
                demand(status!='CANCELLED','cancelled task changed')
                expected={'COMPLETE':'READY','ACCEPT':'ACCEPTED','REOPEN':'OPEN','CANCEL':'CANCELLED'}.get(event.action,status)
                demand(event.state==expected and event.request_sha256==digest({'task_id':str(task.pk),**payload}),'execution event state/hash mismatch')
                seq=event.sequence;status=event.state;at=event.created_at
        except (ValueError,AttributeError) as error:result['errors'].append({'execution_task':str(task.pk),'error':str(error)})
    return result
