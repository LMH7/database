"""Native Windows install helper. Never overwrites existing databases/roles."""
import os
import secrets
from pathlib import Path
import psycopg
from psycopg import sql

root=Path(__file__).resolve().parent.parent
if (root/'.env').exists():raise SystemExit('已有.env，保留现有配置。')
password=secrets.token_urlsafe(32)
port=int(os.environ.get('VILLAGE_SETUP_DB_PORT','5432'))
with psycopg.connect(host='127.0.0.1',port=port,dbname='postgres',user='postgres',password=os.environ['VILLAGE_SETUP_ADMIN_PASSWORD'],autocommit=True) as conn:
    if conn.execute("SELECT 1 FROM pg_roles WHERE rolname='zhaoxing'").fetchone() or conn.execute("SELECT 1 FROM pg_database WHERE datname='zhaoxing'").fetchone():
        raise SystemExit('检测到已有zhaoxing账号或数据库。请使用已有.env连接；本脚本不会重设密码或覆盖数据。')
    conn.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}').format(sql.Identifier('zhaoxing'),sql.Literal(password)))
    conn.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier('zhaoxing'),sql.Identifier('zhaoxing')))
addresses=list(dict.fromkeys(['localhost','127.0.0.1',os.environ.get('VILLAGE_SETUP_SERVER_ADDRESS','127.0.0.1')]))
with (root/'.env').open('x',encoding='utf-8') as f:
    f.write(f'DB_ENGINE=postgresql\nDB_HOST=127.0.0.1\nDB_PORT={port}\nDB_NAME=zhaoxing\nDB_USER=zhaoxing\nDB_PASSWORD={password}\nALLOWED_HOSTS={",".join(addresses)}\nDEBUG=0\n')
print('已创建专用数据库与最小权限账号，连接信息保存在本机.env中。')
