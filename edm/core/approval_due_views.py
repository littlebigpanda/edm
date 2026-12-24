from .views import api, body
from . import approval_due_notices as notices, approval_deadlines as deadlines, approval_deadline_batch


@api(('POST',))
def change(request, approval_id):
    return deadlines.change(request.user, approval_id, body(request))


@api()
def history(request, approval_id):
    return deadlines.history(request.user, approval_id, request.GET)


@api(('POST',))
def batch_preview(request):
    return approval_deadline_batch.preview(request.user, body(request))


@api(('POST',))
def batch_commit(request):
    return approval_deadline_batch.commit(request.user, body(request))


@api()
def feed(request):
    return notices.feed(request.user, request.GET)


@api(('POST',))
def open_notice(request, notice_id):
    return notices.read(request.user, [notice_id], open_target=True)


@api()
def unread(request):
    if request.GET:
        raise ValueError('未阅计数不接受筛选条件')
    return {'unread': len(notices.snapshot(request.user)[0])}


@api(('POST',))
def read(request):
    data = body(request)
    if not isinstance(data, dict) or set(data) != {'ids'}:
        raise ValueError('已阅请求无效')
    return notices.read(request.user, data['ids'])

