"""Bounded HTTP transfers, approved import sources, and immutable package publication."""
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
from cryptography.exceptions import InvalidTag
from uuid import uuid4

from django.conf import settings
from django.http import StreamingHttpResponse, HttpResponse
from django.utils import timezone
from scripts import backup_volumes as v
from . import backup_center as b
from .services import Conflict, audit
from .views import api, body

CHUNK=8*1024**2
INDEX=re.compile(r'[0-9a-f]{32}')
HASH=re.compile(r'[0-9a-f]{64}')
SESSION='edm.backup.file'


def inbox():
    return b.directory('backup-inbox')


def sources():
    result={'inbox':inbox()}
    for name,raw in json.loads(os.getenv('EDM_BACKUP_IMPORT_ROOTS','{}')).items():
        root=Path(raw)
        if (name!='inbox' and re.fullmatch(r'[\w-]{1,32}',name) and root.is_absolute()
                and root.resolve()==root and root.is_dir() and root!=settings.RUNTIME
                and root not in settings.RUNTIME.parents and settings.RUNTIME not in root.parents):
            result[name]=root
    return result


def source(alias,name):
    root=sources().get(alias)
    if root is None or not isinstance(name,str) or not re.fullmatch(r'[\w][\w ().-]{0,175}\.(?:edmbak|edmset|edminc)',name):
        raise ValueError('仅允许已登记目录中的备份包')
    p=root/name
    if p.resolve()!=p or p.is_symlink() or not (p.is_file() if name.endswith('.edmbak') else p.is_dir()):
        raise ValueError('来源不可用或含链接')
    return p


def identify(p):
    paths=v.members(p)
    items=[(x.name,x.stat().st_size,x.stat().st_mtime_ns,x.stat().st_ino) for x in paths]
    return dict(name=p.name,parts=len(paths),size=sum(x[1] for x in items),
                stamp=hashlib.sha256(json.dumps(items).encode()).hexdigest())


def scan():
    rows=[]
    for alias,root in sources().items():
        try:
            for p in sorted(root.iterdir()):
                if not p.name.endswith(('.edmbak','.edmset','.edminc')):
                    continue
                try:
                    rows.append(dict(alias=alias,**identify(source(alias,p.name))))
                except (OSError,ValueError,KeyError,TypeError):
                    rows.append(dict(alias=alias,name=p.name,invalid=True))
                if len(rows)>=500:
                    return dict(items=rows,truncated=True)
        except OSError:
            rows.append(dict(alias=alias,name='目录不可用',invalid=True))
    return dict(items=rows,truncated=False)


def reporter(label):
    prev=0
    def update(done,total):
        nonlocal prev
        if time.monotonic()-prev>=1 or done==total:
            prev=time.monotonic()
            with b.LOCK:
                s=b.state()
                if s.get('job'):
                    s['job'].update(message=label,done=done,total=total)
                    b.save(s)
    return update


def export_path(info):
    name=info['id']+'.edmset' if info.get('volumes') else 'export.edmbak'
    if not INDEX.fullmatch(info['id']):
        raise Conflict('导出编号无效')
    return b.directory('backup-center')/name


def clear(info):
    p=export_path(info)
    if p.resolve()!=p or p.is_symlink():
        raise Conflict('临时目录异常')
    if info.get('volumes'):
        shutil.rmtree(p)
    else:
        p.unlink(missing_ok=True)


def pack(key,m,j):
    root=b.directory('backup-center')
    path=root/(j['id']+'.edmset')
    if path.exists():
        raise b.Stop('临时包已存在，请重新创建任务')
    try:
        size,parts=v.write_set(b.point(key),m,settings.SECRET_KEY.encode(),path,reporter('正在加密分卷'))
        v.decode(path,settings.SECRET_KEY.encode(),progress=reporter('正在回读校验所有分卷'))
        if b.digest(b.point(key)/'manifest.json')!=j['hash']:
            raise b.Stop('备份清单已变化')
        b.admin(j['user'])
        with b.LOCK:
            s=b.state()
            s['export']=dict(point=key,id=j['id'],size=size,volumes=parts)
            b.save(s)
    except Exception:
        if path.is_dir() and path.resolve()==path:
            shutil.rmtree(path)
        raise
    return '已生成并验证完整加密包，可续传下载或按分卷保存'


