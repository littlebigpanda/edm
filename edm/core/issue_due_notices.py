"""Daily issue deadlines, tied to an immutable phase and current permissions."""
from uuid import UUID
from zoneinfo import ZoneInfo
from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Case, CharField, DateField, Exists, F, IntegerField, Max, OuterRef, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from . import drawing_issues as issues
from .document_bundles import actor
from .gate import gate
from .models import DrawingIssue as Issue, DrawingIssueEvent as Event, DrawingIssueDueNotice as Notice
from .query_tools import number
from .services import Conflict, Forbidden, audit

BEIJING = ZoneInfo('Asia/Shanghai')


def current_phase(issue):
    """Every explicit state/assignment action starts a new phase, even a round trip."""
    return issue.events.exclude(action='COMMENT').aggregate(value=Max('sequence'))['value'] or 0


def target(issue, today=None):
    state = issues.current_state(issue)
    if state['state'] not in {'OPEN', 'IN_PROGRESS', 'RESOLVED'} or not state['due_date']:
        return None
    if today is not None and state['due_date'] > today:
        return None
    recipient_id = issue.creator_id if state['state'] == 'RESOLVED' else state['assignee_id']
    recipient = actor(User.objects.get(pk=recipient_id))
    doc, state = issues.access(recipient, issue, state)
    capabilities = issues.capabilities(recipient, issue, state, doc)
    if not capabilities['close' if state['state'] == 'RESOLVED' else 'resolve']:
        return None
    return state, recipient, current_phase(issue)


def allowed(user, notice, current=None):
    # Read fresh objects as well as a fresh user; select_related caches must not
    # turn a revoked scope, role or changed phase into a delivery authorization.
    if current is None:
        issue = Issue.objects.select_related('release__revision__document').get(pk=notice.issue_id)
        candidate = target(issue)
    else:
        issue, candidate = current
    if not candidate:
        raise Forbidden()
    state, recipient, phase = candidate
    if (user.pk != notice.recipient_id or recipient.pk != user.pk or phase != notice.phase_sequence or
            (state['state'], state['assignee_id'], state['due_date']) !=
            (notice.state, notice.assignee_id, notice.due_date)):
        raise Forbidden()
    # target() already checked this same recipient's fresh identity, issue
    # access and action. Callers validate the requesting session separately.
    return issue


def visible(user, *, upper, unread_only):
    phases = Event.objects.filter(issue_id=OuterRef('issue_id')).exclude(action='COMMENT').order_by('-sequence')
    rows = Notice.objects.filter(recipient=user, pk__lte=upper).annotate(
        current_phase=Coalesce(Subquery(phases.values('sequence')[:1]), Value(0), output_field=IntegerField())
    ).filter(phase_sequence=F('current_phase')).select_related('assignee').order_by('-pk')
    if unread_only:
        rows = rows.filter(read_at=None)
    result = []
    current = {}
    for notice in rows:
        if notice.issue_id not in current:
            issue = Issue.objects.select_related('release__revision__document').get(pk=notice.issue_id)
            try:
                candidate = target(issue)
            except Forbidden:
                candidate = None
            current[notice.issue_id] = (issue, candidate)
        try:
            issue = allowed(user, notice, current[notice.issue_id])
        except Forbidden:
            continue
        confirm = notice.state == 'RESOLVED'
        result.append({
            'id': notice.pk, 'issue_id': str(issue.pk), 'sequence': notice.sequence,
            'title': issue.title, 'document_code': issue.release.revision.document.code,
            'revision': issue.release.revision.label, 'state': notice.state,
            'due_date': notice.due_date, 'reminder_on': notice.reminder_on,
            'created_at': notice.created_at, 'read_at': notice.read_at,
            'kind': 'DUE', 'action': 'DUE', 'target_action': 'CONFIRM' if confirm else 'HANDLE',
            'text': '问题处理期限为 ' + notice.due_date.isoformat() + ('，请核对处理结果；需要修正时可重新打开。' if confirm else '，请核对当前问题并记录处理进展。'),
            'assignee': issues.person(notice.assignee),
        })
    return result


def snapshot(user, *, upper=None, unread_only=False):
    user = actor(user)
    initial_page = upper is None
    if upper is None:
        upper = Notice.objects.filter(recipient=user).aggregate(value=Max('pk'))['value'] or 0
    rows = visible(user, upper=upper, unread_only=unread_only)
    if initial_page:
        # Do not reveal an upper identifier from a now-invisible issue.
        upper = max((row['id'] for row in rows), default=0)
    # Fixed upper excludes new notices, but revocation, read receipts, displayed
    # names and phase changes invalidate the complete response before delivery.
    final = visible(actor(user), upper=upper, unread_only=unread_only)
    actor(user)
    if rows != final:
        raise Conflict('问题到期提醒已变化，请重新查询')
    return rows, upper


def unread(user):
    rows, _ = snapshot(user, unread_only=True)
    return {'unread': len(rows)}


