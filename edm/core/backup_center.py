"""One durable control file per data volume. Only the web service runs the executor."""
import io
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connections
from django.utils.crypto import constant_time_compare
from scripts.recovery_verification import verify_backup, digest
from .access import can
from .models import AuditEvent, Blob
from .backup_dedup import BackupFiles, mode
from .services import audit, Conflict, Forbidden

CST = timezone(timedelta(hours=8))
DEFAULT = dict(enabled=False, time='02:00', daily=7, weekly=4, monthly=12,mode='incremental')
LOCK = threading.RLock()
WAKE = threading.Event()
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}')
KINDS = {'manual':'手动', 'auto':'自动', 'before':'切换前', 'import':'导入'}
ACTIONS = {'manual':'手动备份','auto':'自动备份','check':'校验','restore':'隔离恢复',
           'scan_target':'扫描来源','receive_target':'从存储卷导入','probe_target':'测试目录','enable_target':'启用外部备份','replicate':'外部副本',
           'activate':'切换恢复库','export':'加密导出','import':'导入备份','repair':'补回缺失文件','selective':'指定附件修复','drill':'恢复演练'}


class Stop(Exception):
    """Message safe to show to the operator."""


def now():
    return datetime.now(CST)


def directory(name):
    path = settings.RUNTIME / name
    if path.resolve() != path or path.is_symlink():
        raise Stop('备份目录异常，请检查存储位置')
    path.mkdir(mode=0o777 if os.name=="nt" else 0o700, exist_ok=True)
    return path


def state():
    path = directory('backup-center')/'state.json'
    if not path.exists():
        return dict(policy=DEFAULT.copy(), points={}, revision=0, job=None, recent=[])
    s=json.loads(path.read_text('utf8'))
    # Existing 0.73 plans keep their execution time, day marker and retention.
    s['policy'].setdefault('mode','incremental')
    return s


def save(s):
    root = directory('backup-center')
    tmp = root/(uuid4().hex+'.tmp')
    try:
        with tmp.open('x', encoding='utf8') as out:
            json.dump(s, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, root/'state.json')
    finally:
        tmp.unlink(missing_ok=True)


def admin(pk):
    user = User.objects.select_related('profile').filter(pk=pk, is_active=True).first()
    if not user or not can(user,'manage') or user.profile.must_change_password:
        raise Forbidden()
    return user


def policy(data):
    if type(data) != dict or type(data.get('enabled')) != bool or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', str(data.get('time'))):
        raise ValueError('请设置每日执行时间')
    for k,limit in [('daily',90),('weekly',52),('monthly',36)]:
        if type(data.get(k)) != int or not (1 if k=='daily' else 0) <= data[k] <= limit:
            raise ValueError('保留数量应为日 1–90、周 0–52、月 0–36')
    result={**{k:data[k] for k in DEFAULT if k!='mode'},'mode':mode(data.get('mode','full'))}
    for k in ('monthly_full','monthly_drill'):
        if k in data:
            if type(data[k])!=bool:
                raise ValueError('月度选项无效')
            result[k]=data[k]
    return result


def next_run(s):
    p=s['policy']
    if not p['enabled']:
        return None
    current=now()
    hour,minute=map(int,p['time'].split(':'))
    at=current.replace(hour=hour,minute=minute,second=0,microsecond=0)
    if s.get('done')==at.date().isoformat() or at < datetime.fromisoformat(s['enabled_at']):
        at+=timedelta(days=1)
    if s.get('retry'):
        at=max(at,datetime.fromisoformat(s['retry']))
    return at


def point(key):
    if not isinstance(key,str) or not NAME.fullmatch(key):
        raise ValueError('无效的备份编号')
    root=directory('restorepoints')/key
    if root.resolve()!=root or not root.is_dir() or root.is_symlink():
        raise ValueError('恢复点不存在或已移走')
    return root


def inventory(s):
    rows=[]
    for root in directory('restorepoints').iterdir():
        if not root.is_dir() or root.is_symlink() or not NAME.fullmatch(root.name):
            continue
        key=root.name
        meta=s['points'].get(key,{})
        row=dict(id=key,kind=KINDS.get(meta.get('kind'),'升级 / 历史'),locked=meta.get('locked',True),
                 managed=meta.get('kind') in ('manual','auto','import'),note=meta.get('note',''),
                 checked=meta.get('checked'),size=0,at='',status='未完成',mode='full',shared=0,reused=0)
        try:
            path=point(key)/'manifest.json'
            if path.is_symlink():
                continue
            m=json.loads(path.read_text('utf8'))
            counts=m['row_counts']
            if m.get('backup_mode')=='incremental' and meta.get('kind')!='import':
                stats=m['dedup']
                row.update(mode='incremental',shared=stats['shared_bytes'],reused=stats['shared_files'])
            stamp=datetime.fromisoformat(m['created_at']).astimezone(CST)
            from .backup_staging import estimate
            vault_size,db_size=estimate(m)
            row.update(at=stamp.isoformat(),size=sum(v['size'] for v in m['files'].values()),
                       vault_size=vault_size,db_size=db_size,
                       files=counts['core_blob'],docs=counts['core_document'],users=counts['auth_user'],
                       status='待校验' if not meta.get('hash') else
                       ('已校验' if digest(path)==meta['hash'] and not meta.get('bad') else '校验异常'))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            pass
        row['copy']=meta.get('copy')
        row['pending']=key in s.get('replica',{}).get('pending',{})
        rows.append(row)
    return sorted(rows,key=lambda r:r['at'],reverse=True)


