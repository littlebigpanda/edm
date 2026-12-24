"""Live drawing issue alerts, including unsigned recalls and outstanding paper."""
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from edm.core.access import granted_documents
from edm.core.document_bundles import actor
from edm.core.services import Conflict
from . import distribution_state as lifecycle
from .models import Distribution, DistributionRecipient, PaperCopy, Receipt


def predicates(now):
    stopped = Q(status='ACTIVE') & (Q(expires__lte=now) | Q(basis__in=lifecycle.STOPPED))
    return {
        'stop': stopped,
        'return': Q(status='RECALLED', member=True, returned=False),
        'receive': (Q(status='ACTIVE', member=True, received=False, basis='CURRENT', downloadable=True)
                    & (Q(expires__isnull=True) | Q(expires__gt=now))),
        'paper': (stopped | Q(status='RECALLED')) & Q(outstanding_paper=True),
    }


def allowed(user):
    def docs(action):
        return granted_documents(user, action).filter(pk=OuterRef('document_release__revision__document_id'))
    members = DistributionRecipient.objects.filter(distribution_id=OuterRef('pk'), user=user)
    signed = Receipt.objects.filter(distribution_id=OuterRef('pk'), actor=user)
    outstanding = PaperCopy.objects.filter(member__distribution_id=OuterRef('pk'), events__stage='ISSUED').exclude(events__stage='RETURNED')
    return lifecycle.annotated(Distribution.objects.filter(document_release__isnull=False)).filter(
        Exists(docs('view')), Exists(docs('preview'))).alias(
        member=Exists(members), manager=Exists(docs('publish')),
        received=Exists(signed.filter(stage='RECEIVED')), returned=Exists(signed.filter(stage='RETURNED')),
        downloadable=Exists(docs('download')) | Exists(docs('download_pdf')),
        outstanding_paper=(Exists(outstanding.filter(member__user=user)) | (Exists(docs('publish')) & Exists(outstanding))),
    ).filter(Q(member=True) | Q(manager=True))


def counts(user):
    def snapshot():
        rules = predicates(timezone.now())
        return allowed(actor(user)).aggregate(**{key: Count('pk', filter=q) for key, q in rules.items()})
    result = snapshot()
    if result != snapshot():
        raise Conflict('分发待办或权限已变化，请刷新后重试')
    return {'counts': result}
