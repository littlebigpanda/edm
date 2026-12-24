from .views import api, body
from . import issue_due_notices as notices


@api()
def feed(request):
    return notices.feed(request.user, request.GET)


@api()
def unread(request):
    if request.GET:
        raise ValueError('未阅计数不接受筛选条件')
    return notices.unread(request.user)


@api(('POST',))
def read(request):
    data = body(request)
    if not isinstance(data, dict) or set(data) != {'ids'}:
        raise ValueError('已阅请求字段无效')
    return notices.mark_read(request.user, data['ids'])
