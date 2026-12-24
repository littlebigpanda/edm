"""Explicit fixed-iteration downloads; never substitute heads or skip denied files."""
import csv
import hashlib
import io
import shutil
import uuid
import zipfile
from pathlib import PurePosixPath
from django.conf import settings
from django.contrib.auth.models import User
from django.core import signing
from django.db import connection, transaction
from django.http import FileResponse
from .access import visible_documents, visible_iteration, iteration_status
from .models import Iteration, Profile
from .query_tools import safe_cell
from .services import Forbidden, Conflict, canonical, audit
from .storage import path_for, validate_path, file_digest

MAX_ITEMS = 50
MAX_FILES = 200
MAX_BYTES = 250 * 1024**2
TOKEN_AGE = 15 * 60
SALT = 'edm.document-bundle.v1'


def actor(user):
    fresh = User.objects.get(pk=user.pk)
    if not fresh.is_active or fresh.password != user.password or Profile.objects.filter(user=fresh, must_change_password=True).exists():
        raise Forbidden()
    bound=getattr(user,'_edm_pilot',None)
    if bound:
        from .role_pilot import state
        current=state(fresh)
        if (bound['active'],bound['version'])!=(current['active'],current['version']):raise Forbidden()
        fresh._edm_pilot=current
    return fresh


def selection(data):
    if not isinstance(data, dict):raise ValueError('下载清单须为对象')
    items = data.get('items')
    mode = data.get('mode')
    if mode not in ('all', 'pdf') or not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError('请选择 1—50 个具体版本，并指定原件或 PDF')
    refs = []
    for item in items:
        if not isinstance(item, dict):raise ValueError('下载清单格式无效')
        refs.append({'document_id': str(uuid.UUID(str(item.get('document_id')))),
                     'iteration_id': str(uuid.UUID(str(item.get('iteration_id'))))})
    if len({item['iteration_id'] for item in refs}) != len(refs):raise ValueError('下载清单包含重复版本')
    return refs, mode


def manifest(user, refs, mode):
    user = actor(user)
    ids = [row['document_id'] for row in refs]
    allowed = {action: set(map(str, visible_documents(user, action).filter(pk__in=ids).values_list('pk', flat=True)))
               for action in ('view', 'history', 'download', 'download_pdf')}
    def check(_user, action, doc):return str(doc.pk) in allowed[action]
    iterations = {str(it.pk): it for it in Iteration.objects.filter(pk__in=[row['iteration_id'] for row in refs])
                  .select_related('revision__document__current_release__snapshot').prefetch_related('attachments__blob')}
    # Authorize the entire selection before revealing filenames, counts or missing-PDF hints.
    for ref in refs:
        it = iterations.get(ref['iteration_id'])
        if not it or str(it.revision.document_id) != ref['document_id'] or not visible_iteration(user, it, permission_check=check):raise Forbidden()
        if not check(user, 'download', it.revision.document) and not (mode == 'pdf' and check(user, 'download_pdf', it.revision.document)):raise Forbidden()
    rows, sources, count, size = [], {}, 0, 0
    for index, ref in enumerate(refs, 1):
        it = iterations[ref['iteration_id']];doc = it.revision.document
        # Short generated folders isolate identical original names without renaming originals.
        folder = f'{index:03d}_{str(it.pk)[:8]}'
        files, names = [], set()
        for attachment in sorted(it.attachments.all(), key=lambda a: a.path):
            if mode == 'pdf' and PurePosixPath(attachment.name).suffix.lower() != '.pdf':continue
            original_path = validate_path(attachment.path)
            archive_path = validate_path(folder + '/' + original_path)
            key = archive_path.casefold()
            if any(key == name or key.startswith(name + '/') or name.startswith(key + '/') for name in names):
                raise ValueError('附件路径大小写或文件夹冲突，无法安全解压到 Windows')
            names.add(archive_path.casefold())
            count += 1;size += attachment.blob.size
            if count > MAX_FILES or size > MAX_BYTES:raise ValueError('单包最多 200 个附件、250 MiB，请拆分下载清单')
            files.append({'id':str(attachment.pk),'name':attachment.name,'path':original_path,'archive_path':archive_path,
                          'size':attachment.blob.size,'sha256':attachment.blob.sha256,'role':attachment.role})
            sources[archive_path] = attachment.blob
        if not files:raise ValueError(f'{doc.code} 的所选版本没有可下载的' + (' PDF' if mode == 'pdf' else '附件'))
        rows.append({**ref,'namespace':doc.namespace,'code':doc.code,'legacy_code':doc.legacy_code,
                     'title':it.metadata.get('title', doc.title),'revision':it.revision.label,'iteration':it.number,
                     'status':iteration_status(it),'folder':folder,'files':files})
    return {'schema':'rt.document-bundle/1','mode':mode,'items':rows,'file_count':count,'total_bytes':size}, sources


