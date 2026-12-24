"""Resume an interrupted vault copy at verified file boundaries, before creating any DB."""
import os
import time
import json
from . import backup_center as b
from .backup_transfer import reporter
from scripts.backup_volumes import PRIVATE
from scripts.recovery_verification import verify_runtime_files


def cached(sha):
    return b.directory('recovery-cache')/sha


def estimate(m):
    data=sum(x['size'] for n,x in m['files'].items() if n.startswith('vault/'))
    db=max(m.get('database_bytes',0),m['files']['database.dump']['size']*3)
    return data,db


def database_free():
    path=b.directory('backup-center')/'transfer'/'database-space.json'
    if path.is_file() and not path.is_symlink() and time.time()-path.stat().st_mtime<120:
        return int(json.loads(path.read_text('utf8'))['bytes'])
    return None


def prepare(key,m,sha):
    source=b.point(key)
    root=cached(sha)
    if root.resolve()!=root:
        raise b.Stop('缓存目录不合法')
    root.mkdir(mode=PRIVATE,exist_ok=True)
    (root/'vault').mkdir(exist_ok=True)
    data,db=estimate(m)
    db_free=database_free()
    if db_free is not None and db_free<db+512*1024**2:
        raise b.Stop('数据库卷可用空间不足，请先检查恢复容量')
    report=reporter('正在准备隔离文件，已完成的文件可续用')
    done=0
    copy=[]
    for name,entry in m['files'].items():
        if not (name.startswith('vault/') or name=='secret.key'):
            continue
        dest=root/name
        if dest.resolve()!=dest:
            raise b.Stop('隔离文件路径异常')
        if dest.exists() and dest.stat().st_size==entry['size'] and b.digest(dest)==entry['sha256']:
            done+=entry['size']
        else:
            copy.append((name,entry))
    b.ensure_space(max(0,data-done)+db)
    for name,entry in copy:
        dest=root/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        part=dest.with_name(dest.name+'.tmp')
        if part.is_symlink():
            raise b.Stop('临时文件异常')
        part.unlink(missing_ok=True)
        with (source/name).open('rb') as inp,part.open('xb') as out:
            while chunk:=inp.read(4*1024**2):
                out.write(chunk)
                done+=len(chunk)
                report(min(done,data),data)
            out.flush()
            os.fsync(out.fileno())
        if b.digest(part)!=entry['sha256']:
            raise b.Stop('隔离文件校验失败')
        os.replace(part,dest)
    verify_runtime_files(m,root)
    return root
