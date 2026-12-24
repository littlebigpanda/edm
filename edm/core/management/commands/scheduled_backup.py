"""Explicitly started scheduler; no host cron or remote notifications are installed."""
import io
import json
import signal
import time
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand,CommandError
from django.db import close_old_connections
from django.utils import timezone
from edm.core.models import AuditEvent

class Command(BaseCommand):
    help='Run verified backups on an interval. Retains all recovery points and records failures.'
    def add_arguments(self,parser):
        parser.add_argument('--destination',required=True)
        parser.add_argument('--interval-hours',type=int,default=24)
        parser.add_argument('--pg-bin',default=str(settings.BASE_DIR/'.tools/pgsql/bin'))
        parser.add_argument('--once',action='store_true')
    def handle(self,*args,**options):
        destination=Path(options['destination'])
        if not destination.is_absolute():raise CommandError('备份目录必须是明确的绝对路径')
        destination=destination.resolve()
        if not 1<=options['interval_hours']<=168:raise CommandError('备份间隔限 1—168 小时')
        if destination==settings.RUNTIME or (settings.RUNTIME/'vault')==destination or (settings.RUNTIME/'vault') in destination.parents:
            raise CommandError('备份不能写入原件库或运行目录根部')
        destination.mkdir(parents=True,exist_ok=True)
        stopping=False
        def stop(*_):
            nonlocal stopping
            stopping=True
        if not options['once']:
            signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
        while not stopping:
            close_old_connections()
            latest=AuditEvent.objects.filter(action='backup.schedule.completed').order_by('-pk').first()
            due=not latest or (timezone.now()-latest.created_at).total_seconds()>=options['interval_hours']*3600
            if options['once'] or due:
                import uuid
                target=destination/('edm-'+timezone.now().strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8])
                try:
                    call_command('verify_integrity',record=True,stdout=io.StringIO())
                    call_command('backup_edm',output=str(target),pg_bin=options['pg_bin'],stdout=io.StringIO())
                    from edm.core.storage import file_digest
                    manifest=json.loads((target/'manifest.json').read_text(encoding='utf-8'))
                    for relative,entry in manifest['files'].items():
                        file=target/relative
                        if file.stat().st_size!=entry['size'] or file_digest(file)!=entry['sha256']:raise CommandError('备份副本校验失败')
                    from edm.core.services import audit
                    audit(None,'backup.schedule.completed',target.name,target=str(target),files=len(manifest['files']))
                    self.stdout.write(json.dumps({'backup':str(target),'verified':True},ensure_ascii=False));self.stdout.flush()
                except Exception as exc:
                    from edm.core.services import audit
                    audit(None,'backup.schedule.failed',target.name,error_type=type(exc).__name__)
                    if options['once']:raise CommandError('备份未完成，请检查登记的运维异常') from exc
                    self.stderr.write('备份失败，已记录运维事件；保留不完整目录用于诊断。')
                if options['once']:return
            # Short sleeps permit clean shutdown; failed runs retry after five minutes.
            for _ in range(300):
                if stopping:break
                time.sleep(1)
