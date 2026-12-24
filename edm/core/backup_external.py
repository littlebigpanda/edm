"""External policy and receipts are independent of the local point catalogue."""
from datetime import datetime
import hashlib
import json
import os
from scripts import backup_volumes as volumes, external_objects
from deployment.backup_target import write_json
from . import backup_center as b

DEFAULT=dict(mode='full',cleanup=False,daily=7,weekly=4,monthly=12)


def policy(data):
    if not isinstance(data,dict) or data.get('mode') not in ('full','incremental') or type(data.get('cleanup'))!=bool:
        raise ValueError('请选择外部备份方式和清理开关')
    for key,low,high in [('daily',1,365),('weekly',0,104),('monthly',0,120)]:
        if type(data.get(key))!=int or not low<=data[key]<=high:
            raise ValueError('外部保留数量应为日 1–365、周 0–104、月 0–120')
    return {k:data[k] for k in DEFAULT}


def catalog(s,dest):
    if not dest:
        return {}
    identity=hashlib.sha256((dest['root']+'\n'+dest['folder']).encode()).hexdigest()
    return s.setdefault('external_catalog',{}).setdefault(identity,{})


def receipts(s,dest):
    return catalog(s,dest).setdefault('copies',{})


def plan(s,dest,new=None):
    p=s.get('external_policy',DEFAULT)
    rows=list(receipts(s,dest).values())
    if new:
        rows.append(new)
    auto=[dict(id=x['id'],kind='自动',status='已校验',at=x['source_at'],locked=x['locked'] or
               s['points'].get(x['point'],{}).get('locked',False)) for x in rows if x['automatic']]
    auto.sort(key=lambda x:x['at'],reverse=True)
    return list(b.expired(auto,p))


def summary(s,dest):
    items=receipts(s,dest)
    pending=set(plan(s,dest))
    rows=sorted(items.values(),key=lambda x:x['at'],reverse=True)
    return dict(policy=s.get('external_policy',DEFAULT),count=len(items),eligible=len(pending),
                records=[dict(x,eligible=x['id'] in pending,
                              local_lock=s['points'].get(x['point'],{}).get('locked',False)) for x in rows],
                cleanup=catalog(s,dest).get('cleanup'))


def change(s,user,op,data):
    r=s['replica']
    if op=='external_policy':
        p=policy(data.get('policy'))
        b.audit(user,'backup.external.policy','replica',previous=s.get('external_policy',DEFAULT),**p)
        s['external_policy']=p
    else:
        item=receipts(s,r.get('target')).get(data.get('copy_id'))
        if not item or not item['automatic'] or type(data.get('locked'))!=bool:
            raise b.Conflict('外部记录已变化，或该副本永久受保护')
        item['locked']=data['locked']
        b.audit(user,'backup.external.lock',item['id'],locked=item['locked'])
    r['revision']=r.get('revision',0)+1


