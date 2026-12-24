"""Serial, replay-safe changes to a working set, including signed human confirmation."""
from uuid import uuid4

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from ..models import TitleCapture
from ..services import Conflict, Forbidden
from . import set_checks, set_reports, sets, standards
from .schema import FIELDS, configuration
from .service import clean_text, current_generation, editor, identifier, object_data
from .standards import digest

SALT='edm.title-set.seal.v1'
AGE=900
FIELDS_FOR={
    'PAUSE':set(), 'RESUME':set(), 'REMOVE':{'source'}, 'RULES':{'rules'},
    'EDIT':{'page','generation','values'}, 'RETRY':{'page','pages','generation','template','config','failed'},
}


def clean_values(data):
    if set(object_data(data))-set(FIELDS):
        raise ValueError('只能核对标题栏中的已定义字段')
    values={}
    for name,item in data.items():
        spec=FIELDS[name]
        value=clean_text(item,spec[0],spec[1],True)
        if value:
            values[name]=value
    if not values:raise ValueError('请至少保留一项有效读数')
    return values


def edit(user,batch,job,data,reason,key,fingerprint):
    if job.status!='READY' or not job.preview_id:
        raise Conflict('本页尚未完成识别')
    from .panels import unresolved
    if unresolved(job.result):raise Conflict('请先选定标题栏或框选单个栏位后重读，不能直接覆盖多栏结果')
    sets.verify_source(job.source)
    sets.verify_source(job.preview)
    prior=job.set_events.filter(kind='EDIT',generation=job.generation).order_by('-number').first()
    original=set_reports.corrected(job,prior)
    values=clean_values(data.get('values'))
    changes=[{'key':k,'before':original.get(k,''),'after':values.get(k,'')} for k in FIELDS
             if original.get(k,'')!=values.get(k,'')]
    if not changes and prior:
        raise Conflict('本页已经核实，字段没有变化')
    evidence={'values':values,'changes':changes,'original':set_reports.reading(job),
              'reading_hash':digest([job.engine,job.config,job.result]),
              'source':job.source_hash,'page':job.page,'preview_id':str(job.preview_id),'preview_hash':job.preview.sha256}
    return sets.record(batch,user,'EDIT',key,fingerprint,reason,evidence,capture=job)


def validate_reuse(jobs,config):
    """Reject a known incompatible layout before replacing any existing page result."""
    expected=config.get('standard',{}).get('paper')
    for job in jobs:
        result=job.result
        if job.status!='READY':continue
        problem=''
        if expected and result.get('paper_mm') and expected!=result.get('paper'):
            problem=f'原件图幅与 {expected} 不符'
        elif config.get('aspect') and result.get('width') and result.get('height'):
            ratio=result['width']/result['height']
            if config.get('rotation',0)%180!=result.get('rotation',0)%180:ratio=1/ratio
            if abs(config['aspect']/ratio-1)>.05:
                problem='宽高比或方向与模板不符'
        if config.get('method')=='text' and result.get('medium')=='image':
            problem='纯图片不能使用仅图内文字的模板'
        if problem:
            raise ValueError(f'{job.filename} 第 {job.page} 页{problem}，请分开选择。全部原读数已保留')


