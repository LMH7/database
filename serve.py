"""Local WSGI server with a separate scheduler subprocess. No development server in deployment."""
import argparse
import os
import subprocess
import sys
from pathlib import Path
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--host',default='127.0.0.1');parser.add_argument('--port',type=int,default=8000);parser.add_argument('--no-scheduler',action='store_true');opts=parser.parse_args()
    from config.wsgi import application
    from waitress import serve
    worker=None
    if not opts.no_scheduler:worker=subprocess.Popen([sys.executable,str(Path(__file__).with_name('manage.py')),'schedule_tasks','--loop'],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        print(f'Village platform http://{opts.host}:{opts.port}',flush=True)
        serve(application,host=opts.host,port=opts.port,threads=8,max_request_body_size=55*1024*1024)
    finally:
        if worker:worker.terminate();worker.wait(timeout=10)
