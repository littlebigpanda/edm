"""Opt-in ordinary business posts. All sessions/workers see the same active post."""
import hashlib
from contextlib import contextmanager
from django.conf import settings
from django.db import connection,transaction
from django.contrib.auth.models import User
from django.utils.crypto import constant_time_compare
from .models import Configuration,ConfigurationRevision

KIND='account_posts'
POSTS={'engineer':'研发设计','reviewer':'校对 / 审核','approver':'技术批准','controller':'文控发布'}
SESSION='edm_post_generation'
BASE_SESSION='edm_post_principal'
POST_LOCK_NAMESPACE=174838816


def enabled():return getattr(settings,'EDM_ROLE_PILOT_ENABLED',False)


def signature(user):
    p=user.profile
    return [p.role,p.company_id,p.department_id]


def state(user):
    primary=user.profile.role
    result={'primary':primary,'active':primary,'options':[primary],'version':0}
    entry=Configuration.objects.filter(kind=KIND,key=str(user.pk)).select_related('head').first()
    if not entry:return result
    result['version']=entry.version
    if not enabled() or not entry.active or not entry.head_id or primary not in POSTS or user.is_staff or user.is_superuser:return result
    c=entry.head.content
    if c.get('scope')!=signature(user):return result
    options=c.get('options',[])
    if not isinstance(options,list) or not options or primary not in options or not all(isinstance(v,str) and v in POSTS for v in options):return result
    result.update(options=options,active=c['active'] if c.get('active') in options else primary)
    return result


def effective_key(user):
    primary=user.profile.role
    if not enabled() or primary not in POSTS:return primary
    fixed=getattr(user,'_edm_pilot',None)
    if fixed is None and connection.in_atomic_block:
        # A transaction may be checking a different account (reviewer,
        # approver, publisher or worker principal). Bind that account's post
        # through commit as well. Do not wait while holding business row locks.
        with connection.cursor() as cur:
            cur.execute('SELECT pg_try_advisory_xact_lock_shared(%s,%s)',[174838816,user.pk])
            if not cur.fetchone()[0]:
                from .services import Conflict
                raise Conflict('相关人员正在切换岗位，请刷新后重试')
    return (fixed if fixed is not None else state(user))['active']


def generation(user):
    if not enabled():return 0
    fixed=getattr(user,'_edm_pilot',None)
    return (fixed if fixed is not None else state(user))['version']


@contextmanager
def account_lock(pk,exclusive=False):
    lock='pg_advisory_lock' if exclusive else 'pg_advisory_lock_shared'
    unlock='pg_advisory_unlock' if exclusive else 'pg_advisory_unlock_shared'
    with connection.cursor() as cur:cur.execute('SELECT '+lock+'(%s,%s)',[POST_LOCK_NAMESPACE,pk])
    try:yield
    finally:
        with connection.cursor() as cur:cur.execute('SELECT '+unlock+'(%s,%s)',[POST_LOCK_NAMESPACE,pk])


def admin_write_lock(pk):
    # Transaction-lifetime lock for account edits outside the switch endpoint.
    with connection.cursor() as cur:cur.execute('SELECT pg_advisory_xact_lock(%s,%s)',[POST_LOCK_NAMESPACE,pk])


def persist(actor,target,options,active,reason,action):
    from .services import canonical,audit
    entry,_=Configuration.objects.select_for_update().get_or_create(kind=KIND,key=str(target.pk))
    before=entry.head.content if entry.head_id else {}
    content={'scope':signature(target),'options':options,'active':active}
    revision=ConfigurationRevision.objects.create(kind=KIND,key=entry.key,number=entry.version+1,content=content,
        sha256=hashlib.sha256(canonical(content)).hexdigest(),actor=actor)
    entry.version+=1;entry.head=revision;entry.active=len(options)>1;entry.save()
    audit(actor,action,target.pk,reason=reason,revision=entry.version,
          previous=before.get('active',target.profile.role),active=active,options=options)
    return entry.version


def clear_on_transfer(actor,target,reason):
    if not enabled() and not Configuration.objects.filter(kind=KIND,key=str(target.pk),active=True).exists():return
    admin_write_lock(target.pk)
    persist(actor,target,[target.profile.role],target.profile.role,reason,'role.assignment.reset')


def require_enabled():
    from .services import Forbidden
    if not enabled():raise Forbidden()


@transaction.atomic
def assign(admin,target_id,payload):
    from .administration import change_guard,user_state
    from .services import Conflict
    from .configuration import text
    require_enabled();admin=change_guard(admin)
    if target_id==admin.pk:raise ValueError('不能给自己的账号配置试点岗位')
    admin_write_lock(target_id)
    user=User.objects.select_for_update(of=('self',)).select_related('profile').get(pk=target_id,is_active=True)
    primary=user.profile.role
    if primary not in POSTS or user.is_superuser or user.is_staff:raise ValueError('此类账号不能混用试点岗位')
    before=state(user);options=payload.get('additional')
    if type(payload.get('version')) is not int or payload['version']!=before['version'] or not constant_time_compare(str(payload.get('expected_state','')),user_state(user)):
        raise Conflict('账号、岗位或授权已变化，请重新核对')
    if not isinstance(options,list) or len(options)>3 or any(not isinstance(k,str) or k not in POSTS or k==primary for k in options) or len(set(options))!=len(options):
        raise ValueError('只能选择不同的普通业务岗位')
    reason=text(payload.get('reason',''),'授权依据',500)
    all_posts=[primary]+sorted(options)
    if sorted(all_posts)==sorted(before['options']):return before
    active=before['active'] if before['active'] in all_posts else primary
    persist(admin,user,all_posts,active,reason,'role.assignment.change')
    return state(user)


@transaction.atomic
def switch(actor,payload):
    from .services import Conflict,Forbidden
    from .configuration import text
    require_enabled()
    admin_write_lock(actor.pk)
    user=User.objects.select_for_update(of=('self',)).select_related('profile').get(pk=actor.pk,is_active=True)
    if user.password!=actor.password or user.profile.must_change_password or user.is_superuser or user.is_staff:raise Forbidden()
    current=state(user);requested=payload.get('post')
    if type(payload.get('version')) is not int or payload['version']!=current['version']:raise Conflict('岗位配置已变化，请刷新')
    if requested not in POSTS or requested not in current['options']:raise Forbidden()
    if requested==current['active']:raise ValueError('该岗位已经生效')
    reason=text(payload.get('reason',''),'切换原因',500)
    user._edm_pilot=current
    return persist(user,user,current['options'],requested,reason,'role.switch')


def stamp_login(sender,request,user,**kwargs):
    if request is not None and enabled():
        if hasattr(user,'profile'):
            request.session[BASE_SESSION]=signature(user)
            request.session[SESSION]=generation(user)
