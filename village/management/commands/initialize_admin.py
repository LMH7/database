import getpass
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import ValidationError
from village.models import User
from village.services import audit

class Command(BaseCommand):
    help='交互初始化书记账号，不在命令行暴露密码，不生成演示业务。'
    def handle(self,*args,**options):
        if User.objects.filter(username='secretary').exists():
            self.stdout.write('书记账号已存在，保留原密码。');return
        password=getpass.getpass('请设置书记初始密码（至少10位）：')
        confirm=getpass.getpass('请再输入一次：')
        if password!=confirm:raise CommandError('两次密码不一致。')
        try:validate_password(password)
        except ValidationError as exc:raise CommandError('；'.join(exc.messages))
        user=User.objects.create_user(username='secretary',password=password,display_name='村党委书记',position='党委书记',role='super',must_change_password=True)
        audit(None,'部署初始化书记账号',user)
        self.stdout.write('已创建secretary账号，首次登录须改密。没有生成演示数据。')
