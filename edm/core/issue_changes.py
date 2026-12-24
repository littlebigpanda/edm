"""Append-only issue associations to frozen engineering changes; no implicit release or closure."""
import re
from uuid import UUID
from django.db import transaction
from .models import DrawingIssue,DrawingIssueChangeLink,DrawingIssueChangeWithdrawal,Snapshot,Release
from . import drawing_issues as issues
from .services import Conflict,Forbidden
from .access import can,role
from .document_bundles import actor

MAX_LINKS=20

def payload(value):
    if not isinstance(value,dict):raise ValueError('变更关联内容无效')
    if value.get('kind')=='LINK' and set(value)=={'kind','snapshot_id','snapshot_sha256'}:
        if not isinstance(value['snapshot_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',value['snapshot_sha256']):raise ValueError('变更快照摘要无效')
        return {'kind':'LINK','snapshot_id':str(UUID(str(value['snapshot_id']))),'snapshot_sha256':value['snapshot_sha256']}
    if value.get('kind')=='WITHDRAW' and set(value)=={'kind','id'}:
        return {'kind':'WITHDRAW','id':str(UUID(str(value['id'])))}
    raise ValueError('请选择固定变更快照或需要撤销的关联')

def allowed(user,issue,state,doc):
    return state['state']!='CLOSED' and role(user)!='auditor' and issues.handler(user,doc)

def document_snapshots(snapshot,doc_id):
    entries=snapshot.manifest.get('documents',[])
    identities={row['snapshot_id']:row['sha256'] for row in entries}
    result=list(Snapshot.objects.filter(pk__in=identities,iteration__revision__document_id=doc_id).select_related('iteration__revision'))
    if not result or any(identities[str(row.pk)]!=row.sha256 for row in result):
        raise Conflict('该变更快照未包含本图的直接变更，请选择包含本图的已送审工程变更')
    return result

def read(user,snapshot,doc_id):
    if role(user)=='production':raise Forbidden()
    from edm.engineering.workflow import read_snapshot
    read_snapshot(user,snapshot)
    return document_snapshots(snapshot,doc_id)

def validate(user,issue,state,doc,data):
    fresh=actor(user)
    issues.access(fresh,issue,state)
    if not allowed(fresh,issue,state,doc):raise Forbidden()
    if data['kind']=='LINK':
        from edm.engineering.models import EngineeringSnapshot
        snap=EngineeringSnapshot.objects.select_related('change').get(pk=data['snapshot_id'])
        if snap.sha256!=data['snapshot_sha256']:raise Conflict('变更快照已不匹配，请重新核对')
        read(fresh,snap,doc.pk)
        if issue.change_links.count()>=MAX_LINKS:raise Conflict('每个问题最多追加 20 次变更关联，含已撤销记录')
        if issue.change_links.filter(snapshot=snap,withdrawal__isnull=True).exists():raise Conflict('已关联该固定变更快照，请刷新记录')
        return snap
    link=DrawingIssueChangeLink.objects.select_related('event','snapshot__change').get(pk=data['id'],issue=issue)
    read(fresh,link.snapshot,doc.pk)
    if hasattr(link,'withdrawal'):raise Conflict('该关联已撤销，请刷新记录')
    if link.event.actor_id!=fresh.pk and not can(fresh,'publish',doc):raise Forbidden()
    return link

def persist(event,data,target):
    if data['kind']=='LINK':DrawingIssueChangeLink.objects.create(issue=event.issue,event=event,snapshot=target,snapshot_sha256=data['snapshot_sha256'])
    else:DrawingIssueChangeWithdrawal.objects.create(link=target,event=event)

def finalize(user,issue,state,doc,data,target):
    fresh=actor(user);issues.access(fresh,issue,state)
    if not allowed(fresh,issue,state,doc):raise Forbidden()
    read(fresh,target if data['kind']=='LINK' else target.snapshot,doc.pk)

def write(user,issue_id,data):
    return issues.act(actor(user),issue_id,{**data,'action':'COMMENT'},_change=payload(data.get('change')))

def event_payload(event):
    if hasattr(event,'change_link'):
        link=event.change_link
        return {'kind':'LINK','snapshot_id':str(link.snapshot_id),'snapshot_sha256':link.snapshot_sha256}
    if hasattr(event,'change_withdrawal'):return {'kind':'WITHDRAW','id':str(event.change_withdrawal.link_id)}
    return None

def published_release(snapshot,doc_id):
    from edm.engineering.models import EngineeringRelease
    if not EngineeringRelease.objects.filter(snapshot=snapshot).exists():return None
    fixed=document_snapshots(snapshot,doc_id)
    return Release.objects.filter(snapshot_id__in=[entry.pk for entry in fixed],revision__document_id=doc_id).select_related('revision__document','snapshot').first()

def describe(user,link,state,doc):
    read(user,link.snapshot,doc.pk)
    release=published_release(link.snapshot,doc.pk)
    withdrawn=hasattr(link,'withdrawal')
    current=bool(release and release.revision.document.current_release_id==release.pk and release.revision.status=='RELEASED')
    return {'id':str(link.pk),'change_id':str(link.snapshot.change_id),'snapshot_id':str(link.snapshot_id),
        'snapshot_sha256':link.snapshot_sha256,'title':link.snapshot.manifest['title'],'status':link.snapshot.change.status,
        'sequence':link.event.sequence,'actor':issues.person(link.event.actor),'created_at':link.event.created_at,
        'withdrawn':withdrawn,'withdrawal_sequence':link.withdrawal.event.sequence if withdrawn else None,
        'can_withdraw':not withdrawn and allowed(user,link.issue,state,doc) and (user.pk==link.event.actor_id or can(user,'publish',doc)),
        'release':{'release_id':str(release.pk),'snapshot_sha256':release.snapshot.sha256,'revision':release.revision.label,'current':current} if release else None,
        'can_use_resolution':not withdrawn and current and issues.capabilities(user,link.issue,state,doc)['resolve']}

def listing(user,issue,state,doc):
    result=[]
    for link in issue.change_links.select_related('issue','event__actor','snapshot__change','withdrawal__event').order_by('event__sequence'):
        try:result.append(describe(user,link,state,doc))
        except Forbidden:continue
    return result

def options(user,issue_id,query=''):
    from edm.engineering.models import EngineeringSnapshot
    from .configuration import text
    user=actor(user);issue=DrawingIssue.objects.select_related('release__revision__document').get(pk=issue_id)
    doc,state=issues.access(user,issue)
    if not allowed(user,issue,state,doc):raise Forbidden()
    query=text(query,'变更关键词',160,True)
    qs=EngineeringSnapshot.objects.filter(change__document_approvals__approval__snapshot__iteration__revision__document_id=doc.pk)
    if query:qs=qs.filter(manifest__title__icontains=query)
    linked=issue.change_links.filter(withdrawal__isnull=True).values_list('snapshot_id',flat=True)
    qs=qs.exclude(pk__in=linked).select_related('change').distinct().order_by('-created_at','pk')
    result=[];more=False
    # No total counts from unauthorized changes. Bound scanning and require a narrower term if needed.
    for index,snap in enumerate(qs[:201]):
        if index==200:break
        try:read(user,snap,doc.pk)
        except Forbidden:continue
        if len(result)==25:more=True;break
        result.append({'snapshot_id':str(snap.pk),'snapshot_sha256':snap.sha256,'change_id':str(snap.change_id),
            'title':snap.manifest['title'],'status':snap.change.status,'submitted_at':snap.created_at})
    return {'issue_id':str(issue.pk),'sequence':state['sequence'],'items':result,'more':more,'limit':25}

@transaction.atomic
def resolution_option(user,issue_id,link_id):
    user=actor(user);issue=DrawingIssue.objects.select_related('release__revision__document').get(pk=issue_id)
    doc,state=issues.access(user,issue)
    if not issues.capabilities(user,issue,state,doc)['resolve']:raise Forbidden()
    link=issue.change_links.select_related('snapshot__change').get(pk=link_id)
    if hasattr(link,'withdrawal'):raise Conflict('关联已撤销，请重新核对')
    read(user,link.snapshot,doc.pk);release=published_release(link.snapshot,doc.pk)
    if not release or release.revision.document.current_release_id!=release.pk or release.revision.status!='RELEASED':
        raise Conflict('该变更尚未发布本图的当前正式版，不能作为本次处理依据')
    from .issue_resolution import validate as validate_resolution
    validate_resolution(user,issue,{'release_id':str(release.pk),'snapshot_sha256':release.snapshot.sha256})
    return {'issue_id':str(issue.pk),'sequence':state['sequence'],'link_id':str(link.pk),
        'release':{'release_id':str(release.pk),'snapshot_sha256':release.snapshot.sha256,'revision':release.revision.label,
            'document_code':doc.code,'released_at':release.created_at}}

def reverse(user,snapshot):
    result=[];more=False
    for link in snapshot.issue_links.select_related('issue__release__revision__document','issue__creator','event').order_by('-event__created_at'):
        try:
            doc,state=issues.access(user,link.issue)
            value=describe(user,link,state,doc)
        except Forbidden:continue
        if len(result)==100:more=True;break
        result.append({'issue_id':str(link.issue_id),'title':link.issue.title,'document_code':doc.code,'state':state['state'],
            'sequence':state['sequence'],'link_sequence':link.event.sequence,'withdrawn':value['withdrawn']})
    return {'items':result,'more':more,'limit':100}
