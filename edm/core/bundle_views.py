from .views import api, body
from . import document_bundles


@api(('POST',))
def preview(request):
    return document_bundles.preview(request.user, body(request))


@api(('POST',))
def download(request):
    data = body(request)
    if not isinstance(data, dict):raise ValueError('下载请求须为对象')
    return document_bundles.download(request.user, data.get('token'))
