"""Authenticated, read-only check of a particular electronic or numbered paper copy."""
from hashlib import sha256
import re
from uuid import UUID

from django.conf import settings
from django.utils import timezone

from edm.core.access import document_actions, role, visible_iteration
from edm.core.document_bundles import actor
from edm.core.services import Conflict, Forbidden, audit, canonical
from . import distribution_state as lifecycle
from .distribution import issuer, metadata_access, receiver_restriction
from .models import ControlledCopy, Distribution, PaperCopy, Receipt


def bound(copy, dist, recipient_id, *, paper=False):
    """Compare the *issued* PDF set with its own release, even after supersession."""
    manifest = copy.manifest
    release = dist.document_release
    if not release:
        return False
    snapshot = release.snapshot
    try:
        if (manifest['distribution_id'] != str(dist.pk) or manifest['recipient_id'] != recipient_id
                or release.revision_id != snapshot.iteration.revision_id
                or sha256(canonical(snapshot.manifest)).hexdigest() != snapshot.sha256):
            return False
        if paper and manifest['paper_serial'] != copy.serial:
            return False
        # Pre-0.66 copies have no printed verification ID. Only exact stored identities
        # and complete PDF sets qualify; never infer a match from title, name or serial.
        if paper or 'verification' in manifest:
            if manifest['release_id'] != str(release.pk) or manifest['snapshot_sha256'] != snapshot.sha256:
                return False
        if 'verification' in manifest:
            label = manifest['verification']
            if (label['id'] != str(copy.pk) or label['kind'] != ('paper' if paper else 'controlled')
                    or label['version'] != f'{release.revision.label}.{snapshot.iteration.number}'):
                return False
        expected = sorted((entry['id'], item['id'], entry['path'], entry['sha256'])
                          for item in snapshot.manifest['items'] if item['id'] == str(snapshot.iteration_id)
                          for entry in item['files'] if entry['role'] == 'pdf')
        files = sorted((e['attachment_id'], e['iteration_id'], e['path'], e['sha256']) for e in manifest['files'])
        return bool(files) and expected == files
    except (TypeError, KeyError, AttributeError):
        return False


def parse(data):
    if (not isinstance(data, dict) or set(data) - {'id', 'serial', 'previous'}
            or ('id' in data) == ('serial' in data)
            or ('previous' in data and not re.fullmatch('[0-9a-f]{64}', str(data['previous'])))):
        raise ValueError('请提供一个副本核验编号或纸本编号')
    if 'serial' in data:
        if not isinstance(data['serial'], str):
            raise ValueError('纸本编号格式无效')
        serial = data['serial'].strip().upper()
        if not re.fullmatch('[A-Z0-9][A-Z0-9._-]{0,63}', serial):
            raise ValueError('纸本编号格式无效')
        return {'serial': serial}
    try:
        return {'pk': UUID(str(data['id']))}
    except ValueError:
        raise ValueError('核验编号格式无效') from None


def fixed_copy(query):
    paper = PaperCopy.objects.select_related('member__user__profile', 'output').filter(**query).first()
    electronic = None
    if 'pk' in query:
        electronic = ControlledCopy.objects.select_related('actor__profile', 'output').filter(**query).first()
    if bool(paper) == bool(electronic):
        raise Forbidden()
    if paper:
        return paper, paper.member.distribution_id, paper.member.user, True
    return electronic, electronic.distribution_id, electronic.actor, False


def decision(state, basis, stage, permitted, received):
    if state in ('RECALLED', 'EXPIRED'):
        return state
    if basis != 'CURRENT':
        return basis
    if stage in ('CANCELLED', 'RETURNED'):
        return stage
    if not permitted:
        return 'RESTRICTED'
    if stage:
        if not settings.PAPER_COPIES_ENABLED:
            return 'DISABLED'
        if stage != 'SIGNED':
            return stage
    elif not received:
        return 'UNSIGNED'
    return 'CURRENT'


def snapshot(user, query):
    user = actor(user)
    copy, dist_id, owner, paper = fixed_copy(query)
    dist = lifecycle.annotated(Distribution.objects.filter(document_release__isnull=False)).select_related(
        'document_release__revision__document__scope',
        'document_release__revision__document__current_release__revision',
        'document_release__revision__document__current_release__snapshot__iteration__revision',
        'document_release__snapshot__iteration__revision__document__scope'
    ).get(pk=dist_id)
    if owner.pk != user.pk:
        issuer(user, dist)
    metadata_access(user, dist)
    if not dist.recipients.filter(user=owner).exists():
        raise Forbidden()
    if not bound(copy, dist, owner.pk, paper=paper):
        raise Conflict('副本与登记的发布依据不一致，请停止使用并联系文控')
    doc = dist.document_release.revision.document
    now = timezone.now()
    state = lifecycle.state(dist, now)
    stage = ''
    if paper:
        stage = copy.events.order_by('-pk').values_list('stage', flat=True).first() or 'REGISTERED'
    received = set(Receipt.objects.filter(distribution=dist, actor=owner).values_list('stage', flat=True))
    actions = document_actions(user, doc)
    allowed = bool({'download_pdf', 'download'} & actions) and not receiver_restriction(owner, doc)
    verdict = decision(state, dist.basis, stage, allowed, 'RECEIVED' in received)
    current = None
    release = doc.current_release
    if (release and release.revision.status == 'RELEASED' and release.revision.head_id == release.snapshot.iteration_id
            and release.revision.document_id == doc.pk and visible_iteration(user, release.snapshot.iteration)):
        fixed = release.snapshot.manifest['document']
        current = {'document_id': str(doc.pk), 'code': fixed['code'], 'namespace': fixed['namespace'],
                   'title': fixed['title'], 'version': f'{release.revision.label}.{release.snapshot.iteration.number}'}
    # Never supply an old file URL, filename, source digest, or draft metadata to the checker.
    show_version = dist.basis == 'CURRENT' or (role(user) != 'production' and 'history' in actions)
    show_hash = allowed and dist.basis == 'CURRENT' and state == 'ACTIVE' and (paper or owner.pk == user.pk)
    return {
        'id': str(copy.pk), 'kind': 'paper' if paper else 'controlled',
        'serial': copy.serial if paper else None, 'stage': stage, 'verdict': verdict, 'current': current,
        'version': (f'{dist.document_release.revision.label}.{dist.document_release.snapshot.iteration.number}'
                    if show_version else None),
        'mine': user.pk == owner.pk, 'recipient': owner.username, 'distribution_id': str(dist.pk),
        'received': 'RECEIVED' in received, 'returned': 'RETURNED' in received,
        'basis_status': dist.basis, 'state': state,
        'created_at': copy.created_at.isoformat(), 'expires': dist.expires.isoformat() if dist.expires else None,
        'pdf_sha256': copy.output.sha256 if show_hash else None,
    }


def check(user, data):
    query = parse(data)
    result = snapshot(user, query)
    if result != snapshot(user, query):
        raise Conflict('图纸、交接记录或权限已变化，请重新核对')
    fingerprint = sha256(canonical(result)).hexdigest()
    if data.get('previous') != fingerprint:
        audit(actor(user), 'distribution.verify', result['distribution_id'], copy=result['id'],
              kind=result['kind'], verdict=result['verdict'])
    return {**result, 'checked_at': timezone.now(), 'fingerprint': fingerprint}
