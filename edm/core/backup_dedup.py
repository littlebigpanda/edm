"""File-level deduplication. A point owns every name; the filesystem counts links."""
import errno
import json
import os
import re
import shutil
from .storage import file_digest

VAULT=re.compile(r'vault/([a-f0-9]{2})/\1[a-f0-9]{6}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}')
FALLBACK={errno.EXDEV,errno.EMLINK,errno.ENOSYS,errno.EPERM,errno.EOPNOTSUPP}


def mode(value):
    if value not in ('full','incremental'):
        raise ValueError('请选择全量备份或文件增量备份')
    return value


class BackupFiles:
    """Only verified incremental points can lend bytes. No link to the live vault."""
    def __init__(self):
        self.sources={}
        self.shared=0
        self.reused=0
        self.checked=set()
        self.copied=0

    def index(self,root,expected):
        manifest=root/'manifest.json'
        if manifest.is_symlink() or not manifest.is_file() or file_digest(manifest)!=expected:
            raise ValueError('增量来源清单异常')
        data=json.loads(manifest.read_bytes())
        if data.get('backup_mode')!='incremental':
            raise ValueError('增量来源类型不符')
        for name,item in data['files'].items():
            if VAULT.fullmatch(name):
                self.sources.setdefault((item['sha256'],item['size']),root/name)

    def estimate(self,entries):
        return sum(size for sha,size in set(entries) if (sha,size) not in self.sources)

    def put(self,live,dest,sha,size):
        key=(sha,size)
        old=self.sources.get(key)
        if old is not None:
            if key not in self.checked:
                if (old.resolve()!=old or not old.is_file() or old.samefile(live)
                        or old.stat().st_size!=size or file_digest(old)!=sha):
                    raise ValueError('共享文件校验失败，请检查原恢复点')
                self.checked.add(key)
            try:
                os.link(old,dest,follow_symlinks=False)
            except OSError as exc:
                if exc.errno not in FALLBACK:
                    raise
            else:
                self.shared+=size
                self.reused+=1
                return
        if shutil.disk_usage(dest.parent).free < size+512*1024**2:
            raise ValueError('增量备份可用空间不足')
        with live.open('rb') as source,dest.open('xb') as target:
            shutil.copyfileobj(source,target,1024**2)
        self.copied+=size
        self.sources[key]=dest
        self.checked.discard(key)

    def stats(self):
        return dict(shared_bytes=self.shared,shared_files=self.reused,new_file_bytes=self.copied)
