from .views import api,body
from . import void_flows

@api()
def detail(request):return void_flows.detail(request.user,request.GET.get('kind'),request.GET.get('id'))

@api(('GET','POST'))
def handovers(request):
    if request.method=='GET':return void_flows.handover_detail(request.user,request.GET.get('kind'),request.GET.get('id'))
    row=void_flows.transfer(request.user,body(request));return {'id':row.pk,'sequence':row.sequence}

@api(('POST',))
def decide(request):
    obj=void_flows.decide(request.user,body(request));return {'status':obj.status}
