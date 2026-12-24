"""Traceable file export and a local simulator outbox; no real ERP connector."""
import hashlib,io,json,os,re,uuid
from datetime import timedelta
from urllib.parse import urlparse
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from edm.core.services import audit,canonical,Conflict,Forbidden
from edm.core.storage import store,verify,path_for
from edm.core.gate import gate
from .models import Item,BOM,EngineeringRelease,ERPDelivery
from .access import require
from .catalog import text
from .workflow import permitted,read_snapshot

DEFAULT_MAPPING={field:field for field in ['code','namespace','revision','iteration_id','unit','name','specification']}

def allowed(user,release):
    permitted(user,release.snapshot.change,'publish');manifest=read_snapshot(user,release.snapshot)
    for entry in manifest['items']:require(user,'download',Item.objects.get(pk=entry['item_id']))
    for entry in manifest['boms']:require(user,'download',BOM.objects.get(pk=entry['bom_id']))
    return manifest

def payload_for(release,manifest,mapping):
    if not isinstance(mapping,dict) or set(mapping)!=set(DEFAULT_MAPPING):raise ValueError('ERP 字段映射须包含全部必需字段')
    if any(not isinstance(value,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',value) or value in {'item_id','configuration','attributes'} for value in mapping.values()) or len(set(mapping.values()))!=len(mapping):raise ValueError('ERP 映射字段无效或重复')
    items=[]
    for entry in manifest['items']:
        values={'code':entry['code'],'namespace':entry['namespace'],'revision':entry['revision'],'iteration_id':entry['id'],'unit':entry['unit'],
            'name':entry['content']['name'],'specification':entry['content']['specification']}
        row={mapping[field]:value for field,value in values.items()};row.update(item_id=entry['item_id'],configuration=entry['configuration'],attributes=entry['content']['attributes']);items.append(row)
    return {'schema':'rt.erp-engineering-export/1','baseline_id':str(release.pk),'snapshot_id':str(release.snapshot_id),'snapshot_hash':release.snapshot.sha256,
        'test_only':manifest['test_only'],'mapping':mapping,'items':items,'boms':manifest['boms'],
        'documents':[{'snapshot_id':entry['snapshot_id'],'sha256':entry['sha256']} for entry in manifest['documents']],
        'limitations':['engineering revisions and EBOM only; no ERP master-code allocation or reverse overwrite','target field semantics require an enterprise adapter before real ERP use']}

@transaction.atomic
def prepare_delivery(user,data):
    release=EngineeringRelease.objects.get(pk=data['release_id']);manifest=allowed(user,release)
    key=text(data.get('key'),'接口稳定批次号',100);destination=data.get('destination','FILE_EXPORT')
    if destination not in {'FILE_EXPORT','LOCAL_SIMULATOR'}:raise ValueError('当前仅支持标准文件导出或隔离本地模拟器')
    if destination!='FILE_EXPORT' and not settings.ERP_INTEGRATION_ENABLED:raise Conflict('ERP 对接当前暂停；可使用标准文件导出')
    payload=payload_for(release,manifest,data.get('mapping',DEFAULT_MAPPING));digest=hashlib.sha256(canonical(payload)).hexdigest()
    old=ERPDelivery.objects.filter(key=key).first()
    if old:
        if old.requested_by_id!=user.pk or old.sha256!=digest or old.destination!=destination:raise Conflict('接口批次号已用于其他内容、操作者或目标')
        return old
    blob=store(io.BytesIO(canonical(payload)))
    delivery=ERPDelivery.objects.create(key=key,release=release,requested_by=user,mapping=payload['mapping'],payload=blob,sha256=digest,destination=destination,
        status='READY' if destination=='FILE_EXPORT' else 'PENDING')
    audit(user,'erp.prepare',delivery.pk,key=key,baseline=str(release.pk),destination=destination,sha256=digest);return delivery

@transaction.atomic
def retry_delivery(user,delivery_id):
    if not settings.ERP_INTEGRATION_ENABLED:raise Conflict('ERP 对接当前暂停，不执行接口重试')
    delivery=ERPDelivery.objects.select_for_update().get(pk=delivery_id);allowed(user,delivery.release)
    if delivery.status!='FAILED' or delivery.destination!='LOCAL_SIMULATOR':raise Conflict('此接口任务无需重试')
    delivery.status='PENDING';delivery.attempts=0;delivery.error='';delivery.token=None;delivery.lease_until=None;delivery.save()
    audit(user,'erp.retry',delivery.pk,key=delivery.key);return delivery

def simulator_secret():
    path=settings.RUNTIME/'erp-simulator.key'
    if not path.exists():
        import secrets
        temporary=settings.RUNTIME/'tmp'/('erp-key-'+uuid.uuid4().hex)
        try:
            temporary.parent.mkdir(parents=True,exist_ok=True);temporary.write_text(secrets.token_urlsafe(40),encoding='utf-8');os.link(temporary,path)
        except FileExistsError:pass
        finally:temporary.unlink(missing_ok=True)
    return path.read_text(encoding='utf-8').strip()

def process_erp():
    if not settings.ERP_INTEGRATION_ENABLED:return False
    with gate():
        if (settings.RUNTIME/'maintenance.lock').exists():return False
        with transaction.atomic():
            delivery=ERPDelivery.objects.select_for_update(skip_locked=True).filter(destination='LOCAL_SIMULATOR').filter(Q(status='PENDING')|Q(status='RUNNING',lease_until__lt=timezone.now())).order_by('created_at').first()
            if not delivery:return False
            if delivery.attempts>=3:delivery.status='FAILED';delivery.error='模拟接口重试超限';delivery.save();return True
            delivery.status='RUNNING';delivery.attempts+=1;delivery.token=uuid.uuid4();delivery.lease_until=timezone.now()+timedelta(seconds=90);delivery.save();token=delivery.token
        try:
            delivery.requested_by.refresh_from_db();allowed(delivery.requested_by,delivery.release);verify(delivery.payload)
            address=os.environ.get('EDM_ERP_SIMULATOR_URL','http://127.0.0.1:8855/upsert');parsed=urlparse(address)
            local_target=(parsed.hostname=='127.0.0.1' and parsed.port is not None and 1024<=parsed.port<=65535) or (parsed.hostname=='erp-simulator' and parsed.port==8855)
            if parsed.scheme!='http' or not local_target or parsed.path!='/upsert' or parsed.query or parsed.username is not None or parsed.password is not None or parsed.fragment:raise ValueError('ERP 目标必须是已配置的隔离本地模拟器')
            import urllib.request
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self,*args,**kwargs):return None
            payload=json.loads(path_for(delivery.payload).read_bytes());body=canonical({'key':delivery.key,'sha256':delivery.sha256,'payload':payload})
            request=urllib.request.Request(address,data=body,headers={'Authorization':'Bearer '+simulator_secret(),'Content-Type':'application/json'},method='POST')
            with urllib.request.build_opener(NoRedirect).open(request,timeout=30) as response:raw=response.read(65537)
            if len(raw)>65536:raise ValueError('模拟接口响应超限')
            result=json.loads(raw)
            if result.get('key')!=delivery.key or result.get('sha256')!=delivery.sha256 or not isinstance(result.get('external_id'),str) or not 1<=len(result['external_id'])<=100:raise ValueError('模拟接口回执与固定批次不一致')
            with transaction.atomic():
                locked=ERPDelivery.objects.select_for_update().get(pk=delivery.pk)
                if locked.token!=token or locked.status!='RUNNING':return True
                delivery.requested_by.refresh_from_db();allowed(delivery.requested_by,delivery.release)
                locked.status='SUCCESS';locked.external_id=result['external_id'];locked.error='';locked.lease_until=None;locked.save()
                audit(delivery.requested_by,'erp.success',delivery.pk,key=delivery.key,external_id=locked.external_id,sha256=delivery.sha256,destination='LOCAL_SIMULATOR')
        except Exception as error:
            with transaction.atomic():
                locked=ERPDelivery.objects.select_for_update().get(pk=delivery.pk)
                if locked.token==token and locked.status=='RUNNING':
                    locked.status='FAILED';locked.error=str(error)[:1000];locked.lease_until=None;locked.save();audit(delivery.requested_by,'erp.failed',delivery.pk,key=delivery.key,error=str(error)[:300])
        return True
