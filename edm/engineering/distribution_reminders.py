"""Explicit receipt/return reminders with fixed recipients; reading never signs a receipt."""
import hashlib,uuid
from datetime import timedelta
from django.db import transaction
from django.contrib.auth.models import User
from django.utils import timezone
from edm.core.document_bundles import actor
from edm.core.services import Forbidden,Conflict,canonical,audit
from edm.core.query_tools import number
from .models import Distribution,DistributionReminder,DistributionReminderDelivery
from .distribution import issuer,metadata_access,files_for
from .distribution_deadlines import current
from .catalog import text
from .access import read_permissions
from . import distribution_state as lifecycle


@transaction.atomic
def send(user,distribution_id,data):
    if not isinstance(data,dict) or set(data)-{'comment','stage','expected_version','key'}:raise ValueError('催办请求无效')
    stage=data.get('stage');version=data.get('expected_version')
    if stage not in {'RECEIVED','RETURNED'} or type(version) is not int or version<0:raise ValueError('请刷新后核对催办阶段与期限')
    key=uuid.UUID(str(data.get('key')));comment=text(data.get('comment'),'站内催办说明',500)
    distribution_id=uuid.UUID(str(distribution_id))
    digest=hashlib.sha256(canonical({'distribution_id':str(distribution_id),'comment':comment,'stage':stage,'expected_version':version})).hexdigest()
    value=lifecycle.locked(distribution_id)
    user=actor(user);issuer(user,value);metadata_access(user,value)
    old=DistributionReminder.objects.filter(actor=user,key=key).first()
    if old:
        if old.distribution_id!=value.pk or old.request_sha256!=digest:raise Conflict('该请求标识已用于另一项催办')
        return old.audit
    now=timezone.now();actual='RETURNED' if value.status=='RECALLED' else 'RECEIVED'
    if actual!=stage or (stage=='RECEIVED' and value.expires and value.expires<=now):raise Conflict('分发阶段或有效期已变化，请刷新后重试')
    current_version,dates=current(value.deadline_events.all())
    if version!=current_version:raise Conflict('办理期限已调整，请刷新后核对催办')
    if stage=='RECEIVED':files_for(user,value)
    pending=list(value.recipients.exclude(user_id__in=value.receipts.filter(stage=stage).values('actor_id')).select_related('user').order_by('user_id'))
    if not pending:raise Conflict('此阶段已全部完成，无需催办')
    for row in pending:
        if not row.user.is_active:raise Conflict('存在已禁用的待办理接收人，请先处理接收范围')
        metadata_access(row.user,value)
        if stage=='RECEIVED':files_for(row.user,value)
    # Distribution lock serializes different senders and duplicate clicks with receipts/recall.
    if DistributionReminder.objects.filter(distribution=value,stage=stage,created_at__gt=now-timedelta(minutes=10)).exists():
        raise Conflict('此分发的同一办理阶段 10 分钟内已催办，请稍后再试')
    event=audit(user,'distribution.remind',value.pk,stage=stage,comment=comment,recipients=[r.user_id for r in pending],
                deadline_version=version,due_on=dates[stage].isoformat() if dates[stage] else None)
    batch=DistributionReminder.objects.create(distribution=value,actor=user,key=key,stage=stage,deadline_version=version,
        due_on=dates[stage],comment=comment,request_sha256=digest,audit=event)
    DistributionReminderDelivery.objects.bulk_create([DistributionReminderDelivery(reminder=batch,recipient=r.user) for r in pending])
    return event


def visible(user):
    user=actor(user);allowed=[]
    values=Distribution.objects.filter(reminder_batches__deliveries__recipient=user).distinct().select_related(
        'document_release__revision__document','engineering_release__snapshot__change')
    with read_permissions():
        for value in values:
            try:metadata_access(user,value)
            except Forbidden:continue
            allowed.append(value.pk)
    return DistributionReminderDelivery.objects.filter(recipient=user,reminder__distribution_id__in=allowed)


def unread(user):return {'unread':visible(user).filter(read_at=None).count()}


