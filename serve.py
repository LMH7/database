"""Local WSGI server with a separate scheduler subprocess. No development server in deployment."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--host',default='127.0.0.1');parser.add_argument('--port',type=int,default=8000);parser.add_argument('--no-scheduler',action='store_true');opts=parser.parse_args()
    from django.conf import settings
    from config.wsgi import application
    from waitress import serve
    stop_flag=settings.DATA_DIR/'scheduler.stop'
    stop_flag.unlink(missing_ok=True)
    worker=None
    if not opts.no_scheduler:worker=subprocess.Popen([sys.executable,str(Path(__file__).with_name('manage.py')),'schedule_tasks','--loop'],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        print(f'Village platform http://{opts.host}:{opts.port}',flush=True)
        serve(application,host=opts.host,port=opts.port,threads=8,max_request_body_size=55*1024*1024)
    finally:
        if worker:
            stop_flag.write_text('stop',encoding='utf-8')
            try:worker.wait(timeout=30)
            except subprocess.TimeoutExpired:
                worker.terminate();worker.wait(timeout=10)
                lock=settings.DATA_DIR/'maintenance.lock'
                if lock.exists():
                    try:
                        if json.loads(lock.read_text(encoding='utf-8')).get('pid')==worker.pid:lock.unlink(missing_ok=True)
                    except (ValueError,OSError):pass
            stop_flag.unlink(missing_ok=True)
