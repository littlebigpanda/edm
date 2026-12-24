"""Role-scoped preparation and download evidence for a fixed drawing distribution."""
from django.db.models import Count, Max
from django.utils import timezone

from edm.core.document_bundles import actor
from edm.core.models import AuditEvent
from edm.core.query_tools import number
from edm.core.services import Conflict, Forbidden
from . import distribution_state as lifecycle
from .distribution import files_for, issuer, metadata_access, recipient
from .models import ControlledCopy, Distribution

PAGE_SIZE = 20


def page(user, distribution_id, requested):
    user = actor(user)
    dist = lifecycle.annotated(Distribution.objects.filter(document_release__isnull=False)).get(pk=distribution_id)
    metadata_access(user, dist)
    copies = ControlledCopy.objects.filter(distribution=dist)
    try:
        issuer(user, dist)
        manager = True
    except Forbidden:
        recipient(user, dist)
        manager = False
        copies = copies.filter(actor=user)
    available = False
    if dist.recipients.filter(user=user).exists():
        try:
            files_for(user, dist, verify_bytes=False)
            available = True
        except (Forbidden, Conflict, ValueError):
            pass
    total = copies.count()
    pages = max(1, (total + PAGE_SIZE - 1)//PAGE_SIZE)
    index = min(requested, pages)
    group = list(copies.select_related('actor').order_by('-created_at', '-pk')[(index-1)*PAGE_SIZE:index*PAGE_SIZE])
    downloads = AuditEvent.objects.filter(
        action='distribution.download', result='ok', object_id=str(dist.pk),
        detail__copy__in=[str(copy.pk) for copy in group]
    ).values('detail__copy', 'actor_id').annotate(downloads=Count('pk'), last=Max('created_at'))
    stats = {(entry['detail__copy'], entry['actor_id']): entry for entry in downloads}
    rows = []
    for copy in group:
        history = stats.get((str(copy.pk), copy.actor_id), {})
        rows.append({'id': str(copy.pk), 'purpose': copy.purpose, 'holder': copy.actor.username,
                     'created_at': copy.created_at, 'can_download': available and copy.actor_id == user.pk,
                     'download_requests': history.get('downloads', 0), 'last_request': history.get('last')})
    return {'distribution_id': str(dist.pk), 'scope': 'all' if manager else 'mine', 'items': rows,
            'total': total, 'page': index, 'pages': pages, 'state': lifecycle.state(dist, timezone.now())}


def history(user, distribution_id, params):
    if set(params)-{'page'} or (hasattr(params, 'getlist') and len(params.getlist('page')) > 1):
        raise ValueError('副本记录查询条件无效')
    requested = number(params.get('page', 1), '副本页码')
    result = page(user, distribution_id, requested)
    if result != page(user, distribution_id, requested):
        raise Conflict('副本记录、分发状态或权限已变化，请刷新后重试')
    return result
