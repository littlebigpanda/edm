from .views import api,body
from . import flow_tracking as tracking
from . import flow_handover


@api(('GET','POST'))
def handovers(request):
    if request.method=='GET':return flow_handover.detail(request.user,request.GET.get('kind'),request.GET.get('id'))
    row=flow_handover.transfer(request.user,body(request))
    return {'id':row.pk,'sequence':row.sequence}


@api()
def flows(request):return tracking.listing(request.user,request.GET)


@api()
def export(request):
    from .flow_exports import export as generate
    return generate(request.user,request.GET)


@api(('GET','POST'))
def reminders(request):
    if request.method=='POST':
        row=tracking.remind(request.user,body(request))
        return tracking.reminder_data(request.user,row,[])
    return tracking.reminders(request.user,request.GET)


@api(('POST',))
def read(request,reminder_id):
    row=tracking.mark_read(request.user,reminder_id)
    return {'id':row.pk,'read_at':row.read_at}


@api()
def unread(request):return tracking.unread_count(request.user)


@api(('POST',))
def read_many(request):return tracking.mark_many(request.user,body(request).get('ids'))
