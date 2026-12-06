import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
from datetime import datetime
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection,transaction
from .services import audit

def pg_command(tool,args,input_data=None):
    db=settings.DATABASES['default'];env=os.environ.copy();env['PGPASSWORD']=db['PASSWORD']
    if shutil.which(tool):cmd=[tool,'-h',db['HOST'],'-p',str(db['PORT']),'-U',db['USER'],'-d',db['NAME'],*args]
    elif os.getenv('DB_BACKUP_CONTAINER'):
        cmd=['docker','exec','-i','-e','PGPASSWORD='+db['PASSWORD'],os.environ['DB_BACKUP_CONTAINER'],tool,'-U',db['USER'],'-d',db['NAME'],*args]
    else:raise ValidationError('未找到PostgreSQL客户端。请安装pg_dump/psql或配置DB_BACKUP_CONTAINER。')
    result=subprocess.run(cmd,input=input_data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=180)
    if result.returncode:raise ValidationError('数据库备份/恢复失败，请检查连接和客户端版本。'+result.stderr.decode('utf-8',errors='replace')[:400])
    return result.stdout

def create_backup(actor=None):
    settings.BACKUP_ROOT.mkdir(parents=True,exist_ok=True)
    lock=settings.DATA_DIR/'maintenance.lock'
    try:
        handle=lock.open('x');handle.write('backup');handle.close()
    except FileExistsError:raise ValidationError('已有备份或维护操作正在执行。')
    try:
        # All mutation services cooperate with this lock through request middleware.
        # Take DB and attachment files while the application is in maintenance mode.
        with ExitStack() as stack, tempfile.TemporaryDirectory(prefix='zhaoxing-backup-') as td:
            if connection.vendor=='postgresql':
                stack.enter_context(transaction.atomic())
                tables=sorted(t for t in connection.introspection.table_names() if t.startswith('village_'))
                # Wait for in-flight writers, then block further DML during DB+file capture.
                with connection.cursor() as cursor:
                    cursor.execute('LOCK TABLE '+','.join(connection.ops.quote_name(t) for t in tables)+' IN SHARE MODE')
            temp=Path(td)
            if connection.vendor=='postgresql':
                database_name='database.sql';(temp/database_name).write_bytes(pg_command('pg_dump',['--no-owner','--no-privileges','--clean','--if-exists']))
            else:
                database_name='database.sqlite3'
                target=sqlite3.connect(temp/database_name)
                connection.ensure_connection();connection.connection.backup(target);target.close()
            manifest={'version':1,'engine':connection.vendor,'created_at':datetime.now().isoformat(),'database':database_name,'files':{}}
            name='village-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.zip';dest=settings.BACKUP_ROOT/name
            with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as out:
                def add(path,key):
                    payload=path.read_bytes();manifest['files'][key]=hashlib.sha256(payload).hexdigest();out.writestr(key,payload)
                add(temp/database_name,database_name)
                if settings.MEDIA_ROOT.exists():
                    for p in settings.MEDIA_ROOT.rglob('*'):
                        if p.is_file() and not p.is_symlink():add(p,'uploads/'+p.relative_to(settings.MEDIA_ROOT).as_posix())
                out.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            audit(actor,'完成本地备份',reason=name)
            return dest
    finally:lock.unlink(missing_ok=True)

def verify_backup(path):
    try:
        with zipfile.ZipFile(path) as z:
            manifest=json.loads(z.read('manifest.json'))
            for name,digest in manifest['files'].items():
                p=PurePosixPath(name)
                if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name:raise ValidationError('备份包含非法路径。')
                if hashlib.sha256(z.read(name)).hexdigest()!=digest:raise ValidationError('备份文件校验失败。')
            if manifest['database'] not in manifest['files']:raise ValidationError('备份缺少数据库。')
            return manifest
    except (zipfile.BadZipFile,KeyError,ValueError) as e:raise ValidationError('无效备份包。') from e

def restore_backup(path,confirm=False):
    if not confirm:raise ValidationError('必须显式确认替换当前数据库；请先停止业务服务并备份当前数据。')
    manifest=verify_backup(path)
    if manifest['engine']!=connection.vendor:raise ValidationError('备份与当前数据库类型不一致。')
    lock=settings.DATA_DIR/'maintenance.lock'
    try:
        with lock.open('x') as f:f.write('restore')
    except FileExistsError:raise ValidationError('已有维护操作正在运行。')
    try:
        with zipfile.ZipFile(path) as z:
            if connection.vendor=='postgresql':
                connection.close();pg_command('psql',['--set','ON_ERROR_STOP=on','--single-transaction'],z.read(manifest['database']))
            else:
                connection.close();dbpath=Path(settings.DATABASES['default']['NAME']);dbpath.write_bytes(z.read(manifest['database']))
            settings.MEDIA_ROOT.mkdir(parents=True,exist_ok=True)
            for name in manifest['files']:
                if name.startswith('uploads/'):
                    dest=settings.MEDIA_ROOT/Path(*PurePosixPath(name).parts[1:]);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(z.read(name))
        audit(None,'从本地备份恢复',reason=Path(path).name)
    finally:lock.unlink(missing_ok=True)
