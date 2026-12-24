"""Account-independent recovery preflight; no Django setup or database writes."""
import hashlib
import json
import re
import zipfile
from pathlib import Path,PurePosixPath

REQUIRED={'database.dump','secret.key','application.zip','configuration.json','requirements.lock','package-lock.json'}
ROOT_FILES=['manage.py','requirements.lock','package.json','package-lock.json','Dockerfile','compose.yaml','web/tsconfig.json','README.md','AGENT.md','AGENTS.md']
DIRECTORIES=['edm','scripts','web/src','web/dist','docs','deployment']


def digest(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):result.update(chunk)
    return result.hexdigest()


def relative_name(name):
    if not isinstance(name,str) or not name or '\\' in name or ':' in name or '\x00' in name:
        raise ValueError('恢复集含无效文件路径')
    path=PurePosixPath(name)
    if path.is_absolute() or any(part in {'..','.'} for part in name.split('/')) or path.as_posix()!=name:
        raise ValueError('恢复集含无效文件路径')
    return path


def application_files(root):
    root=Path(root);result={name for name in ROOT_FILES if (root/name).is_file()}
    for directory in DIRECTORIES:
        for path in (root/directory).rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix!='.pyc':result.add(path.relative_to(root).as_posix())
    return result


# No legacy application fingerprints are approved for a new installation.
PINNED_APPLICATIONS={}


def verify_backup(source,application_root,*,allow_073=False):
    source=Path(source).resolve();application_root=Path(application_root).resolve()
    manifest_path=source/'manifest.json'
    if manifest_path.is_symlink():raise ValueError('恢复清单不能是链接')
    manifest=json.loads(manifest_path.read_text('utf-8'))
    if manifest.get('schema')!='rt.backup/1':raise ValueError('恢复清单格式不支持')
    files=manifest.get('files');counts=manifest.get('row_counts')
    if not isinstance(files,dict) or not REQUIRED<=set(files):raise ValueError('恢复集缺少必需文件')
    if not isinstance(counts,dict) or not {'auth_user','core_blob','django_migrations'}<=set(counts):raise ValueError('恢复集缺少完整数据表计数')
    for table,count in counts.items():
        if not re.fullmatch(r'(core|engineering|manufacturing|auth|django)_[a-z0-9_]+',table) or type(count)!=int or count<0:
            raise ValueError('恢复集数据表计数无效')
    for name,entry in files.items():
        relative_name(name);path=source/name
        if path.resolve()!=path or not path.is_file():raise ValueError('恢复文件缺失或含链接')
        if not isinstance(entry,dict) or type(entry.get('size'))!=int or entry['size']<0 or not re.fullmatch('[a-f0-9]{64}',str(entry.get('sha256',''))):raise ValueError('恢复文件校验项无效')
        if path.stat().st_size!=entry['size'] or digest(path)!=entry['sha256']:raise ValueError('恢复文件大小或摘要不匹配')
    vault=source/'vault'
    if vault.is_symlink() or (not vault.exists() and counts['core_blob']):raise ValueError('恢复文件库缺失或含链接')
    for path in vault.rglob('*'):
        if path.resolve()!=path or path.is_symlink():raise ValueError('恢复文件库不能含链接')
        if path.is_file() and path.relative_to(source).as_posix() not in files:raise ValueError('恢复文件库含未登记文件')
    required_application=set(ROOT_FILES)|{'edm/settings.py','web/src/App.vue'}
    with zipfile.ZipFile(source/'application.zip') as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)):raise ValueError('恢复应用包含重复文件')
        if not required_application<=set(names) or not any(name.startswith('web/dist/') for name in names):raise ValueError('恢复应用包不完整')
        matches=set(names)==application_files(application_root)
        if not matches and not allow_073:raise ValueError('请使用恢复点配套的完整应用，不能混用不同版本源码')
        inventory={}
        for name in names:
            relative_name(name);target=application_root/name
            if target.resolve()!=target:raise ValueError('配套应用文件含链接')
            result=hashlib.sha256();size=0
            with archive.open(name) as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):size+=len(chunk);result.update(chunk)
            inventory[name]=result.hexdigest()
            if matches and (not target.is_file() or size!=target.stat().st_size or inventory[name]!=digest(target)):
                matches=False
        if not matches:
            fingerprint=hashlib.sha256(''.join(n+' '+inventory[n]+'\n' for n in sorted(names)).encode()).hexdigest()
            if not allow_073 or fingerprint not in PINNED_APPLICATIONS:
                raise ValueError('配套应用源码或资源与恢复点不匹配')
    report={'manifest_sha256':digest(manifest_path),'files_verified':len(files),'application_members':len(names),'application_matches':matches,'row_count_tables':len(counts)}
    if not matches:report['compatible_release']=PINNED_APPLICATIONS[fingerprint]
    return manifest,report


def targets(source,runtime,database,application_root,*,existing=False):
    source=Path(source).resolve();runtime=Path(runtime).resolve();root=Path(application_root).resolve()
    if not re.fullmatch(r'edm_restore_[a-z0-9_]{1,48}',database):raise ValueError('目标须为新的 edm_restore_ 小写数据库名')
    if runtime==source or source in runtime.parents or runtime in source.parents:raise ValueError('恢复目录与恢复集必须彼此独立')
    if runtime==root or runtime in root.parents or runtime==root/'runtime' or (root/'runtime/vault')==runtime or (root/'runtime/vault') in runtime.parents:
        raise ValueError('禁止使用当前应用、运行目录或原件库作为恢复目标')
    if root in runtime.parents and root/'runtime' not in runtime.parents:
        raise ValueError('项目内恢复目录须位于 runtime 的独立子目录')
    if existing:
        if not runtime.is_dir() or not (runtime/'secret.key').is_file() or not (runtime/'vault').is_dir():raise ValueError('恢复目标不是完整的既有独立目录')
    elif runtime.exists():raise ValueError('恢复目标目录已存在，不会覆盖')
    return runtime


def verify_runtime_files(manifest,runtime):
    runtime=Path(runtime).resolve()
    for name,entry in manifest['files'].items():
        if name=='secret.key' or name.startswith('vault/'):
            path=runtime/name
            if path.resolve()!=path or not path.is_file() or path.stat().st_size!=entry['size'] or digest(path)!=entry['sha256']:
                raise ValueError('恢复文件或密钥与恢复点不一致')
    for path in (runtime/'vault').rglob('*'):
        if path.is_symlink() or path.resolve()!=path:raise ValueError('恢复文件库不能含链接')
        if path.is_file() and path.relative_to(runtime).as_posix() not in manifest['files']:raise ValueError('恢复文件库含未登记文件')