def requeue(user,batch,jobs,data):
    if 'template' in data and 'config' in data:
        raise ValueError('请选择模板或自定义选区中的一种')
    panel='template' in data and object_data(data['template']).get('kind')=='panel'
    if panel:
        if len(jobs)!=1 or 'page' not in data:raise ValueError('请为每个图面单独选择标题栏')
        from .panels import choice
        config=choice(jobs[0],data['template'])
    elif 'config' in data:
        config=configuration(data['config'])
    else:
        config=standards.resolve(user,batch.scope_id,data.get('template',{'kind':'auto'}))
    if config.get('method')=='ocr' and (not settings.EDM_OCR_ENABLED or any(j.filename.lower().endswith(('.dxf','.dwg')) for j in jobs)):
        raise ValueError('本次选择不支持强制 OCR')
    if 'pages' in data:validate_reuse(jobs,config)
    changes=[]
    checked=set()
    for job in jobs:
        if job.status not in ('FAILED','READY'):
            raise Conflict('请等待当前识别结束')
        if job.source_id not in checked:
            sets.verify_source(job.source)
            checked.add(job.source_id)
        before=str(job.generation)
        job.generation=uuid4()
        changes.append({'id':str(job.pk),'before':before,'after':str(job.generation),
                        'prior_reading':digest([job.engine,job.config,job.result])})
        job.config=config
        job.preview=None
        job.engine=job.failure=''
        job.result={}
        job.status='PENDING'
        job.lease=job.due_at=None
        job.attempts=0
        job.updated=timezone.now()
    TitleCapture.objects.bulk_update(jobs,['generation','config','preview','engine','failure','result','status',
                                          'lease','due_at','attempts','updated'],batch_size=40)
    if data.get('template') and not panel and standards.resolve(user,batch.scope_id,data['template'])!=config:
        raise Conflict('本次重读的模板已变化，未提交任何页面')
    return {'pages':changes,'config':config}


@transaction.atomic
def change(user,pk,data):
    user=editor(user)
    kind=object_data(data).get('operation')
    if not isinstance(kind,str) or kind not in FIELDS_FOR or set(data)-{'operation','key','version','reason'}-FIELDS_FOR[kind]:
        raise ValueError('成套任务操作无效')
    key=sets.request_key(user,data)
    fingerprint=digest([str(pk),data])
    previous=sets.replay(user,key,fingerprint)
    if previous:return previous
    user,batch,sources=sets.open_set(user,pk,lock=True)
    sets.version_check(batch,data)
    reason=clean_text(data.get('reason'),'操作依据',500)
    payload={}
    if kind in ('PAUSE','RESUME'):
        if (kind=='PAUSE') != (batch.status=='OPEN'):
            raise Conflict('任务状态已变化')
        batch.status='PAUSED' if kind=='PAUSE' else 'OPEN'
    elif kind=='RULES':
        updated=set_checks.rules(data.get('rules'))
        if updated==batch.rules:raise ValueError('检查要求没有变化')
        payload={'old':batch.rules,'new':updated}
        batch.rules=updated
    elif kind=='REMOVE':
        if len(sources)<=1:
            raise Conflict('须保留至少一份原件，可先补入替代文件')
        source=batch.files.select_for_update().get(pk=identifier(data.get('source')),excluded=False)
        pages=list(source.captures.select_for_update().order_by('pk'))
        if any(j.status=='RUNNING' and j.due_at>timezone.now() for j in pages):
            raise Conflict('本文件还有页面正在识别，请暂停并等待本页完成后再移出')
        source.excluded=True
        source.save(update_fields=['excluded'])
        payload={'id':str(source.pk),'filename':source.filename,'source':source.source_hash,'pages':source.pages}
    else:
        selected=TitleCapture.objects.filter(batch_source_id__in=[s.pk for s in sources]).select_related(
            'source','preview','batch_source__attachment__iteration__revision','batch_source__intake'
        ).select_for_update(of=('self',)).order_by('pk')
        if 'pages' in data:
            refs=data['pages']
            if (not isinstance(refs,list) or not 1<=len(refs)<=set_checks.MAX_PAGES
                    or set(data)&{'page','generation','config','failed'}):
                raise ValueError('批量重读请仅选择本套的 1 至 500 个页面和一种读图方式')
            identities={}
            for ref in refs:
                if set(object_data(ref))!={'id','generation'}:raise ValueError('请逐页确认重读目标')
                page=identifier(ref['id'])
                if page in identities:raise ValueError('不能重复选择同一页')
                identities[page]=identifier(ref['generation'])
            jobs=list(selected.filter(pk__in=identities))
            if len(jobs)!=len(identities) or any(item.generation!=identities[item.pk] for item in jobs):
                raise Conflict('选中的页面有变化，请返回套图重新核对')
        elif data.get('failed') is True:
            if 'page' in data or 'generation' in data or 'config' in data:
                raise ValueError('重试失败页时请勿指定单页或局部选区')
            jobs=list(selected.filter(status='FAILED'))
            if not jobs:raise Conflict('当前没有识别失败的页面')
        else:
            job=selected.get(pk=identifier(data.get('page')))
            current_generation(job,data)
            jobs=[job]
        sources_by_id={source.pk:source for source in sources}
        if any(not sets.is_current(sources_by_id[sid]) for sid in {job.batch_source_id for job in jobs}):
            raise Conflict('原件已经换版，请移出过期来源后再核对')
        if kind=='EDIT':
            return edit(user,batch,jobs[0],data,reason,key,fingerprint)
        payload=requeue(user,batch,jobs,data)
    return sets.record(batch,user,kind,key,fingerprint,reason,payload)


