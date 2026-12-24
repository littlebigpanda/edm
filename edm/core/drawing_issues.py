"""Drawing feedback tied to a released snapshot; issue handling never releases files."""
import hashlib
from datetime import date
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q,F,OuterRef,Subquery,Value,Case,When,Exists,CharField,DateField,BigIntegerField,IntegerField
from django.db.models.functions import Coalesce
from django.utils import timezone
from .models import Document,Release,DrawingIssue,DrawingIssueEvent,DrawingIssueWatch
from .access import can,granted_documents,visible_documents,role
from .configuration import text
from .services import Forbidden,Conflict,audit,canonical,require

STATES={'OPEN','IN_PROGRESS','RESOLVED','CLOSED'}
HANDLERS=('edit','review','approve','publish')

def digest(value):return hashlib.sha256(canonical(value)).hexdigest()

def deadline(value):
    if value in (None,''):return None
    if not isinstance(value,str):raise ValueError('处理期限无效')
    try:result=date.fromisoformat(value)
    except ValueError:raise ValueError('处理期限须为 YYYY-MM-DD') from None
    if result.isoformat()!=value or not 2000<=result.year<=2100:raise ValueError('处理期限超出有效范围')
    return result

def handler(user,doc):
    return can(user,'view',doc) and can(user,'preview',doc) and any(can(user,action,doc) for action in HANDLERS)

def current_state(issue):
    last=issue.events.order_by('-sequence').first()
    return {'sequence':last.sequence if last else 0,'state':last.state if last else 'OPEN',
            'assignee_id':last.assignee_id if last else issue.assignee_id,'due_date':last.due_date if last else issue.due_date}

def access(user,issue,state=None):
    doc=issue.release.revision.document
    require(user,'view',doc);require(user,'preview',doc)
    state=state or current_state(issue)
    audit_reader=can(user,'audit') and can(user,'history',doc)
    if user.pk not in {issue.creator_id,state['assignee_id']} and not handler(user,doc) and not audit_reader:raise Forbidden()
    return doc,state

def capabilities(user,issue,state,doc):
    if role(user)=='auditor':return {key:False for key in ('comment','assign','start','resolve','close','reopen')}
    assigned=user.pk==state['assignee_id'] and handler(user,doc)
    confirm=user.pk==issue.creator_id or (can(user,'publish',doc) and user.pk!=state['assignee_id'])
    opened=state['state']!='CLOSED'
    return {'comment':opened,'assign':opened and (user.pk==issue.creator_id or handler(user,doc)),
            'start':assigned and state['state']=='OPEN','resolve':assigned and state['state'] in {'OPEN','IN_PROGRESS'},
            'close':confirm and state['state']=='RESOLVED','reopen':confirm and state['state'] in {'RESOLVED','CLOSED'}}

def person(user):return {'id':user.pk,'name':user.first_name or user.username}

def candidates(user,doc):
    require(user,'view',doc);require(user,'preview',doc)
    return [person(actor) for actor in User.objects.filter(is_active=True).select_related('profile').order_by('username') if handler(actor,doc)]

def options(user,doc_id):
    if role(user)=='auditor':raise Forbidden()
    doc=visible_documents(user).select_related('current_release__revision','current_release__snapshot').get(pk=doc_id)
    require(user,'view',doc);require(user,'preview',doc)
    release=doc.current_release
    if not release or release.revision.status!='RELEASED':raise Conflict('只有当前正式版可提交新的图纸问题')
    eligible=candidates(user,doc)
    author_id=release.snapshot.iteration.author_id
    default=author_id if any(row['id']==author_id for row in eligible) else eligible[0]['id'] if len(eligible)==1 else None
    from .issue_templates import listing as templates
    return {'document_id':str(doc.pk),'release_id':str(release.pk),'iteration_id':str(release.snapshot.iteration_id),
            'revision':release.revision.label,'code':doc.code,'assignees':eligible,'default_assignee_id':default,'templates':templates(doc),
            'pdf_files':[{'id':str(a.pk),'name':a.name,'path':a.path,'sha256':a.blob.sha256}
                         for a in release.snapshot.iteration.attachments.select_related('blob').order_by('path') if a.name.lower().endswith('.pdf')]}

