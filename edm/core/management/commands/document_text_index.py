from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.utils import timezone
from edm.core.gate import gate
from edm.core.indexed_search import process_one,extension
from edm.core.models import TextIndexFile,Attachment
from django.conf import settings
from pathlib import Path
from edm.core import content_search
import hashlib


class Command(BaseCommand):
    help='领取本地索引批次。--retry ATTACHMENT_ID 完整重建指定附件。多页 OCR 由后续批次继续处理。'
    def add_arguments(self,parser):
        parser.add_argument('--limit',type=int,default=100)
        parser.add_argument('--retry')
    def handle(self,*args,**options):
        if not 1<=options['limit']<=100000:raise CommandError('limit 须为 1—100000')
        if options['retry']:
            with gate(),transaction.atomic():
                file=Attachment.objects.select_for_update().filter(extension(),pk=options['retry']).select_related('blob').first()
                if not file:raise CommandError('找不到可索引附件')
                kind=Path(file.name).suffix.lower()[1:]
                version=content_search.extractor_id(kind)
                current=TextIndexFile.objects.select_for_update().filter(pk=file.pk).first()
                if (current and current.status=='PROCESSING' and current.lease and
                        current.next_attempt and current.next_attempt>timezone.now()):
                    raise CommandError('此附件正在建立索引，请待当前批次结束后再重建')
                # The CLI is an explicit full rebuild. UI retries keep all
                # successful pages and only schedule unresolved work.
                versions={version}
                if kind=='pdf':versions.add(content_search.EXTRACTOR)
                for extractor in versions:
                    key=hashlib.sha256((extractor+':'+file.blob.sha256).encode()).hexdigest()
                    (settings.RUNTIME/'text-index'/(key+'.json')).unlink(missing_ok=True)
                if current:current.locations.all().delete()
                TextIndexFile.objects.update_or_create(attachment=file,defaults={
                    'sha256':file.blob.sha256,'extractor':version,'status':'PENDING',
                    'progress':{'force_refresh':True},'units':0,'attempts':0,'omissions':{},
                    'lease':None,'next_attempt':None,'started_at':None,'failure_code':''})
        count=0
        if options['retry']:
            count=int(process_one(options['retry']))
        else:
            while count<options['limit'] and process_one():count+=1
        self.stdout.write(f'Processed {count} index batch(es).')
