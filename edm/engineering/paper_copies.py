"""Physical transmittal evidence for a fixed formal drawing distribution."""
import hashlib
import re
import uuid

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection,transaction
from django.utils import timezone
from edm.core.document_bundles import actor
from edm.core.models import Document
from edm.core.services import Conflict,Forbidden,audit,canonical
from edm.core.storage import store,verify,path_for
from .catalog import text
from .distribution import issuer,metadata_access,files_for,watermarked_pdf
from .models import Distribution,DistributionRecipient,PaperCopy,PaperCopyEvent


def enabled():
    if not settings.PAPER_COPIES_ENABLED:
        raise Conflict('纸质副本制度已关闭，历史台账可按权限查看；启用后才能办理')


def readable(user,value,member=None):
    if not value.document_release_id:raise Forbidden()
    metadata_access(user,value)
    try:issuer(user,value);return True
    except Forbidden:
        if member is not None:
            if member.user_id!=user.pk:raise Forbidden()
        elif not value.recipients.filter(user_id=user.pk).exists():raise Forbidden()
        return False


def current(distribution):
    release=distribution.document_release
    if not release or release.revision.status!='RELEASED' or release.revision.document.current_release_id!=release.pk:
        raise Conflict('分发依据已换版或作废，只能追踪和回收旧纸本')
    if distribution.status!='ACTIVE' or (distribution.expires and distribution.expires<=timezone.now()):
        raise Conflict('分发已到期或回收，只能追踪和回收旧纸本')


def locked_distribution(id):
    doc_id=Distribution.objects.filter(pk=id).values_list('document_release__revision__document_id',flat=True).first()
    if not doc_id:raise Forbidden()
    Document.objects.select_for_update().get(pk=doc_id)
    return Distribution.objects.select_for_update(of=('self',)).select_related(
        'document_release__revision__document','document_release__snapshot__iteration__revision__document').get(pk=id)


def target_files(user,distribution,member,*,verify_bytes=False):
    current(distribution)
    files=files_for(user,distribution,verify_bytes=verify_bytes)
    person=User.objects.select_related('profile').get(pk=member.user_id)
    if not person.is_active or person.profile.must_change_password:raise Forbidden()
    if person.pk!=user.pk:files_for(person,distribution,verify_bytes=False)
    return person,files


def lock_key(key):
    lock=int.from_bytes(hashlib.sha256(canonical(key)).digest()[:8],'big',signed=True)
    with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock(%s)',[lock])


def digest(values):return hashlib.sha256(canonical(values)).hexdigest()


@transaction.atomic
def register(user,distribution_id,data,*,origin=None):
    enabled();user=actor(user)
    if not isinstance(data,dict) or set(data)!={'key','serial','recipient_id','reason'}:raise ValueError('纸本登记字段无效')
    serial=text(data['serial'],'副本编号',64).upper()
    if not re.fullmatch('[A-Z0-9][A-Z0-9._-]{0,63}',serial):raise ValueError('副本编号限英文字母、数字、点、短横线或下划线')
    reason=text(data['reason'],'登记依据',500);key=uuid.UUID(str(data['key']))
    if type(data['recipient_id']) is not int:raise ValueError('请选择已列入分发的接收人')
    lock_key(['paper-registration',user.pk,str(key)]);lock_key(['paper-serial',serial])
    d=locked_distribution(distribution_id);user=actor(user);issuer(user,d);metadata_access(user,d)
    member=DistributionRecipient.objects.select_related('user').get(distribution=d,user_id=data['recipient_id'])
    stamp=digest([str(d.pk),serial,member.user_id,reason])
    old=PaperCopy.objects.filter(actor=user,key=key).first()
    if old:
        if old.request_sha256!=stamp:raise Conflict('登记回执已绑定其他输入')
        return old
    if PaperCopy.objects.filter(serial=serial).exists():raise Conflict('编号已使用，请核对或另选编号')
    recipient,files=target_files(user,d,member,verify_bytes=True)
    copy_id=uuid.uuid4()
    pdf,manifest=watermarked_pdf(recipient,d,files,timezone.now(),paper_serial=serial,copy_id=copy_id,origin=origin)
    manifest.update(paper_serial=serial,release_id=str(d.document_release_id),snapshot_sha256=d.document_release.snapshot.sha256)
    output=store(pdf)
    user=actor(user);issuer(user,d);target_files(user,d,member)
    copy=PaperCopy.objects.create(id=copy_id,serial=serial,member=member,actor=user,key=key,reason=reason,
        request_sha256=stamp,manifest=manifest,output=output)
    audit(user,'paper.register',d.pk,copy=str(copy.pk),serial=serial,recipient=recipient.pk,release=manifest['release_id'],
          snapshot=manifest['snapshot_sha256'],pdf_sha256=output.sha256,reason=reason)
    return copy


