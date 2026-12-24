"""Durable backup events, job history and per-administrator acknowledgement."""
from datetime import datetime
import errno
import logging
import shutil
import threading
from uuid import uuid4

from . import backup_alerts, backup_center as b, backup_replica as replica, backup_retry
from .backup_staging import database_free

MAX_LOGS=500
FAULT={'auto':'auto','manual':'local','check':'integrity','drill':'drill','replicate':'replica'}
JOB_LABELS={v:k for k,v in b.ACTIONS.items()}
log=logging.getLogger(__name__)


def monitor(s):
    target=(s.get('replica') or {}).get('target')
    if target:
        return dict(root=target['root'],base=target['path'],remote=target.get('remote',False))
    return s.get('storage_watch')


def select_storage(s,user,root,revision):
    if (s.get('replica') or {}).get('target'):
        raise b.Conflict('外部同步正在使用当前目录，请先核对外部路径')
    if type(revision)!=int or revision!=s.get('monitor_revision',0):
        raise b.Conflict('监测设置已变化，请刷新后重新选择')
    if root=='':
        target=None
    else:
        match=next((row for row in replica.catalog() or [] if row.get('id')==root),None)
        if not match:
            raise b.Conflict('未发现指定存储，请核查挂载后重试')
        target=dict(root=match['id'],base=match['base'],remote=bool(match.get('remote')))
    if s.get('storage_watch')!=target:
        b.audit(user,'backup.monitor.change',root or 'off',read_only=True)
        s.update(storage_watch=target,monitor_revision=revision+1)
    update(s)


def errors(exc):
    """Do not expose command output, paths, environment or credentials to the browser."""
    if isinstance(exc,b.Stop):
        return str(exc)[:320],'operation_stopped'
    if isinstance(exc,b.Forbidden):
        return '管理员权限已变化，请重新登录核对。','permission_changed'
    if isinstance(exc,b.Conflict):
        return '任务条件已变化，请刷新后核对最新状态。','conflict'
    if isinstance(exc,FileNotFoundError):
        return '所需文件不存在，请检查原件和备份目录。','missing_file'
    if isinstance(exc,OSError):
        if exc.errno in (errno.ENOSPC,getattr(errno,'EDQUOT',-1)):
            return '存储空间或配额不足，请先释放空间。','storage_full'
        if exc.errno in (errno.EACCES,errno.EPERM,errno.EROFS):
            return '存储目录不可写，请检查挂载状态及权限。','storage_permission'
        return '存储读写失败，请检查文件、挂载和剩余容量。','storage_io'
    if isinstance(exc,(KeyError,ValueError)):
        return '备份文件或校验依据异常，请核对原恢复点。','invalid_input'
    return '任务未完成，请检查服务及存储状态，按任务编号核查。',type(exc).__name__[:64]


def migrate(s):
    if 'logs' in s:
        return
    s['logs']=[]
    for old in s.get('recent',[])[:20]:
        entry=b.public(old)
        if entry and entry.get('id') and entry.get('label'):
            entry['action']=JOB_LABELS.get(entry['label'],'legacy')
            entry['trigger']='历史'
            s['logs'].append(entry)
    if 'backup_faults' not in s:
        s['backup_faults']={k:True for k in backup_alerts._legacy_faults(s.get('recent',[]))}


def update(s,now=None):
    """Compute a fresh projection under the scheduler lock; no remote filesystem access."""
    current=now or b.now()
    target=monitor(s)
    state=s
    if not (s.get('replica') or {}).get('target'):
        state={**s,'replica':{'target':target}}
        faults=s.get('backup_faults')
        if faults is None:
            faults={k:True for k in backup_alerts._legacy_faults(s.get('recent',[]))}
        state['backup_faults']={k:v for k,v in faults.items() if k not in ('replica','cleanup')}
    try:
        roots=replica.catalog()
    except (OSError,ValueError):
        roots=None
    try:
        free=database_free()
    except (OSError,ValueError,KeyError):
        free=None
    observations=backup_alerts.evaluate(state,roots=roots,disk=shutil.disk_usage(b.settings.RUNTIME),db_free=free,now=current)
    changed=backup_alerts.reconcile(s,observations,current)
    if changed:
        known={item['id'] for item in s['backup_alerts'] if not item.get('resolved_at')}
        reads=s.get('alert_reads',{})
        s['alert_reads']={uid:[i for i in ids if i in known] for uid,ids in reads.items() if known.intersection(ids)}
    return changed


