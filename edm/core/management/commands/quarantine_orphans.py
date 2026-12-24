"""Report abandoned filesystem writes with no Blob row; all registered objects are retained."""
import json
import uuid
from datetime import timedelta
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from edm.core.models import Blob
from edm.core.services import audit
from edm.core.gate import gate

class Command(BaseCommand):
    help='Dry-run orphan scan. --apply moves aged unregistered bytes to quarantine; never deletes a registered Blob.'
    def add_arguments(self,parser):
        parser.add_argument('--days',type=int,default=30);parser.add_argument('--apply',action='store_true')
    def handle(self,*args,**options):
        if not 7<=options['days']<=3650:raise CommandError('孤儿文件保留天数限 7—3650')
        cutoff=(timezone.now()-timedelta(days=options['days'])).timestamp()
        root=(settings.RUNTIME/'vault').resolve();destination=(settings.RUNTIME/'quarantine').resolve();items=[]
        if (settings.RUNTIME/'maintenance.lock').exists():raise CommandError('正在备份维护，稍后核对孤儿文件')
        with gate(exclusive=True):
            if (settings.RUNTIME/'maintenance.lock').exists():raise CommandError('正在备份维护，稍后核对孤儿文件')
            for bucket in root.iterdir() if root.exists() else []:
                if bucket.is_symlink() or not bucket.resolve().is_relative_to(root) or len(bucket.name)!=2 or not bucket.is_dir():raise CommandError('原件库目录边界异常')
                for file in bucket.iterdir():
                    try:identity=uuid.UUID(file.name)
                    except ValueError:raise CommandError('原件库出现未知文件，停止自动隔离')
                    if file.is_symlink() or not file.resolve().is_relative_to(bucket.resolve()) or not file.is_file() or bucket.name!=str(identity)[:2]:raise CommandError('原件存储路径异常')
                    if file.stat().st_mtime>=cutoff or Blob.objects.filter(pk=identity).exists():continue
                    entry={'id':str(identity),'bytes':file.stat().st_size};items.append(entry)
                    if options['apply']:
                        target=destination/(str(identity)+'.'+uuid.uuid4().hex+'.orphan')
                        if destination.is_symlink() or not destination.is_relative_to(settings.RUNTIME.resolve()) or target.exists():raise CommandError('隔离目录边界异常')
                        destination.mkdir(parents=True,exist_ok=True)
                        file.rename(target)
                        audit(None,'vault.orphan.quarantined',identity,bytes=entry['bytes'],path=target.name,retention_days=options['days'])
        self.stdout.write(json.dumps({'apply':options['apply'],'items':items,'registered_blobs_removed':0},ensure_ascii=False))