@transaction.atomic
def transition(user,copy_id,data):
    enabled()
    if not isinstance(data,dict) or set(data)!={'stage','expected','reason','key'}:raise ValueError('交接记录字段无效')
    stage=data['stage'];expected=data['expected'];key=uuid.UUID(str(data['key']));reason=text(data['reason'],'实物办理依据',500)
    if stage not in {'ISSUED','SIGNED','RETURNED','CANCELLED'} or expected not in {'REGISTERED','ISSUED','SIGNED'}:raise ValueError('纸本状态无效')
    d=locked_distribution(PaperCopy.objects.values_list('member__distribution_id',flat=True).get(pk=copy_id))
    copy=PaperCopy.objects.select_for_update(of=('self',)).select_related('member').get(pk=copy_id)
    def authorized():
        person=actor(user);manager=readable(person,d,copy.member)
        if stage=='SIGNED':
            if person.pk!=copy.member.user_id:raise Forbidden()
        elif not manager:raise Forbidden()
        return person
    person=authorized();stamp=digest([str(copy.pk),stage,expected,reason])
    old=PaperCopyEvent.objects.filter(actor=person,key=key).first()
    if old:
        if old.request_sha256!=stamp:raise Conflict('提交标识已绑定另一条交接记录')
        return old
    latest=copy.events.order_by('-pk').values_list('stage',flat=True).first() or 'REGISTERED'
    allowed={'ISSUED':{'REGISTERED'},'SIGNED':{'ISSUED'},'RETURNED':{'ISSUED','SIGNED'},'CANCELLED':{'REGISTERED'}}
    if latest!=expected or latest not in allowed[stage]:raise Conflict('纸本已被办理或状态变化，请刷新后核对')
    if stage in {'ISSUED','SIGNED'}:target_files(person,d,copy.member)
    event=PaperCopyEvent.objects.create(copy=copy,actor=person,key=key,stage=stage,reason=reason,request_sha256=stamp)
    authorized();audit(person,'paper.'+stage.lower(),d.pk,copy=str(copy.pk),serial=copy.serial,before=latest,event=event.pk,reason=reason)
    return event


def serialize(copy,manager,user):
    events=sorted(copy.events.all(),key=lambda e:e.pk)
    try:current(copy.member.distribution);active=True
    except Conflict:active=False
    return {'id':str(copy.pk),'serial':copy.serial,'distribution_id':str(copy.member.distribution_id),
            'release_id':copy.manifest['release_id'],'title':copy.member.distribution.title,
            'manager':manager,'active_release':active,'mine':copy.member.user_id==user.pk,'recipient':copy.member.user.username,
            'status':events[-1].stage if events else 'REGISTERED','registered_at':copy.created_at,
            'registered_by':copy.actor.username,'reason':copy.reason,'pdf_sha256':copy.output.sha256,
            'events':[{'stage':e.stage,'at':e.created_at,'actor':e.actor.username,'reason':e.reason} for e in events]}


