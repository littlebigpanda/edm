"""Append-only, explicitly maintained receipt/return deadlines; no automatic receipts."""
import hashlib,re,uuid
from datetime import date
from django.db import transaction
from django.utils import timezone
from edm.core.document_bundles import actor
from edm.core.services import Conflict,canonical,audit
from .models import Distribution,DistributionDeadline
from .distribution import issuer,metadata_access
from . import distribution_state as lifecycle
from .catalog import text


def due_date(value):
    if value in (None,''):return None
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):raise ValueError('办理期限须为 YYYY-MM-DD 日期')
    result=date.fromisoformat(value)
    if result<timezone.localdate():raise ValueError('新的办理期限不能早于今天')
    return result


def current(events):
    dates={'RECEIVED':None,'RETURNED':None};number=0
    for event in sorted(events,key=lambda value:value.number):
        dates[event.stage]=event.due_on;number=event.number
    return number,dates


@transaction.atomic
def change(user,distribution_id,data):
    if not isinstance(data,dict) or set(data)-{'stage','due_on','reason','key','expected_version'}:raise ValueError('办理期限请求无效')
    stage=data.get('stage');version=data.get('expected_version')
    if stage not in {'RECEIVED','RETURNED'} or type(version) is not int or version<0:raise ValueError('期限阶段或版本无效')
    distribution_id=uuid.UUID(str(distribution_id))
    key=uuid.UUID(str(data.get('key')));reason=text(data.get('reason'),'调整期限依据',500)
    raw=data.get('due_on')
    if raw is not None and not isinstance(raw,str):raise ValueError('办理期限须为日期或空值')
    raw=raw or None
    digest=hashlib.sha256(canonical({'distribution_id':str(distribution_id),'stage':stage,'due_on':raw,'reason':reason,'expected_version':version})).hexdigest()
    value=lifecycle.locked(distribution_id)
    user=actor(user);issuer(user,value);metadata_access(user,value)
    old=DistributionDeadline.objects.filter(actor=user,key=key).first()
    if old:
        if old.distribution_id!=value.pk or old.request_sha256!=digest:raise Conflict('此提交标识已用于另一项期限调整')
        return old
    if stage=='RECEIVED':lifecycle.require_open(value)
    elif value.status!='RECALLED':
        raise Conflict('分发阶段已变化，请刷新后调整当前办理期限')
    pending=value.recipients.exclude(user_id__in=value.receipts.filter(stage=stage).values('actor_id')).exists()
    if not pending:raise Conflict('此阶段已全部完成，无需调整办理期限')
    number,dates=current(value.deadline_events.all())
    if version!=number:raise Conflict('办理期限已被其他人调整，请刷新后重新核对')
    due=due_date(raw)
    if dates[stage]==due:raise Conflict('办理期限未变化')
    result=DistributionDeadline.objects.create(distribution=value,number=number+1,stage=stage,due_on=due,
        actor=user,reason=reason,key=key,request_sha256=digest)
    audit(user,'distribution.deadline',value.pk,event=result.pk,number=result.number,stage=stage,
          before=dates[stage].isoformat() if dates[stage] else None,after=due.isoformat() if due else None,reason=reason)
    return result


def inspect():
    errors=[];last={};count=0
    for event in DistributionDeadline.objects.order_by('distribution_id','number'):
        count+=1;expected=last.get(event.distribution_id,0)+1
        if event.number!=expected:errors.append({'distribution':str(event.distribution_id),'error':'deadline sequence gap'})
        last[event.distribution_id]=event.number
        request={'distribution_id':str(event.distribution_id),'stage':event.stage,'due_on':event.due_on.isoformat() if event.due_on else None,
                 'reason':event.reason,'expected_version':event.number-1}
        if hashlib.sha256(canonical(request)).hexdigest()!=event.request_sha256:
            errors.append({'deadline':event.pk,'error':'deadline request hash mismatch'})
    return {'events':count,'errors':errors}