def overview(user=None):
    from . import backup_activity as activity
    from .backup_replica import summary
    from .backup_staging import database_free
    with LOCK:
        s=state()
        activity.refresh(s)
        disk=shutil.disk_usage(settings.RUNTIME)
        rows=inventory(s)
        latest=AuditEvent.objects.filter(action='backup.completed').order_by('-pk').first()
        return dict(policy=s['policy'],revision=s['revision'],next=next_run(s),items=rows,replica=summary(s),
                    alerts=activity.visible(s,user) if user else [],logs=activity.logs(s,user,rows) if user else [],
                    free=disk.free,db_free=database_free(),total=disk.total,last=latest.created_at if latest else None,
                    job=public(s['job']),recent=s['recent'],stage=s.get('stage'),
                    export=s.get('export'),drill=s.get('drill'),retry=s.get('retry'),online=running())


def public(job):
    return {k:job[k] for k in ('id','label','point','at','status','message','done','total') if k in job} if job else None


def make_job(op, key='', user=None, **data):
    return dict(id=uuid4().hex,action=op,label=ACTIONS[op],point=key,at=now().isoformat(),
                user=user.pk if user else None,status='等待执行',**data)


def new_id(kind):
    return 'web-'+kind+'-'+now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:8]


def pg_bin():
    return str(settings.BASE_DIR/'.tools/pgsql/bin' if os.name=='nt' else Path('/usr/local/bin'))


def check(key, expected=None):
    root=point(key)
    if expected and digest(root/'manifest.json')!=expected:
        raise Stop('备份清单已变化，请保留现场并核查')
    try:
        m,proof=verify_backup(root,settings.BASE_DIR,allow_073=True)
    except ValueError as exc:
        if '应用' in str(exc) or '源码' in str(exc):
            raise Stop('应用版本或资源不一致，请使用备份配套版本隔离核查') from exc
        raise Stop('文件校验失败，请检查恢复点完整性') from exc
    if not constant_time_compare((root/'secret.key').read_bytes(),settings.SECRET_KEY.encode()):
        raise Stop('备份和当前站点密钥不匹配')
    if expected and proof['manifest_sha256']!=expected:
        raise Stop('校验期间备份发生变化')
    return m,proof['manifest_sha256']


def record(key, sha, **meta):
    with LOCK:
        s=state()
        s['points'].setdefault(key,{}).update(hash=sha,checked=now().isoformat(),bad=False,**meta)
        save(s)


def ensure_space(size):
    if shutil.disk_usage(settings.RUNTIME).free < size + 512*1024**2:
        raise Stop('可用空间不足，须另留至少 512 MiB，请检查数据卷')


def create(kind,note='',under_gate=False,backup_mode='full'):
    from .management.commands.backup_edm import Command
    from django.db.models import Sum
    reuse=None
    if mode(backup_mode)=='incremental' and not under_gate and kind in ('manual','auto'):
        reuse=BackupFiles()
        for old,meta in reversed(list(state()['points'].items())):
            if meta.get('mode')=='incremental' and meta.get('kind') in ('manual','auto') and not meta.get('bad'):
                try:
                    reuse.index(point(old),meta['hash'])
                except (OSError,ValueError,KeyError) as exc:
                    raise Stop('已有增量备份清单异常，请先核查或改用全量备份') from exc
        estimate=reuse.estimate(Blob.objects.values_list('sha256','size').iterator())
    else:
        estimate=Blob.objects.aggregate(size=Sum('size'))['size'] or 0
    ensure_space(estimate+128*1024**2)
    key=new_id(kind)
    target=directory('restorepoints')/key
    if under_gate:
        Command().write_locked(target, time.monotonic(), pg_bin=pg_bin(),without_local_profile=True)
    else:
        call_command('verify_integrity',stdout=io.StringIO())
        call_command('backup_edm',output=str(target),pg_bin=pg_bin(),without_local_profile=True,
                     backup_files=reuse,stdout=io.StringIO())
    manifest,sha=check(key)
    from .backup_staging import estimate
    total=sum(x['size'] for x in manifest['files'].values())
    with LOCK:
        s=state()
        s.update(backup_estimate=total,database_estimate=estimate(manifest)[1])
        s['points'][key]=dict(hash=sha,checked=now().isoformat(),bad=False,kind=kind,locked=kind=='before',
                              note=note,mode='incremental' if reuse else 'full',bytes=total,files=manifest['row_counts']['core_blob'])
        save(s)
    return key


