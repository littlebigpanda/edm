import hashlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from datetime import datetime,timezone
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import connection
from edm.core.models import Blob
from edm.core.storage import verify,path_for,file_digest
from edm.core.gate import gate
from edm.core.services import audit

class Command(BaseCommand):
    stealth_options=('backup_files',)
    help='Consistent DB + referenced blobs + key backup under a global write barrier.'
    def add_arguments(self,parser):
        parser.add_argument('--without-local-profile',action='store_true',help='Omit the optional Windows host database profile for an independent instance');parser.add_argument('--output',required=True);parser.add_argument('--pg-bin',default=str(settings.BASE_DIR/'.tools/pgsql/bin'))
    def handle(self,*args,**options):
        target=Path(options['output']).resolve()
        if target.exists():raise CommandError('备份目标已存在；请选择新的恢复点目录')
        flag=settings.RUNTIME/'maintenance.lock'
        start=time.monotonic()
        try:
            with flag.open('x',encoding='utf-8') as marker: marker.write('backup')
        except FileExistsError: raise CommandError('已处于维护状态，请先核实其他任务')
        try:
            with gate(exclusive=True):
                manifest=self.write_locked(target,start,**options)
            self.stdout.write(json.dumps({'backup':str(target),'files':len(manifest['files']),'seconds':manifest['seconds']},ensure_ascii=False))
        except Exception as error:
            # Leave partial destination for diagnostics. No manifest means not a valid recovery point.
            try:audit(None,'backup.failed',target.name[:100],target=str(target),error_type=type(error).__name__)
            except Exception:pass
            raise
        finally:flag.unlink(missing_ok=True)

    def write_locked(self,target,start,**options):
        # Caller owns the exclusive advisory lock and maintenance marker.
        if os.name=='nt':target.mkdir(parents=True)
        else:target.mkdir(parents=True,mode=0o700)
        audit(None,'backup.started',target.name[:100],target=str(target))
        db=settings.DATABASES['default'];env=os.environ.copy();env['PGPASSWORD']=db['PASSWORD']
        binary=str(Path(options['pg_bin'])/('pg_dump.exe' if os.name=='nt' else 'pg_dump'))
        from scripts.restore_watch import run
        run([binary,'-h',db['HOST'],'-p',str(db['PORT']),'-U',db['USER'],'-d',db['NAME'],'-Fc','-f',str(target/'database.dump')],env=env).check_returncode()
        files={}
        reuse=options.get('backup_files')
        for blob in Blob.objects.all().iterator():
            verify(blob);relative=f'vault/{str(blob.pk)[:2]}/{blob.pk}';dest=target/relative;dest.parent.mkdir(parents=True,exist_ok=True)
            if reuse is None:
                shutil.copyfile(path_for(blob),dest)
            else:
                reuse.put(path_for(blob),dest,blob.sha256,blob.size)
            files[relative]={'sha256':blob.sha256,'size':blob.size}
        (target/'secret.key').write_text(settings.SECRET_KEY,encoding='utf-8')
        for name in ['database.dump','secret.key']:files[name]={'sha256':file_digest(target/name),'size':(target/name).stat().st_size}
        counts={}
        with connection.cursor() as c:
            for table in connection.introspection.table_names():
                if table.startswith(('core_','engineering_','manufacturing_','auth_','django_')):
                    c.execute(f'SELECT count(*) FROM {connection.ops.quote_name(table)}');counts[table]=c.fetchone()[0]
        for name in ['requirements.lock','package-lock.json']:
            if (settings.BASE_DIR/name).exists():shutil.copyfile(settings.BASE_DIR/name,target/name);files[name]={'sha256':file_digest(target/name),'size':(target/name).stat().st_size}
        # Keep the exact application and built browser assets needed for an offline restore.
        with zipfile.ZipFile(target/'application.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for directory in ['edm','scripts','web/src','web/dist','docs','deployment']:
                for path in (settings.BASE_DIR/directory).rglob('*'):
                    if path.is_file() and '__pycache__' not in path.parts and path.suffix!='.pyc':archive.write(path,path.relative_to(settings.BASE_DIR).as_posix())
            for name in ['manage.py','requirements.lock','package.json','package-lock.json','Dockerfile','compose.yaml','web/tsconfig.json','README.md','AGENT.md','AGENTS.md']:
                archive.write(settings.BASE_DIR/name,name)
        configuration={'allowed_hosts':settings.ALLOWED_HOSTS,'https_cookies':settings.SESSION_COOKIE_SECURE,
            'demo_mode':settings.DEMO_MODE,'trial_mode':settings.EDM_TRIAL_MODE,
            'title_block_auto':settings.EDM_TITLE_BLOCK_AUTO,'ocr_language':settings.EDM_OCR_LANGUAGE,
            'ocr_engine':settings.EDM_OCR_ENGINE,'processing_limits':settings.EDM_PROCESSING.public(),
            'trusted_proxy':bool(settings.SECURE_PROXY_SSL_HEADER),'csrf_trusted_origins':settings.CSRF_TRUSTED_ORIGINS,
            'max_file_bytes':settings.MAX_FILE_BYTES,'timezone':settings.TIME_ZONE,
            'erp_integration_enabled':settings.ERP_INTEGRATION_ENABLED,
            'enterprise_approvals_enabled':settings.ENTERPRISE_APPROVALS_ENABLED,
            'paper_copies_enabled':settings.PAPER_COPIES_ENABLED,
            'role_pilot_enabled':settings.EDM_ROLE_PILOT_ENABLED,
            'ocr_enabled':os.environ.get('EDM_OCR_ENABLED','0')=='1',
            'execution_reminders_enabled':settings.EXECUTION_REMINDERS_ENABLED,
            'issue_reminders_enabled':settings.ISSUE_REMINDERS_ENABLED,
            'approval_reminders_enabled':settings.APPROVAL_REMINDERS_ENABLED,
            'distribution_reminders_enabled':settings.DISTRIBUTION_REMINDERS_ENABLED,
            'database':{k:db[k] for k in ['HOST','PORT','NAME','USER']},'secret_key_file':'secret.key'}
        (target/'configuration.json').write_text(json.dumps(configuration,ensure_ascii=False,indent=2),encoding='utf-8')
        for name in ['application.zip','configuration.json']:files[name]={'sha256':file_digest(target/name),'size':(target/name).stat().st_size}
        if (settings.BASE_DIR/'.env').exists():
            shutil.copyfile(settings.BASE_DIR/'.env',target/'deployment.env');files['deployment.env']={'sha256':file_digest(target/'deployment.env'),'size':(target/'deployment.env').stat().st_size}
        local_profile=settings.BASE_DIR/'.tools/m4-local-database.json'
        if local_profile.exists() and not options['without_local_profile']:
            # This optional development profile contains credentials, like deployment.env.
            # Keep it inside the protected recovery set; never print its contents.
            shutil.copyfile(local_profile,target/'local-database.json')
            files['local-database.json']={'sha256':file_digest(target/'local-database.json'),'size':(target/'local-database.json').stat().st_size}
        manifest={'schema':'rt.backup/1','created_at':datetime.now(timezone.utc).isoformat(),'files':files,'row_counts':counts,
            'seconds':round(time.monotonic()-start,3),'database':db['NAME'],'mode':'maintenance + shared/exclusive PostgreSQL advisory barrier'}
        with connection.cursor() as cursor:
            cursor.execute('select pg_database_size(current_database())')
            manifest['database_bytes']=cursor.fetchone()[0]
        manifest['backup_mode']='incremental' if reuse is not None else 'full'
        if reuse is not None:
            manifest['dedup']=reuse.stats()
        (target/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        audit(None,'backup.completed',target.name[:100],target=str(target),files=len(files),seconds=manifest['seconds'])
        return manifest
