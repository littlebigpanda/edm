"""Reviewed, atomic assignment/deadline batches using immutable issue events."""
from uuid import UUID,uuid4,uuid5
from django.contrib.auth.models import User
from django.core import signing
from django.db import transaction
from . import drawing_issues as issues
from .document_bundles import actor
from .models import DrawingIssue
from .services import Forbidden,Conflict,audit
from .configuration import text

MAX_ITEMS=25
TOKEN_AGE=900
SALT='edm.issue-batch.assign.v1'


def selection(data):
    if not isinstance(data,dict):raise ValueError('批量请求须为对象')
    values=data.get('items')
    if not isinstance(values,list) or not 1<=len(values)<=MAX_ITEMS:raise ValueError('请选择本页 1—25 条问题')
    result=[]
    for value in values:
        if not isinstance(value,dict) or set(value)!={'id','sequence'}:raise ValueError('问题清单格式无效')
        if type(value['sequence'])!=int or not 0<=value['sequence']<=200:raise ValueError('问题处理序号无效')
        result.append({'id':str(UUID(str(value['id']))),'sequence':value['sequence']})
    if len({row['id'] for row in result})!=len(result):raise ValueError('不能重复选择同一问题')
    return sorted(result,key=lambda row:row['id'])


def changes(data):
    value=data.get('changes')
    if not isinstance(value,dict) or set(value)-{'assignee_id','due_mode','due_date','text'}:raise ValueError('批量修改内容无效')
    assignee=value.get('assignee_id');mode=value.get('due_mode','keep')
    if assignee is not None and (type(assignee)!=int or assignee<1):raise ValueError('负责人无效')
    if mode not in {'keep','set','clear'}:raise ValueError('请选择保留、设置或清除期限')
    due=issues.deadline(value.get('due_date'))
    if (mode=='set')!=(due is not None):raise ValueError('设置期限须填写日期，保留或清除时不能传入日期')
    if assignee is None and mode=='keep':raise ValueError('请选择需要调整的负责人或期限')
    return {'assignee_id':assignee,'due_mode':mode,'due_date':due.isoformat() if due else None,'text':text(value.get('text'),'批量调整依据',4000)}


def load(user,refs,lock=False):
    qs=DrawingIssue.objects.filter(pk__in=[row['id'] for row in refs]).select_related('release__revision__document','release__snapshot','creator').order_by('pk')
    if lock:qs=qs.select_for_update(of=('self',))
    rows=list(qs)
    if len(rows)!=len(refs):raise Forbidden()
    # Authorize every selected issue before exposing any candidate names or details.
    return [(row,*issues.access(user,row)) for row in rows]


def editable(user,rows,refs):
    expected={row['id']:row['sequence'] for row in refs}
    for row,doc,state in rows:
        if state['sequence']!=expected[str(row.pk)]:raise Conflict('所选问题已有新的处理记录，请刷新列表重新选择')
        if not issues.capabilities(user,row,state,doc)['assign']:raise Forbidden()


def item(row,doc,state):
    return {'id':str(row.pk),'sequence':state['sequence'],'title':row.title,'document_code':doc.code,'revision':row.release.revision.label,
            'state':state['state'],'assignee':issues.person(User.objects.get(pk=state['assignee_id'])),
            'due_date':state['due_date'].isoformat() if state['due_date'] else None}


def options(user,data):
    user=actor(user);refs=selection(data);rows=load(user,refs);editable(user,rows,refs)
    docs={doc.pk:doc for _,doc,_ in rows};common=None;people={}
    for doc in docs.values():
        eligible={person['id']:person for person in issues.candidates(user,doc)}
        people.update(eligible);common=set(eligible) if common is None else common&set(eligible)
    return {'items':[item(*row) for row in rows],'assignees':[people[key] for key in sorted(common or [])],'max_items':MAX_ITEMS}