def expired(rows,p):
    # Keep the newest representative of each of the last N distinct calendar buckets.
    buckets={k:set() for k in ('daily','weekly','monthly')}
    for row in rows:
        if row['kind']!='自动' or row['locked'] or row.get('pending') or row['status']!='已校验':
            continue
        day=datetime.fromisoformat(row['at']).date()
        keep=False
        for k,token in zip(buckets,(day,day.isocalendar()[:2],(day.year,day.month))):
            if len(buckets[k])<p[k] and token not in buckets[k]:
                buckets[k].add(token)
                keep=True
        if not keep:
            yield row['id']


def remove(s,key,user=None):
    if key in s.get('replica',{}).get('pending',{}):
        raise Conflict('外部副本尚未完成，请先补传或停用该目标')
    meta=s['points'].get(key,{})
    if meta.get('locked',True) or meta.get('kind') not in ('manual','auto','import') or not key.startswith('web-'+meta['kind']+'-'):
        raise Conflict('此恢复点受保护，不能删除')
    if any((s.get(k) or {}).get('point')==key for k in ('stage','export')):
        raise Conflict('请先处理关联的隔离库或下载包')
    if not any(r['id']!=key and r['status']=='已校验' and r['kind']!='导入' for r in inventory(s)):
        raise Conflict('至少保留一个其他已校验的本站备份')
    root=point(key)
    if any(f.is_symlink() for f in root.rglob('*')):
        raise Conflict('恢复点含链接，停止清理')
    audit(user,'backup.remove',key)
    # Unlink only this point's files. Shared bytes survive until the last link is gone.
    shutil.rmtree(root)
    del s['points'][key]


def progress(message):
    with LOCK:
        s=state()
        s['job'].update(message=message,done=0,total=0)
        save(s)


def execute(j):
    op,key=j['action'],j['point']
    user=admin(j['user']) if j['user'] else None
    if user and not constant_time_compare(user.get_session_auth_hash(),j['auth']):
        raise Stop('账号已变化，请重新验证')
    if op in ('replicate','probe_target','enable_target','scan_target','receive_target'):
        from .backup_replica import send
        return send(j)
    if op in ('auto','manual'):
        progress('检查原件并生成一致性备份，期间会短暂停写')
        method=mode(j.get('mode','full'))
        key=create(op,j.get('note',''),backup_mode=method)
        j['point']=key
        with LOCK:
            from .backup_replica import enqueue
            s=state()
            if s.get('replica',{}).get('target'):
                enqueue(s,key)
                save(s)
        if op=='auto' and not j.get('initial'):
            with LOCK:
                s=state()
                rows=inventory(s)
                if any(r['status']=='校验异常' and r['managed'] for r in rows):
                    return '自动备份已校验。历史备份校验异常，暂停过期清理'
                for old in expired(rows,s['policy']):
                    if all((s.get(k) or {}).get('point')!=old for k in ('stage','export')):
                        remove(s,old)
                save(s)
        return ('增量' if method=='incremental' else '全量')+'备份已生成，完整数据库、文件及应用校验通过'
    if op=='selective':
        from .backup_maintenance import repair
        return repair(j)
    if op=='import':
        from .backup_packages import unpack
        return unpack(j)
    progress('正在逐项校验备份文件和应用版本')
    m,sha=check(key,j.get('hash'))
    record(key,sha)
    if op=='check':
        return '全部文件、程序版本和清单校验通过'
    if op=='drill':
        from .backup_maintenance import drill
        return drill(j,m,sha)
    admin(user.pk)
    if op not in ('repair','activate','restore'):
        ensure_space(sum(v['size'] for v in m['files'].values()))
    if op=='export':
        from .backup_packages import pack
        return pack(key,m,j)
    from .backup_recovery import recover
    return recover(j,m,sha)


