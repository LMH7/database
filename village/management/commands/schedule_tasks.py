import time
import json
from datetime import datetime
from django.core.management.base import BaseCommand
from django.db import connections
from django.conf import settings
from village.services import generate_tasks
from village.backup import create_backup,backup_status,backup_files,replicate_backup,write_json
class Command(BaseCommand):
    help='补齐周期任务；--loop 每60秒检查，每日自动备份一次（本地文件记录）。'
    def add_arguments(self,p):p.add_argument('--loop',action='store_true')
    def handle(self,*args,**opts):
        state=settings.DATA_DIR/'scheduler.json'
        stop_flag=settings.DATA_DIR/'scheduler.stop'
        while True:
            if opts['loop'] and stop_flag.exists():break
            try:
                if not (settings.DATA_DIR/'maintenance.lock').exists():
                    count=generate_tasks();self.stdout.write(f'周期任务新增 {count}')
                    last=json.loads(state.read_text(encoding='utf-8')) if state.exists() else {}
                    today=datetime.now().date().isoformat()
                    if opts['loop'] and last.get('last_backup')!=today:
                        backup=create_backup();write_json(state,{'last_backup':today,'path':str(backup)})
                    elif opts['loop']:
                        status=backup_status()
                        if status['mirror_path'] and not status['mirror_ok']:
                            files=backup_files()
                            if files:replicate_backup(files[0])
            except Exception as exc:
                self.stderr.write(f'定时检查失败：{exc}')
                with (settings.DATA_DIR/'scheduler-error.log').open('a',encoding='utf-8') as f:
                    f.write(f'{datetime.now().isoformat()} {exc}\n')
            finally:connections.close_all()
            if not opts['loop']:break
            for _ in range(60):
                if stop_flag.exists():return
                time.sleep(1)
