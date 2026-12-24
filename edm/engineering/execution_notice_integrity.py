from django.utils import timezone
from .models import ExecutionNotice

def inspect():
    result={'notices':0,'errors':[]}
    def demand(value,message):
        if not value:raise ValueError(message)
    for notice in ExecutionNotice.objects.select_related('task','event'):
        result['notices']+=1
        try:
            task=notice.task;event=notice.event
            if event:demand(event.task_id==task.pk and event.sequence==notice.sequence,'notice event mismatch')
            else:demand(notice.sequence==0,'notice origin sequence mismatch')
            state=event.state if event else 'OPEN';due=event.due_on if event else task.due_on
            assigned=event.assignee_id if event else task.assignee_id;author=event.actor_id if event else task.created_by_id
            demand(notice.state==state and notice.due_on==due,'notice state mismatch')
            demand(notice.created_at>=(event.created_at if event else task.created_at),'notice predates source')
            demand(notice.read_at is None or notice.read_at>=notice.created_at,'notice receipt predates notice')
            if notice.kind=='UPDATE':
                demand(notice.recipient_id in {task.created_by_id,assigned}-{author} and notice.reminder_on is None,'invalid update recipient')
            else:
                demand(notice.kind=='DUE' and state in {'OPEN','READY'} and due is not None and notice.reminder_on is not None,'invalid due notice')
                demand(due<=notice.reminder_on==timezone.localtime(notice.created_at).date(),'invalid reminder day')
                demand(notice.recipient_id==(assigned if state=='OPEN' else task.created_by_id),'invalid reminder recipient')
                demand(not task.events.filter(sequence__gt=notice.sequence,created_at__lt=notice.created_at).exists(),'reminder used superseded event')
        except (ValueError,AttributeError,TypeError) as error:result['errors'].append({'execution_notice':notice.pk,'error':str(error)})
    return result
