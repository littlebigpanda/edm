"""Preview exactly what will change; append a single review receipt in the check-in transaction."""
from copy import copy
import uuid

from django.core import signing
from django.db import transaction
from django.db.models import Q

from .. import document_maintenance, services
from ..attributes import iteration_metadata, template_for
from ..configuration import attribute_templates
from ..models import Attachment, Document, Snapshot, TitleCapture, TitleReview
from ..services import Conflict, active_revision, audit
from ..storage import verify
from .queries import attachment_info, digest, record, stamp
from .schema import CORE, FIELDS, MAPPABLE
from .service import (FILE_RELS, authorize_file, clean_text, current_generation, editor,
                      get_job, identifier, object_data, slot)

SALT='edm.title-block.check.v1'
AGE=15*60
INPUT={'key','generation','values','apply','reason','category','namespace'}
CONFIRM={'token','acknowledged'}


def _parameters(data):
    if set(object_data(data))-INPUT-CONFIRM:
        raise ValueError('请仅提交核对字段，图号归属、旧号和原件不能覆盖')
    values=data.get('values')
    if not isinstance(values,dict) or set(values)-set(FIELDS):raise ValueError('核对字段无效')
    cleaned={}
    for key,value in values.items():
        label,limit,_=FIELDS[key]
        v=clean_text(value,label,limit,True)
        if v:cleaned[key]=v
    if not cleaned:raise ValueError('请至少核对或补录一项')
    apply=data.get('apply',[])
    if (not isinstance(apply,list) or any(k not in MAPPABLE for k in apply)
            or len(set(apply))!=len(apply) or set(apply)-set(cleaned)):
        raise ValueError('仅可采用已核对的名称、材料、表面处理或引用标准，不支持清空属性')
    return {'values':cleaned,'apply':sorted(apply),'reason':clean_text(data.get('reason'),'核对说明',500),
            'namespace':clean_text(data.get('namespace',''),'编号空间',40,True),
            'category':clean_text(data.get('category',''),'分类',80,True),
            'generation':str(identifier(data.get('generation'))),'key':str(identifier(data.get('key')))}