def preview(user, data):
    refs, mode = selection(data)
    result, _ = manifest(user, refs, mode)
    digest = hashlib.sha256(canonical(result)).hexdigest()
    token = signing.dumps({'user':user.pk,'items':refs,'mode':mode,'sha256':digest}, salt=SALT, compress=True)
    return {**result,'manifest_sha256':digest,'token':token,'expires_in':TOKEN_AGE}


def copy_verified(archive, path, blob):
    digest = hashlib.sha256();size = 0
    try:
        with path_for(blob).open('rb') as source, archive.open(path, 'w') as target:
            for chunk in iter(lambda:source.read(1024**2), b''):
                size += len(chunk)
                if size > blob.size:raise Conflict('原件大小校验失败，下载已停止')
                digest.update(chunk);target.write(chunk)
    except OSError as exc:raise Conflict('原件读取失败，下载已停止，请联系管理员核查存储') from exc
    if size != blob.size or digest.hexdigest() != blob.sha256:raise Conflict('原件摘要校验失败，下载已停止')


class BundleResponse(FileResponse):
    def __init__(self, path):
        self.bundle_path = path
        super().__init__(path.open('rb'), as_attachment=True, filename='EDM-documents.zip', content_type='application/zip')

    def close(self):
        try:super().close()
        finally:self.bundle_path.unlink(missing_ok=True)


@transaction.atomic
def download(user, token):
    if not isinstance(token, str) or len(token) > 24000:raise ValueError('请先核对下载清单')
    try:claim = signing.loads(token, salt=SALT, max_age=TOKEN_AGE)
    except signing.BadSignature:raise Conflict('下载清单已过期或无效，请重新核对') from None
    if claim.get('user') != user.pk:raise Forbidden()
    refs, mode = selection(claim)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s, %s)', [872103821, user.pk])
        if not cursor.fetchone()[0]:raise Conflict('当前账号正在生成另一份下载包，请稍后重试')
    result, sources = manifest(user, refs, mode)
    if hashlib.sha256(canonical(result)).hexdigest() != claim['sha256']:raise Conflict('版本状态或附件已变化，请重新核对清单')
    directory = settings.RUNTIME / 'tmp';directory.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(directory).free < result['total_bytes'] + 64 * 1024**2:raise Conflict('临时存储空间不足，请联系管理员')
    path = directory / f'bundle-{uuid.uuid4()}.zip'
    response = None
    try:
        with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_STORED) as archive:
            archive.writestr('_edm/manifest.json', canonical(result))
            sheet = io.StringIO(newline='');writer = csv.writer(sheet)
            writer.writerow(['命名空间','图号','名称','修订','迭代','状态','原路径','包内路径','字节数','SHA-256'])
            for row in result['items']:
                for entry in row['files']:
                    copy_verified(archive, entry['archive_path'], sources[entry['archive_path']])
                    writer.writerow([safe_cell(value) for value in (row['namespace'],row['code'],row['title'],row['revision'],row['iteration'],row['status'],entry['path'],entry['archive_path'],entry['size'],entry['sha256'])])
            archive.writestr('_edm/图纸清单.csv', sheet.getvalue().encode('utf-8-sig'))
        digest = file_digest(path)
        # Reload accounts, grants and lifecycle after I/O; never reuse request permission caches here.
        fresh, _ = manifest(user, refs, mode)
        if fresh != result:raise Conflict('生成期间版本状态已变化，请重新核对清单')
        audit(user, 'document.bundle.download', mode=mode, iterations=[r['iteration_id'] for r in refs],
              manifest_sha256=claim['sha256'], sha256=digest, file_count=result['file_count'], total_bytes=result['total_bytes'])
        response = BundleResponse(path)
        response['X-Content-SHA256'] = digest
        return response
    finally:
        if response is None:path.unlink(missing_ok=True)
