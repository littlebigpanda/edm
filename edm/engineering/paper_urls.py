from django.http import FileResponse
from django.urls import path
from edm.core.views import api,body
from . import paper_copies as service

@api()
def ledger(request):return service.ledger(request.user,request.GET)

@api(('GET','POST'))
def distribution(request,distribution_id):
    if request.method=='GET':return service.ledger(request.user,request.GET,distribution_id)
    result=service.register(request.user,distribution_id,body(request),origin=request.build_absolute_uri('/'));return {'id':str(result.pk),'serial':result.serial}

@api(('POST',))
def event(request,copy_id):
    result=service.transition(request.user,copy_id,body(request));return {'event':result.pk,'stage':result.stage}

@api(('POST',))
def print_file(request,copy_id):
    copy,file=service.print_file(request.user,copy_id)
    response=FileResponse(file.open('rb'),content_type='application/pdf',as_attachment=True,filename=copy.serial+'.pdf')
    response['X-Content-SHA256']=copy.output.sha256
    return response

urlpatterns=[path('',ledger),path('distributions/<uuid:distribution_id>',distribution),
             path('<uuid:copy_id>/events',event),path('<uuid:copy_id>/print',print_file)]