def plan(user,rows,refs,change):
    editable(user,rows,refs);result=[]
    for row,doc,state in rows:
        before=item(row,doc,state);target=change['assignee_id'] or state['assignee_id']
        assignee=User.objects.get(pk=target)
        if not issues.handler(assignee,doc):raise Forbidden()
        due=before['due_date'] if change['due_mode']=='keep' else change['due_date']
        changed=target!=state['assignee_id'] or due!=before['due_date']
        if changed and state['sequence']>=200:raise Conflict('所选问题已达到处理记录上限，请先单独处理')
        result.append({**before,'after_assignee':issues.person(assignee),'after_due_date':due,'changed':changed})
    if not any(row['changed'] for row in result):raise ValueError('所选问题的负责人和期限均未变化')
    return result


def preview(user,data):
    user=actor(user);refs=selection(data);change=changes(data);rows=plan(user,load(user,refs),refs,change)
    claim={'user':user.pk,'batch':str(uuid4()),'items':refs,'changes':change,'plan':rows}
    return {'batch_id':claim['batch'],'items':rows,'text':change['text'],'changed_count':sum(row['changed'] for row in rows),
            'unchanged_count':sum(not row['changed'] for row in rows),'expires_in':TOKEN_AGE,
            'token':signing.dumps(claim,salt=SALT,compress=True)}


def event_payload(claim,row):
    return {'key':str(uuid5(UUID(claim['batch']),row['id'])),'sequence':row['sequence'],'action':'ASSIGN',
            'text':claim['changes']['text'],'assignee_id':row['after_assignee']['id'],'due_date':row['after_due_date']}


def prior_events(user,rows,claim):
    found=[];by_id={str(row.pk):row for row,_,_ in rows}
    for expected in claim['plan']:
        if not expected['changed']:continue
        payload=event_payload(claim,expected);event=by_id[expected['id']].events.filter(actor=user,key=payload['key']).first()
        if event:
            digest=issues.digest({key:value for key,value in payload.items() if key!='key'})
            if event.request_hash!=digest:raise Conflict('该批操作标识已用于不同内容，请重新核对')
            found.append({'id':expected['id'],'event_id':event.pk,'sequence':event.sequence})
    return found


@transaction.atomic
def commit(user,data):
    token=data.get('token') if isinstance(data,dict) else None
    if not isinstance(token,str) or len(token)>65536:raise ValueError('请先核对批量修改预览')
    try:claim=signing.loads(token,salt=SALT,max_age=TOKEN_AGE)
    except signing.BadSignature:raise Conflict('批量预览已过期或无效，请重新核对') from None
    user=actor(user)
    if claim.get('user')!=user.pk:raise Forbidden()
    refs=selection(claim);change=changes(claim)
    # Consistent UUID ordering prevents overlapping batches from locking in reverse order.
    rows=load(user,refs,lock=True);changed=sum(row['changed'] for row in claim['plan'])
    found=prior_events(user,rows,claim)
    if found:
        if len(found)!=changed:raise Conflict('发现不完整的既有批量操作，请刷新问题记录核对')
        return {'batch_id':claim['batch'],'updated':len(found),'unchanged':len(rows)-len(found),'replayed':True,'items':found}
    if plan(user,rows,refs,change)!=claim['plan']:raise Conflict('负责人或问题内容已变化，请重新核对批量预览')
    for row in claim['plan']:
        if row['changed']:issues.act(user,row['id'],event_payload(claim,row))
    # Account/role/grant changes during preparation must roll back every issue and notice.
    fresh=actor(user)
    for row,_,_ in rows:
        doc,state=issues.access(fresh,row)
        if not issues.capabilities(fresh,row,state,doc)['assign'] or not issues.handler(User.objects.get(pk=state['assignee_id']),doc):raise Forbidden()
    result=prior_events(fresh,rows,claim)
    audit(fresh,'drawing.issue.batch.assign',claim['batch'],issues=result,unchanged=len(rows)-len(result))
    return {'batch_id':claim['batch'],'updated':len(result),'unchanged':len(rows)-len(result),'replayed':False,'items':result}
