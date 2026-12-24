"""Resumable, bounded uploads bind a checkout and commit one complete immutable iteration."""
from datetime import timedelta
from pathlib import Path
import hashlib
import os
import re
import uuid
from django.conf import settings
from django.core.files import File
from django.db import transaction,connection
from django.utils import timezone
from .models import Document,UploadSession,UploadChunk,MigrationRow
from .services import require,expected,active_revision,checkout,checkin,prepare_files,audit,Conflict,Forbidden,canonical
from .attributes import template_for,iteration_metadata
from .storage import validate_path,file_digest
from .file_formats import ORIGINAL_FORMATS

CHUNK_BYTES=8*1024*1024
FILE_BYTES=2*1024**3
PACKET_BYTES=4*1024**3


def lock_creation(user,kind,key):
    value=int.from_bytes(hashlib.sha256(canonical([kind,user.pk,key])).digest()[:8],'big',signed=True)
    with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock(%s)',[value])

def clean_manifest(value):
    if not isinstance(value,list) or not 1<=len(value)<=20:raise ValueError('附件清单限 1—20 项')
    result=[];seen=set();total=0
    for row in value:
        if not isinstance(row,dict):raise ValueError('附件清单无效')
        path=validate_path(row.get('path',''));size=row.get('size')
        if path.casefold() in seen:raise ValueError('路径大小写重复，不自动改名')
        if type(size)!=int or not 1<=size<=FILE_BYTES:raise ValueError('单文件大小限 1 字节—2 GB')
        role=row.get('role','native');suffix=Path(path).suffix.lower()
        if suffix not in ORIGINAL_FORMATS:raise ValueError('附件格式不在归档范围')
        if role not in {'native','pdf','step','reference'} or (role=='pdf' and suffix!='.pdf') or (role=='step' and suffix not in {'.step','.stp'}):raise ValueError('文件角色与格式不匹配')
        if (suffix=='.pdf' or role=='step') and size>settings.MAX_FILE_BYTES:raise ValueError('配套 PDF/STEP 限 100 MB；较大 CAD 原件请选择原件角色')
        note=row.get('pairing_note','')
        if not isinstance(note,str) or len(note)>300 or (role in {'pdf','step'} and not note.strip()):raise ValueError('请填写配套文件与原件/配置的核验说明')
        sha=row.get('sha256','')
        if not isinstance(sha,str) or (sha and not re.fullmatch('[a-f0-9]{64}',sha)):raise ValueError('文件摘要无效')
        chunk_hashes=row.get('chunk_sha256')
        if chunk_hashes is not None and (not isinstance(chunk_hashes,list) or len(chunk_hashes)!=(size+CHUNK_BYTES-1)//CHUNK_BYTES
            or any(not isinstance(value,str) or not re.fullmatch('[a-f0-9]{64}',value) for value in chunk_hashes)):
            raise ValueError('原文件分块摘要数量或格式无效')
        total+=size;seen.add(path.casefold())
        result.append({'path':path,'size':size,'role':role,'pairing_note':note.strip(),'sha256':sha})
        if chunk_hashes is not None:result[-1]['chunk_sha256']=chunk_hashes
    if total>PACKET_BYTES:raise ValueError('单次续传检入总量限 4 GB')
    return result

def authorize(user,session,writing=True):
    if session.actor_id!=user.pk:raise Forbidden()
    require(user,'edit',session.document)
    if writing and (session.status!='OPEN' or session.expires<=timezone.now()):raise Conflict('上传任务已结束或过期，请保留原文件并建立新的上传任务')

def check_lock(user,session):
    doc=Document.objects.select_for_update().get(pk=session.document_id)
    require(user,'edit',doc);expected(doc,session.version)
    if doc.lock_owner_id!=user.pk or str(doc.lock_token)!=str(session.lock_token) or not doc.lock_until or doc.lock_until<=timezone.now():
        raise Conflict('检出已失效；请重新检出并绑定本上传任务，不能使用旧凭据提交')
    if active_revision(doc).status!='DRAFT' or active_revision(doc).head_id!=session.source_head_id or doc.verification=='IMPORT_RETRACTED':
        raise Conflict('工作内容已变化或导入已撤销，请建立新的上传任务')
    return doc

def chunk_path(session,index,offset):
    root=(settings.RUNTIME/'uploads'/str(session.pk)).resolve()
    result=root/str(index)/str(offset)
    if not result.resolve().is_relative_to(root):raise ValueError('上传暂存路径无效')
    return result


