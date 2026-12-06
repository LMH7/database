import time
import json
from datetime import datetime
from django.core.management.base import BaseCommand
from django.db import connections
from django.conf import settings
from village.services import generate_tasks
from village.backup import create_backup
class Command(BaseCommand):
    help='补齐周期任务；--loop 每60秒检查，每日自动备份一次（本地文件记录）。'
    def add_arguments(self,p):p.add_argument('--loop',action='store_true')
    def handle(self,*args,**opts):
        state=settings.DATA_DIR/'scheduler.json'
        while True:
            try:
                if not (settings.DATA_DIR/'maintenance.lock').exists():
                    count=generate_tasks();self.stdout.write(f'周期任务新增 {count}')
                    last=json.loads(state.read_text()) if state.exists() else {}
                    today=datetime.now().date().isoformat()
                    if opts['loop'] and last.get('last_backup')!=today:
                        backup=create_backup();state.write_text(json.dumps({'last_backup':today,'path':str(backup)}),encoding='utf-8')
            except Exception as exc:
                self.stderr.write(f'定时检查失败：{exc}')
                (settings.DATA_DIR/'scheduler-error.log').write_text(f'{datetime.now().isoformat()} {exc}\n',encoding='utf-8')
            finally:connections.close_all()
            if not opts['loop']:break
            time.sleep(60)
