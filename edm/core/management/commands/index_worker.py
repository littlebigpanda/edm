"""Process one bounded text batch at a time, independently from the 3D worker."""
import time
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from edm.core.indexed_search import process_one
from edm.core.title_blocks.worker import FairIndex, lease_seconds
from edm.core.worker_health import WorkerMonitor, graceful_stop, error_code


class Command(BaseCommand):
    help='处理本地正文索引与图框识别。--once 清空当前可执行项后退出。'

    def add_arguments(self, parser):
        parser.add_argument('--once',action='store_true')

    def handle(self,*args,**options):
        once=options['once']
        monitor=WorkerMonitor('index',once=once)
        next_job=FairIndex(process_one)
        with graceful_stop():
            try:
                monitor.start()
                while True:
                    if not options['once'] and (settings.RUNTIME/'maintenance.lock').exists():
                        close_old_connections()
                        time.sleep(1)
                        continue
                    processed=False
                    try:
                        close_old_connections()
                        monitor.begin('index',budget=max(settings.EDM_PROCESSING.index_lease,lease_seconds()))
                        processed=next_job()
                        monitor.finish()
                    except Exception as exc:
                        monitor.failed(exc)
                        self.stderr.write('Index worker: '+error_code(exc))
                        close_old_connections()
                        if once:raise CommandError(error_code(exc)) from None
                    if not processed:
                        if once:break
                        time.sleep(3)
            except KeyboardInterrupt:
                return
            finally:
                monitor.stop()
                close_old_connections()
