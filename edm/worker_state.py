"""Worker status rules shared by Django and the lightweight local probe."""
from datetime import timedelta

IDLE_STALE_SECONDS=90


def observed_state(row,now,paused,enabled):
    if row.stopped_at:return 'stopped'
    if paused:return 'paused'
    if row.phase_deadline_at:
        if row.phase_deadline_at<=now:return 'stale'
    elif row.last_seen_at<now-timedelta(seconds=IDLE_STALE_SECONDS):
        return 'stale'
    if row.consecutive_errors:return 'degraded'
    reminders=row.reminders or {}
    for kind in enabled:
        entry=reminders if kind=='execution' else reminders.get(kind,{})
        if entry.get('status')=='failed':return 'degraded'
    if not row.phase_deadline_at and not row.last_progress_at:return 'unknown'
    return 'busy' if row.phase_deadline_at else 'healthy'