def _proposal(user,job,params):
    current_generation(job,params)
    if job.status!='READY' or not job.preview_id:raise Conflict('请等图面识别完成后再核对')
    from .panels import unresolved
    if unresolved(job.result):raise Conflict('本页存在多个候选或未检查完的标题栏，请先选定一个栏位或框选后重读')
    if TitleReview.objects.filter(Q(capture=job,generation=job.generation)|
          Q(attachment_id=job.attachment_id,page=job.page,target_generation=job.generation)).exists():
        raise Conflict('该次识别已有核对记录，如需更正请发起重新识别')
    values=params['values']
    apply=params['apply']
    prior=attachment_info(job.attachment)
    if prior:
        if params['namespace'] or params['category']:raise ValueError('不能更换已有资料的编号空间或分类')
        if prior['locked']:raise Conflict('当前图纸已检出，请完成或取消检出后再核对')
        doc=copy(job.attachment.iteration.revision.document)
        attributes=prior['attributes'].copy()
        rev=prior['revision']
    else:
        if not all(values.get(k) for k in ('code','title')):raise ValueError('建档须核对图号和名称')
        if not params['namespace']:raise ValueError('请填写编号空间')
        if params['category'] not in {t['category'] for t in attribute_templates()}:
            raise ValueError('请选择当前可用的资料分类')
        doc=Document(code=values['code'],title=values['title'],category=params['category'],
                     namespace=params['namespace'],scope=job.intake_scope,owner_id=user.profile.company_id)
        if Document.objects.filter(namespace=doc.namespace,code=doc.code).exists():
            raise Conflict('该编号空间的图号不可用，请核对已有资料。未改号或覆盖原件')
        attributes={}
        rev='A'
    warnings=[]
    if 'attribute_mismatch' in job.result.get('notes',[]):
        warnings.append('块属性标记与提示文字不一致，请对照 CAD 原图核实字段对应关系')
    origin=job.result.get('panel_origin')
    if origin:
        warnings.append(f"已采用第 {origin['index']} / {origin['count']} 栏。档案仍保留完整原件，请确认整页内容都属于本档案并可按相同权限使用")
    received=job.result.get('fields',{})
    if job.result.get('notes') and 'conflict' in job.result['notes']:
        warnings.append('图面有多种候选读法，请按原件逐项核对')
    required=job.result.get('standard',{}).get('required',CORE)
    if any(k not in values for k in required):
        warnings.append('仍缺少'+ '、'.join(FIELDS[k][0] for k in required if k not in values))
    if 'paper_unknown' in job.result.get('notes',[]):
        warnings.append('本页无法核实物理图幅，请对照原图确认')
    if prior and values.get('code') and values['code']!=doc.code:
        warnings.append(f'图面图号与档案不一致，档案保留 {doc.code}')
    if values.get('revision') and values['revision']!=rev:
        warnings.append(f'图面版本与系统修订不同，系统修订为 {rev}')
    edits=[{'key':key,'before':received.get(key,{}).get('value',''),'after':values.get(key,'')}
           for key in FIELDS if received.get(key,{}).get('value','')!=values.get(key,'')]
    changes=[]
    if not prior:
        changes=[{'key':k,'before':'','after':values[k]} for k in ('code','title')]
    template=template_for(doc.category)
    allowed={f['key'] for f in template['fields'] if f['type']=='text'}
    for k in apply:
        if k!='title' and k not in allowed:raise ValueError(FIELDS[k][0]+'不属于本分类的可写文本属性')
        before=doc.title if k=='title' else attributes.get(k,'')
        if values[k]==before:continue
        changes.append({'key':k,'before':before,'after':values[k]})
        if k=='title':doc.title=values[k]
        else:attributes[k]=values[k]
    action='create' if not prior else 'amend' if changes else 'record'
    if action=='record' and Snapshot.objects.filter(iteration_id=job.attachment.iteration_id).exists():
        raise Conflict('该迭代已有送审快照。请先检入新迭代再追加核对记录')
    metadata=iteration_metadata(doc,attributes) if changes else {}
    if prior and changes:
        old=job.attachment.iteration.metadata.get('attribute_template')
        if old and old!=metadata['attribute_template']:
            raise Conflict('技术属性模板已更新，请先在图纸详情核对分类，再重新识别')
    return {'action':action,'from':prior,'values':values,'changes':changes,'warnings':warnings,
            'edits':edits,'apply':apply,'reason':params['reason'],'actor':user.pk,
            'category':doc.category,'namespace':doc.namespace,'code':doc.code,'title':doc.title,'revision':rev,
            'scope':doc.scope.name,'scope_id':doc.scope_id,'owner':doc.owner_id,
            'attributes':attributes,'template':digest(metadata.get('attribute_template',template)),
            'file':job.filename,'page':job.page,'source':job.source_hash,'capture':str(job.pk),
            'source_attachment':str(job.attachment_id) if prior else None,
            'generation':str(job.generation),'preview_hash':job.preview.sha256,
            'reading_hash':digest([job.engine,job.config,job.result])}


def _verify(job):
    try:
        verify(job.source)
        verify(job.preview)
    except (OSError,ValueError):raise Conflict('原件或核对图校验失败，已停止操作') from None


def preview(user,pk,data):
    user=editor(user)
    params=_parameters(data)
    job=get_job(user,pk)
    plan=_proposal(user,job,params)
    _verify(job)
    fresh=get_job(user,pk)
    if stamp(job)!=stamp(fresh) or plan!=_proposal(editor(user),fresh,params):
        raise Conflict('图面、档案或模板已经变化，请重新核对')
    proof=signing.dumps([params['key'],digest(plan)],salt=SALT)
    return {'plan':plan,'token':proof,'valid_seconds':AGE}


def _receipt(user,review):
    file=Attachment.objects.select_related(*FILE_RELS).get(pk=review.attachment_id)
    doc=authorize_file(editor(user),file,current=False)
    return {'review':record(review),'document':str(doc.pk),'iteration':str(file.iteration_id),
            'code':doc.code,'label':review.evidence['target']['label'],'attachment':str(file.pk)}


def _replay(user,pk,params,fingerprint):
    review=TitleReview.objects.filter(actor=user,key=params['key']).select_related('actor').first()
    if not review:return None
    if review.request_hash!=fingerprint or review.capture_id!=pk:
        raise Conflict('提交标识已用于另一份核对，未重复写入')
    return _receipt(user,review)


