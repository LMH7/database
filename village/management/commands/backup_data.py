from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import ValidationError
from village.backup import create_backup
class Command(BaseCommand):
    help='本地一致性备份数据库、全部附件及数据库内的模板配置'
    def handle(self,*args,**opts):
        try:self.stdout.write(str(create_backup()))
        except ValidationError as e:raise CommandError('; '.join(e.messages))
