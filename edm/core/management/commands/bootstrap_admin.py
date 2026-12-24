"""Initialize an empty production instance without demonstration data or passwords."""
from pathlib import Path
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction,connection
from edm.core.models import Profile
from edm.core.services import audit
from edm.core.gate import gate

class Command(BaseCommand):
    help='Create the first system administrator. Reads a protected password file and prints no secret.'
    def add_arguments(self,parser):
        parser.add_argument('--username',required=True)
        parser.add_argument('--name',required=True)
        parser.add_argument('--password-file',required=True)
    def handle(self,*args,**options):
        username=options['username'].strip();name=options['name'].strip()
        if not username or len(username)>150 or not name or len(name)>150:raise CommandError('账号与姓名长度无效')
        path=Path(options['password_file']).resolve()
        if not path.is_file() or path.stat().st_size>1024:raise CommandError('初始密码文件不存在或过大')
        password=path.read_text(encoding='utf-8-sig').rstrip('\r\n')
        user=User(username=username,first_name=name)
        try:
            UnicodeUsernameValidator()(username)
            if not 12<=len(password)<=128:raise ValidationError('初始密码长度须为 12—128')
            validate_password(password,user)
        except ValidationError as exc:raise CommandError('；'.join(exc.messages)) from None
        with gate(),transaction.atomic():
            with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock(872103819)')
            if Profile.objects.exists() or User.objects.filter(username=username).exists():
                raise CommandError('仅允许初始化空账号库；已有实例请由管理员维护账号')
            user.set_password(password);user.save()
            Profile.objects.create(user=user,role='admin',must_change_password=True)
            audit(user,'account.bootstrap',user.pk)
        self.stdout.write('首位管理员已创建；首次登录必须改密。请妥善交付并按制度清理初始密码文件。')
