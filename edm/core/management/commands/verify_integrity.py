import hashlib
import json
import time
from contextlib import nullcontext
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from edm.core.models import Blob,Snapshot,Document
from edm.core.storage import verify
from edm.core.services import canonical,audit
from edm.core.gate import gate

class Command(BaseCommand):
    help='Verify referenced bytes and snapshots; --record appends an operational audit result.'
    def add_arguments(self,parser):parser.add_argument('--record',action='store_true',help='Record status for the administrator operations page')
    def handle(self,*args,**options):
        count=0;errors=[];start=time.monotonic();record=options.get('record',False)
        if record and (settings.RUNTIME/'maintenance.lock').exists():raise CommandError('正在备份维护，稍后再登记完整性检查')
        with gate() if record else nullcontext():
            if record and (settings.RUNTIME/'maintenance.lock').exists():raise CommandError('正在备份维护，稍后再登记完整性检查')
            for blob in Blob.objects.all().iterator():
                try:verify(blob);count+=1
                except Exception as e:errors.append({'blob':str(blob.pk),'error':str(e)})
            for snap in Snapshot.objects.all().iterator():
                if hashlib.sha256(canonical(snap.manifest)).hexdigest()!=snap.sha256:errors.append({'snapshot':str(snap.pk),'error':'hash mismatch'})
            for d in Document.objects.exclude(current_release=None).select_related('current_release__revision'):
                if d.current_release.revision.document_id!=d.pk:errors.append({'document':str(d.pk),'error':'wrong current release'})
            from edm.engineering.integrity import inspect_engineering
            engineering=inspect_engineering();errors.extend(engineering['errors'])
            from edm.manufacturing.integrity import inspect_manufacturing
            manufacturing=inspect_manufacturing();errors.extend(manufacturing['errors'])
            from edm.core.extension_integrity import inspect_extensions
            extensions=inspect_extensions();errors.extend(extensions['errors'])
            from edm.core.issue_integrity import inspect_issues
            issues=inspect_issues();errors.extend(issues['errors'])
            from edm.core.title_blocks.integrity import inspect_titles
            titles=inspect_titles();errors.extend(titles['errors'])
            if record:audit(None,'integrity.failed' if errors else 'integrity.completed','vault',
                            checked_blobs=count,error_count=len(errors),seconds=round(time.monotonic()-start,3))
        self.stdout.write(json.dumps({'checked_blobs':count,'errors':errors,'recorded':record,'engineering':engineering,'manufacturing':manufacturing,'extensions':extensions,'drawing_issues':issues,'title_blocks':titles},ensure_ascii=False))
        if errors:raise CommandError('完整性检查未通过')