def chunk_size(session,index,offset):
    if type(index)!=int or not 0<=index<len(session.manifest) or type(offset)!=int or offset<0 or offset%CHUNK_BYTES:
        raise ValueError('分块位置无效')
    size=min(CHUNK_BYTES,session.manifest[index]['size']-offset)
    if size<=0:raise ValueError('分块位置超出文件范围')
    return size


def valid_chunk(path,size,sha):
    try:return path.is_file() and path.stat().st_size==size and file_digest(path)==sha
    except FileNotFoundError:return False


def check_source_hash(session,index,offset,sha):
    hashes=session.manifest[index].get('chunk_sha256')
    if hashes and hashes[offset//CHUNK_BYTES]!=sha:raise Conflict('所选文件与建任务时的原文件不同，请重新选择原文件')


def source(user,document_id):
    """Read one editable working head and current template, never historical fallback."""
    from .document_bundles import actor
    user=actor(user)
    doc=Document.objects.get(pk=document_id);require(user,'edit',doc);require(user,'view',doc)
    revision=active_revision(doc)
    if revision.status!='DRAFT' or doc.verification=='IMPORT_RETRACTED':raise Conflict('只能向活动草稿检入')
    result={'id':str(doc.pk),'code':doc.code,'title':doc.title,'category':doc.category,'version':doc.version,
            'source_head_id':str(revision.head_id) if revision.head_id else None,
            'attributes':revision.head.metadata.get('attributes',{}) if revision.head_id else {},
            'source_template':revision.head.metadata.get('attribute_template') if revision.head_id else None,
            'template':template_for(doc.category)}
    fresh=Document.objects.get(pk=doc.pk);current_user=actor(user);require(current_user,'edit',fresh);require(current_user,'view',fresh)
    fresh_revision=active_revision(fresh)
    if fresh.version!=doc.version or fresh_revision.status!='DRAFT' or fresh_revision.head_id!=revision.head_id or template_for(fresh.category)!=result['template']:
        raise Conflict('草稿或属性模板已变化，请重新选择资料')
    return result


@transaction.atomic
def verify_chunk(user,session_id,index,offset,sha):
    # Verify at most one 8 MB block per request, keeping large NAS resumes bounded.
    Document.objects.select_for_update().get(pk=UploadSession.objects.values_list('document_id',flat=True).get(pk=session_id))
    session=UploadSession.objects.select_for_update().select_related('document').get(pk=session_id)
    authorize(user,session);check_lock(user,session)
    size=chunk_size(session,index,offset)
    if not isinstance(sha,str) or not re.fullmatch('[a-f0-9]{64}',sha):raise ValueError('分块摘要无效')
    check_source_hash(session,index,offset,sha)
    chunk=session.chunks.filter(file_index=index,offset=offset).first()
    if chunk and (chunk.sha256!=sha or chunk.size!=size):raise Conflict('所选文件与已接收分块不同，不能拼接')
    return {'file_index':index,'offset':offset,'size':size,'sha256':sha,
            'verified':bool(chunk and valid_chunk(chunk_path(session,index,offset),size,sha))}

@transaction.atomic
def begin(user,data):
    key=data.get('key','')
    if not isinstance(key,str) or not 1<=len(key)<=100:raise ValueError('上传任务幂等标识无效')
    lock_creation(user,'upload',key)
    existing=UploadSession.objects.filter(actor=user,key=key).select_related('document').first()
    files=clean_manifest(data.get('files'))
    if existing:
        authorize(user,existing,False)
        if (str(existing.document_id)!=str(data.get('document_id')) or existing.manifest!=files
            or existing.reason!=str(data.get('reason','')).strip() or existing.attributes!=data.get('attributes',{})
            or str(existing.migration_row_id or '')!=str(data.get('migration_row_id') or '')):
            raise Conflict('上传标识已用于另一份内容或属性')
        return existing
    if any(not file['sha256'] and not file.get('chunk_sha256') for file in files):
        raise ValueError('新上传任务须提供完整文件 SHA-256 或全部分块摘要，请重新选择原文件核验')
    doc=Document.objects.select_for_update().get(pk=data['document_id']);require(user,'edit',doc);expected(doc,data.get('version'))
    if active_revision(doc).status!='DRAFT' or doc.verification=='IMPORT_RETRACTED':raise Conflict('只能向活动草稿检入')
    reason=data.get('reason','')
    if not isinstance(reason,str) or not reason.strip() or len(reason)>500:raise ValueError('请填写检入原因')
    if 'source_head_id' in data and str(data['source_head_id'] or '')!=str(active_revision(doc).head_id or ''):
        raise Conflict('工作迭代已变化，请重新选择资料并核对属性')
    if 'template' in data and data['template']!=template_for(doc.category):
        raise Conflict('属性模板已变化，请重新选择资料并核对属性')
    attributes=data.get('attributes',{});iteration_metadata(doc,attributes)
    if not doc.lock_owner_id or not doc.lock_until or doc.lock_until<=timezone.now():doc=checkout(user,doc.pk,doc.version)
    if doc.lock_owner_id!=user.pk:raise Conflict('资料由其他人检出')
    row=MigrationRow.objects.select_for_update().get(pk=data['migration_row_id']) if data.get('migration_row_id') else None
    if row:
        if row.job.actor_id!=user.pk or row.document_id!=doc.pk or row.status!='CREATED':raise Forbidden()
        expected_files=clean_manifest(row.source['files'])
        # A legacy manifest may omit block hashes. Bind them now without changing its declared paths/content.
        comparison=[{key:value for key,value in file.items() if key!='chunk_sha256' or 'chunk_sha256' in expected_file}
                    for file,expected_file in zip(files,expected_files)]
        if comparison!=expected_files or len(files)!=len(expected_files):raise Conflict('迁移附件与已确认的批次清单不一致')
    session=UploadSession.objects.create(actor=user,document=doc,key=key,version=doc.version,lock_token=doc.lock_token,
        source_head=active_revision(doc).head,manifest=files,template=template_for(doc.category),attributes=attributes,
        reason=reason.strip(),expires=timezone.now()+timedelta(hours=48),migration_row=row)
    audit(user,'upload.begin',session.pk,document=str(doc.pk),files=len(files),bytes=sum(row['size'] for row in files))
    return session

def status(user,session):
    authorize(user,session,False)
    current_template=template_for(session.document.category) if session.status=='OPEN' else session.template
    chunks=[]
    for chunk in session.chunks.order_by('file_index','offset'):
        path=chunk_path(session,chunk.file_index,chunk.offset)
        present=path.is_file() and path.stat().st_size==chunk.size
        chunks.append({'file_index':chunk.file_index,'offset':chunk.offset,'size':chunk.size,'sha256':chunk.sha256,'present':present})
    return {'id':str(session.pk),'document_id':str(session.document_id),'document_code':session.document.code,
        'status':session.status,'expires':session.expires,'files':session.manifest,'chunks':chunks,'chunk_bytes':CHUNK_BYTES,
        'reason':session.reason,'attributes':session.attributes,'template':session.template,
        'current_template':current_template,'template_changed':current_template!=session.template,
        'receipt_iteration_id':str(session.receipt_id) if session.receipt_id else None,'version':session.version,
        'verified_files':list(session.receipt.attachments.order_by('path').values('path','blob__sha256','blob__size')) if session.receipt_id else [],
        'migration_row_id':session.migration_row_id,'expired':session.expires<=timezone.now()}

@transaction.atomic
def receive(user,session_id,index,offset,payload,sha):
    Document.objects.select_for_update().get(pk=UploadSession.objects.values_list('document_id',flat=True).get(pk=session_id))
    session=UploadSession.objects.select_for_update().select_related('document').get(pk=session_id)
    authorize(user,session);check_lock(user,session)
    size=chunk_size(session,index,offset)
    if size<=0 or len(payload)!=size or not re.fullmatch('[a-f0-9]{64}',str(sha)) or hashlib.sha256(payload).hexdigest()!=sha:
        raise ValueError('分块长度或 SHA-256 不一致')
    check_source_hash(session,index,offset,sha)
    existing=UploadChunk.objects.filter(session=session,file_index=index,offset=offset).first()
    if existing and (existing.sha256!=sha or existing.size!=size):raise Conflict('相同分块标识不能替换内容')
    target=chunk_path(session,index,offset);target.parent.mkdir(parents=True,exist_ok=True)
    healthy=valid_chunk(target,size,sha)
    repair=target.exists() and not healthy
    if repair and not existing:raise Conflict('未登记的暂存分块与本次内容不同，请取消任务后重新上传')
    if not healthy:
        temporary=target.with_name(target.name+'.'+uuid.uuid4().hex+'.part')
        try:
            with temporary.open('xb') as stream:stream.write(payload);stream.flush();os.fsync(stream.fileno())
            if repair:os.replace(temporary,target)
            else:os.link(temporary,target)
        finally:temporary.unlink(missing_ok=True)
    if not existing:UploadChunk.objects.create(session=session,file_index=index,offset=offset,size=size,sha256=sha)
    if existing and not healthy:audit(user,'upload.chunk.repair',session.pk,file_index=index,offset=offset,sha256=sha)
    return {'ok':True,'offset':offset,'sha256':sha,'repaired':bool(existing and not healthy)}

@transaction.atomic
def rebind(user,session_id,data):
    Document.objects.select_for_update().get(pk=UploadSession.objects.values_list('document_id',flat=True).get(pk=session_id))
    session=UploadSession.objects.select_for_update().select_related('document').get(pk=session_id);authorize(user,session)
    doc=Document.objects.select_for_update().get(pk=session.document_id);expected(doc,data.get('version'))
    if active_revision(doc).head_id!=session.source_head_id:raise Conflict('期间已有新的检入，不能把旧上传并入新内容')
    if not doc.lock_owner_id or not doc.lock_until or doc.lock_until<=timezone.now():doc=checkout(user,doc.pk,doc.version)
    if doc.lock_owner_id!=user.pk:raise Conflict('资料由其他人检出')
    if 'attributes' in data:
        iteration_metadata(doc,data['attributes']);session.attributes=data['attributes'];session.template=template_for(doc.category)
    session.version=doc.version;session.lock_token=doc.lock_token;session.save()
    audit(user,'upload.rebind',session.pk,document=str(doc.pk),version=doc.version)
    return session

@transaction.atomic
def commit(user,session_id):
    Document.objects.select_for_update().get(pk=UploadSession.objects.values_list('document_id',flat=True).get(pk=session_id))
    session=UploadSession.objects.select_for_update().select_related('document').get(pk=session_id)
    authorize(user,session,False)
    if session.status=='COMMITTED':return session
    authorize(user,session);doc=check_lock(user,session)
    if template_for(doc.category)!=session.template:raise Conflict('属性模板已更新，请刷新属性并重新绑定上传任务')
    streams=[];assembled=[]
    try:
        for index,file in enumerate(session.manifest):
            folder=settings.RUNTIME/'uploads'/str(session.pk)/'assembled';folder.mkdir(parents=True,exist_ok=True)
            target=folder/(str(index)+'-'+uuid.uuid4().hex)
            with target.open('xb') as output:
                assembled.append(target)
                for offset in range(0,file['size'],CHUNK_BYTES):
                    chunk=session.chunks.filter(file_index=index,offset=offset).first();path=chunk_path(session,index,offset)
                    if not chunk or not path.is_file() or path.stat().st_size!=chunk.size or file_digest(path)!=chunk.sha256:raise Conflict('存在缺失或损坏分块，请重新选择原文件续传')
                    check_source_hash(session,index,offset,chunk.sha256)
                    with path.open('rb') as source:
                        for block in iter(lambda:source.read(1024*1024),b''):output.write(block)
            stream=File(target.open('rb'),name=Path(file['path']).name);streams.append((stream,target))
        prepared=prepare_files([stream for stream,_ in streams],session.manifest,file_limit=FILE_BYTES,packet_limit=PACKET_BYTES)
        checkin(user,doc.pk,session.version,session.lock_token,prepared,session.reason,metadata={'attributes':session.attributes})
        doc.refresh_from_db();session.receipt=active_revision(doc).head;session.status='COMMITTED';session.save(update_fields=['receipt','status'])
        if session.migration_row_id:
            row=MigrationRow.objects.select_for_update().get(pk=session.migration_row_id)
            if row.status!='CREATED' or row.iteration_id:raise Conflict('迁移行已处理')
            row.iteration=session.receipt;row.status='UPLOADED';row.error='';row.save()
        audit(user,'upload.commit',session.pk,document=str(doc.pk),iteration=str(session.receipt_id),files=len(prepared))
        return session
    finally:
        for stream,_ in streams:stream.close()
        for path in assembled:path.unlink(missing_ok=True)

@transaction.atomic
def cancel(user,session_id):
    Document.objects.select_for_update().get(pk=UploadSession.objects.values_list('document_id',flat=True).get(pk=session_id))
    session=UploadSession.objects.select_for_update().select_related('document').get(pk=session_id);authorize(user,session,False)
    if session.status=='COMMITTED':raise Conflict('已提交的原件不能通过取消上传删除')
    session.status='ABORTED';session.save(update_fields=['status']);audit(user,'upload.cancel',session.pk)
    return session
