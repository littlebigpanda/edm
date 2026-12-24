"""Portable node transport helpers. No Django, vault access or untrusted executable loading."""
import hashlib
import json
import re
import zipfile
from pathlib import Path,PurePosixPath

MAX_PACKAGE_BYTES=500*1024*1024

def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def file_hash(file):
    value=hashlib.sha256()
    with Path(file).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()

def safe_path(value):
    if not isinstance(value,str) or not value or len(value)>240 or '\\' in value or ':' in value or value.startswith('/'):
        raise ValueError('Invalid input relative path')
    for part in value.split('/'):
        if part in {'','.','..'} or part.endswith(('.', ' ')) or any(ord(c)<32 or c in '<>"|?*' for c in part):raise ValueError('Invalid input filename')
        if part.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:raise ValueError('Reserved input filename')
    return PurePosixPath(value)

def unpack(task,archive,work):
    manifest=task['input_manifest']
    if manifest.get('schema')!='rt.cad-input/1' or digest(manifest)!=task['input_sha256']:raise ValueError('Input manifest checksum mismatch')
    entries=manifest['entries']
    if not isinstance(entries,list) or not 1<=len(entries)<=2000:raise ValueError('Input file collection invalid')
    selected={};seen=set()
    for row in entries:
        path=safe_path(row['path']).as_posix()
        if path.casefold() in seen:raise ValueError('Case-colliding input filenames')
        seen.add(path.casefold())
        if row.get('attachment_id'):
            if type(row.get('size'))!=int or not 0<row['size']<=MAX_PACKAGE_BYTES or not re.fullmatch('[a-f0-9]{64}',str(row.get('sha256',''))):raise ValueError('Invalid input size/hash')
            selected[path]=row
    if sum(row['size'] for row in selected.values())>MAX_PACKAGE_BYTES:raise ValueError('Input package exceeds limit')
    root=(Path(work)/'inputs').resolve();root.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(archive) as packet:
        infos=packet.infolist()
        if len(infos)!=len(selected) or {row.filename for row in infos}!=set(selected):raise ValueError('Unexpected input ZIP collection')
        for info in infos:
            row=selected[info.filename]
            if info.is_dir() or info.flag_bits&1 or info.file_size!=row['size'] or (info.external_attr>>16)&0o170000==0o120000:raise ValueError('Invalid input ZIP entry')
            target=root.joinpath(*safe_path(info.filename).parts)
            if not target.resolve().is_relative_to(root):raise ValueError('Input path escapes task')
            target.parent.mkdir(parents=True,exist_ok=True)
            value=hashlib.sha256();size=0
            with packet.open(info) as source,target.open('xb') as output:
                for block in iter(lambda:source.read(1024*1024),b''):
                    size+=len(block)
                    if size>row['size']:raise ValueError('Expanded input exceeds declared size')
                    value.update(block);output.write(block)
            if size!=row['size'] or value.hexdigest()!=row['sha256']:raise ValueError('Input content checksum mismatch')
    source=root.joinpath(*safe_path(manifest['root_path']).parts)
    if not source.is_file() or file_hash(source)!=task['source_hash']:raise ValueError('Root source mismatch')
    return source

def verify_inputs(task,work):
    root=(Path(work)/'inputs').resolve()
    for row in task['input_manifest']['entries']:
        if row.get('attachment_id'):
            file=root.joinpath(*safe_path(row['path']).parts)
            if not file.resolve().is_relative_to(root) or file.stat().st_size!=row['size'] or file_hash(file)!=row['sha256']:
                raise ValueError('CAD adapter modified or lost an original input')
