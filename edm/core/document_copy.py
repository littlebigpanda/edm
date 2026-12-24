"""Explicit independent-document reuse, with fixed source, review and atomic receipt."""
from copy import deepcopy
import hashlib
from pathlib import Path
import uuid

from django.core import signing
from django.db import connection, transaction
from . import access, services
from .attributes import iteration_metadata
from .document_bundles import actor
from .models import AuditEvent, Document, Iteration, Scope
from .services import Conflict, Forbidden, canonical, require
from .storage import verify

SALT = 'edm.independent-copy.v1'
AGE = 900


def inputs(data):
    if not isinstance(data, dict) or set(data) != {'source_id', 'scope_id', 'namespace', 'code', 'title', 'reason'}:
        raise ValueError('请提供固定来源、新图号、名称、资料区和复制原因')
    clean = {'source_id': str(uuid.UUID(str(data['source_id'])))}
    if type(data['scope_id']) != int or data['scope_id'] <= 0:
        raise ValueError('目标资料区无效')
    clean['scope_id'] = data['scope_id']
    for key, limit in [('namespace', 40), ('code', 100), ('title', 200), ('reason', 500)]:
        value = data[key]
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise ValueError('复制字段不能为空或超过长度上限')
        clean[key] = value.strip()
    return clean


def source(user, clean):
    user = actor(user)
    iteration = Iteration.objects.select_related('revision__document__current_release__snapshot').get(pk=clean['source_id'])
    doc = iteration.revision.document
    if not access.visible_iteration(user, iteration):
        raise Forbidden()
    require(user, 'download', doc)
    scope = Scope.objects.get(pk=clean['scope_id'])
    for action in ['create', 'edit', 'view']:
        require(user, action, scope=scope)
    if not user.profile.company_id or scope.company_id and scope.company_id != user.profile.company_id:
        raise Forbidden()
    files = list(iteration.attachments.select_related('blob').order_by('path', 'pk'))
    if not files or len(files) > 20 or sum(f.blob.size for f in files) > 250 * 1024**2:
        raise ValueError('独立文档复制限 1—20 个附件和合计 250 MiB')
    from edm.engineering.models import DependencyManifest
    if (iteration.metadata.get('cad_sources') or DependencyManifest.objects.filter(root_attachment__iteration=iteration).exists()
            or any(Path(f.name).suffix.lower() in {'.sldasm', '.zip'} for f in files)):
        raise ValueError('含装配包或 CAD 核验来源的资料须使用完整设计复用流程，不能作为独立文档复制')
    # Validate technical attributes against today's target template; no old
    # CAD verification, approval or dependency mapping is copied as a fact.
    target = Document(title=clean['title'], category=iteration.metadata.get('category') or doc.category)
    metadata = iteration_metadata(target, deepcopy(iteration.metadata.get('attributes', {})))
    return iteration, scope, files, {'source': {'document_id': str(doc.pk), 'iteration_id': str(iteration.pk),
        'code': doc.code, 'revision': iteration.revision.label, 'iteration': iteration.number,
        'title': iteration.metadata.get('title') or doc.code, 'version': doc.version},
        'target': {**clean, 'owner_id': user.profile.company_id, 'scope_name': scope.name}, 'metadata': metadata,
        'files': [{'id': str(f.pk), 'path': f.path, 'name': f.name, 'role': f.role, 'pairing_note': f.pairing_note,
                   'sha256': f.blob.sha256, 'size': f.blob.size} for f in files]}


def preview(user, data):
    clean = inputs(data)
    _, _, _, result = source(user, clean)
    if Document.objects.filter(namespace=clean['namespace'], code=clean['code']).exists():
        raise Conflict('新图号已经存在，请选择其他编号')
    _, _, _, final = source(actor(user), clean)
    if result != final:
        raise Conflict('来源或目标权限在核对期间已变化')
    actor(user)
    digest = hashlib.sha256(canonical(result)).hexdigest()
    token = signing.dumps({'user': user.pk, 'input': clean, 'sha256': digest}, salt=SALT, compress=True)
    return {**result, 'token': token, 'sha256': digest, 'expires_in': AGE}