def make_delta(key,m,base,payload,packet):
    from .backup_transfer import reporter
    point=b.point(key)
    secret=b.settings.SECRET_KEY.encode()
    cache={}
    if base:
        path=b.directory('backup-center')/('objects-'+base['id']+'.json')
        if path.is_file() and not path.is_symlink() and b.digest(path)==base['cache']:
            cache=json.loads(path.read_bytes())
            packet['base']=[base['filename'],base['sha']]
    total=volumes.validate(m)
    estimate=sum(x['size'] for n,x in m['files'].items() if not n.startswith('vault/') or x['sha256'] not in cache)
    b.ensure_space(estimate+max(16*1024**2,estimate//100))
    rows=[]
    sources=[]
    next_index={}
    progress=reporter('正在生成外部文件增量')
    done=0
    with payload.open('xb') as output:
        def write(stream):
            nonlocal done
            h=hashlib.sha256()
            start=output.tell()
            for raw in stream:
                output.write(raw)
                h.update(raw)
                done+=len(raw)
                progress(min(total,done),total)
            return [h.hexdigest(),output.tell()-start]
        rows.append(write(volumes.encode(point,m,secret,lambda *_:None,external=True)))
        sources.append(None)
        for name,item in m['files'].items():
            if not name.startswith('vault/'):
                continue
            digest=item['sha256']
            if digest in next_index:
                idx=next_index[digest][0]
                rows.append(rows[idx])
                sources.append(-idx)
                done+=item['size']
            elif digest in cache:
                idx,sha,size=cache[digest]
                rows.append([sha,size])
                sources.append(idx)
                done+=item['size']
            else:
                rows.append(write(external_objects.encode(point/name,item,secret)))
                sources.append(None)
            next_index[digest]=[len(rows)-1,*rows[-1]]
        output.flush()
        os.fsync(output.fileno())
    cache_path=b.directory('backup-center')/('objects-'+packet['id']+'.json')
    write_json(cache_path,next_index)
    index=json.dumps(rows,separators=(',',':')).encode()
    if len(index)>volumes.MAX_MANIFEST:
        raise b.Stop('外部索引太大，无法安全发布')
    packet.update(op='incremental',rows=rows,sources=sources,sha=hashlib.sha256(index).hexdigest(),
                  size=payload.stat().st_size,logical=sum(row[1] for row in rows))
    return b.digest(cache_path)


def prepare(j,m,sha,payload,packet):
    from .backup_packages import encrypt_point
    s=b.state()
    dest=j['target']
    key=j['point']
    p=s.get('external_policy',DEFAULT)
    auto=j.get('retry_automatic',not j['user']) and s['points'][key].get('kind')=='auto'
    source=datetime.fromisoformat(m['created_at']).astimezone(b.CST)
    j['external']=dict(id=j['id'],point=key,automatic=auto,locked=not auto,mode=p['mode'],
                       source_at=source.isoformat())
    packet['automatic']=auto
    packet['point']=key
    if p['mode']=='incremental':
        store=catalog(s,dest)
        base=receipts(s,dest).get(store.get('base'))
        j['external']['cache']=make_delta(key,m,base,payload,packet)
        if b.digest(b.point(key)/'manifest.json')!=sha:
            raise b.Stop('本机备份清单已变化，停止外部写入')
    else:
        encrypt_point(key,m,payload,sha)
        packet.update(op='copy',size=payload.stat().st_size,sha=b.digest(payload))
    if auto and p['cleanup']:
        copies=receipts(s,dest)
        # Never expire the point just written, including a late retry of an old day.
        expired=[i for i in plan(s,dest,j['external']) if i in copies][:100]
        packet['prune']=[[copies[i]['filename'],copies[i]['sha']] for i in expired]
        j['candidates']=expired


def finish(s,j,ok):
    store=catalog(s,j['target'])
    root=b.directory('backup-center')
    if not ok:
        (root/('objects-'+j['id']+'.json')).unlink(missing_ok=True)
        if j.get('invalid_base'):
            store.pop('base',None)
        return
    copies=receipts(s,j['target'])
    receipt=j['receipt']
    copies[j['id']]=dict(j['external'],**{k:v for k,v in receipt.items() if k!='point'})
    if receipt['mode']=='incremental':
        old=store.get('base')
        store['base']=j['id']
        if old and old!=j['id']:
            try:
                (root/('objects-'+old+'.json')).unlink(missing_ok=True)
            except OSError:
                pass
    if j.get('candidates'):
        removed=set(j.get('removed',[]))
        deleted=[]
        for i in j['candidates']:
            if i in copies and copies[i]['filename'] in removed:
                prior=copies.pop(i)
                deleted.append(i)
                current=s['points'].get(prior['point'],{})
                if (current.get('copy') or {}).get('filename')==prior['filename']:
                    current.pop('copy',None)
                if store.get('base')==i:
                    store.pop('base',None)
        store['cleanup']=dict(at=b.now().isoformat(),removed=len(deleted),skipped=len(j['candidates'])-len(deleted))
        j['deleted']=deleted
    s['replica']['revision']=s['replica'].get('revision',0)+1
