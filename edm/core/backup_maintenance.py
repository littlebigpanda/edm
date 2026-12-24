"""Scoped file recovery and disposable drills. No version, ACL or approval rewrites."""
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from . import backup_center as b
from . import backup_recovery as r
from .models import Blob, Attachment
from .services import audit
from .gate import gate
from .storage import path_for, verify


def selection(data):
    spec={k:str(data.get(k,'')).strip() for k in ('document','scope','revision')}
    if (not (spec['document'] or spec['scope']) or (spec['revision'] and not spec['document'])
            or any(len(x)>100 for x in spec.values())):
        raise ValueError('填写准确的图号或资料区编号，指定修订时还需填写图号')
    if spec['scope'] and not spec['scope'].isdecimal():
        raise ValueError('请使用资料区数字编号')
    spec['corrupt']=data.get('corrupt') is True
    if spec['corrupt'] and data.get('confirm')!='隔离损坏文件':
        raise ValueError('请填写隔离损坏文件确认文字')
    return spec


def matches(spec):
    q=Attachment.objects.all()
    if spec['scope']:
        q=q.filter(iteration__revision__document__scope_id=int(spec['scope']))
    if spec['document']:
        q=q.filter(iteration__revision__document__code=spec['document'])
        if q.values('iteration__revision__document').distinct().count()>1:
            raise b.Stop('图号存在多个匹配，请同时指定资料区')
    if spec['revision']:
        q=q.filter(iteration__revision__label=spec['revision'])
    return Blob.objects.filter(pk__in=q.values('blob_id'))


def repair(j):
    # Only accept a manifest pinned by a successful local verification.
    import json
    source=b.point(j['point'])
    manifest=source/'manifest.json'
    if manifest.is_symlink() or b.digest(manifest)!=j['hash']:
        raise b.Stop('备份清单已变化')
    m=json.loads(manifest.read_bytes())
    spec=j['selection']
    count=bad=missing=skipped=0
    with r.maintenance(),gate(exclusive=True):
        user=b.admin(j['user'])
        if user.get_session_auth_hash()!=j['auth']:
            raise b.Stop('身份已变化，请重新验证')
        for blob in matches(spec).iterator():
            file=path_for(blob)
            rel=file.relative_to(settings.RUNTIME).as_posix()
            if file.resolve()!=file or file.is_symlink():
                raise b.Stop('原件目录异常')
            count+=1
            exists=file.exists()
            if exists:
                if file.is_file() and file.stat().st_size==blob.size and b.digest(file)==blob.sha256:
                    continue
                if not file.is_file() or not spec['corrupt']:
                    skipped+=1
                    continue
            old=source/rel
            if (m['files'].get(rel)!={'size':blob.size,'sha256':blob.sha256} or old.resolve()!=old
                    or not old.is_file() or old.stat().st_size!=blob.size):
                skipped+=1
                continue
            b.ensure_space(blob.size)
            file.parent.mkdir(exist_ok=True,parents=True)
            with tempfile.NamedTemporaryFile(dir=settings.RUNTIME/'tmp',delete=False) as f:
                tmp=Path(f.name)
            try:
                shutil.copyfile(old,tmp)
                if b.digest(tmp)!=blob.sha256:
                    raise b.Stop('备份原件摘要异常，停止补回')
                if exists:
                    quarantine=b.directory('backup-quarantine')/(j['id']+'-'+str(blob.pk))
                    os.link(file,quarantine)
                    audit(user,'backup.damage.quarantine',blob.pk,job=j['id'],point=j['point'])
                    os.replace(tmp,file)
                    bad+=1
                else:
                    os.link(tmp,file)
                    missing+=1
                verify(blob)
                audit(user,'backup.file.repaired',blob.pk,job=j['id'],point=j['point'])
            finally:
                tmp.unlink(missing_ok=True)
    if not count:
        raise b.Stop('未找到对应的已登记图纸附件')
    return f'核对 {count} 个文件，补回 {missing} 个，隔离并修复 {bad} 个，无法修复 {skipped} 个'


def drill(j,m,sha):
    from .backup_staging import prepare
    cached=prepare(j['point'],m,sha)
    token=uuid4().hex
    b.progress('正在独立目录和新库演练恢复，不切换业务站')
    db,folder=r.inspect(j['point'],token,'restore',cached)
    result=r.proof(db)
    r.discard(dict(token=token,hash=sha,oid=result['oid']))
    j['report']=dict(point=j['point'],at=b.now().isoformat(),changed=len(result['changes']),
                     allowed=result['allowed'],restored=result['restored'])
    return '演练通过，隔离副本已移除，现库未切换。差异表 '+str(len(result['changes']))+' 项'
