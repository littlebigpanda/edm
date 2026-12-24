import time
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from edm.core.worker import process_one
from edm.core.indexed_search import process_one as index_text
from edm.core.title_blocks.worker import FairIndex, lease_seconds
from edm.core.worker_health import WorkerMonitor, graceful_stop, error_code

class Command(BaseCommand):
    def add_arguments(self,parser): parser.add_argument('--once',action='store_true')
    def handle(self,*args,**options):
        monitor = WorkerMonitor('preview', once=options['once'])
        next_job=FairIndex(index_text)
        with graceful_stop():
            try:
                monitor.start()
                while True:
                    if not options['once'] and (settings.RUNTIME/'maintenance.lock').exists():
                        close_old_connections()
                        time.sleep(1)
                        continue
                    processed = False
                    try:
                        close_old_connections()
                        limits=settings.EDM_PROCESSING
                        budget=limits.step_lease+(0 if settings.EDM_SEPARATE_INDEX else max(limits.index_lease,lease_seconds()))
                        monitor.begin('preview',budget=budget)
                        processed = process_one()
                        if not settings.EDM_SEPARATE_INDEX:
                            processed = next_job() or processed
                        monitor.finish()
                    except Exception as error:
                        monitor.failed(error)
                        self.stderr.write('Preview worker: ' + error_code(error))
                        close_old_connections()
                        if options['once']:
                            raise CommandError(error_code(error)) from None
                    if options['once']:
                        if not processed:
                            break
                    elif not processed:
                        time.sleep(2)
            except KeyboardInterrupt:
                return
            finally:
                monitor.stop()
                close_old_connections()
