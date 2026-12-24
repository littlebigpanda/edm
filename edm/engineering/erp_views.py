from django.http import FileResponse
from django.conf import settings
from edm.core.views import api,body
from edm.core.services import audit,Forbidden
from edm.core.storage import verify,path_for
from .models import ERPDelivery
from .erp import prepare_delivery,retry_delivery,allowed,DEFAULT_MAPPING

@api(('GET','POST'))
def deliveries(request):
    if request.method=='POST':return {'id':str(prepare_delivery(request.user,body(request)).pk)}
    result=[]
    for delivery in ERPDelivery.objects.select_related('release__snapshot__change').order_by('-created_at'):
        try:allowed(request.user,delivery.release)
        except Forbidden:continue
        result.append({'id':str(delivery.pk),'key':delivery.key,'release_id':str(delivery.release_id),'title':delivery.release.snapshot.change.title,
            'sha256':delivery.sha256,'mapping':delivery.mapping,'destination':delivery.destination,'status':delivery.status,'attempts':delivery.attempts,
            'external_id':delivery.external_id,'error':delivery.error,'created_at':delivery.created_at})
        if len(result)>=200:break
    return {'items':result,'default_mapping':DEFAULT_MAPPING,'integration_enabled':settings.ERP_INTEGRATION_ENABLED}

@api(('POST',))
def retry(request,delivery_id):return {'id':str(retry_delivery(request.user,delivery_id).pk)}

@api()
def payload(request,delivery_id):
    delivery=ERPDelivery.objects.get(pk=delivery_id);allowed(request.user,delivery.release);verify(delivery.payload)
    audit(request.user,'erp.export',delivery.pk,key=delivery.key,sha256=delivery.sha256,destination=delivery.destination)
    return FileResponse(path_for(delivery.payload).open('rb'),as_attachment=True,filename='engineering-erp-'+str(delivery.pk)+'.json')