def serialize(user,issue,detail=False,state=None):
    doc,state=access(user,issue,state);assignee=User.objects.get(pk=state['assignee_id'])
    release=issue.release
    result={'id':str(issue.pk),'document_id':str(doc.pk),'document_code':doc.code,'release_id':str(release.pk),
            'revision':release.revision.label,'iteration_id':str(release.snapshot.iteration_id),'source_hash':release.snapshot.sha256,
            'source_current':doc.current_release_id==release.pk and release.revision.status=='RELEASED',
            'title':issue.title,'description':issue.description,'priority':issue.priority,'created_at':issue.created_at,
            'creator':person(issue.creator),'assignee':person(assignee),'assignee_eligible':handler(assignee,doc),
            'sequence':state['sequence'],'state':state['state'],'due_date':state['due_date'],
            'overdue':bool(state['due_date'] and state['due_date']<timezone.localdate() and state['state']!='CLOSED'),
            'actions':capabilities(user,issue,state,doc),'current_drawing_url':'/?drawing='+str(doc.pk)}
    if hasattr(issue,'effective_updated'):result['updated_at']=issue.effective_updated
    if detail:
        result['can_export_report']=can(user,'download',doc) or can(user,'download_pdf',doc)
        from .issue_watch import state as watch_state
        result['watch']=watch_state(user,issue)
        from .issue_placement import describe as describe_placement
        result['placement']=describe_placement(user,issue)
        from .issue_resolution import describe
        result['events']=[{'id':event.pk,'sequence':event.sequence,'action':event.action,'text':event.text,'state':event.state,
                          'actor':person(event.actor),'assignee':person(event.assignee),'due_date':event.due_date,'created_at':event.created_at,
                          'resolution':describe(user,event)}
                         for event in issue.events.select_related('actor','assignee','resolution_release__revision__document__current_release__snapshot',
                             'resolution_release__snapshot__iteration__revision').order_by('sequence')]
        resolved=next((entry for entry in reversed(result['events']) if entry['action']=='RESOLVE'),None)
        result['resolution_needs_update']=bool(state['state']=='RESOLVED' and resolved and resolved['resolution'] and not resolved['resolution']['current'])
        result['assignees']=candidates(user,doc) if result['actions']['assign'] else []
        from .issue_evidence import listing as evidence_listing
        result['evidence']=evidence_listing(user,issue,state,doc)
        from .issue_changes import listing as change_listing,allowed as change_allowed
        result['change_links']=change_listing(user,issue,state,doc)
        result['can_link_change']=change_allowed(user,issue,state,doc)
        from .issue_change_drafts import listing as draft_listing,allowed as draft_allowed
        result['change_drafts']=draft_listing(user,issue)
        result['can_create_change_draft']=draft_allowed(user,state,doc)
    return result

@transaction.atomic
def create(user,data):
    if role(user)=='auditor':raise Forbidden()
    key=UUID(str(data['key']));release_id=UUID(str(data['release_id']))
    original={'release_id':str(release_id),'title':text(data.get('title'),'问题标题',160),
              'description':text(data.get('description'),'问题描述',4000),'priority':data.get('priority','NORMAL'),
              'assignee_id':data.get('assignee_id'),'due_date':deadline(data.get('due_date'))}
    if original['priority'] not in {'NORMAL','HIGH'} or type(original['assignee_id'])!=int:raise ValueError('优先级或负责人无效')
    from .issue_placement import payload as placement_payload,validate as validate_placement
    placement=placement_payload(data.get('placement'))
    if placement:original['placement']=placement
    source_hash=digest({**original,'due_date':original['due_date'].isoformat() if original['due_date'] else None})
    # Serialize same-actor idempotency keys even when requests target different documents.
    User.objects.select_for_update().get(pk=user.pk)
    old=DrawingIssue.objects.filter(creator=user,key=key).first()
    if old:
        access(user,old)
        if old.request_hash!=source_hash:raise Conflict('同一提交标识不能用于不同的问题内容')
        return serialize(user,old,True)
    release=Release.objects.select_related('revision','snapshot').get(pk=release_id)
    doc=Document.objects.select_for_update().get(pk=release.revision.document_id)
    require(user,'view',doc);require(user,'preview',doc)
    if doc.current_release_id!=release.pk or release.revision.status!='RELEASED':raise Conflict('正式版已变化，请重新打开当前图纸后反馈')
    actor=User.objects.get(pk=original['assignee_id'])
    if not handler(actor,doc):raise Forbidden()
    if placement:validate_placement(release,placement)
    issue=DrawingIssue.objects.create(creator=user,key=key,request_hash=source_hash,**original)
    from .issue_notices import publish as publish_notice
    publish_notice(issue)
    audit(user,'drawing.issue.create',doc.pk,issue=str(issue.pk),release=str(release.pk),assignee=actor.pk)
    return serialize(user,issue,True)

