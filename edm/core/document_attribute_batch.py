"""Explicit draft attribute batches; immutable iterations and bytes are retained."""
import hashlib
from uuid import UUID,uuid4
from django.core import signing
from django.db import transaction
from .models import Document,AuditEvent
from .document_bundles import actor
from .attributes import template_for,iteration_metadata
from .configuration import text
from .services import require,active_revision,checkout,Conflict,Forbidden,audit,canonical
from .document_maintenance import amend

MAX_ITEMS=25
MAX_FILES=200
MAX_BYTES=250*1024**2
TOKEN_AGE=900
SALT='edm.document.attributes.batch.v1'


def selection(data):
    values=data.get('items') if isinstance(data,dict) else None
    if not isinstance(values,list) or not 1<=len(values)<=MAX_ITEMS:raise ValueError('请选择 1—25 份草稿')
    result=[]
    for value in values:
        if not isinstance(value,dict) or set(value)!={'document_id','iteration_id'}:raise ValueError('草稿清单格式无效')
        result.append({key:str(UUID(str(value[key]))) for key in ('document_id','iteration_id')})
    if len({row['document_id'] for row in result})!=len(result):raise ValueError('同一图纸只能选择一个工作版本')
    return sorted(result,key=lambda row:row['document_id'])


def load(user,refs,lock=False):
    query=Document.objects.filter(pk__in=[row['document_id'] for row in refs]).order_by('pk')
    if lock:query=query.select_for_update(of=('self',))
    documents=list(query)
    if len(documents)!=len(refs):raise Forbidden()
    for doc in documents:require(user,'view',doc);require(user,'edit',doc)
    return documents


def state(doc,ref):
    revision=active_revision(doc)
    if doc.verification=='IMPORT_RETRACTED' or revision.status!='DRAFT' or not revision.head_id or str(revision.head_id)!=ref['iteration_id']:
        raise Conflict('所选内容不是已检入的活动草稿，请刷新并重新选择工作版本')
    if doc.lock_owner_id:raise Conflict('所选草稿已被检出，请先完成或取消该次编辑')
    template=template_for(doc.category);head=revision.head
    if head.metadata.get('attribute_template')!=template:
        raise Conflict('属性模板已变化，请先在单份草稿中核对迁移后再批量修改')
    files=list(head.attachments.select_related('blob'))
    if not files:raise Conflict('当前草稿没有附件，请先完整检入')
    return {'document_id':str(doc.pk),'iteration_id':str(head.pk),'version':doc.version,'code':doc.code,'namespace':doc.namespace,
            'title':doc.title,'category':doc.category,'revision':revision.label,'iteration':head.number,
            'attributes':head.metadata.get('attributes',{}),'template':template,
            'file_count':len(files),'total_bytes':sum(file.blob.size for file in files)}


def states(documents,refs):
    by_id={row['document_id']:row for row in refs}
    rows=[state(doc,by_id[str(doc.pk)]) for doc in documents]
    if any(row['category']!=rows[0]['category'] or row['template']!=rows[0]['template'] for row in rows):
        raise ValueError('请按相同分类和属性模板分别操作')
    if sum(row['file_count'] for row in rows)>MAX_FILES or sum(row['total_bytes'] for row in rows)>MAX_BYTES:
        raise ValueError('每批附件总量限 200 个、250 MiB，请拆分草稿清单')
    return rows


def options(user,data):
    user=actor(user);refs=selection(data);rows=states(load(user,refs),refs)
    return {'items':rows,'template':rows[0]['template'],'max_items':MAX_ITEMS}


def changes(data):
    values=data.get('changes')
    if not isinstance(values,list) or not 1<=len(values)<=40:raise ValueError('请选择需要设置或清除的技术属性')
    clean=[]
    for row in values:
        if not isinstance(row,dict) or set(row)!={'key','mode','value'} or not isinstance(row['key'],str):raise ValueError('属性修改格式无效')
        if row['mode'] not in {'set','clear'}:raise ValueError('属性操作须为设置或清除')
        if row['mode']=='clear' and row['value'] is not None:raise ValueError('清除属性不能携带新值')
        if row['mode']=='set' and (row['value'] is None or row['value']==''):raise ValueError('设置属性须填写明确的新值，清空请使用清除操作')
        clean.append(dict(row))
    if len({row['key'] for row in clean})!=len(clean):raise ValueError('同一属性不能重复修改')
    return sorted(clean,key=lambda row:row['key'])


