"""Copy a verified point independently from its local schedule and retention."""
from datetime import timedelta,datetime
import json
import time
from deployment.backup_target import components, write_json
from . import backup_center as b, backup_external as external

ERRORS={'base':'增量来源不可用，将用本机恢复点重新建立基准', 'offline':'目标盘未挂载或设备身份已改变，请检查飞牛挂载',
        'mount':'检测到挂载变化，请重新核对目标卷',
        'space':'目标空间不足，请至少额外保留 512 MiB',
        'directory':'目录含链接或同名文件，请更改目录',
        'permission':'目标只读或没有权限，请检查共享及目录权限',
        'checksum':'外部副本回读校验不符，请检查目标盘',
        'collision':'目标文件已存在且不一致，未覆盖',
        'invalid':'目录或加密包无效'}


def spool():
    root=b.directory('backup-center')/'transfer'
    if root.resolve()!=root:
        raise b.Stop('传输目录异常')
    root.mkdir(mode=0o777 if b.os.name=='nt' else 0o700,exist_ok=True)
    return root


def catalog():
    path=spool()/'roots.json'
    if not path.is_file() or time.time()-path.stat().st_mtime>110:
        return None
    return json.loads(path.read_text('utf8'))


def location(data):
    folder='/'.join(components(data.get('folder')))
    root=next((x for x in catalog() or [] if x['id']==data.get('root')),None)
    if not root:
        raise b.Conflict('找不到该目标，请检查飞牛复制服务和挂载状态后刷新')
    return dict(root=root['id'],folder=folder,path=root['base']+'/'+folder,remote=root['remote'])


def summary(s):
    from .backup_activity import monitor
    r=s.get('replica',{})
    roots=catalog()
    queue=r.get('pending',{})
    return dict(external=external.summary(s,r.get('target')),roots=roots or [],online=roots is not None,active=r.get('target'),scan=r.get('scan'),
                monitor=monitor(s),monitor_revision=s.get('monitor_revision',0),
                available=any(x['id']==(r.get('target') or {}).get('root') for x in roots or []),
                pending=len(queue),retry=min(queue.values(),default=None),failure=r.get('failure'),
                last=r.get('last'),probe=r.get('probe'),revision=r.get('revision',0))


def configure(s,user,op,data):
    r=s.setdefault('replica',{})
    if data.get('revision')!=r.get('revision',0):
        raise b.Conflict('存储设置已更新，请刷新')
    if op in ('external_policy','external_lock'):
        return external.change(s,user,op,data)
    if op=='replica_off':
        for k in ('replica','cleanup'):
            s.get('backup_faults',{}).pop(k,None)
        b.audit(user,'backup.replica.disabled','replica',pending=len(r.get('pending',{})))
        s['replica']=dict(revision=r.get('revision',0)+1)
        return
    if op in ('probe_target','enable_target','scan_target','receive_target'):
        target=location(data)
        job=b.make_job(op,user=user,target=target)
        if op=='receive_target':
            scan=r.get('scan') or {}
            entry=next((x for x in scan.get('rows',[]) if x['stamp']==data.get('stamp')),None)
            if not entry or scan['target']!=target:
                raise b.Conflict('来源已变化，请重新扫描')
            b.ensure_space(2*entry['size'])
            job['entry']=entry
    elif op=='replicate':
        key=data.get('point')
        b.point(key)
        meta=s['points'].get(key,{})
        if not meta.get('hash') or meta.get('bad') or not r.get('target'):
            raise b.Conflict('请先启用外部路径并校验恢复点')
        job=b.make_job(op,key,user,target=r['target'],hash=meta['hash'])
    else:
        raise ValueError('操作无效')
    if user:
        job['auth']=user.get_session_auth_hash()
    b.audit(user,'backup.web.request',job['point'],operation=op,job=job['id'],destination=job['target']['path'])
    s['job']=job


def enqueue(s,key):
    r=s.get('replica',{})
    if r.get('target'):
        r.setdefault('pending',{})[key]=b.now().isoformat()
        b.WAKE.set()


def next_job(s):
    r=s.get('replica',{})
    if not r.get('target'):
        return
    for key,at in r.get('pending',{}).items():
        if datetime.fromisoformat(at)<=b.now():
            job=b.make_job('replicate',key,target=r['target'],hash=s['points'][key]['hash'])
            if key in r.get('pending_auto',{}):
                job['retry_automatic']=r['pending_auto'][key]
            return job


