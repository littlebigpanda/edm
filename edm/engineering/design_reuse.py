"""Make a new assembly from one fixed, verified dependency manifest."""
import hashlib
import uuid
from pathlib import PurePosixPath

from django.core import signing
from django.db import connection, transaction

from edm.core import services
from edm.core import access as document_access
from edm.core.document_bundles import actor
from edm.core import role_pilot
from edm.core.models import Attachment, AuditEvent, Document, Scope
from edm.core.services import Conflict, Forbidden, canonical, require as doc_require
from . import catalog, dependencies
from .access import require
from .models import DependencyManifest, Item

SALT = 'edm.assembly-design-reuse.1'


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def post_context(user):
    return [role_pilot.enabled(),role_pilot.generation(user)]


def inspect(user, ident, data, *, available=True):
    user = actor(user)
    m = DependencyManifest.objects.select_related('iteration__revision__item', 'root_attachment').get(pk=ident)
    source_item = m.iteration.revision.item
    require(user, 'download', source_item)
    entries = m.content['entries']
    if len(entries) > 100 or sum(e.get('size', 0) for e in entries) > 250 * 1024**2:
        raise ValueError('本次设计复用限 100 个依赖条目、250 MiB')
    validated = dependencies.check_manifest(user, m)
    if m.content.get('candidate_source'):
        from .cad_reference_drafts import live
        from .models import CADTask
        live(CADTask.objects.get(pk=m.content['candidate_source']['task_id']).verification)
    if not validated or validated.result != 'VERIFIED' or m.iteration.revision.status == 'VOID':
        raise Conflict('请选择最近一次干净目录重开核验通过且未作废的固定装配')
    scope = Scope.objects.get(pk=data['scope_id'])
    for action in ('create', 'edit', 'view'):
        doc_require(user, action, scope=scope)
    if not user.profile.company_id or scope.company_id and scope.company_id != user.profile.company_id:
        raise Forbidden()
    namespace = catalog.text(data['namespace'], '命名空间', 40)
    code = catalog.text(data['item_code'], '新装配物料号', 100)
    title = catalog.text(data['title'], '新装配名称')
    reason = catalog.text(data['reason'], '设计复用原因', 500)
    if available and Item.objects.filter(namespace=namespace, code=code).exists():
        raise Conflict('新装配物料号已使用')
    actions = data.get('actions')
    physical = {e['path'] for e in entries if e.get('attachment_id')}
    if not isinstance(actions, dict) or set(actions) != physical:
        raise ValueError('每个实体文件都须明确选择复制、复用或替换')
    rows, files, new_codes = [], {}, set()
    selected_bytes=0
    for entry in entries:
        path = entry['path']
        refs = [edge['from'] for edge in m.content['edges'] if edge['to'] == path]
        if not entry.get('attachment_id'):
            rows.append({**entry, 'action':'declared', 'parents':refs})
            continue
        original = dependencies.attachment_for(user, entry['attachment_id'])
        choice = actions[path]
        if not isinstance(choice, dict):
            raise ValueError('依赖处理方式无效')
        action = choice.get('action')
        fields = {'reuse':{'action'}, 'copy':{'action','code'}, 'replace':{'action','attachment_id'}}
        if action not in fields or set(choice) != fields[action]:
            raise ValueError('依赖处理字段无效')
        if action == 'replace':
            candidate=Attachment.objects.select_related('iteration__revision__document','blob').get(pk=choice['attachment_id'])
            if not document_access.visible_iteration(user,candidate.iteration):
                raise Forbidden()
            doc_require(user,'download',candidate.iteration.revision.document)
            selected_bytes+=candidate.blob.size
            if selected_bytes>250*1024**2:
                raise ValueError('目标固定包超过 250 MiB')
            selected=dependencies.attachment_for(user,candidate.pk)
        else:
            selected=original
            selected_bytes+=selected.blob.size
            if selected_bytes>250*1024**2:
                raise ValueError('目标固定包超过 250 MiB')
        if selected.iteration.revision.status == 'VOID' or original.iteration.revision.status == 'VOID':
            raise Conflict('已作废来源或替代文件不能用于新设计')
        if selected.name != PurePosixPath(path).name:
            raise ValueError('替代文件须保留该参照的原名；改名须先在 CAD 中更新内部引用')
        if action == 'replace' and selected.pk == original.pk:
            raise ValueError('替换应选择不同的固定附件')
        files[path] = selected
        new_code = catalog.text(choice['code'], '新图号', 100) if action == 'copy' else ''
        if new_code:
            if new_code in new_codes or available and Document.objects.filter(namespace=namespace, code=new_code).exists():
                raise Conflict('复制图号已存在或本批重复')
            new_codes.add(new_code)
        rows.append({**entry, 'action':action, 'parents':refs, 'new_code':new_code,
                     'selected_file':str(selected.pk), 'selected_iteration':str(selected.iteration_id),
                     'selected_sha256':selected.blob.sha256, 'selected_size':selected.blob.size,
                     'selected_code':selected.iteration.revision.document.code})
    root_path=m.content['root_path']
    if actions[root_path]['action']!='copy' and any(
            p!=root_path and actions[p]['action']!='copy' and f.pk==files[root_path].pk for p,f in files.items()):
        raise ValueError('复用后的主附件必须在清单中恰好出现一次')
    review = {'manifest_id':str(m.pk), 'manifest_sha256':m.sha256, 'validation':validated.pk,
              'test_only':validated.test_only, 'source_status':m.iteration.revision.status,
              'scope_id':scope.pk,'scope_name':scope.name,'namespace':namespace,'item_code':code,'title':title,
              'reason':reason,'configuration':m.configuration,'root_path':m.content['root_path'],
              'entries':rows,'edges':m.content['edges']}
    return m, scope, files, review


