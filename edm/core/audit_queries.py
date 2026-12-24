"""Auditor-only filters and stable paging bounded by an append-only event watermark."""
import hashlib,json
from django.db.models import Max
from .models import AuditEvent
from .services import require,audit,canonical
from .query_tools import text,number,apply_dates,csv_response

FIELDS=['id','actor__username','action','object_id','result','detail','created_at']

def query(user,params):
    require(user,'audit')
    newest=AuditEvent.objects.aggregate(value=Max('pk'))['value'] or 0
    snapshot=number(params.get('snapshot',str(newest)),'审计快照',minimum=0,maximum=9223372036854775807)
    snapshot=min(snapshot,newest);qs=AuditEvent.objects.filter(pk__lte=snapshot)
    actor=text(params.get('actor',''),'操作者',150)
    if actor:qs=qs.filter(actor__username=actor)
    action=text(params.get('action',''),'动作前缀',70)
    if action:qs=qs.filter(action__startswith=action)
    identity=text(params.get('object',''),'对象标识',100)
    if identity:qs=qs.filter(object_id=identity)
    result=text(params.get('result',''),'审计结果',30)
    if result:
        if result not in {'ok','failed','denied'}:raise ValueError('审计结果无效')
        qs=qs.filter(result=result)
    qs=apply_dates(qs,params)
    return qs.order_by('-pk'),snapshot

def results(user,params):
    from .document_bundles import actor
    qs,snapshot=query(user,params);page=number(params.get('page','1'),'审计页码')
    size=number(params.get('page_size','300'),'审计页大小',maximum=300)
    result={'items':list(qs[(page-1)*size:page*size].values(*FIELDS)),'total':qs.count(),'page':page,'page_size':size,'snapshot_id':snapshot}
    fresh=actor(user)
    require(fresh,'audit')
    audit(fresh,'audit.read',snapshot,count=len(result['items']),page=page)
    return result

def export_rows(user,params):
    qs,snapshot=query(user,params);events=list(qs.values(*FIELDS)[:10001])
    if len(events)>10000:raise ValueError('审计一次最多导出 10000 条，请缩小日期或动作范围')
    return [(row['id'],row['created_at'].isoformat(),row['actor__username'] or '',row['action'],row['object_id'],row['result'],json.dumps(row['detail'],ensure_ascii=False,sort_keys=True),snapshot)
            for row in events],snapshot


def export(user,params):
    from django.utils import timezone
    from .metadata_exports import parameters,generation
    from .document_bundles import actor
    from .services import Conflict
    params=parameters(params,{'snapshot','actor','action','object','result','created_from','created_to','page_size'})
    if 'page_size' in params:number(params.pop('page_size'),'审计页大小',maximum=300)
    with generation(user) as user:
        stamp=timezone.now();rows,snapshot=export_rows(user,params)
        fixed={**params,'snapshot':str(snapshot)}
        response=csv_response(['event_id','created_at','actor','action','object_id','result','detail_json','snapshot_id'],rows,'EDM-audit-'+str(snapshot)+'.csv')
        fresh=actor(user)
        if export_rows(fresh,fixed)!=(rows,snapshot):raise Conflict('生成期间审计查询结果或操作者信息已变化，请重新查询后导出')
        response['X-EDM-Row-Count']=str(len(rows));response['X-EDM-Generated-At']=stamp.isoformat();response['X-EDM-Snapshot-ID']=str(snapshot)
        audit(fresh,'audit.export',snapshot,count=len(rows),query_hash=hashlib.sha256(canonical(fixed)).hexdigest(),sha256=response['X-Content-SHA256'],generated_at=stamp.isoformat())
        return response