def plan(documents,refs,change):
    rows=states(documents,refs);by_id={str(doc.pk):doc for doc in documents}
    fields={field['key']:field for field in rows[0]['template']['fields']}
    if any(item['key'] not in fields for item in change):raise ValueError('不能修改当前模板之外的属性')
    for row in rows:
        after=dict(row['attributes'])
        for item in change:
            if item['mode']=='clear':after.pop(item['key'],None)
            else:after[item['key']]=item['value']
        after=iteration_metadata(by_id[row['document_id']],after)['attributes']
        if any(item['mode']=='set' and item['key'] not in after for item in change):raise ValueError('设置属性不能使用空白内容')
        row['after_attributes']=after;row['changed']=after!=row['attributes']
        row['differences']=[{'key':item['key'],'label':fields[item['key']]['label'],'before':row['attributes'].get(item['key']),
                             'after':after.get(item['key'])} for item in change if row['attributes'].get(item['key'])!=after.get(item['key'])]
    if not any(row['changed'] for row in rows):raise ValueError('所选草稿的技术属性均未变化')
    return rows


def preview(user,data):
    user=actor(user);refs=selection(data);change=changes(data);reason=text(data.get('reason'),'维护原因',500)
    rows=plan(load(user,refs),refs,change)
    claim={'user':user.pk,'batch':str(uuid4()),'items':refs,'changes':change,'reason':reason,'plan':rows}
    if len(canonical(claim))>180000:raise ValueError('预览内容过大，请拆分草稿清单')
    return {'batch_id':claim['batch'],'items':rows,'reason':reason,'changed_count':sum(row['changed'] for row in rows),
            'unchanged_count':sum(not row['changed'] for row in rows),'expires_in':TOKEN_AGE,'token':signing.dumps(claim,salt=SALT,compress=True)}


@transaction.atomic
def commit(user,data):
    token=data.get('token') if isinstance(data,dict) else None
    if not isinstance(token,str) or len(token)>260000:raise ValueError('请先核对批量属性预览')
    try:claim=signing.loads(token,salt=SALT,max_age=TOKEN_AGE)
    except signing.BadSignature:raise Conflict('批量属性预览已过期或无效，请重新核对') from None
    user=actor(user)
    if claim.get('user')!=user.pk:raise Forbidden()
    refs=selection(claim);change=changes(claim);documents=load(user,refs,lock=True)
    request_hash=hashlib.sha256(canonical(claim)).hexdigest()
    prior=AuditEvent.objects.filter(actor=user,action='document.attributes.batch',object_id=claim['batch']).first()
    if prior:
        if prior.detail.get('request_hash')!=request_hash:raise Conflict('此批操作标识已经用于其他内容')
        return {**prior.detail['result'],'replayed':True}
    if plan(documents,refs,change)!=claim['plan']:raise Conflict('草稿、属性或模板已变化，请重新预览')
    result=[]
    for row in claim['plan']:
        if not row['changed']:continue
        doc=checkout(user,row['document_id'],row['version'])
        updated=amend(user,doc.pk,{'version':doc.version,'token':str(doc.lock_token),'title':row['title'],'category':row['category'],
                                 'attributes':row['after_attributes'],'reason':claim['reason']})
        result.append({'document_id':row['document_id'],'revision':row['revision'],'iteration':row['iteration']+1,**updated})
    # Never retain account or permission caches across the potentially long file checks.
    fresh=actor(user);current_docs=load(fresh,refs)
    for doc,row in zip(current_docs,claim['plan']):
        if template_for(doc.category)!=row['template']:raise Conflict('提交期间属性模板已变化，整批未保存')
        if row['changed'] and active_revision(doc).head.metadata['attributes']!=row['after_attributes']:
            raise Conflict('提交内容与预览不一致，整批未保存')
    response={'batch_id':claim['batch'],'updated':len(result),'unchanged':len(documents)-len(result),'items':result,'replayed':False}
    audit(fresh,'document.attributes.batch',claim['batch'],request_hash=request_hash,reason=claim['reason'],plan=claim['plan'],result=response)
    return response
