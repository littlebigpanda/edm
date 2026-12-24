"""Individually authenticated vault files. Control data always uses a fresh encrypted stream."""
import hashlib
import json
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from scripts import backup_volumes as v

MAGIC=b'RTEDM076'


def members(path):
    index=v.regular(path/'index.json')
    if index.stat().st_size>v.MAX_MANIFEST:
        raise ValueError('外部索引过大')
    parts=[]
    for i,(sha,size) in enumerate(json.loads(index.read_bytes())):
        part=v.regular(path/f'{i:08d}.part')
        if part.stat().st_size!=size or v.digest(part)!=sha:
            raise ValueError('外部恢复点分片校验失败')
        parts.append(part)
    if not parts or len(list(path.iterdir()))!=len(parts)+1:
        raise ValueError('外部恢复点成员不匹配')
    return parts


def frames(size):
    for i,offset in enumerate(range(0,size,v.BLOCK)):
        yield i.to_bytes(12,'big'),min(v.BLOCK,size-offset)
    yield ((size+v.BLOCK-1)//v.BLOCK).to_bytes(12,'big'),0


def cipher(secret,salt,item):
    # Same content is reusable across UUIDs. The authenticated point manifest binds path to size and digest.
    context=MAGIC+b'/vault/'+bytes.fromhex(item['sha256'])+item['size'].to_bytes(8,'big')
    return AESGCM(v.key(secret,salt,context)),context


def encode(source,item,secret):
    salt=os.urandom(32)
    aead,aad=cipher(secret,salt,item)
    yield salt
    h=hashlib.sha256()
    with v.regular(source).open('rb') as stream:
        for nonce,n in frames(item['size']):
            raw=stream.read(n)
            if len(raw)!=n:
                raise ValueError('原件不完整')
            h.update(raw)
            yield aead.encrypt(nonce,raw,aad)
        if stream.read(1) or h.hexdigest()!=item['sha256']:
            raise ValueError('原件内容变化')


def restore(reader,m,secret,target,progress,done,total):
    for name,item in m['files'].items():
        if not name.startswith('vault/'):
            continue
        aead,aad=cipher(secret,reader.take(32),item)
        h=hashlib.sha256()
        out=None
        if target:
            dest=target/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            out=dest.open('xb')
        try:
            for nonce,n in frames(item['size']):
                raw=aead.decrypt(nonce,reader.take(n+16),aad)
                h.update(raw)
                if out:
                    out.write(raw)
                done+=n
                progress(done,total)
            if h.hexdigest()!=item['sha256']:
                raise ValueError('外部文件摘要不一致')
        finally:
            if out:
                out.close()
