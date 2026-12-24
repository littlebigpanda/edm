"""Personal, daily reminders for a fixed drawing distribution deadline."""
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Case, CharField, Exists, Max, OuterRef, Q, Subquery, Value, When
from django.utils import timezone

from edm.core.document_bundles import actor
from edm.core.gate import gate
from edm.core.query_tools import number
from edm.core.services import Conflict, Forbidden, audit
from .distribution import files_for, metadata_access
from . import distribution_state as lifecycle
from .models import Distribution, DistributionDeadline, DistributionRecipient, DrawingDistributionDueNotice as Notice, Receipt


BEIJING = ZoneInfo('Asia/Shanghai')


def eligible(stamp):
    """SQL narrows both the worker's page and the inbox before any file access."""
    invalid = lifecycle.annotated(Distribution.objects.filter(pk=OuterRef('distribution_id'))).filter(basis__in=lifecycle.STOPPED)
    members = DistributionRecipient.objects.filter(
        distribution__document_release__isnull=False, user__is_active=True
    ).filter(
        Q(distribution__status='RECALLED') |
        (Q(distribution__status='ACTIVE') & ~Exists(invalid) &
         (Q(distribution__expires__isnull=True) | Q(distribution__expires__gt=stamp)))
    ).annotate(current_stage=Case(When(distribution__status='RECALLED', then=Value('RETURNED')),
                                  default=Value('RECEIVED'), output_field=CharField()))
    latest = DistributionDeadline.objects.filter(distribution_id=OuterRef('distribution_id'),
                                                  stage=OuterRef('current_stage')).order_by('-number')
    signed = Receipt.objects.filter(distribution_id=OuterRef('distribution_id'),
                                    actor_id=OuterRef('user_id'), stage=OuterRef('current_stage'))
    return members.annotate(deadline_pk=Subquery(latest.values('pk')[:1]),
                            due=Subquery(latest.values('due_on')[:1]),
                            assigned_at=Subquery(latest.values('created_at')[:1])).filter(
        ~Exists(signed), due__lte=stamp.astimezone(BEIJING).date(), assigned_at__lte=stamp)


def authorized(user, distribution, stage):
    user = actor(user)
    if stage == 'RECEIVED':
        files_for(user, distribution, verify_bytes=False)
    else:
        metadata_access(user, distribution)
    return user


@transaction.atomic
def notify_one(member_id, distribution_id, stamp):
    # Receipt, recall, and deadline changes take the same parent lock.
    if not Distribution.objects.select_for_update(skip_locked=True).filter(pk=distribution_id).first():
        return 0
    def target():
        member = eligible(stamp).select_related('distribution', 'user').filter(
            pk=member_id, distribution_id=distribution_id).first()
        if member:
            authorized(member.user, member.distribution, member.current_stage)
        return member
    member = target()
    if not member:
        return 0
    day = stamp.astimezone(BEIJING).date()
    notice, created = Notice.objects.get_or_create(member=member, stage=member.current_stage, reminder_on=day,
        defaults={'deadline_id': member.deadline_pk, 'created_at': stamp})
    if created:
        final = target()
        if not final or final.deadline_pk != notice.deadline_id:
            raise Conflict('签收或回收期限已变化')
        actor(member.user)
    return int(created)