@transaction.atomic
def act(user,issue_id,data,*,_evidence=None,_change=None,_draft=None):
    # Lock the mutable event sequence only; joined immutable release rows must not
    # be locked before the document, because publication locks document then revision.
    issue=DrawingIssue.objects.select_for_update(of=('self',)).select_related('release__revision__document','release__snapshot','creator').get(pk=issue_id)
    doc,state=access(user,issue);key=UUID(str(data['key']));action=data.get('action')
    if action not in {'COMMENT','ASSIGN','START','RESOLVE','CLOSE','REOPEN'}:raise ValueError('问题操作无效')
    payload={'action':action,'sequence':data.get('sequence'),'text':text(data.get('text'),'处理说明',4000)}
    from .issue_resolution import payload as resolution_payload,validate as validate_resolution,close_basis
    resolution=resolution_payload(data,action)
    if resolution:payload['resolution']=resolution
    if _evidence:
        if action!='COMMENT':raise ValueError('图片证据须作为追加说明保存')
        payload['evidence']={key:value for key,value in _evidence.items() if key!='content'}
    if _change:
        if action!='COMMENT' or _evidence:raise ValueError('变更关联须独立追加说明')
        payload['change']=_change
    if _draft:
        if action!='COMMENT' or _evidence or _change:raise ValueError('发起变更草稿须独立追加说明')
        payload['change_draft']=_draft
    if action=='ASSIGN':payload.update(assignee_id=data.get('assignee_id'),due_date=deadline(data.get('due_date')))
    source_hash=digest({**payload,**({'due_date':payload['due_date'].isoformat() if payload['due_date'] else None} if action=='ASSIGN' else {})})
    old=issue.events.filter(actor=user,key=key).first()
    if old:
        if old.request_hash!=source_hash:raise Conflict('同一操作标识不能用于不同的处理内容')
        if _draft:
            from .issue_change_drafts import read
            read(user,old.change_draft)
        return serialize(user,issue,True)
    if type(payload['sequence'])!=int or payload['sequence']!=state['sequence']:raise Conflict('问题已有新的处理记录，请刷新后操作')
    if not capabilities(user,issue,state,doc)[action.lower()]:raise Forbidden()
    if state['sequence']>=200:raise Conflict('单条问题最多 200 次处理记录，请联系文控归档后另建问题')
    fixed_resolution=validate_resolution(user,issue,resolution) if resolution else None
    if action=='CLOSE':close_basis(user,issue)
    if _evidence:
        from .issue_evidence import validate_append
        validate_append(user,issue,state,doc,_evidence)
    if _change:
        from .issue_changes import validate as validate_change
        change_target=validate_change(user,issue,state,doc,_change)
    if _draft:
        from .issue_change_drafts import validate as validate_draft
        draft_target=validate_draft(user,issue,state,doc,_draft)
    if action=='ASSIGN':
        if type(payload['assignee_id'])!=int:raise ValueError('负责人无效')
        actor=User.objects.get(pk=payload['assignee_id'])
        if not handler(actor,doc):raise Forbidden()
        state['assignee_id']=actor.pk;state['due_date']=payload['due_date']
    state['state']={'START':'IN_PROGRESS','RESOLVE':'RESOLVED','CLOSE':'CLOSED','REOPEN':'OPEN'}.get(action,state['state'])
    event=DrawingIssueEvent.objects.create(issue=issue,sequence=state['sequence']+1,actor=user,key=key,request_hash=source_hash,
        action=action,text=payload['text'],state=state['state'],assignee_id=state['assignee_id'],due_date=state['due_date'],
        resolution_release=fixed_resolution,resolution_sha256=resolution['snapshot_sha256'] if resolution else '')
    if _evidence:
        from .issue_evidence import persist
        persist(event,_evidence)
    if _change:
        from .issue_changes import persist as persist_change,finalize
        persist_change(event,_change,change_target);finalize(user,issue,state,doc,_change,change_target)
    if _draft:
        from .issue_change_drafts import persist as persist_draft,finalize as finalize_draft
        draft_origin=persist_draft(event,_draft,draft_target);finalize_draft(user,issue,state,doc,draft_origin)
    from .issue_notices import publish as publish_notice
    publish_notice(issue,event)
    audit(user,'drawing.issue.'+action.lower(),doc.pk,issue=str(issue.pk),event=event.pk,sequence=event.sequence)
    return serialize(user,issue,True)