def checked_report(user,batch,sources):
    if batch.status!='OPEN':
        raise Conflict('请先恢复识别或检查是否已完成核对')
    data=set_reports.compute(user,batch,sources)
    if not data['can_seal']:
        raise Conflict('请先补齐原件、完成识别并解决所有阻断项')
    for source in sources:
        sets.verify_source(source.source)
    for job in TitleCapture.objects.filter(batch_source__in=sources).select_related('preview'):
        if not job.preview_id:raise Conflict('缺少核对图，无法确认')
        sets.verify_source(job.preview)
    return data


def preview(user,pk,data):
    user,batch,sources=sets.open_set(user,pk)
    if set(object_data(data))!={'version','reason','check_hash'}:raise ValueError('请核对此次检查结果')
    sets.version_check(batch,data)
    reason=clean_text(data['reason'],'整套核对说明',500)
    report=checked_report(user,batch,sources)
    proof=digest(report)
    if proof!=data['check_hash']:raise Conflict('检查内容已变化，请重新核对')
    current,new,files=sets.open_set(user,pk)
    if new.version!=batch.version or report!=set_reports.compute(current,new,files):
        raise Conflict('核对期间发生变化，请刷新后重试')
    claim={'batch':str(batch.pk),'version':batch.version,'key':str(uuid4()),'actor':user.pk,'reason':reason,'proof':proof}
    return {'token':signing.dumps(claim,salt=SALT),'valid_seconds':AGE,'check_hash':proof,
            'reason':reason,'pages':len(report['items']),'files':len(sources),
            'codes':len({set_checks.norm(r['values']['code']) for r in report['items']}),
            'confirmed':sum(r['confirmed'] for r in report['items']),'warnings':report['findings']}


def verified_claim(user,pk,data,salt):
    if set(object_data(data))!={'token','confirmed'} or data['confirmed'] is not True:
        raise ValueError('请明确确认核对范围和结果')
    if not isinstance(data['token'],str) or len(data['token'])>12000:
        raise ValueError('预览凭据无效')
    try:
        claim=signing.loads(data['token'],salt=salt,max_age=AGE)
    except signing.BadSignature:
        raise Conflict('预览已失效，请重新核对') from None
    if claim['actor']!=user.pk or claim['batch']!=str(pk):
        raise Forbidden()
    return claim


@transaction.atomic
def seal(user,pk,data):
    user=editor(user)
    claim=verified_claim(user,pk,data,SALT)
    key=sets.request_key(user,claim)
    previous=sets.replay(user,key,digest(claim))
    if previous:return previous
    user,batch,sources=sets.open_set(user,pk,lock=True)
    sets.version_check(batch,claim)
    report=checked_report(user,batch,sources)
    if digest(report)!=claim['proof']:
        raise Conflict('检查结果或原件已变化，请重新预览')
    batch.status='SEALED'
    response=sets.record(batch,user,'SEAL',key,digest(claim),claim['reason'],{'report':report,'proof':claim['proof']})
    who,current,files=sets.open_set(user,pk)
    if digest(set_reports.compute(who,current,files))!=claim['proof']:
        raise Conflict('确认期间识别依据发生变化，未封存')
    return response
