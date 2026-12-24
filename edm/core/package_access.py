"""Recheck the entire fixed package immediately before handing it to a client."""
import hashlib

from .document_bundles import actor
from .models import Attachment, Iteration, Release
from .access import can, visible_iteration
from .services import Forbidden, Conflict, canonical, require


def document(user, release_id):
    fresh = actor(user)
    release = Release.objects.select_related('revision__document', 'snapshot__iteration__revision__document').get(pk=release_id)
    require(fresh, 'download', release.revision.document)
    if not visible_iteration(fresh, release.snapshot.iteration):
        raise Forbidden()
    return fresh, release


def attachment(user, attachment_id):
    # No disk I/O after these checks: bytes were verified while building the ZIP.
    file = Attachment.objects.select_related('iteration__revision__document').get(pk=attachment_id)
    doc = file.iteration.revision.document
    if doc.verification == 'IMPORT_RETRACTED':
        raise Conflict('已撤销导入不能用于装配或 CAD 任务')
    if not visible_iteration(user, file.iteration) or not can(user, 'download', doc):
        raise Forbidden()
    return file


def dependency(user, manifest_id):
    from edm.engineering.models import DependencyManifest
    from edm.engineering.access import require as engineering_require, visible_iteration as engineering_visible
    from edm.engineering.cad_reference_drafts import check_origin
    fresh = actor(user)
    manifest = DependencyManifest.objects.select_related('iteration__revision__item').get(pk=manifest_id)
    engineering_require(fresh, 'download', manifest.iteration.revision.item)
    if not engineering_visible(fresh, manifest.iteration):
        raise Forbidden()
    if hashlib.sha256(canonical(manifest.content)).hexdigest() != manifest.sha256:
        raise Conflict('依赖清单摘要不一致')
    check_origin(manifest)
    for entry in manifest.content['entries']:
        if entry.get('attachment_id'):
            file = attachment(fresh, entry['attachment_id'])
            if file.blob.sha256 != entry['sha256'] or file.blob.size != entry['size']:
                raise Conflict('依赖文件与固定校验值不一致')
    return fresh, manifest


def engineering(user, release_id):
    from edm.engineering.models import EngineeringRelease, Item, BOM
    from edm.engineering.access import require as engineering_require
    from edm.engineering.workflow import permitted, read_snapshot
    fresh = actor(user)
    release = EngineeringRelease.objects.select_related('snapshot__change').get(pk=release_id)
    permitted(fresh, release.snapshot.change, 'download')
    manifest = read_snapshot(fresh, release.snapshot)
    for entry in manifest['items']:
        engineering_require(fresh, 'download', Item.objects.get(pk=entry['item_id']))
    for entry in manifest['boms']:
        engineering_require(fresh, 'download', BOM.objects.get(pk=entry['bom_id']))
    for entry in manifest['referenced_documents']:
        iteration = Iteration.objects.select_related('revision__document').get(pk=entry['iteration_id'])
        require(fresh, 'download', iteration.revision.document)
        if not visible_iteration(fresh, iteration):
            raise Forbidden()
    for dependency in manifest['dependencies']:
        for entry in dependency['content']['entries']:
            if entry.get('attachment_id'):
                attachment(fresh, entry['attachment_id'])
    return fresh, release