def filtered(user,query):
    box=query.get('box','assigned');state=query.get('state','active');priority=query.get('priority','');overdue=query.get('overdue','')
    if box not in {'assigned','created','watched','all'} or state not in STATES|{'','active'} or priority not in {'','NORMAL','HIGH'} or overdue not in {'','1'}:raise ValueError('问题筛选无效')
    allowed=granted_documents(user).filter(pk__in=granted_documents(user,'preview').values('pk'))
    handled=Q(pk__in=[])
    for action in HANDLERS:handled|=Q(pk__in=granted_documents(user,action).values('pk'))
    handled=allowed.filter(handled)
    audit_docs=allowed.filter(pk__in=granted_documents(user,'history').values('pk')) if can(user,'audit') else Document.objects.none()
    last=DrawingIssueEvent.objects.filter(issue_id=OuterRef('pk')).order_by('-sequence')
    qs=DrawingIssue.objects.filter(release__revision__document_id__in=allowed.values('pk')).annotate(
        effective_state=Coalesce(Subquery(last.values('state')[:1]),Value('OPEN'),output_field=CharField()),
        effective_assignee=Coalesce(Subquery(last.values('assignee_id')[:1]),F('assignee_id'),output_field=BigIntegerField()),
        effective_sequence=Coalesce(Subquery(last.values('sequence')[:1]),Value(0),output_field=IntegerField()),
        effective_updated=Coalesce(Subquery(last.values('created_at')[:1]),F('created_at')),
        effective_due=Case(When(Exists(last),then=Subquery(last.values('due_date')[:1])),default=F('due_date'),output_field=DateField()))
    qs=qs.filter(Q(creator=user)|Q(effective_assignee=user.pk)|Q(release__revision__document_id__in=handled.values('pk'))|Q(release__revision__document_id__in=audit_docs.values('pk')))
    if box=='assigned':qs=qs.filter(effective_assignee=user.pk)
    if box=='created':qs=qs.filter(creator=user)
    if box=='watched':qs=qs.filter(Exists(DrawingIssueWatch.objects.filter(issue_id=OuterRef('pk'),user=user,stopped_at=None)))
    if state=='active':qs=qs.exclude(effective_state='CLOSED')
    elif state:qs=qs.filter(effective_state=state)
    if priority:qs=qs.filter(priority=priority)
    if overdue:qs=qs.exclude(effective_state='CLOSED').filter(effective_due__lt=timezone.localdate())
    if query.get('document_id'):qs=qs.filter(release__revision__document_id=UUID(query['document_id']))
    from .query_tools import text as query_text,number,apply_dates
    term=query_text(query.get('q',''),'问题关键词',160)
    if term:qs=qs.filter(Q(title__icontains=term)|Q(description__icontains=term)|Q(release__revision__document__code__icontains=term))
    if query.get('assignee_id'):qs=qs.filter(effective_assignee=number(query['assignee_id'],'负责人',maximum=2147483647))
    from .issue_query_options import deadlines
    return deadlines(apply_dates(qs,query),query)

def listing(user,query):
    from .query_tools import number
    from .issue_reports import overview
    from .issue_query_options import ordered,validate
    page=number(query.get('page',1),'页码',maximum=10000)
    qs=filtered(user,query);summary=overview(qs);total=summary['total']
    rows=ordered(qs.select_related('creator','release__snapshot','release__revision__document'),query)[(page-1)*25:page*25]
    return {'items':[serialize(user,row,state={'state':row.effective_state,'assignee_id':row.effective_assignee,'sequence':row.effective_sequence,'due_date':row.effective_due}) for row in rows],
            'total':total,'page':page,'page_size':25,'summary':summary,'sort':validate(query)[0],'due_window':validate(query)[1]}
