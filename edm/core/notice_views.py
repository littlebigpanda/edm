from .views import api,body
from .query_tools import number
from . import document_notices as notices


def payload(request):
    data=body(request)
    if not isinstance(data,dict):raise ValueError('请求须为对象')
    return data


@api(('GET','POST'))
def watches(request):
    return notices.watches(request.user) if request.method=='GET' else notices.follow(request.user,payload(request))


@api(('POST',))
def follow_many(request):
    return notices.follow_many(request.user,payload(request).get('document_ids'))


@api(('POST',))
def remove_watch(request,watch_id):
    return notices.remove_watch(request.user,watch_id)


@api()
def feed(request):
    upper=request.GET.get('upper')
    return notices.feed(request.user,page=number(request.GET.get('page','1'),'页码'),box=request.GET.get('box','unread'),
                        kind=request.GET.get('kind',''),upper=number(upper,'动态上界',minimum=0,maximum=9223372036854775807) if upper is not None else None)


@api()
def unread(request):
    return notices.unread_count(request.user)


@api(('POST',))
def read(request):
    return notices.mark_read(request.user,payload(request).get('ids'))
