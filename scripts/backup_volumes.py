"""Self-contained encrypted backups. No Django setup or connection needed."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from scripts.recovery_verification import relative_name, REQUIRED, digest

MAGIC=b'RTEDM075'
LEGACY=b'RTEDM073'
BLOCK=4*1024**2
VOLUME=1024**3
RESERVE=512*1024**2
PRIVATE=0o777 if os.name=='nt' else 0o700
MAX_MANIFEST=256*1024**2


def room(folder,needed):
    if shutil.disk_usage(folder).free < needed+RESERVE:
        raise ValueError('目标空间不足，须另留 512 MiB')


def regular(p):
    if p.is_symlink() or p.resolve()!=p or not p.is_file():
        raise ValueError('备份文件缺失或为链接')
    return p


def members(path):
    if path.is_symlink() or path.resolve()!=path:
        raise ValueError('拒绝读取链接')
    if path.is_file():
        return [regular(path)]
    if path.is_dir() and path.name.endswith('.edminc'):
        from scripts.external_objects import members as external_members
        return external_members(path)
    if path.is_dir() and not (path/'complete.json').exists():
        # A folder of browser-downloaded parts. The authenticated end frame is mandatory.
        parts=sorted(path.glob('*.edmbak.?????'))
        if not parts:
            raise ValueError('未找到导出分卷')
        prefix=parts[0].name[:-5]
        for i,p in enumerate(parts,1):
            if regular(p).name!=prefix+f'{i:05d}':
                raise ValueError('分卷混用或编号不连续')
        return parts
    if not path.is_dir() or not regular(path/'complete.json').stat().st_size<2048:
        raise ValueError('未完成的分卷')
    data=json.loads((path/'complete.json').read_bytes())
    parts=sorted(path.glob('*.part'))
    if not parts or len(parts)!=data['count'] or sum(regular(p).stat().st_size for p in parts)!=data['size']:
        raise ValueError('分卷缺失或长度不符')
    if any(p.name!=f'{i:08d}.part' for i,p in enumerate(parts)):
        raise ValueError('分卷编号不连续')
    return parts


def read_range(paths,start,end):
    """Half-open range across adjacent files."""
    for path in paths:
        size=regular(path).stat().st_size
        if start<size and end>0:
            with path.open('rb') as stream:
                stream.seek(start)
                left=min(size,end)-start
                while left:
                    raw=stream.read(min(left,1024**2))
                    if not raw:
                        raise ValueError('分卷提前结束')
                    left-=len(raw)
                    yield raw
        start=max(0,start-size)
        end-=size
        if end<=0:
            return
    if end>0:
        raise ValueError('分卷不完整')


class Reader:
    def __init__(self,path):
        self.parts=members(path)
        self.size=sum(p.stat().st_size for p in self.parts)
        self.chunks=read_range(self.parts,0,self.size)
        self.cache=bytearray()
        self.offset=0

    def take(self,count):
        if count<0 or self.offset+count>self.size:
            raise ValueError('备份包长度错误')
        while len(self.cache)<count:
            self.cache.extend(next(self.chunks))
        raw=bytes(self.cache[:count])
        del self.cache[:count]
        self.offset+=count
        return raw


def key(secret,salt,magic):
    return HKDF(algorithm=hashes.SHA256(),length=32,salt=salt,info=magic).derive(secret)


def validate(m):
    files=m['files']
    if m['schema']!='rt.backup/1' or not REQUIRED<=files.keys():
        raise ValueError('清单不完整')
    for name,item in files.items():
        relative_name(name)
        if name not in REQUIRED|{'deployment.env','local-database.json'} and not re.fullmatch('vault/[a-f0-9]{2}/[a-f0-9-]{36}',name):
            raise ValueError('未允许的备份成员')
        if type(item['size']) is not int or item['size']<0 or not re.fullmatch('[0-9a-f]{64}',item['sha256']):
            raise ValueError('清单校验项无效')
    return sum(v['size'] for v in files.values())


def encode(source,manifest,secret,progress,*,external=False):
    from scripts import external_objects
    # One random key per stream. Frame ordering, size and end marker are authenticated.
    m={**manifest,'backup_mode':'full','source_mode':manifest.get('backup_mode','full')}
    m.pop('dedup',None)
    total=validate(m)
    meta=json.dumps(m,ensure_ascii=False,separators=(',',':')).encode()
    if len(meta)>MAX_MANIFEST:
        raise ValueError('清单过大，请分批归档')
    salt=os.urandom(32)
    magic=external_objects.MAGIC if external else MAGIC
    header=magic+salt+len(meta).to_bytes(8,'big')
    cipher=AESGCM(key(secret,salt,magic))
    yield header
    seq=done=0
    for name,item in [('manifest.json',{'size':len(meta)}),*m['files'].items()]:
        if external and name.startswith('vault/'):
            continue
        h=hashlib.sha256()
        with (io.BytesIO(meta) if name=='manifest.json' else regular(source/name).open('rb')) as src:
            left=item['size']
            while left:
                block=src.read(min(BLOCK,left))
                if not block:
                    raise ValueError('备份成员读取不完整')
                left-=len(block)
                h.update(block)
                yield cipher.encrypt(seq.to_bytes(12,'big'),block,header)
                seq+=1
                if name!='manifest.json':
                    done+=len(block)
                    progress(done,total)
            if src.read(1) or (name!='manifest.json' and h.hexdigest()!=item['sha256']):
                raise ValueError('备份成员发生变化')
    yield cipher.encrypt(seq.to_bytes(12,'big'),b'',header)


def write_set(source,manifest,secret,target,progress=lambda *_:None):
    size=validate(manifest)
    room(target.parent,size+len(json.dumps(manifest).encode())+32*(len(manifest['files'])+size//BLOCK+16))
    target.mkdir(mode=PRIVATE)
    index=written=0
    stream=None
    try:
        for block in encode(source,manifest,secret,progress):
            if stream is None or stream.tell()+len(block)>VOLUME:
                if stream:
                    stream.flush()
                    os.fsync(stream.fileno())
                    stream.close()
                stream=(target/f'{index:08d}.part').open('xb')
                index+=1
            stream.write(block)
            written+=len(block)
        stream.flush()
        os.fsync(stream.fileno())
    finally:
        if stream:
            stream.close()
    with (target/'complete.json').open('x') as out:
        json.dump(dict(count=index,size=written),out)
        out.flush()
        os.fsync(out.fileno())
    return written,index


def legacy(reader,secret,target,progress):
    """0.73/74 uses a single GCM tag. Verify before parsing any ZIP member."""
    salt,nonce=reader.take(16),reader.take(12)
    decrypt=Cipher(algorithms.AES(key(secret,salt,LEGACY)),modes.GCM(nonce)).decryptor()
    room(target.parent,reader.size)
    with tempfile.TemporaryFile(dir=target.parent) as tmp:
        while reader.size-reader.offset>16:
            tmp.write(decrypt.update(reader.take(min(BLOCK,reader.size-reader.offset-16))))
            progress(reader.offset,reader.size)
        tmp.write(decrypt.finalize_with_tag(reader.take(16)))
        with zipfile.ZipFile(tmp) as archive:
            if archive.getinfo('manifest.json').file_size>MAX_MANIFEST:
                raise ValueError('旧包清单过大')
            m=json.loads(archive.read('manifest.json'))
            total=validate(m)
            room(target.parent,total)
            if sorted(archive.namelist())!=sorted(['manifest.json',*m['files']]):
                raise ValueError('旧包与清单不一致')
            for name,item in m['files'].items():
                if archive.getinfo(name).file_size!=item['size']:
                    raise ValueError('旧包成员大小异常')
                dest=target/name
                dest.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(name) as src,dest.open('xb') as out:
                    shutil.copyfileobj(src,out,BLOCK)
                if digest(dest)!=item['sha256']:
                    raise ValueError('旧包文件校验失败')
            (target/'manifest.json').write_bytes(archive.read('manifest.json'))
    return m


def decode(path,secret,target=None,progress=lambda *_:None):
    """Authenticate each frame before release. Caller owns the private staging directory."""
    reader=Reader(path)
    try:
        magic=reader.take(8)
        if magic==LEGACY and target:
            return legacy(reader,secret,target,progress)
        from scripts import external_objects
        if magic not in (MAGIC,external_objects.MAGIC):
            raise ValueError('无法识别备份格式')
        salt,length=reader.take(32),reader.take(8)
        header=magic+salt+length
        cipher=AESGCM(key(secret,salt,magic))
        seq=0
        def blocks(left):
            nonlocal seq
            while left:
                n=min(BLOCK,left)
                raw=cipher.decrypt(seq.to_bytes(12,'big'),reader.take(n+16),header)
                seq+=1
                left-=n
                yield raw
        n=int.from_bytes(length,'big')
        if not 0<n<=MAX_MANIFEST:
            raise ValueError('备份清单长度异常')
        raw=b''.join(blocks(n))
        m=json.loads(raw)
        total=validate(m)
        if target:
            room(target,total)
        done=0
        for name,item in m['files'].items():
            if magic==external_objects.MAGIC and name.startswith('vault/'):
                continue
            h=hashlib.sha256()
            out=None
            if target:
                dest=target/name
                dest.parent.mkdir(exist_ok=True,parents=True)
                out=dest.open('xb')
            try:
                for chunk in blocks(item['size']):
                    h.update(chunk)
                    if out:
                        out.write(chunk)
                    done+=len(chunk)
                    progress(done,total)
            finally:
                if out:
                    out.close()
            if h.hexdigest()!=item['sha256']:
                raise ValueError('文件校验失败')
        cipher.decrypt(seq.to_bytes(12,'big'),reader.take(16),header)
        if magic==external_objects.MAGIC:
            external_objects.restore(reader,m,secret,target,progress,done,total)
        if reader.offset!=reader.size:
            raise ValueError('分卷存在多余内容')
        if target:
            with (target/'manifest.json').open('xb') as out:
                out.write(raw)
        return m
    finally:
        reader.chunks.close()
