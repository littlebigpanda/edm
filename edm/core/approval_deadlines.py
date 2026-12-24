"""Single-drawing handling dates. Every change is a new record on the submitted approval."""
from datetime import date
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from . import flow_tracking as flows
from .document_bundles import actor
from .flow_handover import current_version
from .models import Approval, AuditEvent, DrawingApprovalDeadline as Deadline
from .services import Conflict, Forbidden, audit

BEIJING = ZoneInfo('Asia/Shanghai')
STAGES = ('REVIEW', 'APPROVAL')
HISTORY_PAGE_SIZE = 30


def parse_day(value):
    if value is None or value == '':
        return None
    if not isinstance(value, str):
        raise ValueError('办理期限须为日期')
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ValueError('办理期限须为 YYYY-MM-DD') from None
    if day.isoformat() != value or day < timezone.localdate(timezone=BEIJING):
        raise ValueError('新的办理期限须为今天或以后的 YYYY-MM-DD 日期')
    return day


def may_manage(user, approval, context=None):
    return flows.initiator('document', approval) == user.pk and flows.eligible(user, 'document', approval, 'submit', context)


def adjustment_reason(value, operation='调整'):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
        raise ValueError(f'请填写 1—500 字的期限{operation}原因')
    return value.strip()


def summary(user, approval):
    if 'engineering' in approval.snapshot.manifest or not flows.eligible(user, 'document', approval, 'view'):
        return None
    latest = {}
    for event in approval.deadline_events.order_by('stage', '-pk').distinct('stage'):
        latest[event.stage] = event
    current = latest.get(approval.status)
    return {'review_due_on': latest['REVIEW'].due_on if 'REVIEW' in latest else None,
            'approval_due_on': latest['APPROVAL'].due_on if 'APPROVAL' in latest else None,
            'version': current.pk if current else 0, 'assignment_version': current_version('document', approval),
            'can_manage': approval.status in STAGES and may_manage(user, approval)}


def readable_started_approval(user, approval_id):
    user = actor(user)
    obj = Approval.objects.select_related('snapshot__iteration__revision__document').get(
        pk=approval_id, change_binding__isnull=True, snapshot__manifest__workflow__submitted_by=user.pk)
    if 'engineering' in obj.snapshot.manifest:
        raise Forbidden()
    flows.readable(user, 'document', obj)
    return obj


def history(user, approval_id, params):
    from .approval_deadline_batch import AUDIT_ACTION

    approval = readable_started_approval(user, approval_id)
    if set(params) - {'before'} or (hasattr(params, 'getlist') and len(params.getlist('before')) > 1):
        raise ValueError('期限记录查询参数无效')
    events = approval.deadline_events.all()
    if 'before' in params:
        value = str(params['before'])
        if not value.isascii() or not value.isdecimal() or len(value) > 19:
            raise ValueError('期限记录分页位置无效')
        cursor = int(value)
        if not 0 < cursor < 2**63:
            raise ValueError('期限记录分页位置无效')
        anchor = events.filter(pk=cursor).values_list('created_at', flat=True).first()
        if anchor is None:
            raise ValueError('期限记录分页位置无效')
        events = events.filter(Q(created_at__lt=anchor) | Q(created_at=anchor, pk__lt=cursor))

    # Use the preceding event on this stage, including a previous clear on an older page.
    previous = Deadline.objects.filter(approval_id=approval.pk, stage=OuterRef('stage'), pk__lt=OuterRef('pk'))
    events = events.annotate(old_due_on=Subquery(previous.order_by('-pk').values('due_on')[:1]))
    page = list(events.select_related('actor').order_by('-created_at', '-pk')[:HISTORY_PAGE_SIZE + 1])
    rows = page[:HISTORY_PAGE_SIZE]

    batch_ids = set()
    if rows:
        receipts = Q()
        for row in rows:
            receipts |= Q(detail__event_ids__contains=[row.pk])
        batches = AuditEvent.objects.filter(receipts, action=AUDIT_ACTION, actor_id=user.pk)
        for ids in batches.values_list('detail__event_ids', flat=True):
            batch_ids.update(ids)
    items = []
    for row in rows:
        operation = 'clear' if row.due_on is None else 'set' if row.old_due_on is None else 'adjust'
        items.append({'id': row.pk, 'at': row.created_at, 'stage': row.stage, 'operation': operation,
                      'old_due_on': row.old_due_on, 'due_on': row.due_on, 'actor': row.actor.first_name or row.actor.username,
                      'actor_username': row.actor.username, 'reason': row.reason, 'batch': row.pk in batch_ids})
    readable_started_approval(user, approval_id)
    return {'approval_id': approval.pk, 'items': items, 'next_before': rows[-1].pk if len(page) > len(rows) else None}


