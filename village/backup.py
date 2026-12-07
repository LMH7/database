import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
import uuid
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
from datetime import datetime
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection,transaction
from .services import audit

def pg_command(tool,args,input_data=None):
    db=settings.DATABASES['default'];env=os.environ.copy();env['PGPASSWORD']=db['PASSWORD']
    exe=shutil.which(tool)
    if not exe and os.name=='nt':
        candidate=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'PostgreSQL'/'17'/'bin'/f'{tool}.exe'
        if candidate.is_file():exe=str(candidate)
    if exe:cmd=[exe,'-h',db['HOST'],'-p',str(db['PORT']),'-U',db['USER'],'-d',db['NAME'],*args]
    elif os.getenv('DB_BACKUP_CONTAINER'):
        cmd=['docker','exec','-i','-e','PGPASSWORD='+db['PASSWORD'],os.environ['DB_BACKUP_CONTAINER'],tool,'-U',db['USER'],'-d',db['NAME'],*args]
    else:raise ValidationError('未找到PostgreSQL客户端。请安装pg_dump/psql或配置DB_BACKUP_CONTAINER。')
    result=subprocess.run(cmd,input=input_data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=180)
    if result.returncode:raise ValidationError('数据库备份/恢复失败，请检查连接和客户端版本。'+result.stderr.decode('utf-8',errors='replace')[:400])
    return result.stdout

def _acquire_lock(mode):
    lock=settings.DATA_DIR/'maintenance.lock'
    payload=json.dumps({'mode':mode,'pid':os.getpid()})
    try:
        with lock.open('x',encoding='utf-8') as handle:
            try:handle.write(payload)
            except BaseException:
                handle.close();lock.unlink(missing_ok=True);raise
    except FileExistsError:raise ValidationError('已有备份或维护操作正在执行。' if mode=='backup' else '已有维护操作正在运行。')
    return lock

def _create_local_backup(actor=None):
    settings.BACKUP_ROOT.mkdir(parents=True,exist_ok=True)
    lock=_acquire_lock('backup')
    tmp_dest=None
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
            tmp_dest=settings.BACKUP_ROOT/f'.{name}.{uuid.uuid4().hex}.tmp'
            with zipfile.ZipFile(tmp_dest,'w',zipfile.ZIP_DEFLATED) as out:
                def add(path,key):
                    payload=path.read_bytes();manifest['files'][key]=hashlib.sha256(payload).hexdigest();out.writestr(key,payload)
                add(temp/database_name,database_name)
                if settings.MEDIA_ROOT.exists():
                    for p in settings.MEDIA_ROOT.rglob('*'):
                        if p.is_file() and not p.is_symlink():add(p,'uploads/'+p.relative_to(settings.MEDIA_ROOT).as_posix())
                out.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            tmp_dest.replace(dest);tmp_dest=None
            audit(actor,'完成本地备份',reason=name)
            return dest
    finally:
        if tmp_dest:tmp_dest.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)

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
    lock=_acquire_lock('restore')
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

def write_json(path,value):
    staging=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    staging.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    staging.replace(path)

def backup_config():
    path=settings.DATA_DIR/'backup-config.json'
    if path.exists():
        try:return json.loads(path.read_text(encoding='utf-8'))
        except (ValueError,OSError):raise ValidationError('备份设置文件无法读取，请到数据备份页面重新配置。')
    return {'mirror_path':os.getenv('BACKUP_MIRROR_DIR','')}

def configure_backup(path,actor):
    raw=path.strip()
    if raw:
        target=Path(raw)
        if not target.is_absolute():raise ValidationError('请输入服务器上的绝对目录，或内网共享目录。')
        resolved=target.resolve()
        if resolved.is_relative_to(settings.BASE_DIR.resolve()) or resolved.is_relative_to(settings.BACKUP_ROOT.resolve()):
            raise ValidationError('副本不能放在本项目或本地备份目录内，请选择独立设备上的目录。')
        if not target.is_dir():raise ValidationError('目录不存在或当前服务账号无权访问，请先连接移动硬盘或内网共享目录。')
    write_json(settings.DATA_DIR/'backup-config.json',{'mirror_path':raw})
    (settings.DATA_DIR/'backup-mirror-status.json').unlink(missing_ok=True)
    audit(actor,'配置离线备份副本',reason='副本目录：'+(raw or '未配置'))

def replicate_backup(path,actor=None):
    destination=backup_config().get('mirror_path','')
    status={'at':datetime.now().isoformat(timespec='seconds'),'source':path.name,'destination':destination,'ok':False}
    if not destination:
        status['error']='尚未配置异机或移动硬盘副本。'
    else:
        temporary=None
        try:
            folder=Path(destination)
            if not folder.is_dir():raise OSError('副本目录不可用，请检查设备连接、共享目录和服务账号权限。')
            verify_backup(path)
            target=folder/path.name
            temporary=target.with_suffix('.'+uuid.uuid4().hex+'.copying')
            shutil.copyfile(path,temporary)
            # Hash with explicitly closed file handles before renaming on Windows.
            with path.open('rb') as original,temporary.open('rb') as copied:
                if hashlib.file_digest(original,'sha256').digest()!=hashlib.file_digest(copied,'sha256').digest():
                    raise OSError('副本哈希校验失败。')
            verify_backup(temporary);temporary.replace(target);status['ok']=True;status['error']=''
            audit(actor,'离线备份副本校验成功',reason=path.name)
        except (OSError,ValidationError) as exc:
            status['error']='；'.join(exc.messages) if isinstance(exc,ValidationError) else str(exc)
            if temporary:
                try:temporary.unlink(missing_ok=True)
                except OSError:pass
            audit(actor,'离线备份副本失败',reason=status['error'][:500])
    write_json(settings.DATA_DIR/'backup-mirror-status.json',status)
    return status

def create_backup(actor=None):
    path=_create_local_backup(actor)
    replicate_backup(path,actor)
    return path

def backup_files():
    settings.BACKUP_ROOT.mkdir(parents=True,exist_ok=True)
    return sorted(settings.BACKUP_ROOT.glob('village-*.zip'),key=lambda p:p.stat().st_mtime,reverse=True)

def backup_status():
    paths=backup_files();latest=paths[0] if paths else None
    try:config=backup_config()
    except ValidationError:config={'mirror_path':''}
    path=settings.DATA_DIR/'backup-mirror-status.json'
    try:mirror=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    except (ValueError,OSError):mirror={}
    age=(datetime.now().timestamp()-latest.stat().st_mtime)/3600 if latest else None
    mirror_good=bool(latest and mirror.get('ok') and mirror.get('source')==latest.name and mirror.get('destination')==config.get('mirror_path'))
    return {'latest':latest.name if latest else '', 'last_at':datetime.fromtimestamp(latest.stat().st_mtime) if latest else None,
            'local_ok':age is not None and age<36,'mirror_ok':mirror_good,'mirror':mirror,
            'mirror_path':config.get('mirror_path',''),'protected':mirror_good and age is not None and age<36}
