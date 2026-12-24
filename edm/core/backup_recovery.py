"""Staged recovery. Never execute a dump against an existing database."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
import time
from contextlib import contextmanager
from uuid import uuid4
import psycopg
from psycopg import sql
from django.conf import settings
from django.db import connections
from . import backup_center as b
from .gate import gate
from .storage import path_for, verify
from .models import Blob
from .services import audit

PROTECT={'core_profile','core_grant','core_scope','core_company','core_department',
         'core_configuration','core_configurationrevision','core_release','core_approval',
         'core_snapshot','core_voidrequest','core_documentvoiddecision','django_migrations'}
EPHEMERAL={'django_session','core_workerstatus','core_auditevent','core_loginattempt'}


def connect(db):
    cfg=settings.DATABASES['default']
    return psycopg.connect(dbname=db,host=cfg['HOST'],port=cfg['PORT'],user=cfg['USER'],
                           password=cfg['PASSWORD'],connect_timeout=6)


def signature(db,table,expr='to_jsonb(t)',suffix=''):
    query=sql.SQL("select sha256(convert_to(({})::text,'UTF8')) as h from public.{} t {} order by h").format(
        sql.SQL(expr),sql.Identifier(table),sql.SQL(suffix))
    h=hashlib.sha256()
    with db.cursor() as cur:
        for row in cur.stream(query):
            h.update(row[0])
    return h.hexdigest()


def snapshot(db):
    tables=[r[0] for r in db.execute("select tablename from pg_tables where schemaname='public' order by 1")]
    values={}
    for table in tables:
        if table not in EPHEMERAL:
            values[table]=signature(db,table,"to_jsonb(t)-'last_login'" if table=='auth_user' else 'to_jsonb(t)')
    values['published']=signature(db,'core_document','jsonb_build_array(id,current_release_id)','where current_release_id is not null')
    values['privacy']=signature(db,'core_auditevent','to_jsonb(t)',"where action='trial.privacy.removal'")
    values['bootstrap']=signature(db,'core_auditevent','to_jsonb(t)',"where action='account.bootstrap'")
    return values


def privacy(db):
    # This edition only supports a clean installation with its own bootstrap audit.
    markers=db.execute("select count(*) from core_auditevent where action='trial.privacy.removal'").fetchone()[0]
    created=db.execute("select count(*) from core_auditevent where action='account.bootstrap' and result='ok'").fetchone()[0]
    if settings.EDM_TRIAL_MODE or settings.DEMO_MODE or markers or created != 1:
        raise b.Stop('站点模式或首次建库记录不符，请使用原站配套版本检查备份。')


def db_name():
    return settings.DATABASES['default']['NAME']


def discard(stage):
    import shutil
    db,folder=targets(stage['token'])
    if not folder.is_dir() or folder.resolve()!=folder:
        raise b.Stop('隔离目录异常')
    origin=json.loads((folder/'restore-origin.json').read_text('utf8'))
    if origin['database']!=db or origin['manifest_sha256']!=stage['hash']:
        raise b.Stop('隔离库凭据不匹配')
    with connect('postgres') as control:
        control.autocommit=True
        if control.execute('select oid from pg_database where datname=%s',[db]).fetchone()!=(stage['oid'],):
            raise b.Stop('隔离库身份不符')
        control.execute(sql.SQL('drop database {}').format(sql.Identifier(db)))
    shutil.rmtree(folder)


def targets(token):
    if not re.fullmatch('[a-f0-9]{32}',token):
        raise b.Stop('隔离编号无效')
    name='edm_restore_web_'+token
    if name==db_name():
        raise b.Stop('隔离目标与现库冲突')
    return name,b.directory('isolated')/token


def inspect(key,token,mode,prepared=None):
    db,folder=targets(token)
    if folder.resolve()!=folder:
        raise b.Stop('隔离目录异常')
    from scripts.restore_watch import run
    p=run([sys.executable,'scripts/restore_instance.py','--mode',mode,'--compatible-073',
                      '--backup',str(b.point(key)),'--database',db,'--runtime',str(folder),
                      '--pg-bin',b.pg_bin(),*(['--prepared'] if prepared else [])],cwd=settings.BASE_DIR)
    if p.returncode or not json.loads(p.stdout)['passed']:
        raise b.Stop('隔离库还原或完整性检查失败，原站未切换，请核对数据库权限与文件')
    if prepared:
        import shutil
        shutil.rmtree(prepared)
    return db,folder


def proof(db):
    with connect(db_name()) as live,connect(db) as staged:
        for c in (live,staged):
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            privacy(c)
        a,z=snapshot(live),snapshot(staged)
        changed=sorted(k for k in a.keys()|z.keys() if a.get(k)!=z.get(k))
        blocked=any(k in PROTECT|{'published','privacy','bootstrap'} or k.startswith(('auth_','engineering_','manufacturing_','core_approval')) for k in changed)
        def counts(c):
            return list(c.execute('select (select count(*) from auth_user),(select count(*) from core_grant),(select count(*) from core_document),(select count(*) from core_blob)').fetchone())
        return dict(live=counts(live),restored=counts(staged),changes=changed,
                    allowed=not blocked and a.keys()==z.keys(),
                    fingerprint=hashlib.sha256(json.dumps([a,z],sort_keys=True).encode()).hexdigest(),
                    oid=staged.execute('select oid from pg_database where datname=current_database()').fetchone()[0])


@contextmanager
def maintenance():
    flag=settings.RUNTIME/'maintenance.lock'
    with flag.open('x') as f:
        f.write('restore')
    try:
        yield
    finally:
        flag.unlink(missing_ok=True)


def fill_missing(folder,m):
    # Only fill absent immutable UUIDs already referenced by the live catalog.
    import tempfile
    import shutil
    restored=0
    for blob in Blob.objects.all().iterator():
        target=path_for(blob)
        if target.exists():
            continue
        relative=target.relative_to(settings.RUNTIME).as_posix()
        if m['files'].get(relative)!={'size':blob.size,'sha256':blob.sha256}:
            continue
        if target.resolve()!=target or target.is_symlink():
            raise b.Stop('文件库路径异常')
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=settings.RUNTIME/'tmp',delete=False) as f:
            tmp=Path(f.name)
        try:
            shutil.copyfile(folder/relative,tmp)
            if b.digest(tmp)!=blob.sha256:
                raise b.Stop('待补回文件摘要不符')
            os.link(tmp,target)
            verify(blob)
            restored+=1
        finally:
            tmp.unlink(missing_ok=True)
    return restored


def prepare_stage(db,oid):
    # Keep every live audit row, including anonymous privacy events. Never revive sessions.
    with connect(db_name()) as live,connect(db) as stage:
        if stage.execute("select oid from pg_database where datname=current_database()").fetchone()[0]!=oid:
            raise b.Stop('隔离库身份已变化')
        last=stage.execute('select coalesce(max(id),0) from core_auditevent').fetchone()[0]
        if signature(live,'core_auditevent',suffix='where id<='+str(int(last)))!=signature(stage,'core_auditevent'):
            raise b.Stop('审计历史不一致，拒绝切换')
        with live.cursor().copy(sql.SQL('copy (select * from core_auditevent where id>{} order by id) to stdout').format(sql.Literal(last))) as src:
            with stage.cursor().copy('copy core_auditevent from stdin') as dst:
                for chunk in src:
                    dst.write(chunk)
        stage.execute("select setval(pg_get_serial_sequence('core_auditevent','id'),max(id)) from core_auditevent")
        stage.execute('delete from django_session')
        stage.execute('delete from core_loginattempt')
        with live.cursor().copy('copy core_loginattempt to stdout') as src:
            with stage.cursor().copy('copy core_loginattempt from stdin') as dst:
                for chunk in src:
                    dst.write(chunk)
        stage.execute("select setval(pg_get_serial_sequence('core_loginattempt','id'),coalesce(max(id),1)) from core_loginattempt")
        if signature(live,'core_auditevent')!=signature(stage,'core_auditevent'):
            raise b.Stop('审计移交不完整')


def swap(db,oid,archive):
    # Transactional rename on a third connection. Never force-disconnect clients.
    connections.close_all()
    with connect('postgres') as control:
        control.execute("set local lock_timeout='3s'")
        if control.execute('select oid from pg_database where datname=%s',[db]).fetchone()!=(oid,):
            raise b.Stop('隔离库已变化')
        for old,new in [(db_name(),archive),(db,db_name())]:
            control.execute(sql.SQL('alter database {} rename to {}').format(sql.Identifier(old),sql.Identifier(new)))


def activate(j,stage,db,folder,m):
    if not stage['allowed']:
        raise b.Stop('账号、权限、正式发布或受保护的业务记录存在差异，禁止切换')
    archive='edm_prior_'+uuid4().hex
    with maintenance():
        with gate(exclusive=True):
            user=b.admin(j['user'])
            if user.get_session_auth_hash()!=j['auth']:
                raise b.Stop('账号已变化，请重新验证')
            fresh=proof(db)
            if fresh['fingerprint']!=stage['fingerprint'] or fresh['oid']!=stage['oid'] or not fresh['allowed']:
                raise b.Stop('核对后业务数据发生变化，请重新隔离恢复')
            with connect(db_name()) as live,connect(db) as staged:
                for c in [live,staged]:
                    if c.execute("""select exists(select 1 from core_titlecapture where status in ('RUNNING','PENDING'))
                      or exists(select 1 from core_previewjob where status in ('RUNNING','PENDING'))
                      or exists(select 1 from core_textindexfile where status='RUNNING')
                      or exists(select 1 from engineering_drawingjob where status='RUNNING')
                      or exists(select 1 from core_document where lock_owner_id is not null)""").fetchone()[0]:
                        raise b.Stop('现库或恢复库仍有检出、识别或转换任务')
            # Refuse a switch if any missing file still needs explicit repair.
            b.progress('建立并验证切换前恢复点')
            safety=b.create('before','切换前自动保护',under_gate=True)
            for name,v in m['files'].items():
                if name.startswith('vault/'):
                    file=settings.RUNTIME/name
                    if file.resolve()!=file or not file.is_file() or b.digest(file)!=v['sha256']:
                        raise b.Stop('目标所需原件与当前文件库不一致，请先核查补件')
            audit(user,'backup.activate.prepare',j['point'],previous=archive,safety=safety)
            prepare_stage(db,stage['oid'])
        # Idle workers close their previous connection before the next loop.
        time.sleep(4)
        swap(db,stage['oid'],archive)
        with b.LOCK:
            s=b.state()
            s.update(stage=None,previous=archive)
            b.save(s)
    return '切换完成，旧库及切换前备份已保留，请重新登录'


def recover(j,m,sha):
    op,key=j['action'],j['point']
    if op=='restore':
        token=uuid4().hex
        from .backup_staging import prepare
        cached=prepare(key,m,sha)
        b.progress('正在新库还原数据库、验证文件和比较业务数据')
        db,folder=inspect(key,token,'restore',cached)
        stage=proof(db)
        stage.update(point=key,token=token,at=b.now().isoformat(),hash=sha)
        with b.LOCK:
            s=b.state()
            s['stage']=stage
            b.save(s)
        return '已在新库还原，现库未变，请核对差异'
    stage=b.state()['stage']
    if not stage or stage['token']!=j['token'] or stage['point']!=key or stage['hash']!=sha:
        raise b.Stop('隔离结果已过期')
    db,folder=inspect(key,stage['token'],'verify')
    if op=='repair':
        with maintenance(),gate(exclusive=True):
            user=b.admin(j['user'])
            if user.get_session_auth_hash()!=j['auth']:
                raise b.Stop('账号已变化，请重新验证')
            with connect(db) as staged:
                privacy(staged)
            count=fill_missing(folder,m)
            audit(user,'backup.files.recovered',key,count=count)
        return '已补回 '+str(count)+' 个缺失文件，未改写已有原件'
    if op=='activate':
        return activate(j,stage,db,folder,m)
    raise b.Stop('操作无效')
