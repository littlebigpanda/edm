"""Daily inbox for the effective assignee of an independent drawing approval."""
from django.conf import settings
from django.db import transaction
from django.db.models import BigIntegerField, Exists, F, Func, Max, OuterRef, Subquery, UUIDField, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from . import flow_tracking as flows
from .approval_deadlines import BEIJING
from .document_bundles import actor
from .gate import gate
from .models import Approval, Decision, Document, DrawingApprovalDeadline as Deadline, DrawingApprovalDueNotice as Notice, FlowHandover
from .query_tools import number
from .services import Conflict, Forbidden, audit


def active_deadlines(stamp):
    latest = Deadline.objects.filter(approval_id=OuterRef('approval_id'), stage=OuterRef('stage')).order_by('-pk')
    handover = FlowHandover.objects.filter(approval_id=OuterRef('approval_id')).order_by('-sequence')
    return Deadline.objects.filter(
        ~Exists(handover.filter(created_at__gt=stamp)),
        ~Exists(Decision.objects.filter(approval_id=OuterRef('approval_id'), created_at__gt=stamp)),
        pk=Subquery(latest.values('pk')[:1]), stage=F('approval__status'), approval__change_binding__isnull=True,
        due_on__lte=stamp.astimezone(BEIJING).date(), created_at__lte=stamp
    ).exclude(approval__snapshot__manifest__has_key='engineering').annotate(
        generation=Coalesce(Subquery(handover.values('sequence')[:1]), 0),
        handler=Func(F('approval_id'), Value(None, output_field=UUIDField()), F('stage'),
                     function='rt_flow_actor', output_field=BigIntegerField()))


def target(deadline_id, stamp):
    row = active_deadlines(stamp).select_related('approval__snapshot__iteration__revision__document').filter(pk=deadline_id).first()
    if not row:
        return None
    from django.contrib.auth.models import User
    user = actor(User.objects.get(pk=row.handler))
    if not flows.eligible(user, 'document', row.approval, flows.ACTION[row.stage]):
        raise Forbidden()
    return row, user


@transaction.atomic
def send_one(deadline_id, approval_id, stamp):
    flows.load('document', approval_id, lock=True)
    current = target(deadline_id, stamp)
    if not current:
        return 0
    row, user = current
    notice, created = Notice.objects.get_or_create(deadline=row, assignment_version=row.generation,
        reminder_on=stamp.astimezone(BEIJING).date(), defaults={'recipient':user, 'created_at':stamp})
    if created:
        final = target(deadline_id, stamp)
        if not final or final[0].generation != notice.assignment_version or final[1].pk != user.pk:
            raise Conflict('处理人或期限已变化')
        actor(user)
    return int(created)