def run_due(*, limit=100, after=None, as_of=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('每批扫描范围须为 1—100 个接收人')
    if after is not None:
        after = number(after, '接收记录游标', minimum=0, maximum=9223372036854775807)
    stamp = as_of or timezone.now()
    if timezone.is_naive(stamp):
        raise ValueError('扫描时点须包含时区')
    day = stamp.astimezone(BEIJING).date()
    result = {'enabled': settings.DISTRIBUTION_REMINDERS_ENABLED, 'date': day.isoformat(), 'scanned': 0,
              'created': 0, 'next_cursor': None, 'errors': [], 'maintenance': False}
    if not result['enabled']:
        return result
    with gate():
        if (settings.RUNTIME / 'maintenance.lock').exists():
            result['maintenance'] = True
            return result
        sent = Notice.objects.filter(member_id=OuterRef('pk'), stage=OuterRef('current_stage'), reminder_on=day)
        members = eligible(stamp).filter(~Exists(sent), pk__gt=after or 0).order_by('pk')
        entries = list(members.values_list('pk', 'distribution_id')[:limit])
        for member_id, distribution_id in entries:
            result['scanned'] += 1
            try:
                result['created'] += notify_one(member_id, distribution_id, stamp)
            except (Forbidden, Conflict):
                continue
            except Exception as error:
                result['errors'].append({'member_id': member_id, 'error': type(error).__name__})
        if len(entries) == limit:
            result['next_cursor'] = entries[-1][0]
    return result


def visible(user, upper, *, unread_only=False, ids=None):
    current = eligible(timezone.now()).filter(pk=OuterRef('member_id'))
    notices = Notice.objects.filter(member__user=user, pk__lte=upper,
        deadline_id=Subquery(current.values('deadline_pk')[:1]))
    if unread_only:
        notices = notices.filter(read_at=None)
    if ids is not None:
        notices = notices.filter(pk__in=ids)
    rows = []
    checked = set()
    for notice in notices.select_related('member__distribution__document_release__revision__document',
                                         'deadline').order_by('-pk'):
        dist = notice.member.distribution
        if notice.member_id not in checked:
            try:
                authorized(user, dist, notice.stage)
            except (Forbidden, Conflict, ValueError):
                continue
            checked.add(notice.member_id)
        rows.append({'id': notice.pk, 'distribution_id': str(dist.pk), 'title': dist.title,
                     'code': dist.document_release.revision.document.code, 'revision': dist.document_release.revision.label,
                     'stage': notice.stage, 'due_on': notice.deadline.due_on, 'reminder_on': notice.reminder_on,
                     'overdue': notice.reminder_on > notice.deadline.due_on,
                     'read_at': notice.read_at, 'created_at': notice.created_at})
    return rows


def snapshot(user, upper, unread_only):
    user = actor(user)
    initial = upper is None
    if initial:
        upper = Notice.objects.filter(member__user=user).aggregate(value=Max('pk'))['value'] or 0
    rows = visible(user, upper, unread_only=unread_only)
    if initial:
        upper = rows[0]['id'] if rows else 0
    if visible(actor(user), upper, unread_only=unread_only) != rows:
        raise Conflict('分发期限或访问权限已变化，请刷新')
    actor(user)
    return rows, upper


def unread(user):
    rows, _ = snapshot(user, None, True)
    return {'unread': len(rows)}


def feed(user, query):
    if set(query) - {'box', 'page', 'upper'} or (
        hasattr(query, 'getlist') and any(len(query.getlist(k)) != 1 for k in query)
    ):
        raise ValueError('分发期限提醒筛选无效')
    box = query.get('box', 'unread')
    if box not in {'all', 'unread'}:
        raise ValueError('请选择未阅或全部提醒')
    page = number(query.get('page', 1), '页码', maximum=10000)
    upper = number(query['upper'], '提醒上界', minimum=0, maximum=9223372036854775807) if 'upper' in query else None
    rows, upper = snapshot(user, upper, box == 'unread')
    return {'items': rows[(page-1)*25:page*25], 'total': len(rows), 'upper': upper,
            'page_size': 25, 'page': page, 'box': box}


@transaction.atomic
def mark_read(user, ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 100 or
        any(type(i) is not int or not 0 < i <= 9223372036854775807 for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError('请选择 1—100 条不同的分发期限提醒')
    user = actor(user)
    selected = Notice.objects.filter(member__user=user, pk__in=ids)
    list(Distribution.objects.select_for_update().filter(
        pk__in=selected.values('member__distribution_id')).order_by('pk'))
    def check():
        if len(visible(actor(user), max(ids), ids=ids)) != len(ids):
            raise Forbidden()
    check()
    updated = selected.filter(read_at=None).update(read_at=timezone.now())
    check()
    actor(user)
    if updated:
        audit(user, 'distribution.due.read', 'drawing-distribution', ids=sorted(ids), updated=updated)
    return {'updated': updated}


def inspect():
    errors = []
    for notice in Notice.objects.select_related('member__distribution', 'deadline').iterator():
        deadline = notice.deadline
        if (not notice.member.distribution.document_release_id or deadline.distribution_id != notice.member.distribution_id
            or deadline.stage != notice.stage or not deadline.due_on or deadline.due_on > notice.reminder_on
            or notice.reminder_on != notice.created_at.astimezone(BEIJING).date() or deadline.created_at > notice.created_at
            or (notice.read_at and notice.read_at < notice.created_at)):
            errors.append({'drawing_distribution_due_notice': notice.pk, 'error': 'deadline source mismatch'})
    return {'notices': Notice.objects.count(), 'errors': errors}