def ledger(user,params,distribution_id=None):
    if set(params)-{'after','serial','outstanding'}:raise ValueError('纸本台账筛选无效')
    after=text(params.get('after',''),'页起点',64,False);serial=text(params.get('serial',''),'副本编号',64,False)
    outstanding=params.get('outstanding','0')
    if outstanding not in {'0','1'}:raise ValueError('未回收筛选无效')
    def query(person):
        qs=PaperCopy.objects.select_related('actor','member__user','member__distribution__document_release__revision__document',
            'member__distribution__document_release__snapshot__iteration__revision__document','output').prefetch_related('events__actor').order_by('serial')
        if distribution_id:
            d=Distribution.objects.get(pk=distribution_id);readable(person,d);qs=qs.filter(member__distribution_id=d.pk)
        if serial:qs=qs.filter(serial__icontains=serial)
        if after:qs=qs.filter(serial__gt=after)
        if outstanding=='1':qs=qs.filter(events__stage='ISSUED').exclude(events__stage='RETURNED')
        from edm.core.access import actions_for
        if 'publish' not in actions_for(person):qs=qs.filter(member__user=person)
        access={};rows=[]
        for copy in qs.iterator(chunk_size=50):
            d=copy.member.distribution
            if d.pk not in access:
                try:access[d.pk]=readable(person,d)
                except Forbidden:access[d.pk]=None
            manager=access[d.pk]
            if manager is None or not manager and copy.member.user_id!=person.pk:continue
            rows.append(serialize(copy,manager,person))
            if len(rows)>25:break
        return rows
    first=query(actor(user));rows=query(actor(user))
    if first!=rows:raise Conflict('台账或权限已变化，请重新查询')
    can_register=False
    if distribution_id and settings.PAPER_COPIES_ENABLED:
        person=actor(user);d=Distribution.objects.get(pk=distribution_id)
        try:current(d);issuer(person,d);metadata_access(person,d);files_for(person,d,verify_bytes=False);can_register=True
        except (Forbidden,Conflict,ValueError):pass
    return {'enabled':settings.PAPER_COPIES_ENABLED,'can_register':can_register,'items':rows[:25],'next':rows[24]['serial'] if len(rows)>25 else None}


@transaction.atomic
def print_file(user,copy_id):
    enabled()
    d=locked_distribution(PaperCopy.objects.values_list('member__distribution_id',flat=True).get(pk=copy_id))
    copy=PaperCopy.objects.select_for_update(of=('self',)).select_related('member','output').get(pk=copy_id)
    person=actor(user);issuer(person,d);target_files(person,d,copy.member)
    if copy.events.exists():raise Conflict('仅可获取尚未发放且未取消编号的打印件')
    from .copy_verification import bound
    if not bound(copy,d,copy.member.user_id,paper=True):raise Conflict('纸本与原发布依据不一致，请联系文控')
    verify(copy.output);person=actor(user);issuer(person,d);target_files(person,d,copy.member)
    audit(person,'paper.print_file',d.pk,copy=str(copy.pk),serial=copy.serial,sha256=copy.output.sha256)
    return copy,path_for(copy.output)


def inspect():
    """Run with the normal blob integrity scan; validate historical bindings without current delivery rules."""
    from .copy_verification import bound
    errors=[];count=0;events=0
    for copy in PaperCopy.objects.select_related('member__distribution__document_release__snapshot','output').prefetch_related('events'):
        count+=1;d=copy.member.distribution;manifest=copy.manifest
        if (not bound(copy,d,copy.member.user_id,paper=True) or manifest.get('release_id')!=str(d.document_release_id)
            or manifest.get('snapshot_sha256')!=d.document_release.snapshot.sha256 or manifest.get('recipient_id')!=copy.member.user_id
            or manifest.get('distribution_id')!=str(d.pk) or manifest.get('paper_serial')!=copy.serial
            or copy.request_sha256!=digest([str(d.pk),copy.serial,copy.member.user_id,copy.reason])):
            errors.append({'paper_copy':str(copy.pk),'error':'fixed source mismatch'})
        state='REGISTERED'
        for event in sorted(copy.events.all(),key=lambda e:e.pk):
            events+=1
            if (state not in {'ISSUED':{'REGISTERED'},'SIGNED':{'ISSUED'},'RETURNED':{'ISSUED','SIGNED'},'CANCELLED':{'REGISTERED'}}.get(event.stage,set())
                or event.stage=='SIGNED' and event.actor_id!=copy.member.user_id
                or event.request_sha256!=digest([str(copy.pk),event.stage,state,event.reason])):
                errors.append({'paper_event':event.pk,'error':'invalid event chain'})
            state=event.stage
    return {'copies':count,'events':events,'errors':errors}