@transaction.atomic
def commit(user, data):
    if not isinstance(data, dict) or set(data) != {'token', 'key'} or not isinstance(data['token'], str) or len(data['token']) > 12000:
        raise ValueError('请先核对复制预览')
    key = str(uuid.UUID(str(data['key'])))
    user = actor(user)
    # Serialize this account's retry receipts and new-number decisions.
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s,%s)', [872103857, user.pk])
    receipt = AuditEvent.objects.filter(actor=user, action='document.copy', detail__key=key).first()
    token_hash = hashlib.sha256(data['token'].encode()).hexdigest()
    if receipt:
        if receipt.detail['token_sha256'] != token_hash:
            raise Conflict('重复请求标识对应其他复制内容')
        doc = Document.objects.get(pk=receipt.object_id)
        require(actor(user), 'view', doc)
        return receipt.detail['result']
    try:
        claim = signing.loads(data['token'], salt=SALT, max_age=AGE)
    except signing.BadSignature:
        raise Conflict('复制预览已过期，请重新核对') from None
    if claim['user'] != user.pk:
        raise Forbidden()
    clean = inputs(claim['input'])
    identity = Iteration.objects.values_list('revision__document_id', flat=True).get(pk=clean['source_id'])
    Document.objects.select_for_update().get(pk=identity)
    Scope.objects.select_for_update().get(pk=clean['scope_id'])
    iteration, scope, files, reviewed = source(user, clean)
    if hashlib.sha256(canonical(reviewed)).hexdigest() != claim['sha256']:
        raise Conflict('复制来源、属性模板或目标已变化，请重新预览')
    for file in files:
        verify(file.blob)
    doc = services.create_document(user, scope, {**clean, 'category': reviewed['metadata']['category']})
    doc.verification = 'UNVERIFIED'; doc.save(update_fields=['verification'])
    lock = services.checkout(user, doc.pk, doc.version)
    prepared = [(f.blob, f.path, f.role, f.pairing_note) for f in files]
    services.checkin(user, doc.pk, lock.version, lock.lock_token, prepared, clean['reason'],
                     metadata={'attributes': reviewed['metadata']['attributes']}, cad_sources=[], cad_property_sources=[],
                     copy_source={**reviewed['source'], 'manifest_sha256': claim['sha256']})
    doc.refresh_from_db()
    created = services.active_revision(doc).head
    _, _, _, final = source(actor(user), clean)
    if final != reviewed:
        raise Conflict('复制期间来源、账号或目标权限已变化')
    for action in ['view', 'edit']:
        require(actor(user), action, Document.objects.get(pk=doc.pk))
    result = {'document_id': str(doc.pk), 'iteration_id': str(created.pk), 'code': doc.code,
              'source_iteration_id': str(iteration.pk), 'verification': doc.verification}
    services.audit(actor(user), 'document.copy', doc.pk, key=key, token_sha256=token_hash, source=reviewed['source'],
                   manifest_sha256=claim['sha256'], result=result, reason=clean['reason'])
    return result


def _provenance(user, doc_id):
    user = actor(user)
    doc = access.visible_documents(user).get(pk=doc_id)
    require(user, 'view', doc)
    receipt = AuditEvent.objects.filter(action='document.copy', object_id=str(doc.pk)).first()
    if not receipt:
        return {'source': None}
    original = Iteration.objects.select_related('revision__document__current_release__snapshot').get(pk=receipt.detail['source']['iteration_id'])
    if not access.visible_iteration(user, original):
        return {'source': None, 'restricted': True}
    require(user, 'view', original.revision.document)
    actor(user)
    return {'source': receipt.detail['source'], 'created_at': receipt.created_at,
            'target_iteration_id': receipt.detail['result']['iteration_id']}


def provenance(user, doc_id):
    result = _provenance(actor(user), doc_id)
    if _provenance(actor(user), doc_id) != result:
        raise Conflict('复制来源权限已变化，请刷新')
    actor(user)
    return result


def inspect_copies():
    errors=[];count=0
    for receipt in AuditEvent.objects.filter(action='document.copy'):
        count+=1
        try:
            detail=receipt.detail;result=detail['result']
            original=Iteration.objects.get(pk=detail['source']['iteration_id'])
            copied=Iteration.objects.get(pk=result['iteration_id'],revision__document_id=receipt.object_id)
            if copied.metadata.get('copied_from')!={**detail['source'],'manifest_sha256':detail['manifest_sha256']}:
                raise ValueError('copy provenance mismatch')
            fields=('path','blob_id','role','pairing_note')
            if list(original.attachments.order_by('path').values_list(*fields))!=list(copied.attachments.order_by('path').values_list(*fields)):
                raise ValueError('copy original attachment mismatch')
        except (ValueError,KeyError,TypeError,Iteration.DoesNotExist) as error:
            errors.append({'document_copy':receipt.pk,'error':str(error)})
    return {'copies':count,'errors':errors}
