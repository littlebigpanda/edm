from .views import api,body
from . import document_attribute_batch as batch

@api(('POST',))
def options(request):return batch.options(request.user,body(request))

@api(('POST',))
def preview(request):return batch.preview(request.user,body(request))

@api(('POST',))
def commit(request):return batch.commit(request.user,body(request))
