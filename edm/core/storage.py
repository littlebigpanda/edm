import hashlib
import os
import uuid
from pathlib import Path, PurePosixPath
from django.conf import settings
from .models import Blob

def path_for(blob):
    return settings.RUNTIME / 'vault' / str(blob.id)[:2] / str(blob.id)

def file_digest(path):
    h = hashlib.sha256()
    with open(path,'rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()

def store(stream,max_bytes=None):
    ident = uuid.uuid4()
    target = settings.RUNTIME / 'vault' / str(ident)[:2] / str(ident)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = settings.RUNTIME / 'tmp' / f'{ident}.part'
    digest = hashlib.sha256()
    size = 0
    try:
        with open(temp,'xb') as out:
            for chunk in iter(lambda:stream.read(1024*1024),b''):
                size += len(chunk)
                if size > (max_bytes or settings.MAX_FILE_BYTES): raise ValueError('文件超过当前上传方式的大小上限')
                digest.update(chunk); out.write(chunk)
            out.flush(); os.fsync(out.fileno())
        if not size: raise ValueError('不能上传空文件')
        # New unguessable key and exclusive creation; never replace an existing object.
        os.link(temp, target)
        if os.name != 'nt':
            fd = os.open(target.parent, os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)
        return Blob.objects.create(id=ident, sha256=digest.hexdigest(), size=size)
    finally:
        temp.unlink(missing_ok=True)

def verify(blob):
    p = path_for(blob)
    if not p.is_file() or p.stat().st_size != blob.size or file_digest(p) != blob.sha256:
        raise ValueError('文件完整性检查未通过，操作已停止')

def validate_path(value):
    if not value or len(value) > 240 or '\\' in value or ':' in value or value.startswith('/'):
        raise ValueError('非法文件相对路径')
    p = PurePosixPath(value)
    if any(x in ('','.', '..') for x in value.split('/')): raise ValueError('非法文件相对路径')
    for part in p.parts:
        if part.endswith(('.', ' ')) or any(ord(c)<32 or c in '<>"|?*' for c in part): raise ValueError('文件名含不支持字符')
        if part.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}: raise ValueError('Windows 保留文件名')
    return str(p)