def tick(allow_schedule=True):
    from . import backup_replica as replica, backup_activity as activity
    with LOCK:
        s=state()
        due=next_run(s)
        if allow_schedule and not s['job'] and due and due<=now():
            month=now().strftime('%Y-%m')
            full=s['policy'].get('monthly_full') and s.get('last_full')!=month
            s['job']=make_job('auto',mode='full' if full else s['policy']['mode'])
        if allow_schedule and not s['job'] and s.get('drill_pending') and not s.get('stage'):
            key=s.pop('drill_pending')
            if key in s['points'] and s['policy']['enabled'] and s['policy'].get('monthly_drill'):
                s['job']=make_job('drill',key,hash=s['points'][key]['hash'])
        if allow_schedule and not s['job']:
            s['job']=replica.next_job(s)
        j=s['job']
        if not j:
            if s.get('backup_faults',{}).pop('service',None):
                activity.update(s)
                save(s)
            return
        interrupted=j['status']!='等待执行'
        if not j['user'] and j['action'] in ('auto','replicate'):
            prior=next((row for row in s.get('logs',[]) if row.get('action')==j['action']
                        and (j['action']=='auto' or row['point']==j['point'])),None)
            if prior and prior['status']=='失败':
                j['retry_of']=prior['id']
        j['status']='执行中'
        save(s)
    op=j['action']
    code=''
    try:
        if interrupted and op in ('replicate','probe_target','enable_target','scan_target','receive_target'):
            root=replica.spool()
            for file in ('request.json',j['id']+'.json',j['id']+'.edmbak',j['id']+'.incoming'):
                (root/file).unlink(missing_ok=True)
        if interrupted and op in ('export','import') and (s.get('export') or {}).get('id')!=j['id']:
            # These private work directories never contain published points.
            root=directory('backup-center')
            for name in (j['id']+'.edmset','incoming-'+j['id']):
                temp=root/name
                if re.fullmatch('[0-9a-f]{32}',j['id']) and temp.is_dir() and temp.resolve()==temp:
                    shutil.rmtree(temp)
        if interrupted or (op!='auto' and now()-datetime.fromisoformat(j['at'])>timedelta(minutes=5)):
            raise Stop('任务中断或等待超时，请核查记录后重新提交')
        message=execute(j)
        success=True
    except Exception as exc:
        message,code=activity.errors(exc)
        success=False
    with LOCK:
        s=state()
        if op=='import' and j.get('resumable') and success:
            s['upload']=None
        if op=='drill' and success:
            s['drill']=j['report']
            if not j['user']:
                s['last_scheduled_drill']=now().strftime('%Y-%m')
        if op=='auto':
            if success:
                if j.get('mode')=='full':
                    s['last_full']=now().strftime('%Y-%m')
                if s['policy'].get('monthly_drill') and s.get('last_scheduled_drill')!=now().strftime('%Y-%m'):
                    s['drill_pending']=j['point']
                if j.get('initial'):
                    s.update(policy=policy(j['initial']),enabled_at=now().isoformat(),revision=s['revision']+1)
                s.update(done=now().date().isoformat(),retry=None)
            elif not j.get('initial'):
                s['retry']=(now()+timedelta(minutes=15)).isoformat()
        if op=='check' and not success:
            s['points'].setdefault(j['point'],{})['bad']=True
        if op in ('replicate','probe_target','enable_target','scan_target','receive_target'):
            replica.finish(s,j,success,message)
        j.update(message=message,status='成功' if success else '失败')
        activity.record(s,j,success,code)
        s['recent']=([public(j)]+s['recent'])[:20]
        s['job']=None
        save(s)
    if j.get('candidates'):
        audit(None,'backup.external.cleanup' if len(j.get('deleted',[]))==len(j['candidates']) else 'backup.external.cleanup.failed',
              j['id'],deleted=j.get('deleted',[]),candidates=j['candidates'])
    action='backup.'+('schedule' if op=='auto' else 'web.'+op)
    audit(User.objects.filter(pk=j['user']).first() if j['user'] else None,
          action+('.completed' if success else '.failed'),j['point'],job=j['id'],
          **({'destination':j['target']['path'],'file':j.get('receipt',{}).get('filename','')} if 'target' in j else {}))


_thread=None


def running():
    return bool(_thread and _thread.is_alive())


def serve_jobs():
    import logging
    # Give an image upgrade time to finish both read-only stability checks.
    ready=time.monotonic()+120
    while True:
        WAKE.wait(10)
        WAKE.clear()
        try:
            if not (settings.RUNTIME/'maintenance.lock').exists():
                tick(allow_schedule=time.monotonic()>=ready)
        except Exception as exc:
            logging.getLogger(__name__).error('Backup scheduler: %s',type(exc).__name__)
            try:
                from .backup_activity import scheduler_error
                scheduler_error(exc)
            except Exception as failure:
                logging.getLogger(__name__).error('Backup incident storage: %s',type(failure).__name__)
        finally:
            connections.close_all()


def start():
    global _thread
    # Production uses one multi-threaded Waitress web service per volume.
    if not running():
        from .backup_activity import observe_forever
        _thread=threading.Thread(target=serve_jobs,name='edm-backup',daemon=True)
        _thread.start()
        threading.Thread(target=observe_forever,name='edm-backup-monitor',daemon=True).start()
