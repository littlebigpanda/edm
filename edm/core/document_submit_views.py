from .views import api,body
from . import document_submit_batch as service

@api(('POST',))
def options(request):return service.options(request.user,body(request))

@api(('POST',))
def preview(request):return service.preview(request.user,body(request))

@api(('POST',))
def commit(request):return service.commit(request.user,body(request))