def run_due(*, limit=100, after=None, as_of=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('每批限 1—100 个审批节点')
    cursor = number(after, '游标', minimum=0, maximum=9223372036854775807) if after is not None else 0
    stamp = as_of or timezone.now()
    if timezone.is_naive(stamp):
        raise ValueError('扫描时点须包含时区')
    day = stamp.astimezone(BEIJING).date()
    result = {'enabled':settings.APPROVAL_REMINDERS_ENABLED,'date':day.isoformat(),'scanned':0,
              'created':0,'errors':[],'maintenance':False,'next_cursor':None}
    if not result['enabled']:
        return result
    with gate():
        if (settings.RUNTIME/'maintenance.lock').exists():
            result['maintenance'] = True
            return result
        sent = Notice.objects.filter(deadline_id=OuterRef('pk'), assignment_version=OuterRef('generation'), reminder_on=day)
        pending = active_deadlines(stamp).filter(~Exists(sent), pk__gt=cursor).order_by('pk')
        entries = list(pending.values_list('pk','approval_id')[:limit])
        for deadline_id, approval_id in entries:
            result['scanned'] += 1
            try:
                result['created'] += send_one(deadline_id, approval_id, stamp)
            except (Conflict, Forbidden):
                continue
            except Exception as error:
                result['errors'].append({'deadline_id':deadline_id,'error':type(error).__name__})
        if len(entries) == limit:
            result['next_cursor'] = entries[-1][0]
    return result


def visible(user, upper, unread_only=False, ids=None):
    current = active_deadlines(timezone.now()).filter(pk=OuterRef('deadline_id'), handler=user.pk,
                                                       generation=OuterRef('assignment_version'))
    notices = Notice.objects.filter(Exists(current), recipient=user, pk__lte=upper)
    if unread_only:
        notices = notices.filter(read_at=None)
    if ids is not None:
        notices = notices.filter(pk__in=ids)
    items = []
    checked = {}
    for notice in notices.select_related('deadline__approval__snapshot__iteration__revision__document').order_by('-pk'):
        event = notice.deadline
        approval = event.approval
        if event.pk not in checked:
            checked[event.pk] = flows.eligible(user, 'document', approval, flows.ACTION[event.stage])
        if not checked[event.pk]:
            continue
        iteration = approval.snapshot.iteration
        doc = iteration.revision.document
        items.append({'id': notice.pk, 'approval_id': approval.pk, 'document_id': str(doc.pk),
                      'iteration_id': str(iteration.pk), 'code': doc.code, 'title': iteration.metadata.get('title') or doc.code,
                      'revision': iteration.revision.label, 'iteration': iteration.number, 'snapshot_hash':approval.snapshot.sha256,
                      'stage':event.stage, 'due_on':event.due_on,'reminder_on':notice.reminder_on,
                      'overdue':notice.reminder_on > event.due_on, 'read_at':notice.read_at})
    return items


def snapshot(user, upper=None, unread_only=True):
    user = actor(user)
    initial = upper is None
    if initial:
        upper = Notice.objects.filter(recipient=user).aggregate(value=Max('pk'))['value'] or 0
    rows = visible(user, upper, unread_only)
    if initial:
        upper = rows[0]['id'] if rows else 0
    if visible(actor(user), upper, unread_only) != rows:
        raise Conflict('审批期限或处理资格已变化，请刷新')
    actor(user)
    return rows, upper


def feed(user, query):
    if set(query)-{'box','page','upper'} or (hasattr(query,'getlist') and any(len(query.getlist(k)) != 1 for k in query)):
        raise ValueError('审批提醒筛选条件无效')
    box = query.get('box','unread')
    if box not in {'unread','all'}:
        raise ValueError('请选择未阅或全部')
    page = number(query.get('page',1),'页码',maximum=10000)
    upper = number(query['upper'],'上界',minimum=0,maximum=9223372036854775807) if 'upper' in query else None
    rows, upper = snapshot(user, upper, box=='unread')
    return {'items':rows[(page-1)*25:page*25], 'upper':upper,'total':len(rows),'page':page,'page_size':25,'box':box}


@transaction.atomic
def read(user, ids, *, open_target=False):
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(i) is not int or not 0<i<=9223372036854775807 for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('请选择 1—100 条不同的审批提醒')
    user = actor(user)
    selected = Notice.objects.filter(recipient=user, pk__in=ids)
    list(Document.objects.select_for_update().filter(pk__in=selected.values('deadline__approval__snapshot__iteration__revision__document_id')).order_by('pk'))
    list(Approval.objects.select_for_update().filter(pk__in=selected.values('deadline__approval_id')).order_by('pk'))
    def check():
        rows = visible(actor(user), max(ids), ids=ids)
        if len(rows) != len(ids):
            raise Forbidden()
        return rows
    check()
    updated = selected.filter(read_at=None).update(read_at=timezone.now())
    rows = check()
    actor(user)
    if updated:
        audit(user,'approval.due.read','drawing-approval',ids=sorted(ids),updated=updated)
    return {'updated':updated, 'target':rows[0]} if open_target else {'updated':updated}