def read(s,user,ids):
    if not isinstance(ids,list) or not ids or len(ids)>100 or not all(isinstance(i,str) and len(i)==32 for i in ids):
        raise ValueError('请选择有效的备份提醒')
    valid={row['id'] for row in s.get('backup_alerts',[]) if not row.get('resolved_at')}
    if not set(ids)<=valid:
        raise b.Conflict('提醒状态已变化，请刷新后重新查看')
    reads=s.setdefault('alert_reads',{})
    uid=str(user.pk)
    new=set(ids)-set(reads.get(uid,[]))
    if new:
        b.audit(user,'backup.alert.read','alerts',alerts=sorted(new))
        reads[uid]=sorted(new|set(reads.get(uid,[])))


def visible(s,user):
    read_ids=set(s.get('alert_reads',{}).get(str(user.pk),[]))
    return [dict(item,read=bool(item.get('resolved_at')) or item['id'] in read_ids)
            for item in s.get('backup_alerts',[])]


def notices(user):
    with b.LOCK:
        s=b.state()
        refresh(s)
        live=[x for x in visible(s,user) if not x['resolved_at']]
        unread=[x for x in live if not x['read']]
        return dict(unread=len(unread),active=len(live),
                    title=(unread or live)[0]['title'] if live else '')


def logs(s,user,points=()):
    migrate(s)
    result=[]
    current=b.now()
    for item in s['logs'][:MAX_LOGS]:
        row={k:item[k] for k in ('id','action','label','at','finished_at','seconds','point','status',
                                'message','trigger','retry_of','mode') if k in item}
        detail=item.get('detail',{})
        row['detail']={k:detail[k] for k in ('operator','code','bytes','files','removed','skipped','sent','reused') if k in detail}
        if row['status']=='失败':
            job,reason=backup_retry.plan(s,item,user,now=current)
            row.update(retryable=job is not None,retry_reason=reason)
        result.append(row)
    # The controlled upgrade command runs outside the Web queue. Only show
    # maintenance events for present recovery points, never old host paths.
    keep=[p['id'] for p in points if p['id'].startswith('upgrade-')][:MAX_LOGS]
    if keep:
        events=b.AuditEvent.objects.filter(actor_id=None,object_id__in=keep,
            action__in=['backup.completed','backup.failed']).order_by('-pk')[:MAX_LOGS]
        for event in events:
            ok=event.action=='backup.completed'
            stamp=event.created_at.astimezone(b.CST).isoformat()
            detail={'operator':'系统'}
            if type(event.detail.get('files')) is int:
                detail['files']=event.detail['files']
            result.append(dict(id='maintenance-'+str(event.pk),label='升级保护备份',
                action='upgrade',mode='full',trigger='维护',status='成功' if ok else '失败',
                message='升级前已生成保护点' if ok else '升级前保护备份失败',
                point=event.object_id,at=stamp,finished_at=stamp,detail=detail,retryable=False,
                retry_reason='请通过统一升级流程核查'))
        result.sort(key=lambda row:row['at'],reverse=True)
    return result[:MAX_LOGS]


def retry(s,user,ident):
    migrate(s)
    item=next((entry for entry in s['logs'] if entry['id']==ident),None)
    if not item:
        raise b.Conflict('未找到该任务，请刷新日志')
    job,reason=backup_retry.plan(s,item,user,now=b.now())
    if not job:
        raise b.Conflict(reason)
    b.audit(user,'backup.retry.request',job['point'],job=job['id'],retry_of=ident,operation=job['action'])
    s['job']=job


