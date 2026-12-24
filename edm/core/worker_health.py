"""Bounded observations of real worker progress, without business data or a timer thread.

A phase receives one deadline when the real work starts. No independent heartbeat
can renew that deadline while the work is hung. Observations share the backup
barrier and never run inside a job's transaction.
"""
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import os
import signal
import socket
import threading
import uuid

from django.conf import settings
from django.db import DatabaseError, connection
from django.db.models import Count, Min
from django.utils import timezone

from edm.worker_state import IDLE_STALE_SECONDS, observed_state
from .gate import gate
from .models import WorkerStatus

SERVICES = {'preview': '三维预览服务', 'engineering': '工程处理与提醒服务', 'index': '正文索引与扫描识别'}
BUSY_STALE_SECONDS = 240
QUEUE_WAIT_SECONDS = 300
DETAIL_LIMIT = 20
ERROR_CODES = {'database_unavailable', 'job_failed', 'reminder_scan_failed', 'reminder_partial_failure'}


def host_key():
    # Container hostname differentiates Compose replicas; no hostname is disclosed.
    return hashlib.sha256(socket.gethostname().encode('utf-8')).hexdigest()


def maintenance():
    return (settings.RUNTIME / 'maintenance.lock').exists()


def error_code(error, default='job_failed'):
    return 'database_unavailable' if isinstance(error, DatabaseError) else default


def empty_reminders(enabled):
    return {'enabled': bool(enabled), 'status': 'never' if enabled else 'disabled',
            'last_attempt_at': None, 'last_success_at': None, 'scanned': 0,
            'created': 0, 'error_count': 0, 'consecutive_failures': 0, 'last_error_code': ''}


def reminder_enabled(service, kind='execution'):
    switches = {'execution': settings.EXECUTION_REMINDERS_ENABLED, 'issue': settings.ISSUE_REMINDERS_ENABLED,
                'approval': settings.APPROVAL_REMINDERS_ENABLED, 'distribution': settings.DISTRIBUTION_REMINDERS_ENABLED}
    return service == 'engineering' and switches[kind]


