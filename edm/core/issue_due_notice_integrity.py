"""Check immutable reminder evidence independently of current user eligibility."""
from zoneinfo import ZoneInfo
from django.db.models import Max
from .models import DrawingIssueDueNotice


def inspect():
    result = {'notices': 0, 'errors': []}
    seen = set()

    def demand(value, message):
        if not value:
            raise ValueError(message)

    for notice in DrawingIssueDueNotice.objects.select_related('issue', 'event'):
        result['notices'] += 1
        try:
            source, event = notice.issue, notice.event
            demand(notice.sequence == (event.sequence if event else 0), 'reminder source sequence mismatch')
            demand(not event or event.issue_id == source.pk, 'reminder source issue mismatch')
            state = event.state if event else 'OPEN'
            due = event.due_date if event else source.due_date
            assigned = event.assignee_id if event else source.assignee_id
            phase = source.events.filter(sequence__lte=notice.sequence).exclude(action='COMMENT').aggregate(value=Max('sequence'))['value'] or 0
            demand(notice.phase_sequence == phase, 'reminder phase mismatch')
            demand((notice.state, notice.due_date, notice.assignee_id) == (state, due, assigned), 'reminder fixed state mismatch')
            demand(state in {'OPEN', 'IN_PROGRESS', 'RESOLVED'}, 'reminder terminal state')
            demand(notice.recipient_id == (source.creator_id if state == 'RESOLVED' else assigned), 'reminder recipient mismatch')
            demand(notice.created_at >= (event.created_at if event else source.created_at), 'reminder predates source')
            demand(due is not None and due <= notice.reminder_on == notice.created_at.astimezone(ZoneInfo('Asia/Shanghai')).date(), 'reminder date mismatch')
            demand(not source.events.filter(sequence__gt=notice.sequence, created_at__lt=notice.created_at).exists(), 'reminder used superseded source')
            demand(notice.read_at is None or notice.read_at >= notice.created_at, 'reminder read time mismatch')
            key = (notice.issue_id, notice.reminder_on)
            demand(key not in seen, 'duplicate daily issue reminder')
            seen.add(key)
        except (ValueError, AttributeError, TypeError) as error:
            result['errors'].append({'issue_due_notice': notice.pk, 'error': str(error)})
    return result
