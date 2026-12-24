from django.urls import path

from edm.core.views import api, body
from . import distribution_exchange as exchange, distribution_tasks as tasks, copy_verification, copy_history, distribution_impact


@api()
def attention(request):
    return tasks.counts(request.user)


@api(('POST',))
def assess(request):
    return exchange.assess(request.user, body(request))


@api(('POST',))
def preview(request):
    return exchange.preview(request.user, body(request))


@api(('POST',))
def commit(request):
    return exchange.commit(request.user, body(request))


@api(('POST',))
def verify(request):
    return copy_verification.check(request.user, body(request))


@api()
def copies(request, distribution_id):
    return copy_history.history(request.user, distribution_id, request.GET)


@api()
def impact(request, doc_id):
    return distribution_impact.impact(request.user, doc_id, request.GET)


urlpatterns = [
    path('impact/<uuid:doc_id>', impact),
    path('<uuid:distribution_id>/copies', copies),
    path('verify', verify),
    path('tasks', attention),
    path('exchange/assess', assess),
    path('exchange/preview', preview),
    path('exchange/commit', commit),
]
