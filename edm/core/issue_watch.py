"""Personal subscriptions never grant issue access or change its business sequence."""
from uuid import UUID
from django.db import transaction
from django.utils import timezone
from .models import DrawingIssue,DrawingIssueWatch
from . import drawing_issues as issues
from .document_bundles import actor
from .services import Conflict,Forbidden,audit

MAX_WATCHERS=100


def state(user,issue):
    latest=DrawingIssueWatch.objects.filter(issue=issue,user=user).order_by('-pk').first()
    row=latest if latest and latest.stopped_at is None else None
    return {'issue_id':str(issue.pk),'watching':bool(row),'watch_id':row.pk if row else None,
            'after_sequence':row.after_sequence if row else None,'last_watch_id':latest.pk if latest else None}


@transaction.atomic
def change(user,issue_id,data):
    user=actor(user)
    if type(data.get('enabled')) is not bool:raise ValueError('关注状态无效')
    issue=DrawingIssue.objects.select_for_update(of=('self',)).select_related('release__revision__document','creator').get(pk=issue_id)
    enabled=data['enabled']
    if enabled:
        key=UUID(str(data.get('key')))
        expected=data.get('last_watch_id')
        if expected is not None and (type(expected)!=int or expected<1):raise ValueError('关注记录版本无效')
        doc,current=issues.access(user,issue)
        old=DrawingIssueWatch.objects.filter(user=user,key=key).first()
        if old:
            if old.issue_id!=issue.pk:raise Conflict('同一关注标识不能用于其他问题')
            return state(user,issue)
        active=DrawingIssueWatch.objects.filter(issue=issue,user=user,stopped_at=None).first()
        if active:
            if expected==active.pk:raise Conflict('关注已开启，请刷新后核对当前状态')
            return state(user,issue)
        latest=DrawingIssueWatch.objects.filter(issue=issue,user=user).order_by('-pk').values_list('pk',flat=True).first()
        if expected!=latest:raise Conflict('关注状态已变化，请刷新后重新操作')
        if issue.watches.filter(stopped_at=None).count()>=MAX_WATCHERS:raise Conflict('单条问题最多 100 个主动关注账号')
        row=DrawingIssueWatch.objects.create(issue=issue,user=user,key=key,after_sequence=current['sequence'])
        # Re-read the account and scope before committing a new subscription.
        issues.access(actor(user),issue,current)
        audit(user,'drawing.issue.watch',doc.pk,issue=str(issue.pk),watch=row.pk,after_sequence=row.after_sequence)
    else:
        watch_id=data.get('watch_id')
        if type(watch_id)!=int or watch_id<1:raise ValueError('请选择当前关注记录')
        row=DrawingIssueWatch.objects.filter(pk=watch_id,issue=issue,user=user).first()
        if not row:raise Forbidden()
        current=DrawingIssueWatch.objects.filter(issue=issue,user=user,stopped_at=None).first()
        if current and current.pk!=row.pk:raise Conflict('关注状态已更新，请刷新后重新操作')
        # A user may stop their own subscription after losing content access.
        if row.stopped_at is None:
            row.stopped_at=timezone.now();row.save(update_fields=['stopped_at'])
            audit(user,'drawing.issue.unwatch',issue.release.revision.document_id,issue=str(issue.pk),watch=row.pk)
    return state(user,issue)
