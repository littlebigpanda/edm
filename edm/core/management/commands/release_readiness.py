"""Read-only deployment prerequisites; this is not a production acceptance certificate."""
import json
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand,CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from edm.core.models import AuditEvent, Profile

class Command(BaseCommand):
    help='Report production configuration blockers without changing business data.'
    def add_arguments(self,parser):
        parser.add_argument('--output')
        parser.add_argument('--report-only',action='store_true')
    def handle(self,*args,**options):
        executor=MigrationExecutor(connection)
        pending=executor.migration_plan(executor.loader.graph.leaf_nodes())
        backup=AuditEvent.objects.filter(action='backup.completed').order_by('-pk').first()
        backup_event=AuditEvent.objects.filter(action__in=['backup.completed','backup.failed','backup.schedule.failed','backup.schedule.completed']).order_by('-pk').first()
        integrity=AuditEvent.objects.filter(action__in=['integrity.completed','integrity.failed']).order_by('-pk').first()
        created=AuditEvent.objects.filter(action='account.bootstrap',result='ok').count()
        checks=[
            ('debug_disabled',not settings.DEBUG,'关闭调试模式'),
            ('trial_mode_disabled',not settings.EDM_TRIAL_MODE,'正式环境关闭试用模式'),
            ('demo_mode_disabled',not settings.DEMO_MODE,'正式环境关闭演示模式'),
            ('account_bootstrap',created==1,'需要独立建库的首位管理员记录'),
            ('https_enabled',settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE,'配置实际 HTTPS 入口及安全 Cookie'),
            ('hosts_explicit',bool(settings.ALLOWED_HOSTS) and not {'*','testserver'}.intersection(settings.ALLOWED_HOSTS),'正式允许主机须明确，移除通配与测试主机'),
            ('schema_current',not pending,'应用与数据库迁移须配套'),
            ('administrator_available',Profile.objects.filter(role='admin',user__is_active=True).exists(),'需要至少一个可用管理员'),
            ('backup_recent',bool(backup and backup.created_at>=timezone.now()-timedelta(hours=24) and backup_event.action not in {'backup.failed','backup.schedule.failed'}),'需要最近 24 小时内成功备份记录且没有后续失败（试点阈值）'),
            ('integrity_recent',bool(integrity and integrity.action=='integrity.completed' and integrity.created_at>=timezone.now()-timedelta(hours=24)),'需要最近成功的完整性登记'),
        ]
        report={'schema':'rt.release-readiness/1','at':timezone.now().isoformat(),'configuration_ready':all(p for _,p,_ in checks),
            'checks':[{'id':key,'passed':passed,'requirement':message} for key,passed,message in checks],
            'external_acceptance_required':['browser_business_workflow','representative_CAD_files','independent_backup_and_restore','target_hardware_network_and_TLS','company_roles_and_policies'],
            'note':'此工具只检查当前配置与记录，不替代功能、真实浏览器、恢复或目标环境验收。'}
        value=json.dumps(report,ensure_ascii=False,indent=2)
        if options.get('output'):
            path=Path(options['output']);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(value,encoding='utf-8')
        self.stdout.write(value)
        if not report['configuration_ready'] and not options['report_only']:raise CommandError('上线前配置检查未通过')