def import_package(j):
    root=b.directory('backup-center')
    key=b.new_id('import')
    temp=root/('incoming-'+j['id'])
    target=b.directory('restorepoints')/key
    uploaded=not j.get('source')
    if uploaded:
        path=root/(j['id']+'.upload')
    else:
        spec=j['source']
        path=source(spec['alias'],spec['name'])
        if identify(path)['stamp']!=spec['stamp']:
            raise b.Stop('来源已变，请重新扫描')
    temp.mkdir(mode=v.PRIVATE)
    try:
        v.decode(path,settings.SECRET_KEY.encode(),temp,reporter('正在分块解密并校验文件'))
        m,proof=b.verify_backup(temp,settings.BASE_DIR,allow_073=True)
        if not b.constant_time_compare((temp/'secret.key').read_bytes(),settings.SECRET_KEY.encode()):
            raise b.Stop('站点密钥不一致')
        b.admin(j['user'])
        if target.exists():
            raise b.Stop('目标已存在')
        temp.rename(target)
        b.record(key,proof['manifest_sha256'],kind='import',locked=True,mode='full')
        j['point']=key
        if uploaded:
            path.unlink(missing_ok=True)
        return '导入成功，独立全量恢复点已锁定'
    except InvalidTag as exc:
        raise b.Stop('加密包认证失败，请核对站点密钥、分卷顺序与文件完整性') from exc
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise b.Stop('导入未完成，请检查空间、分卷、密钥及版本') from exc
    finally:
        if temp.is_dir() and temp.resolve()==temp:
            shutil.rmtree(temp)


def uploaded_file(info):
    if not INDEX.fullmatch(info['id']):
        raise Conflict('上传会话无效')
    return v.regular(b.directory('backup-center')/(info['id']+'.upload'))


def outstanding(user):
    item=b.state().get('upload')
    if item and item['user']==user.pk:
        return {k:item[k] for k in ('id','size','offset','fingerprint')}


@api(('GET','POST'))
def transfer(request):
    from .backup_views import confirm
    user=b.admin(request.user.pk)
    if request.method=='GET':
        result=scan()
        b.admin(user.pk)
        return result
    is_part=request.content_type=='application/octet-stream'
    data={} if is_part else body(request)
    op='chunk' if is_part else data.get('action')
    if op in ('start','nas','cancel','finish','authorize'):
        confirm(user,data)
    elif not is_part:
        raise ValueError('未知传输操作')
    if is_part:
        if not 0<int(request.headers.get('Content-Length','0'))<=CHUNK:
            raise ValueError('分块过大或缺失')
        block=request.body
        if hashlib.sha256(block).hexdigest()!=request.headers.get('X-Block-SHA256'):
            raise Conflict('上传块校验失败，请重试')
    with b.LOCK:
        s=b.state()
        user=b.admin(user.pk)
        if op=='authorize':
            x=s.get('export')
            if not x or x['id']!=data.get('id'):
                raise Conflict('下载包已变化')
            request.session[SESSION]=[x['id'],int((timezone.now()+timedelta(hours=8)).timestamp())]
            audit(user,'backup.download.authorize',x['point'])
            return dict(url='/api/backups/file/'+x['id'])
        if s['job']:
            raise Conflict('后台正在执行任务，请稍后续传')
        item=s.get('upload')
        if op=='start':
            size=data.get('size')
            fp=data.get('fingerprint','')
            if type(size)!=int or not 52<size<=2**53-1 or not HASH.fullmatch(fp):
                raise ValueError('备份包大小或标识无效')
            if item:
                if item['user']!=user.pk or item['fingerprint']!=fp or item['size']!=size:
                    raise Conflict('另有未完成上传，请先取消或续传原文件')
                item['auth']=user.get_session_auth_hash()
                if uploaded_file(item).stat().st_size<item['offset']:
                    raise Conflict('暂存文件异常，请取消后重传')
            else:
                b.ensure_space(2*size)
                item=dict(user=user.pk,auth=user.get_session_auth_hash(),id=uuid4().hex,
                          offset=0,size=size,fingerprint=fp)
                (b.directory('backup-center')/(item['id']+'.upload')).touch(mode=0o600,exist_ok=False)
                s['upload']=item
            audit(user,'backup.upload.start',item['id'],size=size,offset=item['offset'])
            b.save(s)
            return dict(id=item['id'],offset=item['offset'],chunk=CHUNK)
        if op=='nas':
            entry=source(data.get('alias'),data.get('name'))
            spec=dict(alias=data['alias'],**identify(entry))
            if spec['stamp']!=data.get('stamp'):
                raise Conflict('目录内容已变化，请重新扫描')
            b.ensure_space(spec['size'])
            j=b.make_job('import',user=user,source=spec,auth=user.get_session_auth_hash())
        else:
            ident=request.headers.get('X-Upload-Id') if is_part else data.get('id')
            if not item or item['id']!=ident or item['user']!=user.pk:
                raise Conflict('上传会话或账号已变化')
            path=uploaded_file(item)
            if op=='cancel':
                path.unlink()
                s['upload']=None
                audit(user,'backup.upload.cancel',ident)
                b.save(s)
                return {'ok':True}
            if item['auth']!=user.get_session_auth_hash():
                raise Conflict('账号已变化，请重新验证')
            if is_part:
                start=int(request.headers.get('X-Upload-Offset','-1'))
                if (start>=0 and start%CHUNK==0 and start+len(block)==item['offset']
                        and len(block)==min(CHUNK,item['size']-start)):
                    with path.open('rb') as prior:
                        prior.seek(start)
                        if prior.read(len(block))==block:
                            return dict(offset=item['offset'])
                if start!=item['offset'] or len(block)!=min(CHUNK,item['size']-start):
                    raise Conflict('分块偏移不一致，请重新选择文件续传')
                b.ensure_space(len(block))
                with path.open('r+b') as out:
                    if out.seek(0,2)<start:
                        raise Conflict('暂存文件异常')
                    out.seek(start)
                    out.write(block)
                    out.truncate()
                    out.flush()
                    os.fsync(out.fileno())
                item['offset']+=len(block)
                b.save(s)
                return dict(offset=item['offset'])
            if item['offset']!=item['size'] or path.stat().st_size!=item['size']:
                raise Conflict('尚未完成全部分块')
            j=b.make_job('import',user=user,auth=user.get_session_auth_hash(),resumable=True)
            j['id']=item['id']
        audit(user,'backup.web.request',operation='import',job=j['id'])
        s['job']=j
        b.save(s)
        b.WAKE.set()
        return {'job':b.public(j)}


