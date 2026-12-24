from edm.core.views import api,body
from . import execution_notices as notices

@api()
def feed(request):return notices.feed(request.user,request.GET)

@api()
def unread(request):return notices.unread(request.user)

@api(('POST',))
def read(request):
    data=body(request)
    if not isinstance(data,dict) or set(data)!={'ids'}:raise ValueError('已阅请求字段无效')
    return notices.mark_read(request.user,data['ids'])
