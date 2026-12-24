"""Validity of one fixed drawing issue, independent of receipt and physical return."""
from django.db.models import Case, CharField, Exists, F, OuterRef, Value, When
from django.db.models.functions import Cast
from django.utils import timezone

from edm.core.models import AuditEvent, Document, Release
from edm.core.services import Conflict

from .models import Distribution


BASIS_LABELS = {
    'CURRENT': '当前正式版', 'SUPERSEDED': '已换版', 'VOID': '已作废',
    'REFERENCE': '历史参考件', 'UNAVAILABLE': '正式依据失效', 'ENGINEERING': '工程配套',
}
STOPPED = {'SUPERSEDED', 'VOID', 'UNAVAILABLE'}


def annotated(query):
    """A deliberate historical issue was created *after* its immediate successor.

    New issues explicitly record the selection in their immutable creation event.
    Only legacy issues use the release chain and creation time. An ambiguous
    timestamp is treated as a stop, never as a historical exception.
    """
    successor = Release.objects.filter(previous_id=OuterRef('document_release_id'),
                                       created_at__lt=OuterRef('created_at'))
    recorded = AuditEvent.objects.filter(action='distribution.create', result='ok',
        object_id=Cast(OuterRef('pk'), CharField()), detail__has_key='reference_only')
    reference = Exists(recorded.filter(detail__reference_only=True)) | (~Exists(recorded) & Exists(successor))
    return query.annotate(basis=Case(
        When(document_release__isnull=True, then=Value('ENGINEERING')),
        When(document_release__revision__status='VOID', then=Value('VOID')),
        When(document_release__revision__status='RELEASED',
             document_release__revision__document__current_release_id=F('document_release_id'),
             document_release__revision__head_id=F('document_release__snapshot__iteration_id'),
             document_release__revision_id=F('document_release__snapshot__iteration__revision_id'),
             then=Value('CURRENT')),
        When(reference, document_release__revision__status='SUPERSEDED',
             then=Value('REFERENCE')),
        When(document_release__revision__status='SUPERSEDED', then=Value('SUPERSEDED')),
        default=Value('UNAVAILABLE'), output_field=CharField()))


def basis(value):
    if not value.document_release_id:
        return 'ENGINEERING'
    if hasattr(value, 'basis'):
        return value.basis
    return annotated(Distribution.objects.filter(pk=value.pk)).values_list('basis', flat=True).get()


def state(value, now=None):
    if value.status == 'RECALLED':
        return 'RECALLED'
    if value.expires and value.expires <= (now or timezone.now()):
        return 'EXPIRED'
    return 'STOPPED' if basis(value) in STOPPED else 'ACTIVE'


def require_open(value):
    if state(value) != 'ACTIVE':
        raise Conflict('分发已换版、作废、回收或到期，请刷新后核对')


def locked(distribution_id):
    """Same ordering as publication, paper handover and bulk replacement."""
    doc_id = Distribution.objects.values_list('document_release__revision__document_id', flat=True).get(pk=distribution_id)
    if doc_id:
        Document.objects.select_for_update().get(pk=doc_id)
    return Distribution.objects.select_for_update().get(pk=distribution_id)
