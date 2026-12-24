"""Transactional issue updates for fixed recipients, filtered by current access."""
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from .models import DrawingIssueNotice,DrawingIssueWatch,Profile
from . import drawing_issues as issues
from .services import Forbidden,audit
from .query_tools import number


def publish(issue,event=None):
    """Called inside the issue mutation transaction; no historical backfill or delivery."""
    actor_id=event.actor_id if event else issue.creator_id
    assignee_id=event.assignee_id if event else issue.assignee_id
    state={'sequence':event.sequence if event else 0,'state':event.state if event else 'OPEN',
           'assignee_id':assignee_id,'due_date':event.due_date if event else issue.due_date}
    watchers={row.user_id:row for row in DrawingIssueWatch.objects.filter(issue=issue,stopped_at=None,after_sequence__lt=state['sequence'])} if event else {}
    primary={issue.creator_id,assignee_id}
    for recipient in User.objects.filter(pk__in=(primary|set(watchers))-{actor_id},is_active=True).select_related('profile'):
        try:issues.access(recipient,issue,state)
        except Forbidden:continue
        DrawingIssueNotice.objects.get_or_create(issue=issue,event=event,sequence=state['sequence'],recipient=recipient,
            defaults={'watch':None if recipient.pk in primary else watchers[recipient.pk]})


def visible(user):
    from .document_bundles import actor
    user=actor(user)
    allowed=issues.filtered(user,{'box':'all','state':''})
    return DrawingIssueNotice.objects.filter(recipient=user,issue_id__in=allowed.values('pk'))


def unread(user):return {'unread':visible(user).filter(read_at=None).count()}


def feed(user,query):
    box=query.get('box','unread')
    if box not in {'unread','all'}:raise ValueError('问题动态筛选无效')
    page=number(query.get('page','1'),'页码',maximum=10000)
    qs=visible(user)
    upper=number(query['upper'],'动态上界',minimum=0,maximum=9223372036854775807) if 'upper' in query else qs.aggregate(value=Max('pk'))['value'] or 0
    qs=qs.filter(pk__lte=upper)
    if box=='unread':qs=qs.filter(read_at=None)
    total=qs.count();rows=[]
    for notice in qs.select_related('event__actor','event__assignee','issue__creator','issue__assignee','issue__release__revision__document').order_by('-pk')[(page-1)*25:page*25]:
        issue,event=notice.issue,notice.event
        # Notice source and recipient never change when the issue is reassigned.
        actor=event.actor if event else issue.creator
        assignee=event.assignee if event else issue.assignee
        rows.append({'id':notice.pk,'issue_id':str(issue.pk),'sequence':notice.sequence,
            'title':issue.title,'document_code':issue.release.revision.document.code,'revision':issue.release.revision.label,
            'action':event.action if event else 'CREATED','text':event.text if event else issue.description,
            'state':event.state if event else 'OPEN','assignee':issues.person(assignee),'actor':issues.person(actor),
            'due_date':event.due_date if event else issue.due_date,'created_at':notice.created_at,'read_at':notice.read_at})
    return {'items':rows,'total':total,'page':page,'page_size':25,'upper':upper,'box':box}


@transaction.atomic
def mark_read(user,ids):
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(value)!=int or value<1 or value>9223372036854775807 for value in ids) or len(set(ids))!=len(ids):
        raise ValueError('请选择 1—100 条不同的问题动态')
    fresh=User.objects.select_for_update().get(pk=user.pk)
    if not fresh.is_active or fresh.password!=user.password or Profile.objects.filter(user=fresh,must_change_password=True).exists():raise Forbidden()
    allowed=set(visible(fresh).filter(pk__in=ids).values_list('pk',flat=True))
    if allowed!=set(ids):raise Forbidden()
    updated=DrawingIssueNotice.objects.filter(pk__in=ids,recipient=fresh,read_at=None).update(read_at=timezone.now())
    if updated:audit(fresh,'drawing.issue.notices.read',notice_ids=sorted(ids),updated=updated)
    return {'updated':updated}