def feed(user, query):
    if set(query) - {'box', 'page', 'upper'}:
        raise ValueError('问题到期提醒筛选无效')
    if hasattr(query, 'getlist') and any(len(query.getlist(key)) != 1 for key in query):
        raise ValueError('筛选条件不能重复')
    box = query.get('box', 'unread')
    if box not in {'unread', 'all'}:
        raise ValueError('问题到期提醒范围无效')
    page = number(query.get('page', '1'), '页码', maximum=10000)
    upper = number(query['upper'], '提醒上界', minimum=0, maximum=9223372036854775807) if 'upper' in query else None
    rows, upper = snapshot(user, upper=upper, unread_only=box == 'unread')
    return {'items': rows[(page - 1) * 25:page * 25], 'total': len(rows), 'page': page,
            'page_size': 25, 'upper': upper, 'box': box}


@transaction.atomic
def mark_read(user, ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 100 or
            any(type(value) != int or not 1 <= value <= 9223372036854775807 for value in ids) or
            len(set(ids)) != len(ids)):
        raise ValueError('请选择 1—100 条不同的问题到期提醒')
    user = actor(user)
    selected = Notice.objects.filter(pk__in=ids, recipient=user)
    if selected.count() != len(ids):
        raise Forbidden()
    # Match the issue-event lock order. Two receivers cannot mark a batch partly
    # after one of its issues was reassigned or closed.
    list(Issue.objects.select_for_update().filter(pk__in=selected.values('issue_id')).order_by('pk'))
    rows = list(selected.select_for_update().order_by('pk'))
    for notice in rows:
        allowed(user, notice)
    updated = Notice.objects.filter(pk__in=ids, recipient=user, read_at=None).update(read_at=timezone.now())
    fresh = actor(user)
    for notice in rows:
        allowed(fresh, notice)
    actor(user)
    if updated:
        audit(fresh, 'drawing.issue.due.read', 'issue-due-notices', ids=sorted(ids), updated=updated)
    return {'updated': updated}


@transaction.atomic
def due_one(issue_id, stamp):
    issue = Issue.objects.select_for_update(skip_locked=True, of=('self',)).select_related('release__revision__document').filter(pk=issue_id).first()
    if not issue:
        return 0
    today = stamp.astimezone(BEIJING).date()
    if Notice.objects.filter(issue=issue, reminder_on=today).exists():
        return 0
    candidate = target(issue, today)
    if not candidate:
        return 0
    state, recipient, phase = candidate
    event = issue.events.order_by('-sequence').first()
    if (event.created_at if event else issue.created_at) > stamp:
        return 0
    Notice.objects.create(issue=issue, event=event, sequence=state['sequence'], phase_sequence=phase,
                          recipient=recipient, assignee_id=state['assignee_id'], state=state['state'],
                          due_date=state['due_date'], reminder_on=today, created_at=stamp)
    final_issue = Issue.objects.select_related('release__revision__document').get(pk=issue.pk)
    final = target(final_issue, today)
    actor(recipient)
    if not final or final[0] != state or final[1].pk != recipient.pk or final[2] != phase:
        raise Conflict('问题提醒目标在核对期间已变化')
    return 1


def run_due(*, limit=100, after=None, as_of=None):
    if type(limit) != int or not 1 <= limit <= 100:
        raise ValueError('每批扫描范围须为 1—100')
    if after:
        after = UUID(str(after))
    stamp = as_of or timezone.now()
    if timezone.is_naive(stamp):
        raise ValueError('扫描时点须包含时区')
    today = stamp.astimezone(BEIJING).date()
    result = {'enabled': settings.ISSUE_REMINDERS_ENABLED, 'date': today.isoformat(), 'scanned': 0,
              'created': 0, 'next_cursor': None, 'errors': [], 'maintenance': False}
    if not settings.ISSUE_REMINDERS_ENABLED:
        return result
    with gate():
        if (settings.RUNTIME / 'maintenance.lock').exists():
            result['maintenance'] = True
            return result
        latest = Event.objects.filter(issue_id=OuterRef('pk')).order_by('-sequence')
        qs = Issue.objects.annotate(
            current_state=Coalesce(Subquery(latest.values('state')[:1]), Value('OPEN'), output_field=CharField()),
            effective_due=Case(When(Exists(latest), then=Subquery(latest.values('due_date')[:1])), default=F('due_date'), output_field=DateField()),
            already=Exists(Notice.objects.filter(issue_id=OuterRef('pk'), reminder_on=today)),
        ).filter(current_state__in=['OPEN', 'IN_PROGRESS', 'RESOLVED'], effective_due__lte=today, already=False)
        if after:
            qs = qs.filter(pk__gt=after)
        ids = list(qs.order_by('pk').values_list('pk', flat=True)[:limit])
        for pk in ids:
            result['scanned'] += 1
            try:
                result['created'] += due_one(pk, stamp)
            except (Forbidden, Conflict):
                pass
            except Exception as error:
                result['errors'].append({'issue_id': str(pk), 'error': type(error).__name__})
        if len(ids) == limit:
            result['next_cursor'] = str(ids[-1])
    return result
