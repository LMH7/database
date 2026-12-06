from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import ValidationError
from village.backup import restore_backup,verify_backup
class Command(BaseCommand):
    help='校验并恢复本地备份。替换数据必须先停止服务，再明确确认。'
    def add_arguments(self,p):
        p.add_argument('file');p.add_argument('--confirm-replace',action='store_true');p.add_argument('--verify-only',action='store_true')
    def handle(self,*args,**opts):
        try:
            if opts['verify_only']:self.stdout.write(str(verify_backup(opts['file'])))
            else:restore_backup(opts['file'],opts['confirm_replace']);self.stdout.write('已恢复；请核验人口统计、附件、历史记录后再启动业务。')
        except ValidationError as e:raise CommandError('; '.join(e.messages))
