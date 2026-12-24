from edm.core.views import api,body
from . import distribution_reminders as reminders
from . import distribution_due_notices as due

@api()
def feed(request):return reminders.feed(request.user,request.GET)

@api()
def unread(request):return reminders.unread(request.user)

@api(('POST',))
def read(request):return reminders.mark_read(request.user,body(request).get('ids'))

@api()
def distribution(request,distribution_id):
    from .distribution_tracking import detail
    return detail(request.user,distribution_id)


@api()
def due_feed(request):
    return due.feed(request.user, request.GET)


@api()
def due_unread(request):
    return due.unread(request.user)


@api(('POST',))
def due_read(request):
    return due.mark_read(request.user, body(request).get('ids'))