@contextmanager
def graceful_stop():
    """SIGTERM follows the same best-effort final observation as Ctrl-C."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.getsignal(signal.SIGTERM)
    def stop(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


class WorkerMonitor:
    def __init__(self, service, *, once=False):
        if service not in SERVICES:
            raise ValueError('Unknown worker service')
        now = timezone.now()
        self.id = uuid.uuid4()
        self.phase_budget = BUSY_STALE_SECONDS
        self.reminder_kind = 'execution'
        self.values = {'service': service, 'run_mode': 'once' if once else 'service', 'host_key': host_key(), 'pid': os.getpid(),
                       'started_at': now, 'last_seen_at': now, 'last_progress_at': None,
                       'phase': 'idle', 'phase_started_at': None, 'phase_deadline_at': None,
                       'stopped_at': None, 'last_error_code': '', 'consecutive_errors': 0,
                       'reminders': {**empty_reminders(reminder_enabled(service)),
                                     **{k: empty_reminders(reminder_enabled(service, k)) for k in ('issue', 'distribution', 'approval')}}}

    def _reminders(self, kind=None):
        kind = kind or self.reminder_kind
        return self.values['reminders'] if kind == 'execution' else self.values['reminders'][kind]

    def _save(self, *, beginning=False):
        if maintenance():
            return False
        try:
            # Both checks matter when a backup starts while acquiring the barrier.
            with gate():
                if maintenance():
                    return False
                observed = timezone.now()
                self.values['last_seen_at'] = observed
                if beginning:
                    # A backup can acquire the exclusive gate after the first
                    # marker check. The phase only starts after that wait ends.
                    self.values['phase_started_at'] = observed
                    self.values['phase_deadline_at'] = observed + timedelta(seconds=self.phase_budget)
                    if self.values['phase'] == 'reminders':
                        self._reminders()['last_attempt_at'] = observed.isoformat()
                WorkerStatus.objects.update_or_create(pk=self.id, defaults=self.values)
            return True
        except DatabaseError:
            # Reporting must not permanently stop a worker after a transient outage.
            # Never retain exception strings or connection details in observations.
            if not connection.in_atomic_block:
                connection.close()
            return False

    def start(self):
        return self._save()

    def begin(self, phase, *, reminder_kind='execution', budget=None):
        if phase not in {'preview', 'drawing', 'erp', 'reminders','index'}:
            raise ValueError('Unknown worker phase')
        if budget is not None and (type(budget)!=int or not 1<=budget<=2000):
            raise ValueError('Invalid processing budget')
        self.phase_budget=budget if budget is not None else BUSY_STALE_SECONDS
        if reminder_kind not in {'execution', 'issue', 'distribution', 'approval'}:
            raise ValueError('Unknown reminder kind')
        self.reminder_kind = reminder_kind
        now = timezone.now()
        self.values.update(last_seen_at=now, phase=phase, phase_started_at=now,
                           phase_deadline_at=now + timedelta(seconds=self.phase_budget))
        if phase == 'reminders':
            enabled = reminder_enabled(self.values['service'], reminder_kind)
            self._reminders().update(enabled=enabled,
                status='running' if enabled else 'disabled',
                last_attempt_at=now.isoformat())
        self._save(beginning=True)

    def finish(self):
        now = timezone.now()
        self.values.update(last_seen_at=now, last_progress_at=now, phase='idle',
                           phase_started_at=None, phase_deadline_at=None,
                           last_error_code='', consecutive_errors=0)
        self._save()

    def failed(self, error, *, reminder=False):
        now = timezone.now()
        code = error_code(error, 'reminder_scan_failed' if reminder else 'job_failed')
        self.values.update(last_seen_at=now, phase='idle', phase_started_at=None,
                           phase_deadline_at=None, last_error_code=code,
                           consecutive_errors=self.values['consecutive_errors'] + 1)
        if reminder:
            state = self._reminders('execution' if reminder is True else reminder)
            state.update(status='failed', scanned=0, created=0, error_count=1,
                         consecutive_failures=state['consecutive_failures'] + 1,
                         last_error_code=code)
        self._save()

    def scan_result(self, result, *, kind='execution'):
        state = self._reminders(kind)
        enabled = bool(result['enabled'])
        state['enabled'] = enabled
        if not enabled:
            state['status'] = 'disabled'
        elif result.get('maintenance'):
            state['status'] = 'paused'
        else:
            errors = len(result.get('errors', []))
            # Only bounded counts are kept; task identities and exception names are not.
            state.update(scanned=max(0, min(100, int(result['scanned']))),
                         created=max(0, min(100, int(result['created']))), error_count=min(100, errors))
            if errors:
                state.update(status='failed', consecutive_failures=state['consecutive_failures'] + 1,
                             last_error_code='reminder_partial_failure')
            else:
                state.update(status='ok', last_success_at=timezone.now().isoformat(),
                             consecutive_failures=0, last_error_code='')
        self.finish()

    def stop(self):
        now = timezone.now()
        self.values.update(last_seen_at=now, stopped_at=now, phase='stopped',
                           phase_started_at=None, phase_deadline_at=None)
        self._save()


def state_for(row, *, now, paused=False):
    enabled={kind for kind in ('execution','issue','distribution','approval')
             if reminder_enabled(row.service,kind)}
    return observed_state(row,now,paused,enabled)


def describe(row, *, now, paused=False):
    reminders = empty_reminders(row.service == 'engineering' and settings.EXECUTION_REMINDERS_ENABLED)
    # Render only known fields, even if a maintenance operator altered diagnostics.
    reminders.update({key: value for key, value in (row.reminders or {}).items() if key in reminders})
    reminders['enabled'] = bool(row.service == 'engineering' and settings.EXECUTION_REMINDERS_ENABLED)
    if not reminders['enabled']:
        reminders['status'] = 'disabled'
    elif paused:
        reminders['status'] = 'paused'
    reminders['last_error_code'] = reminders['last_error_code'] if reminders['last_error_code'] in ERROR_CODES else ''
    others = {}
    for kind in ('issue', 'distribution', 'approval'):
        enabled = reminder_enabled(row.service, kind)
        state = empty_reminders(enabled)
        state.update({key: value for key, value in (row.reminders or {}).get(kind, {}).items() if key in state})
        state['enabled'] = enabled
        if not enabled:
            state['status'] = 'disabled'
        elif paused:
            state['status'] = 'paused'
        state['last_error_code'] = state['last_error_code'] if state['last_error_code'] in ERROR_CODES else ''
        others[kind + '_reminders'] = state
    return {'id': str(row.pk), 'pid': row.pid, 'run_mode': row.run_mode, 'status': state_for(row, now=now, paused=paused),
            **{key: getattr(row, key) for key in ['started_at', 'last_seen_at', 'last_progress_at', 'phase',
                'phase_started_at', 'phase_deadline_at', 'stopped_at', 'consecutive_errors']},
            'last_error_code': row.last_error_code if row.last_error_code in ERROR_CODES else '',
            'reminders': reminders, **others}


def snapshot(*, now=None):
    now = now or timezone.now()
    paused = maintenance()
    services = []
    for key, label in SERVICES.items():
        if key=='index' and not settings.EDM_SEPARATE_INDEX:
            continue
        queryset = WorkerStatus.objects.filter(service=key)
        counts = {state: 0 for state in ['unknown', 'healthy', 'busy', 'stopped', 'stale', 'paused', 'degraded']}
        available = 0
        service_counts = dict.fromkeys(counts, 0)
        # Read only operational columns; full counts remain correct outside the bounded detail page.
        for row in queryset.iterator(chunk_size=200):
            state = state_for(row, now=now, paused=paused)
            counts[state] += 1
            if row.run_mode == 'service':
                service_counts[state] += 1
                available += int(state in {'healthy', 'busy'})
        total = sum(counts.values())
        status = 'paused' if paused else ('healthy' if available else 'unknown')
        if not paused and not available and sum(service_counts.values()):
            status = 'degraded' if service_counts['degraded'] else ('stale' if service_counts['stale'] else ('unknown' if service_counts['unknown'] else 'stopped'))
        services.append({'key': key, 'label': label, 'status': status,
                         'available_instances': available, 'instance_count': total, 'counts': counts,
                         'instances': [describe(row, now=now, paused=paused) for row in queryset.order_by('-started_at', '-id')[:DETAIL_LIMIT]],
                         'detail_limit': DETAIL_LIMIT})
    return {'checked_at': now, 'maintenance': paused, 'services': services,
            'thresholds': {'idle_stale_seconds': IDLE_STALE_SECONDS,
                           'busy_stale_seconds': BUSY_STALE_SECONDS, 'queue_wait_seconds': QUEUE_WAIT_SECONDS}}


def probe(service, *, instance=None):
    if service not in SERVICES:
        raise ValueError('Unknown worker service')
    # Consistent backup may intentionally make the DB unavailable. The shared
    # marker is sufficient to report an explicit pause without touching it.
    if maintenance():
        return {'service': service, 'status': 'paused', 'instance_id': None, 'healthy': True}
    queryset = WorkerStatus.objects.filter(service=service)
    # No fallback to another host/replica or an earlier healthy process.
    queryset = queryset.filter(pk=instance) if instance else queryset.filter(host_key=host_key(), run_mode='service')
    row = queryset.order_by('-started_at', '-id').first()
    value = describe(row, now=timezone.now()) if row else {'status': 'unknown'}
    return {'service': service, 'status': value['status'], 'instance_id': str(row.pk) if row else None,
            'healthy': value['status'] in {'healthy', 'busy', 'paused'}}


def queue_snapshot(*, now=None):
    from .models import PreviewJob
    from edm.engineering.models import DrawingJob, CADTask, ERPDelivery
    now = now or timezone.now()
    result = []
    for key, label, model, field in [
        ('preview', '三维预览', PreviewJob, 'attachment__iteration__created_at'),
        ('DXF', '二维预览', DrawingJob, 'created_at'),
        ('CAD', 'CAD 节点', CADTask, 'created_at'),
        ('ERP', 'ERP 对接', ERPDelivery, 'created_at'),
    ]:
        ready=model.objects.filter(status='PENDING')
        if key=='preview':
            ready=ready.exclude(next_attempt__gt=now)
        data = ready.aggregate(count=Count('pk'), oldest=Min(field))
        age = max(0, int((now - data['oldest']).total_seconds())) if data['oldest'] else None
        paused = key == 'ERP' and not settings.ERP_INTEGRATION_ENABLED
        result.append({'key': key, 'label': label, 'paused': paused, 'pending_count': data['count'],
                       'oldest_pending_at': data['oldest'], 'oldest_wait_seconds': age,
                       'age_basis': 'source_iteration' if key == 'preview' else 'created_at',
                       'warning': not paused and bool(age is not None and age >= QUEUE_WAIT_SECONDS),
                       'threshold_seconds': QUEUE_WAIT_SECONDS})
    return result