def byte_range(header,size):
    if not header:
        return 0,size
    match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
    if not match or not any(match.groups()):
        raise ValueError
    a,z=match.groups()
    if not a:
        start,end=max(0,size-int(z)),size
    else:
        start,end=int(a),min(size,int(z)+1) if z else size
    if start>=end:
        raise ValueError
    return start,end


@api(('GET','HEAD'))
def stream(request,ident):
    user=b.admin(request.user.pk)
    grant=request.session.get(SESSION)
    if not grant or grant[0]!=ident or grant[1]<=timezone.now().timestamp():
        raise Conflict('请重新验证下载密码')
    with b.LOCK:
        x=b.state().get('export')
        if not x or x['id']!=ident:
            raise Conflict('下载包已变化')
        paths=v.members(export_path(x))
        name=x['point']+'.edmbak'
        volume=request.GET.get('part')
        if volume is not None:
            i=int(volume)
            if not 0<=i<len(paths):
                raise ValueError('分卷不存在')
            paths=[paths[i]]
            name+='.'+str(i+1).zfill(5)
        size=sum(p.stat().st_size for p in paths)
        etag='"'+ident+'-'+str(volume or 'all')+'"'
        header=request.headers.get('Range') if request.headers.get('If-Range',etag)==etag else None
        try:
            start,end=byte_range(header,size)
        except ValueError:
            return HttpResponse(status=416,headers={'Content-Range':f'bytes */{size}'})
        if request.method=='GET':
            audit(user,'backup.download',x['point'],start=start,end=end,part=volume)
        response=StreamingHttpResponse(v.read_range(paths,start,end) if request.method=='GET' else (),
            content_type='application/octet-stream',status=206 if header else 200)
        response['Content-Length']=end-start
        response['Content-Disposition']='attachment; filename="'+name+'"'
        response['Accept-Ranges']='bytes'
        response['ETag']=etag
        if header:
            response['Content-Range']=f'bytes {start}-{end-1}/{size}'
        return response