def record(user, approval, stage, day, reason):
    event = Deadline.objects.create(approval=approval, stage=stage, due_on=day, actor=user, reason=reason)
    audit(user, 'approval.deadline', approval.pk, event_id=event.pk, stage=stage, due_on=day.isoformat() if day else None,
          reason=reason, snapshot_hash=approval.snapshot.sha256)
    return event


def initialize(user, approval, review_due_on, approval_due_on):
    days = [parse_day(review_due_on), parse_day(approval_due_on)]
    if not any(days):
        return
    if 'engineering' in approval.snapshot.manifest or not may_manage(actor(user), approval):
        raise Forbidden()
    for stage, day in zip(STAGES, days):
        if day:
            record(user, approval, stage, day, '送审时指定')
    if not may_manage(actor(user), approval):
        raise Forbidden()


@transaction.atomic
def change(user, approval_id, data):
    fields = {'stage', 'version', 'assignment_version', 'snapshot_hash', 'due_on', 'reason'}
    if not isinstance(data, dict) or set(data) != fields or any(
        type(data[k]) is not int or data[k] < 0 for k in ('version','assignment_version')
    ):
        raise ValueError('请重新核对审批节点和期限')
    obj = flows.load('document', approval_id, lock=True)
    if not may_manage(actor(user), obj):
        raise Forbidden()
    stage = obj.status
    if (stage not in STAGES or stage != data['stage'] or obj.snapshot.sha256 != data['snapshot_hash']
        or current_version('document', obj) != data['assignment_version']):
        raise Conflict('审批阶段或处理人已变化，请刷新')
    latest = obj.deadline_events.filter(stage=stage).order_by('-pk').first()
    if (latest.pk if latest else 0) != data['version']:
        raise Conflict('期限已调整，请刷新')
    day = parse_day(data['due_on'])
    if (latest.due_on if latest else None) == day:
        raise Conflict('办理期限未变化')
    event = record(user, obj, stage, day, adjustment_reason(data['reason']))
    if not may_manage(actor(user), obj):
        raise Forbidden()
    return {'version': event.pk}


def inspect():
    from .models import DrawingApprovalDueNotice
    errors = []
    for event in Deadline.objects.select_related('approval__snapshot').iterator():
        snap = event.approval.snapshot
        if ('engineering' in snap.manifest or snap.manifest['workflow']['submitted_by'] != event.actor_id
            or not event.reason.strip() or event.stage not in STAGES or event.created_at < snap.created_at):
            errors.append({'approval_deadline':event.pk,'error':'deadline source mismatch'})
    for notice in DrawingApprovalDueNotice.objects.select_related('deadline__approval').iterator():
        event = notice.deadline
        obj = event.approval
        transfers = obj.handovers.filter(sequence__lte=notice.assignment_version).order_by('-sequence')
        last = transfers.first()
        transfer = transfers.filter(stage=event.stage).first()
        recipient = obj.reviewer_id if event.stage=='REVIEW' else obj.approver_id
        if transfer:
            recipient = transfer.to_user_id
        if ((last.sequence if last else 0) != notice.assignment_version or (last and last.created_at > notice.created_at)
            or recipient != notice.recipient_id or not event.due_on or event.due_on > notice.reminder_on
            or event.created_at > notice.created_at or notice.reminder_on != notice.created_at.astimezone(BEIJING).date()
            or (notice.read_at and notice.read_at < notice.created_at)):
            errors.append({'approval_due_notice':notice.pk,'error':'notice source mismatch'})
    return {'deadlines':Deadline.objects.count(),'notices':DrawingApprovalDueNotice.objects.count(),'errors':errors}

