"""Explicit atomic submission of independent, fixed document drafts."""
import hashlib
from uuid import uuid4
from django.contrib.auth.models import User
from django.core import signing
from django.db import transaction
from .models import Document,Snapshot,AuditEvent
from .document_bundles import actor
from .document_attribute_batch import selection,MAX_FILES,MAX_BYTES
from .configuration import text,workflow_definition
from .access import can
from .services import require,active_revision,snapshot_manifest,submit,Conflict,Forbidden,audit,canonical

SALT='edm.document.submit.batch.v1'
TOKEN_AGE=900


def load(user,refs,lock=False):
    query=Document.objects.filter(pk__in=[ref['document_id'] for ref in refs]).order_by('pk')
    if lock:query=query.select_for_update(of=('self',))
    documents=list(query)
    if len(documents)!=len(refs):raise Forbidden()
    # Authorize the complete selection before revealing titles or readiness errors.
    for doc in documents:
        for action in ('view','preview','submit'):require(user,action,doc)
    return documents


def states(documents,refs):
    refs={row['document_id']:row for row in refs};rows=[]
    for doc in documents:
        revision=active_revision(doc)
        if doc.verification not in {'NEW','VERIFIED'}:raise Conflict('存在尚未核验来源或已撤回的导入资料')
        if revision.status!='DRAFT' or not revision.head_id or str(revision.head_id)!=refs[str(doc.pk)]['iteration_id']:
            raise Conflict('所选内容不是当前已检入草稿，请重新选择工作版本')
        if doc.lock_owner_id:raise Conflict('存在已检出的图纸，请先完成检入')
        if Snapshot.objects.filter(iteration_id=revision.head_id).exists():raise Conflict('所选迭代已经送审过，请先检入新迭代')
        files=list(revision.head.attachments.select_related('blob'))
        if not files:raise Conflict('存在没有附件的草稿，请先完整检入')
        rows.append({'document_id':str(doc.pk),'iteration_id':str(revision.head_id),'version':doc.version,'code':doc.code,'namespace':doc.namespace,
                     'title':revision.head.metadata.get('title',doc.title),'revision':revision.label,'iteration':revision.head.number,
                     'created_by_id':doc.created_by_id,'author_id':revision.head.author_id,'workflow':workflow_definition(doc.category),
                     'file_count':len(files),'total_bytes':sum(file.blob.size for file in files)})
    if sum(row['file_count'] for row in rows)>MAX_FILES or sum(row['total_bytes'] for row in rows)>MAX_BYTES:
        raise ValueError('每批附件总量限 200 个、250 MiB，请拆分送审')
    return rows


def permitted(person,action,documents):
    return person.is_active and all(all(can(person,required,doc) for required in (action,'view','preview')) for doc in documents)


def options(user,data):
    user=actor(user);refs=selection(data);documents=load(user,refs);rows=states(documents,refs)
    excluded={user.pk}|{row[key] for row in rows for key in ('created_by_id','author_id')}
    people=list(User.objects.filter(is_active=True).order_by('pk'));label=lambda p:{'id':p.pk,'name':p.first_name or p.username}
    return {'items':rows,'reviewers':[label(p) for p in people if permitted(p,'review',documents)],
            'approvers':[label(p) for p in people if p.pk not in excluded and permitted(p,'approve',documents)],'max_items':25}


def participants(user,documents,rows,reviewer_id,approver_id):
    reviewer=User.objects.get(pk=reviewer_id);approver=User.objects.get(pk=approver_id)
    if not permitted(reviewer,'review',documents) or not permitted(approver,'approve',documents):
        raise Conflict('审核人或批准人已无整批资料的处理权限，请重新核对')
    excluded={user.pk,reviewer.pk}|{row[key] for row in rows for key in ('created_by_id','author_id')}
    if approver.pk in excluded:raise ValueError('批准人须与整批编制人员及审核人分离')
    return reviewer,approver


def plan(user,documents,refs,reviewer_id,approver_id):
    rows=states(documents,refs);reviewer,approver=participants(user,documents,rows,reviewer_id,approver_id)
    for doc,row in zip(documents,rows):
        manifest=snapshot_manifest(doc,active_revision(doc).head)
        manifest['workflow']={**row['workflow'],'reviewer':reviewer.pk,'approver':approver.pk,'submitted_by':user.pk}
        row['snapshot_sha256']=hashlib.sha256(canonical(manifest)).hexdigest()
        row['files']=[{key:file[key] for key in ('path','role','sha256','size')} for file in manifest['items'][0]['files']]
    return rows,reviewer,approver


def preview(user,data):
    user=actor(user);refs=selection(data);reason=text(data.get('reason'),'送审说明',500)
    rows,reviewer,approver=plan(user,load(user,refs),refs,data.get('reviewer_id'),data.get('approver_id'))
    claim={'user':user.pk,'batch':str(uuid4()),'items':refs,'reviewer_id':reviewer.pk,'approver_id':approver.pk,'reason':reason,'plan':rows}
    if len(canonical(claim))>180000:raise ValueError('送审预览内容过大，请拆分清单')
    return {'batch_id':claim['batch'],'items':rows,'reason':reason,'reviewer':{'id':reviewer.pk,'name':reviewer.first_name or reviewer.username},
            'approver':{'id':approver.pk,'name':approver.first_name or approver.username},'expires_in':TOKEN_AGE,
            'token':signing.dumps(claim,salt=SALT,compress=True)}


@transaction.atomic
def commit(user,data):
    token=data.get('token') if isinstance(data,dict) else None
    if not isinstance(token,str) or len(token)>260000:raise ValueError('请先核对批量送审预览')
    try:claim=signing.loads(token,salt=SALT,max_age=TOKEN_AGE)
    except signing.BadSignature:raise Conflict('送审预览已过期或无效，请重新核对') from None
    user=actor(user)
    if claim.get('user')!=user.pk:raise Forbidden()
    refs=selection(claim);documents=load(user,refs,lock=True);request_hash=hashlib.sha256(canonical(claim)).hexdigest()
    prior=AuditEvent.objects.filter(actor=user,action='document.submit.batch',object_id=claim['batch']).first()
    if prior:
        if prior.detail.get('request_hash')!=request_hash:raise Conflict('送审批次标识已用于其他内容')
        return {**prior.detail['result'],'replayed':True}
    rows,_,_=plan(user,documents,refs,claim['reviewer_id'],claim['approver_id'])
    if rows!=claim['plan']:raise Conflict('草稿、附件或审批模板已变化，请重新预览')
    submitted=[]
    for row in rows:
        approval=submit(user,row['document_id'],row['version'],claim['reviewer_id'],claim['approver_id'])
        if approval.snapshot.sha256!=row['snapshot_sha256']:raise Conflict('送审快照与预览不一致，整批未提交')
        submitted.append({'document_id':row['document_id'],'iteration_id':row['iteration_id'],'approval_id':approval.pk,
                          'snapshot_id':str(approval.snapshot_id),'snapshot_sha256':approval.snapshot.sha256})
    fresh=actor(user);current_docs=load(fresh,refs)
    participants(fresh,current_docs,rows,claim['reviewer_id'],claim['approver_id'])
    for doc,row in zip(current_docs,rows):
        if workflow_definition(doc.category)!=row['workflow']:raise Conflict('提交期间审批模板已变化，整批未提交')
    response={'batch_id':claim['batch'],'submitted':len(submitted),'items':submitted,'replayed':False}
    audit(fresh,'document.submit.batch',claim['batch'],request_hash=request_hash,reason=claim['reason'],plan=rows,result=response)
    return response