def preview(user, manifest_id, data):
    if not isinstance(data,dict) or len(canonical(data)) > 65536:
        raise ValueError('复用方案过大或无效')
    *_, review = inspect(user,manifest_id,data)
    if inspect(actor(user),manifest_id,data)[-1] != review:
        raise Conflict('来源或权限已变化，请重新预览')
    return {**review,'token':signing.dumps({'u':user.pk,'post':post_context(actor(user)),'m':str(manifest_id),'input':data,'hash':digest(review)},
                                           salt=SALT,compress=True)}


@transaction.atomic
def commit(user, manifest_id, data):
    user = actor(user)
    token = data.get('token')
    if not isinstance(token,str) or len(token)>100000:
        raise ValueError('请先预览固定装配的复用方案')
    key = str(uuid.UUID(str(data['key'])))
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s,%s)',[872103864,user.pk])
    old = AuditEvent.objects.filter(actor=user,action='cad.design.copy',detail__key=key).first()
    try:
        claim = signing.loads(token,salt=SALT,max_age=None if old else 900)
    except signing.BadSignature:
        raise Conflict('复用预览已过期，请重新核对') from None
    if claim['u'] != user.pk or claim['m'] != str(manifest_id):
        raise Forbidden()
    if claim.get('post')!=post_context(user):raise Conflict('活动岗位或岗位配置已变化，须重新预览')
    if old:
        if old.detail['token_hash'] != digest(token):
            raise Conflict('请求标识对应另一复用方案')
        inspect(user,manifest_id,claim['input'],available=False)
        result = old.detail['result']
        dependencies.check_manifest(actor(user),DependencyManifest.objects.get(pk=result['manifest_id']))
        return result
    source = DependencyManifest.objects.get(pk=manifest_id)
    Item.objects.select_for_update().get(pk=source.iteration.revision.item_id)
    ids = [e['attachment_id'] for e in source.content['entries'] if e.get('attachment_id')]
    ids.extend(c['attachment_id'] for c in claim['input']['actions'].values() if c.get('action')=='replace')
    doc_ids=Attachment.objects.filter(pk__in=ids).values_list('iteration__revision__document_id',flat=True)
    list(Document.objects.select_for_update().filter(pk__in=doc_ids).order_by('pk'))
    Scope.objects.select_for_update().get(pk=claim['input']['scope_id'])
    m, scope, files, review = inspect(user,manifest_id,claim['input'])
    if digest(review) != claim['hash']:
        raise Conflict('装配或核验依据已变化，请重新预览')
    copied = []
    for row in review['entries']:
        if row['action'] != 'copy':
            continue
        f = files[row['path']]
        doc = services.create_document(user,scope,{'namespace':review['namespace'],'code':row['new_code'],
             'title':f.iteration.metadata.get('title') or f.name,'category':f.iteration.metadata.get('category') or f.iteration.revision.document.category})
        doc.verification='UNVERIFIED'
        doc.origin={'design_copy':True}
        doc.save(update_fields=['verification','origin'])
        lock=services.checkout(user,doc.pk,doc.version)
        created=services.checkin(user,doc.pk,lock.version,lock.lock_token,[(f.blob,f.path,f.role,f.pairing_note)],
             review['reason'],metadata={'attributes':f.iteration.metadata.get('attributes',{})},cad_sources=[],cad_property_sources=[])
        new=services.active_revision(created).head.attachments.get()
        files[row['path']]=new
        copied.append({'document_id':str(created.pk),'attachment_id':str(new.pk),'code':row['new_code']})
    root = files[m.content['root_path']]
    new_item = catalog.create_item(user,{'scope_id':scope.pk,'namespace':review['namespace'],'code':review['item_code'],
        'kind':'assembly','name':review['title'],'unit':m.iteration.revision.item.unit,'configuration':m.configuration,
        'documents':[{'iteration_id':str(root.iteration_id),'role':'assembly','configuration':m.configuration}]})
    entries = [{**e, **({'attachment_id':str(files[e['path']].pk)} if e.get('attachment_id') else {})} for e in m.content['entries']]
    new_manifest = dependencies.create_manifest(user,new_item.pk,new_item.version,{'root_attachment_id':str(root.pk),
        'configuration':m.configuration,'entries':entries,'edges':m.content['edges']})
    if inspect(actor(user),manifest_id,claim['input'],available=False)[-1]!=review:
        raise Conflict('提交期间来源或复用权限已变化')
    dependencies.check_manifest(actor(user),new_manifest)
    result={'item_id':str(new_item.pk),'item_iteration_id':str(new_manifest.iteration_id),
            'manifest_id':str(new_manifest.pk),'copied':copied,'requires_reopen':True}
    services.audit(actor(user),'cad.design.copy',new_item.pk,key=key,token_hash=digest(token),result=result,
                   source_manifest=str(m.pk),source_hash=m.sha256,review_hash=claim['hash'],actions=claim['input']['actions'],
                   reason=review['reason'])
    return result
