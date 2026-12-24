import time
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edm.engineering.drawing import process_drawing
from edm.engineering.erp import process_erp
from edm.engineering.execution_notices import run_due
from edm.core.approval_due_notices import run_due as run_approval_due
from edm.core.issue_due_notices import run_due as run_issue_due
from edm.engineering.distribution_due_notices import run_due as run_distribution_due
from django.utils import timezone
from django.db import close_old_connections
from edm.core.worker_health import WorkerMonitor, graceful_stop, error_code

class Command(BaseCommand):
    help='Process local engineering jobs and bounded execution, issue and drawing distribution reminder scans.'
    def add_arguments(self,parser):parser.add_argument('--once',action='store_true')
    def handle(self,*args,**options):
        scanners = [('execution', run_due), ('issue', run_issue_due), ('distribution', run_distribution_due), ('approval', run_approval_due)]
        scans = {kind: {'next': 0, 'cursor': None, 'day': None} for kind, _ in scanners}
        monitor = WorkerMonitor('engineering', once=options['once'])
        with graceful_stop():
            try:
                monitor.start()
                while True:
                    if not options['once'] and (settings.RUNTIME/'maintenance.lock').exists():
                        close_old_connections()
                        time.sleep(1)
                        continue
                    handled = False
                    once_error = None
                    try:
                        close_old_connections()
                        monitor.begin('drawing')
                        handled=process_drawing()
                        monitor.finish()
                        if settings.ERP_INTEGRATION_ENABLED:
                            monitor.begin('erp')
                            handled=process_erp() or handled
                            monitor.finish()
                    except Exception as error:
                        monitor.failed(error)
                        once_error = error_code(error)
                        self.stderr.write('Engineering worker: '+once_error)
                        close_old_connections()
                    # Independent cursors and failures: one reminder domain must
                    # not starve another, even when a drawing job has failed.
                    day = None
                    for kind, scan in scanners:
                        state = scans[kind]
                        if time.monotonic() < state['next']:
                            continue
                        if day is None:
                            day = timezone.localdate()
                        if day != state['day']:
                            state.update(cursor=None, day=day)
                        try:
                            close_old_connections()
                            if kind == 'execution':
                                monitor.begin('reminders')
                            else:
                                monitor.begin('reminders', reminder_kind=kind)
                            result = scan(after=state['cursor'])
                            if not result['maintenance']:
                                state['cursor'] = result['next_cursor']
                            if kind == 'execution':
                                monitor.scan_result(result)
                            else:
                                monitor.scan_result(result, kind=kind)
                            if result['errors']:
                                once_error = once_error or 'reminder_partial_failure'
                                self.stderr.write(kind.capitalize()+' notice scan: reminder_partial_failure')
                        except Exception as error:
                            monitor.failed(error, reminder=True if kind == 'execution' else kind)
                            code = error_code(error, 'reminder_scan_failed')
                            once_error = once_error or code
                            self.stderr.write(kind.capitalize()+' notice scan: '+code)
                            close_old_connections()
                        state['next'] = time.monotonic()+60
                    if options['once']:
                        if once_error:raise CommandError(once_error)
                        return
                    if not handled:time.sleep(1)
            except KeyboardInterrupt:
                return
            finally:
                monitor.stop()
                close_old_connections()
