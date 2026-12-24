"""Independent volume transfer; the old single-tag reader lives in scripts.backup_volumes."""
import os
from django.conf import settings
from scripts import backup_volumes as volumes
from . import backup_center as b
from .backup_transfer import pack,import_package,reporter


def encrypt_point(key,m,tmp,expected):
    size=volumes.validate(m)
    b.ensure_space(size+max(16*1024**2,size//100))
    with tmp.open('xb') as out:
        for frame in volumes.encode(b.point(key),m,settings.SECRET_KEY.encode(),reporter('正在生成外部加密副本')):
            out.write(frame)
        out.flush()
        os.fsync(out.fileno())
    if b.digest(b.point(key)/'manifest.json')!=expected:
        raise b.Stop('恢复点清单变化，已停止复制')


def unpack(j):
    try:
        return import_package(j)
    finally:
        if not j.get('resumable') and not j.get('source'):
            (b.directory('backup-center')/(j['id']+'.upload')).unlink(missing_ok=True)
