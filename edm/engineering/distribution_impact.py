"""Point-in-time, document-scoped exposure before or after a publication."""
from uuid import UUID

from django.db.models import Count, Q
from django.utils import timezone

from edm.core.access import document_actions
from edm.core.document_bundles import actor
from edm.core.models import Document
from edm.core.services import Conflict, Forbidden
from . import distribution_state as lifecycle
from .distribution_tasks import predicates
from .distribution_tracking import drawing_summary
from .models import ControlledCopy, Distribution, DistributionRecipient, PaperCopy, Receipt


def snapshot(user, doc_id, release_id):
    user = actor(user)
    doc = Document.objects.select_related('scope', 'current_release__revision',
        'current_release__snapshot__iteration__revision__document__scope').get(pk=doc_id)
    if doc.verification == 'IMPORT_RETRACTED' or not {'view', 'preview', 'publish'} <= document_actions(user, doc):
        raise Forbidden()
    if doc.current_release_id != release_id:
        raise Conflict('当前正式版已变化，请刷新图纸再核对分发影响')
    release = doc.current_release
    now = timezone.now()
    issues = lifecycle.annotated(Distribution.objects.filter(document_release__revision__document_id=doc.pk))
    active = issues.filter(document_release_id=release_id, status='ACTIVE', basis='CURRENT').filter(
        Q(expires__isnull=True) | Q(expires__gt=now))
    receivers = DistributionRecipient.objects.filter(distribution__in=active).aggregate(
        total=Count('pk'), distinct_users=Count('user_id', distinct=True))
    copies = ControlledCopy.objects.filter(distribution__in=active).aggregate(
        total=Count('pk'), print_files=Count('pk', filter=Q(purpose='PRINT')))
    paper = PaperCopy.objects.filter(member__distribution__in=issues, events__stage='ISSUED').exclude(events__stage='RETURNED')
    outstanding = paper.aggregate(all_versions=Count('pk'), affected=Count('pk', filter=Q(member__distribution__in=active)))
    current = drawing_summary(user, release) if release.revision.status == 'RELEASED' else None
    return {
        'document_id': str(doc.pk), 'release_id': str(release_id),
        'current': current if current and current['current'] and current['pdf_names'] else None,
        'version': f'{release.revision.label}.{release.snapshot.iteration.number}',
        'released': release.revision.status == 'RELEASED',
        'all_issues': issues.count(), 'active': active.count(), 'recipients': receivers['distinct_users'],
        'deliveries': receivers['total'], 'received': Receipt.objects.filter(distribution__in=active, stage='RECEIVED').count(),
        'copies': copies['total'], 'print_files': copies['print_files'], 'paper_out': outstanding['affected'],
        'outstanding_all': outstanding['all_versions'], 'stopped': issues.filter(predicates(now)['stop']).count(),
    }


def impact(user, doc_id, params):
    if set(params) != {'release_id'} or (hasattr(params, 'getlist') and len(params.getlist('release_id')) != 1):
        raise ValueError('请指定本次核对的正式发布记录')
    release_id = UUID(str(params['release_id']))
    result = snapshot(user, doc_id, release_id)
    if result != snapshot(user, doc_id, release_id):
        raise Conflict('核对期间分发范围、权限或版本已变化，请刷新后重试')
    return {**result, 'checked_at': timezone.now()}