def _apply(user,job,plan,review_id):
    if plan['action']=='record':return job.attachment
    summary={'review':str(review_id),'file':job.filename,'page':job.page,'sha256':job.source_hash,
             'values':plan['values'],'applied':[x['key'] for x in plan['changes']]}
    if plan['action']=='create':
        doc=services.create_document(user,job.intake_scope,
                {k:plan[k] for k in ('namespace','code','title','category')})
        doc=services.checkout(user,doc.pk,doc.version)
        role='pdf' if job.filename.lower().endswith('.pdf') else 'native'
        doc=services.checkin(user,doc.pk,doc.version,doc.lock_token,
             [(job.source,job.filename,role,'标题栏经人工核对后建档')],plan['reason'],
             {'attributes':plan['attributes']},title_evidence=summary)
        path=job.filename
    else:
        origin=plan['from']
        doc=services.checkout(user,origin['id'],origin['version'])
        document_maintenance.amend(user,doc.pk,{
            'version':doc.version,'token':str(doc.lock_token),'category':doc.category,
            'attributes':plan['attributes'],'title':plan['title'],'reason':plan['reason']},
            title_evidence=summary)
        path=job.attachment.path
    it=active_revision(doc).head
    if (it.metadata['attributes']!=plan['attributes'] or digest(it.metadata['attribute_template'])!=plan['template']
        or it.metadata['title']!=plan['title']):
        raise Conflict('图纸属性或模板变化，请重新核对')
    return Attachment.objects.select_related(*FILE_RELS).get(iteration=it,path=path,blob_id=job.source_id)


def _destination(user,job,file):
    if file.pk==job.attachment_id:return job
    dest,_=slot(user,file,job.page)
    # A newly checked in target is private to this transaction. Never overwrite
    # a visible task or another user's review.
    if dest.status!='PENDING' or dest.attempts or dest.source_hash!=job.source_hash:
        raise Conflict('目标图面状态已变化，未覆盖识别结果')
    dest.config=job.config
    dest.engine=job.engine
    dest.status='READY'
    dest.preview=job.preview
    dest.result=job.result
    dest.save()
    return dest


@transaction.atomic
def commit(user,pk,data):
    user=editor(user)
    params=_parameters(data)
    pk=identifier(pk)
    fingerprint=digest([str(pk),params])
    existing=_replay(user,pk,params,fingerprint)
    if existing:return existing
    try:
        signed=signing.loads(data.get('token',''),salt=SALT,max_age=AGE)
    except (signing.BadSignature,TypeError,AttributeError,ValueError):
        raise Conflict('变更预览已失效，请重新核对') from None
    owner=TitleCapture.objects.values_list('attachment__iteration__revision__document_id',flat=True).get(pk=pk)
    if owner:Document.objects.select_for_update().get(pk=owner)
    TitleCapture.objects.select_for_update().get(pk=pk)
    existing=_replay(user,pk,params,fingerprint)
    if existing:return existing
    job=get_job(user,pk)
    plan=_proposal(user,job,params)
    if signed!=[params['key'],digest(plan)]:raise Conflict('预览后图面或核对内容已变化，请重新预览')
    if plan['warnings'] and data.get('acknowledged') is not True:
        raise ValueError('请逐项核对提示后确认保留差异')
    _verify(job)
    rid=uuid.uuid4()
    file=_apply(user,job,plan,rid)
    dest=_destination(user,job,file)
    authorize_file(editor(user),file)
    _verify(job)
    evidence={**plan,'engine':job.engine,'config':job.config,'reading':job.result,
        'preview_blob':str(job.preview_id),'target':{'attachment':str(file.pk),
        'iteration':str(file.iteration_id),'document':str(file.iteration.revision.document_id),
        'label':f'{file.iteration.revision.label}.{file.iteration.number}','generation':str(dest.generation)}}
    review=TitleReview.objects.create(id=rid,capture=job,generation=job.generation,attachment=file,
        target_generation=dest.generation,page=job.page,actor=user,key=params['key'],
        request_hash=fingerprint,evidence=evidence,sha256=digest(evidence))
    if job.intake_key:
        get_job(user,pk)
        job.status='ACCEPTED'
        job.save(update_fields=['status','updated'])
    audit(user,'title.review',file.iteration.revision.document_id,review=str(rid),sha256=review.sha256,
          operation=plan['action'],iteration=str(file.iteration_id),page=job.page)
    return _receipt(user,review)