def feed(user,query):
    if set(query)-{'box','page','upper'} or (hasattr(query,'getlist') and any(len(query.getlist(k))!=1 for k in query)):raise ValueError('催办筛选条件无效')
    box=query.get('box','unread')
    if box not in {'unread','all'}:raise ValueError('催办筛选条件无效')
    page=number(query.get('page',1),'页码',maximum=10000);qs=visible(user)
    upper=number(query['upper'],'消息上界',minimum=0,maximum=9223372036854775807) if 'upper' in query else qs.order_by('-pk').values_list('pk',flat=True).first() or 0
    qs=qs.filter(pk__lte=upper)
    if box=='unread':qs=qs.filter(read_at=None)
    rows=[];now=timezone.now()
    for delivery in qs.select_related('reminder__actor','reminder__distribution').order_by('-pk')[(page-1)*25:page*25]:
        batch=delivery.reminder;value=batch.distribution
        completed=value.receipts.filter(actor=user,stage=batch.stage).exists()
        state='completed' if completed else 'stage_changed' if (value.status=='RECALLED')!=(batch.stage=='RETURNED') else 'expired' if batch.stage=='RECEIVED' and value.expires and value.expires<=now else 'pending'
        if state=='pending' and batch.stage=='RECEIVED':
            try:files_for(user,value,verify_bytes=False)
            except (Forbidden,Conflict,ValueError):state='unavailable'
        rows.append({'id':delivery.pk,'distribution_id':str(value.pk),'title':value.title,'sender':batch.actor.username,
            'stage':batch.stage,'comment':batch.comment,'due_on':batch.due_on,'deadline_version':batch.deadline_version,
            'created_at':batch.created_at,'read_at':delivery.read_at,'current_state':state})
    return {'items':rows,'total':qs.count(),'page':page,'page_size':25,'upper':upper,'box':box}


@transaction.atomic
def mark_read(user,ids):
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(i) is not int or not 0<i<=9223372036854775807 for i in ids) or len(set(ids))!=len(ids):raise ValueError('请选择 1—100 条不同催办消息')
    fresh=User.objects.select_for_update().get(pk=user.pk)
    if fresh.password!=user.password:raise Forbidden()
    user=actor(fresh)
    if set(visible(user).filter(pk__in=ids).values_list('pk',flat=True))!=set(ids):raise Forbidden()
    updated=DistributionReminderDelivery.objects.filter(pk__in=ids,recipient=user,read_at=None).update(read_at=timezone.now())
    if updated:audit(user,'distribution.reminders.read',notice_ids=sorted(ids),updated=updated)
    return {'updated':updated}


def read_status(event,is_issuer,user):
    try:batch=event.distribution_reminder
    except DistributionReminder.DoesNotExist:return None
    deliveries=getattr(batch,'delivery_history',None)
    if deliveries is None:
        deliveries=batch.deliveries.select_related('recipient').order_by('recipient_id')
    return [{'user_id':d.recipient_id,'username':d.recipient.username,'read_at':d.read_at}
            for d in deliveries if is_issuer or d.recipient_id==user.pk]


def inspect():
    errors=[];batches=DistributionReminder.objects.select_related('audit')
    for batch in batches:
        expected={'distribution_id':str(batch.distribution_id),'comment':batch.comment,'stage':batch.stage,'expected_version':batch.deadline_version}
        if hashlib.sha256(canonical(expected)).hexdigest()!=batch.request_sha256:errors.append({'reminder':batch.pk,'error':'request hash mismatch'})
        detail=batch.audit.detail
        recipients=sorted(batch.deliveries.values_list('recipient_id',flat=True))
        if (batch.audit.action!='distribution.remind' or batch.audit.object_id!=str(batch.distribution_id) or batch.audit.actor_id!=batch.actor_id
            or detail.get('stage')!=batch.stage or detail.get('comment')!=batch.comment or sorted(detail.get('recipients',[]))!=recipients
            or detail.get('deadline_version')!=batch.deadline_version or detail.get('due_on')!=(batch.due_on.isoformat() if batch.due_on else None)):
            errors.append({'reminder':batch.pk,'error':'audit source mismatch'})
    return {'batches':batches.count(),'deliveries':DistributionReminderDelivery.objects.count(),'errors':errors}
