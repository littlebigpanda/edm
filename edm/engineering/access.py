"""Role ∩ scope/object grants; explicit denial always wins, including parent identity."""
from contextlib import contextmanager
from contextvars import ContextVar
from django.db.models import Q
from django.utils import timezone
from edm.core.access import actions_for,ROLES,role,scope_lineage
from edm.core.models import Grant,Scope
from edm.core.services import Forbidden
from .models import Item,BOM,EngineeringGrant

_permission_context=ContextVar('engineering_read_permissions',default=None)

@contextmanager
def read_permissions():
    """Reuse grants only within an explicit read operation; never across requests."""
    if _permission_context.get() is not None:
        yield
        return
    token=_permission_context.set({'queries':{},'results':{},'checks':{}})
    try:yield
    finally:_permission_context.reset(token)

def checked_read(key,validate):
    """Reuse successful validation of immutable content within the read scope."""
    context=_permission_context.get()
    if context is None:return validate()
    if key not in context['checks']:
        value=validate()
        if len(context['checks'])>=5000:context['checks'].clear()
        context['checks'][key]=value
    return context['checks'][key]

def scope_rules(user,action):
    if action not in actions_for(user):return [],[]
    grants=list(Grant.objects.filter(group__user=user,active=True,scope__isnull=False).filter(Q(expires=None)|Q(expires__gt=timezone.now())))
    grants=[g for g in grants if action in g.actions or '*' in g.actions]
    scopes={scope.pk:scope for scope in Scope.objects.all()};allow=[];deny=[]
    for scope in scopes.values():
        ancestors,allow_from=scope_lineage(scope,scopes)
        if not ancestors:deny.append(scope.pk);continue
        matched=[grant for grant in grants if grant.scope_id in ancestors]
        if any(grant.deny for grant in matched):deny.append(scope.pk)
        if any(not grant.deny and grant.scope_id in allow_from for grant in matched):allow.append(scope.pk)
    return allow,deny

def visible(user,model=Item,action='view'):
    if action not in actions_for(user):return model.objects.none()
    allowed,denied=scope_rules(user,action)
    grants=list(EngineeringGrant.objects.filter(group__user=user,active=True).filter(Q(expires=None)|Q(expires__gt=timezone.now())))
    grants=[grant for grant in grants if action in grant.actions or '*' in grant.actions]
    field='item_id' if model is Item else 'bom_id';scope='scope_id' if model is Item else 'item__scope_id'
    allow_ids=[getattr(grant,field) for grant in grants if not grant.deny and getattr(grant,field)]
    deny_ids=[getattr(grant,field) for grant in grants if grant.deny and getattr(grant,field)]
    qs=model.objects.filter(Q(**{scope+'__in':allowed})|Q(pk__in=allow_ids)).exclude(Q(**{scope+'__in':denied})|Q(pk__in=deny_ids))
    if model is BOM:qs=qs.filter(item_id__in=visible(user,Item,'view').values('pk'))
    if role(user)=='production':qs=qs.filter(current_revision__status='RELEASED')
    return qs

def can(user,action,obj):
    model=BOM if isinstance(obj,BOM) else Item;context=_permission_context.get()
    if context is None:return visible(user,model,action).filter(pk=obj.pk).exists()
    key=(user.pk,user.is_active,model,action);identity=(*key,obj.pk)
    if identity not in context['results']:
        if key not in context['queries']:context['queries'][key]=visible(user,model,action)
        if len(context['results'])>=5000:context['results'].clear()
        context['results'][identity]=context['queries'][key].filter(pk=obj.pk).exists()
    return context['results'][identity]
def require(user,action,obj):
    if not can(user,action,obj):raise Forbidden('工程资料不存在或无访问权限')

def visible_iteration(user,iteration,bound=False):
    rev=iteration.revision;obj=rev.bom if hasattr(rev,'bom_id') else rev.item
    if not can(user,'view',obj):return False
    current=obj.current_revision_id==rev.pk and rev.status=='RELEASED' and rev.head_id==iteration.pk
    if role(user)=='production':return current or (bound and rev.status in {'RELEASED','SUPERSEDED'} and rev.head_id==iteration.pk)
    if can(user,'history',obj):return True
    if current:return True
    latest=obj.revisions.order_by('-number').first()
    return bool(latest and latest.head_id==iteration.pk and latest.status!='VOID')