def send(j):
    root=spool()
    dest=j['target']
    if not any(x['id']==dest['root'] for x in catalog() or []):
        raise b.Stop('复制服务离线或目标挂载不可用，未写入其他位置')
    ident=j['id']
    packet=dict(id=ident,root=dest['root'],folder=dest['folder'],op='probe')
    payload=root/(ident+'.edmbak')
    request=root/'request.json'
    response=root/(ident+'.json')
    try:
        if j['action']=='scan_target':
            packet.update(op='scan')
        if j['action']=='receive_target':
            packet.update(op='receive',**j['entry'])
        if j['action']=='replicate':
            key=j['point']
            b.progress('正在核验本地恢复点并生成独立加密包')
            m,sha=b.check(key,j['hash'])
            external.prepare(j,m,sha,payload,packet)
        if j['user'] and b.admin(j['user']).get_session_auth_hash()!=j['auth']:
            raise b.Stop('管理员身份变化，请重新验证')
        b.progress('正在读取指定目录' if packet['op'] in ('scan','receive') else '正在等待飞牛写入并回读校验')
        write_json(request,packet)
        deadline=time.monotonic()+(48*3600 if payload.exists() or packet['op']=='receive' else 90)
        while not response.exists():
            if time.monotonic()>deadline or time.time()-request.stat().st_mtime>240:
                raise b.Stop('飞牛复制服务未及时响应，请核查目标状态')
            time.sleep(0.5)
        reply=json.loads(response.read_text('utf8'))
        if not reply['ok']:
            if packet.get('base') and reply['error'] in ('base','checksum','storage'):
                j['invalid_base']=True
            raise b.Stop(ERRORS.get(reply['error'],'目标读写失败，请核对磁盘或网络共享'))
        if packet['op']=='scan':
            j['scan']=dict(target=dest,rows=reply['rows'],at=b.now().isoformat())
            return f"已找到 {len(reply['rows'])} 份加密包，最多显示 50 份"
        if packet['op']=='receive':
            from .backup_packages import unpack
            if b.admin(j['user']).get_session_auth_hash()!=j['auth']:
                raise b.Stop('登录信息变化，请重新验证')
            (root/(ident+'.incoming')).rename(b.directory('backup-center')/(ident+'.upload'))
            return unpack(j)
        if payload.exists() and reply['sha']!=packet['sha']:
            raise b.Stop(ERRORS['checksum'])
        j['receipt']=dict(path=dest['path'],at=b.now().isoformat(),free=reply['free'])
        if payload.exists():
            j['receipt'].update(point=key,filename=reply['name'],size=packet.get('logical',packet['size']),sha=reply['sha'],
                                mode=j['external']['mode'],sent=packet['size'],reused=reply.get('reused',0),linked=reply.get('linked',0))
            j['removed']=reply.get('removed',[])
            if len(j['removed'])!=len(j.get('candidates',[])):
                return '新副本已校验，过期清理未完成，请检查外部目录和文件完整性'
            return '外部加密副本已回读校验，清理 '+str(len(j['removed']))+' 份过期自动副本'
        if j['user'] and b.admin(j['user']).get_session_auth_hash()!=j['auth']:
            raise b.Stop('管理员身份变化，未保存路径')
        return '目录测试通过，已启用外部副本' if j['action']=='enable_target' else '目标目录新建、写入和回读校验通过，设置未改变'
    finally:
        request.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
        payload.unlink(missing_ok=True)
        (root/(ident+'.incoming')).unlink(missing_ok=True)


def finish(s,j,ok,message):
    op=j['action']
    r=s.setdefault('replica',{})
    if op in ('scan_target','receive_target'):
        if ok and op=='scan_target':
            r['scan']=j['scan']
        return
    if op=='replicate':
        external.finish(s,j,ok)
        key=j['point']
        queue=r.setdefault('pending',{})
        if ok:
            r['last']=j['receipt']
            s['points'][key]['copy']=j['receipt']
            queue.pop(key,None)
            r.get('pending_auto',{}).pop(key,None)
            if not queue or (r.get('failure') or {}).get('point')==key:
                r.pop('failure',None)
        else:
            r['failure']=dict(point=key,message=message,at=b.now().isoformat())
            r.setdefault('pending_auto',{})[key]=j.get('retry_automatic',not j['user'])
            queue[key]=(b.now()+timedelta(minutes=15)).isoformat()
    elif ok:
        if op=='enable_target':
            if r.get('target')!=j['target']:
                for k in ('replica','cleanup'):
                    s.get('backup_faults',{}).pop(k,None)
                r=s['replica']=dict(target=j['target'],revision=r.get('revision',0)+1)
            else:
                r['revision']+=1
        r['probe']=j['receipt']
