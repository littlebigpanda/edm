"""Immutable node input closure; no public vault paths or floating latest references."""
import hashlib
from pathlib import PurePosixPath
from edm.core.models import Attachment
from edm.core.services import canonical,Conflict,Forbidden
from edm.core.storage import validate_path,verify
from .dependencies import attachment_for,check_manifest

MAX_INPUT_BYTES=500*1024*1024

def digest(value):return hashlib.sha256(canonical(value)).hexdigest()

def freeze(user,root,configuration,dependency=None):
    entries=[];seen=set()
    if dependency:
        if dependency.root_attachment_id!=root.pk or dependency.configuration!=configuration:raise Conflict('依赖包主文件或配置不匹配')
        check_manifest(user,dependency)
        source=dependency.content['entries']
    else:
        source=[{'attachment_id':str(file.pk),'path':file.path,'configuration':configuration,'reference_type':'file'}
            for file in root.iteration.attachments.order_by('path')]
    for entry in source:
        path=validate_path(entry['path'])
        if path.casefold() in seen:raise ValueError('任务包路径存在大小写冲突')
        seen.add(path.casefold())
        if entry.get('attachment_id'):
            file=attachment_for(user,entry['attachment_id'])
            entries.append({'path':path,'attachment_id':str(file.pk),'iteration_id':str(file.iteration_id),
                'sha256':file.blob.sha256,'size':file.blob.size,'configuration':entry.get('configuration',configuration),
                'reference_type':entry.get('reference_type','file')})
        else:
            entries.append({'path':path,'attachment_id':None,'configuration':entry.get('configuration',configuration),
                'reference_type':entry.get('reference_type','external'),'missing':entry.get('missing',False)})
    if not 1<=len(entries)<=2000 or sum(row.get('size',0) for row in entries)>MAX_INPUT_BYTES:raise ValueError('CAD 节点任务包限 2000 项、500 MB')
    roots=[row for row in entries if row.get('attachment_id')==str(root.pk)]
    if len(roots)!=1:raise ValueError('CAD 任务包须唯一包含指定主文件')
    paths={row['path'].casefold() for row in entries}
    if any(any(parent.as_posix().casefold() in paths for parent in PurePosixPath(row['path']).parents if parent.as_posix()!='.') for row in entries):
        raise ValueError('CAD 任务包文件与目录路径冲突')
    return {'schema':'rt.cad-input/1','root_path':roots[0]['path'],'configuration':configuration,
        'dependency_id':str(dependency.pk) if dependency else None,'dependency_sha256':dependency.sha256 if dependency else None,
        'basis':'fixed_dependency' if dependency else 'same_iteration_attachments','entries':sorted(entries,key=lambda row:row['path'])}

def manifest(task):
    if task.input_manifest:
        if digest(task.input_manifest)!=task.input_sha256:raise Conflict('CAD 任务包摘要不一致')
        return task.input_manifest
    # Legacy jobs remain bound to their original single attachment.
    file=task.attachment
    return {'schema':'rt.cad-input/1','root_path':file.name,'configuration':task.configuration,'dependency_id':None,
        'dependency_sha256':None,'basis':'legacy_single_file','entries':[{'path':file.name,'attachment_id':str(file.pk),
        'iteration_id':str(file.iteration_id),'sha256':file.blob.sha256,'size':file.blob.size,
        'configuration':task.configuration,'reference_type':'file'}]}

def authorize(user,task,verify_bytes=False):
    value=manifest(task)
    if value['configuration']!=task.configuration:raise Conflict('CAD 任务包配置不一致')
    roots=[row for row in value['entries'] if row.get('attachment_id')==str(task.attachment_id)]
    if len(roots)!=1 or roots[0]['path']!=value['root_path'] or roots[0]['sha256']!=task.source_hash:raise Conflict('CAD 主文件绑定不一致')
    files=[]
    for row in value['entries']:
        if not row.get('attachment_id'):continue
        file=attachment_for(user,row['attachment_id'])
        if file.blob.sha256!=row['sha256'] or file.blob.size!=row['size'] or str(file.iteration_id)!=row['iteration_id']:raise Conflict('CAD 固定依赖版本不一致')
        if verify_bytes:verify(file.blob)
        files.append((row,file))
    if task.input_dependency_id:
        dependency=task.input_dependency
        if str(dependency.pk)!=value['dependency_id'] or dependency.sha256!=value['dependency_sha256']:raise Conflict('CAD 依赖清单绑定不一致')
        check_manifest(user,dependency)
    return value,files
