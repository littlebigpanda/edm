"""Explicit issue-origin drafts; creation never edits or releases a drawing."""
import re
from uuid import UUID
from .models import Document,DrawingIssue,DrawingIssueChangeDraft,Revision,Snapshot
from . import drawing_issues as issues
from .access import can,role
from .configuration import text
from .document_bundles import actor
from .services import Conflict,Forbidden

MAX_DRAFTS=10
ACTIVE={'DRAFT','REVIEW','APPROVAL','APPROVED'}

def allowed(user,state,doc):
    return state['state']!='CLOSED' and role(user) not in {'auditor','production'} and issues.handler(user,doc) and can(user,'submit',doc)

def payload(value):
    fields={'revision_id','iteration_id','document_version','title','reason','test_only'}
    if not isinstance(value,dict) or set(value)!=fields:raise ValueError('变更草稿内容无效，请重新核对候选')
    if type(value['document_version'])!=int or value['document_version']<0 or type(value['test_only'])!=bool:raise ValueError('草稿版本或测试标识无效')
    if not re.fullmatch(r'[1-9][0-9]{0,18}',str(value['revision_id'])):raise ValueError('图纸修订标识无效')
    return {'revision_id':str(value['revision_id']),'iteration_id':str(UUID(str(value['iteration_id']))),
        'document_version':value['document_version'],'title':text(value['title'],'变更标题',200),
        'reason':text(value['reason'],'变更原因',1000),'test_only':value['test_only']}

def candidate(doc):
    rev=doc.revisions.select_related('head').order_by('-number').first()
    if not rev or rev.status!='DRAFT' or not rev.head_id:raise Conflict('请先在本图建立并检入需要整改的当前草稿，再从问题发起变更')
    if doc.lock_owner_id:raise Conflict('本图尚在检出编辑中，请先完成检入')
    if Snapshot.objects.filter(iteration_id=rev.head_id).exists():raise Conflict('本图草稿已被送审固定，请先形成新工作迭代')
    return rev

def check_active(issue):
    if issue.change_drafts.count()>=MAX_DRAFTS:raise Conflict('每个问题最多发起 10 份变更草稿，含撤回或驳回记录')
    if issue.change_drafts.filter(change__status__in=ACTIVE).exists():raise Conflict('本问题已有进行中的来源变更，请先处理原变更')

def options(user,issue_id):
    user=actor(user);issue=DrawingIssue.objects.select_related('release__revision__document').get(pk=issue_id)
    doc,state=issues.access(user,issue)
    if not allowed(user,state,doc):raise Forbidden()
    result={'issue_id':str(issue.pk),'sequence':state['sequence'],'candidate':None,'unavailable':'',
        'title':('整改：'+issue.title)[:200],
        'reason':('针对图纸 '+doc.code+' 正式修订 '+issue.release.revision.label+' 的问题：'+issue.title+'\n'+issue.description)[:1000]}
    try:
        check_active(issue);rev=candidate(doc)
        result['candidate']={'revision_id':str(rev.pk),'iteration_id':str(rev.head_id),'document_version':doc.version,
            'document_id':str(doc.pk),'document_code':doc.code,'revision':rev.label,'iteration':rev.head.number}
    except Conflict as error:result['unavailable']=str(error)
    return result

def validate(user,issue,state,doc,data):
    user=actor(user);issues.access(user,issue,state)
    if not allowed(user,state,doc):raise Forbidden()
    # issue -> document, then a new change; no existing engineering row is locked here.
    doc=Document.objects.select_for_update().get(pk=doc.pk)
    issue.release.revision.document=doc
    issues.access(user,issue,state)
    if not allowed(user,state,doc):raise Forbidden()
    check_active(issue);rev=candidate(doc)
    if data['document_version']!=doc.version or data['revision_id']!=str(rev.pk) or data['iteration_id']!=str(rev.head_id):
        raise Conflict('本图草稿或工作版本已变化，请重新核对后发起')
    return rev

def persist(event,data,revision):
    from edm.engineering.workflow import create_change
    change=create_change(event.actor,{'title':data['title'],'reason':data['reason'],'test_only':data['test_only'],'documents':[str(revision.pk)]})
    return DrawingIssueChangeDraft.objects.create(issue=event.issue,event=event,change=change,revision=revision,
        iteration_id=data['iteration_id'],document_version=data['document_version'],payload=data)

def read(user,origin):
    user=actor(user)
    if role(user)=='production':raise Forbidden()
    from edm.engineering.workflow import permitted,read_snapshot
    permitted(user,origin.change)
    if hasattr(origin.change,'snapshot'):read_snapshot(user,origin.change.snapshot)
    return user

def finalize(user,issue,state,doc,origin):
    user=actor(user);doc=Document.objects.get(pk=doc.pk);issue.release.revision.document=doc
    issues.access(user,issue,state)
    if not allowed(user,state,doc):raise Forbidden()
    read(user,origin)

def write(user,issue_id,data):
    return issues.act(actor(user),issue_id,{**data,'action':'COMMENT'},_draft=payload(data.get('draft')))

def describe(user,origin):
    read(user,origin)
    return {'id':str(origin.pk),'change_id':str(origin.change_id),'title':origin.change.title,'status':origin.change.status,
        'sequence':origin.event.sequence,'source_sequence':origin.event.sequence-1,'actor':issues.person(origin.event.actor),
        'created_at':origin.event.created_at,'revision_id':str(origin.revision_id),'iteration_id':str(origin.iteration_id),
        'revision':origin.revision.label,'iteration':origin.iteration.number,'document_version':origin.document_version}

def listing(user,issue):
    result=[]
    for origin in issue.change_drafts.select_related('change','event__actor','revision','iteration').order_by('event__sequence'):
        try:result.append(describe(user,origin))
        except Forbidden:continue
    return result

def reverse(user,change):
    if not hasattr(change,'issue_origin'):return None
    origin=change.issue_origin
    try:
        doc,state=issues.access(user,origin.issue);data=describe(user,origin)
    except Forbidden:return None
    return {**data,'issue_id':str(origin.issue_id),'issue_title':origin.issue.title,'document_code':doc.code,'state':state['state']}

def preserve_document(change,data):
    if not hasattr(change,'issue_origin'):return
    doc_id=change.issue_origin.revision.document_id
    if not Revision.objects.filter(pk__in=data.get('documents',[]),document_id=doc_id).exists():
        raise Conflict('从问题发起的变更必须保留来源图纸；创建来源不可改写')