def record(s,j,success,code=''):
    migrate(s)
    op=j['action']
    key=j['point']
    at=b.now()
    trigger='重试' if j.get('retry_of') else '手动' if j.get('user') else '自动'
    detail=dict(operator='管理员 #'+str(j['user']) if j.get('user') else '系统')
    if code:
        detail['code']=code
    if j.get('candidates'):
        detail.update(removed=len(j.get('deleted',[])),skipped=len(j['candidates'])-len(j.get('deleted',[])))
    if success and op in ('auto','manual','check','drill') and key:
        meta=s['points'].get(key,{})
        if 'bytes' in meta:
            detail.update(bytes=meta['bytes'],files=meta['files'])
    if success and op=='replicate':
        receipt=j['receipt']
        detail.update(sent=receipt['sent'],reused=receipt['reused'],bytes=receipt['size'])
    entry={k:j[k] for k in ('id','at','label','action','point','status','message','retry_of') if k in j}
    seconds=(at-datetime.fromisoformat(j['at'])).total_seconds()
    entry.update(trigger=trigger,detail=detail,finished_at=at.isoformat(),seconds=max(0,round(seconds,2)),
                 mode=(j.get('external') or {}).get('mode') or j.get('mode') or '',
                 context=backup_retry.context(j,s))
    s['logs']=([entry]+s['logs'])[:MAX_LOGS]
    faults=s.setdefault('backup_faults',{})
    if op in FAULT:
        kind=FAULT[op]
        if success:
            previous=faults.get(kind)
            if kind not in ('integrity','replica') or not isinstance(previous,dict) or previous.get('point')==key:
                faults.pop(kind,None)
        else:
            faults[kind]=dict(at=at.isoformat(),point=key,message=entry['message'])
    if op=='replicate' and success and j.get('candidates'):
        if detail.get('skipped'):
            faults['cleanup']=dict(at=at.isoformat(),point=key,message='清理未完成')
            s['logs'].insert(0,dict(id=uuid4().hex,label='外部备份清理',action='cleanup',trigger='自动',
                at=j['at'],finished_at=at.isoformat(),point=key,status='失败',
                message='副本已保存。部分旧副本未清理，请核查后等待下次安全清理。',detail=detail))
            del s['logs'][MAX_LOGS:]
        else:
            faults.pop('cleanup',None)
    if op=='replicate' and not (s.get('replica') or {}).get('pending'):
        faults.pop('replica',None)
    if op=='check':
        failed=next((k for k,m in s.get('points',{}).items() if m.get('bad')),None)
        if failed:
            faults['integrity']=dict(point=failed,at=at.isoformat(),message='备份校验异常')
        elif success:
            faults.pop('integrity',None)
    update(s,at)


def refresh(s):
    if update(s):
        try:
            b.save(s)
        except OSError as exc:
            # Keep reporting capacity even if the volume cannot persist a new incident.
            log.error('Backup alert write unavailable: %s',type(exc).__name__)


def observe():
    with b.LOCK:
        refresh(b.state())


def observe_forever():
    delay=threading.Event()
    while True:
        try:
            if not (b.settings.RUNTIME/'maintenance.lock').exists():
                observe()
        except Exception as exc:
            log.error('Backup observations unavailable: %s',type(exc).__name__)
        delay.wait(30)


def scheduler_error(exc):
    with b.LOCK:
        s=b.state()
        migrate(s)
        if s.get('backup_faults',{}).get('service'):
            return
        stamp=b.now().isoformat()
        message,code=errors(exc)
        s['backup_faults']['service']=dict(at=stamp,point='',message=message)
        s['logs']=([dict(id=uuid4().hex,at=stamp,finished_at=stamp,seconds=0,action='service',
                    label='备份调度服务',trigger='自动',point='',status='失败',message=message,
                    detail=dict(operator='系统',code=code))]+s['logs'])[:MAX_LOGS]
        update(s)
        b.save(s)
