"""Retire only closed/expired chunk directories; never touch the vault or ledger."""
import json
import shutil
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from edm.core.models import UploadSession,Document
from edm.core.services import audit
from edm.core.gate import gate

class Command(BaseCommand):
    help='List old closed/expired upload chunks; --apply removes only those staged directories.'
    def add_arguments(self,parser):
        parser.add_argument('--days',type=int,default=7);parser.add_argument('--apply',action='store_true')
    def handle(self,*args,**options):
        if not 1<=options['days']<=365:raise CommandError('暂存保留天数限 1—365')
        cutoff=timezone.now()-timedelta(days=options['days']);result=[]
        root=(settings.RUNTIME/'uploads').resolve()
        if options['apply'] and (settings.RUNTIME/'maintenance.lock').exists():raise CommandError('正在备份维护，稍后清理')
        with gate():
            if options['apply'] and (settings.RUNTIME/'maintenance.lock').exists():raise CommandError('正在备份维护，稍后清理')
            candidates=UploadSession.objects.filter(created_at__lt=cutoff).filter(Q(status__in=['ABORTED','COMMITTED'])|Q(expires__lt=cutoff))
            for identity in candidates.values_list('pk',flat=True).iterator():
                with transaction.atomic():
                    document_id=UploadSession.objects.values_list('document_id',flat=True).get(pk=identity)
                    Document.objects.select_for_update().get(pk=document_id)
                    session=UploadSession.objects.select_for_update().get(pk=identity)
                    if session.status=='OPEN' and session.expires>=cutoff:continue
                    target=root/str(session.pk)
                    if target.is_symlink() or not target.resolve().is_relative_to(root) or target.resolve()==root:
                        raise CommandError('暂存路径边界异常，已停止')
                    if not target.exists():continue
                    # Refuse reparse/symlink entries instead of traversing them.
                    entries=list(target.rglob('*'))
                    if any(path.is_symlink() or not path.resolve().is_relative_to(target.resolve()) for path in entries):raise CommandError('暂存目录含外部链接，已停止')
                    size=sum(path.stat().st_size for path in entries if path.is_file())
                    result.append({'session':str(session.pk),'bytes':size,'status':session.status})
                    if options['apply']:
                        shutil.rmtree(target)
                        audit(None,'upload.staging.cleaned',session.pk,bytes=size,retention_days=options['days'])
        self.stdout.write(json.dumps({'apply':options['apply'],'items':result,'vault_modified':False},ensure_ascii=False))
