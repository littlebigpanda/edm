"""Commission a new backup center once. All subsequent edits go through the admin UI."""
import json
import os
from uuid import uuid4
from django.core.management.base import BaseCommand, CommandError
from edm.core import backup_center as b


class Command(BaseCommand):
    help='仅首次部署使用。通过网页服务创建首份备份，校验通过后启用每日计划。'

    def add_arguments(self,parser):
        parser.add_argument('--time',required=True)

    def handle(self,*args,**options):
        plan=b.policy({**b.DEFAULT,'enabled':True,'time':options['time']})
        root=b.directory('backup-center')
        state=b.state()
        if (root/'state.json').exists() or (b.settings.RUNTIME/'maintenance.lock').exists():
            raise CommandError('已存在设置或正在维护，请通过网页管理')
        state['job']=b.make_job('auto',initial=plan,mode=plan['mode'],note='首次部署校验')
        temp=root/(uuid4().hex+'.tmp')
        try:
            with temp.open('x',encoding='utf8') as out:
                json.dump(state,out,ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            os.link(temp,root/'state.json')
        finally:
            temp.unlink(missing_ok=True)
        self.stdout.write('首份自动备份已提交，验证通过后才会启用计划。')
