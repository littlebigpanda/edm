from django.utils import timezone
from django.db.models import Q
from .models import Grant, Profile, Document, Scope, Configuration

READ = {'view','preview','download','history'}
ROLES = {
    'engineer': READ | {'create','edit','submit'},
    'reviewer': READ | {'review'},
    'approver': READ | {'approve'},
    'controller': READ | {'publish','void'},
    'production': {'view','preview','download_pdf'},
    'admin': {'manage','unlock','audit'},
    'auditor': READ | {'audit'},
}
# Explicit sample manufacturing actions, still intersected with scope/object grants.
for _manufacturing_role in ('engineer','controller','production'):
    ROLES[_manufacturing_role] |= {'manufacturing_use'}
for _manufacturing_role in ('engineer','reviewer','approver','controller','production','auditor'):
    ROLES[_manufacturing_role] |= {'manufacturing_export'}

def role_definition(user):
    if not user.is_authenticated or not user.is_active:return None
    from .role_pilot import effective_key
    try:key=effective_key(user)
    except Profile.DoesNotExist:return None
    if key in ROLES:return {'base_role':key,'actions':ROLES[key]}
    entry=Configuration.objects.filter(kind='role',key=key,active=True).select_related('head').first()
    return entry.head.content if entry and entry.head_id else None

def role(user):
    definition=role_definition(user)
    return definition['base_role'] if definition else ''

def actions_for(user):
    definition=role_definition(user)
    return set(definition['actions']) & ROLES.get(definition['base_role'],set()) if definition else set()

def scope_lineage(scope,scopes=None):
    """Ancestor denies always apply; allows stop at the nearest private boundary."""
    ancestors=[];allow_from=set();current=scope;cut=False;seen=set()
    while current:
        if current.pk in seen:return [],set()
        seen.add(current.pk);ancestors.append(current.pk)
        if not cut:allow_from.add(current.pk)
        if current.private:cut=True
        current=scopes.get(current.parent_id) if scopes is not None else current.parent
    return ancestors,allow_from

def can(user, action, doc=None, scope=None):
    if doc is not None and doc.verification=='DRAFT_WITHDRAWN':return False
    return grant_allows(user,action,doc,scope)

def grant_allows(user, action, doc=None, scope=None):
    if action not in actions_for(user): return False
    if action in {'manage','unlock','audit'} and doc is None: return True
    scope = doc.scope if doc else scope
    if not scope: return False
    return action in _scoped_actions(user,scope,doc,{action})

def _scoped_actions(user,scope,doc,actions):
    ancestors,allow_from=scope_lineage(scope)
    if not ancestors:return set()
    query=Q(scope_id__in=ancestors)
    if doc is not None:query |= Q(document=doc)
    rows=Grant.objects.filter(group__user=user,active=True).filter(Q(expires=None)|Q(expires__gt=timezone.now())).filter(query)
    allowed=set();denied=set()
    for g in rows:
        if g.document_id and (not doc or g.document_id!=doc.pk):continue
        if not g.deny and not g.document_id and g.scope_id not in allow_from:continue
        (denied if g.deny else allowed).update(actions if '*' in g.actions else actions.intersection(g.actions))
    return allowed-denied

def document_actions(user,doc):
    if doc.verification=='DRAFT_WITHDRAWN':return set()
    return _scoped_actions(user,doc.scope,doc,actions_for(user))


def scope_permissions(user,requested,*,scopes=None):
    """Resolve a folder list in bulk, using the same lineage as individual object checks.

    A grant on a single document never makes its containing folder browsable.
    """
    actions=actions_for(user).intersection(requested)
    if not actions:return {}
    if scopes is None:scopes={s.pk:s for s in Scope.objects.all()}
    grants=Grant.objects.filter(group__user=user,active=True,document__isnull=True,
        scope__isnull=False).filter(Q(expires=None)|Q(expires__gt=timezone.now()))
    return resolve_scope_permissions(actions,scopes,grants)


def resolve_scope_permissions(actions,scopes,grants):
    allows,denies={},{}
    for grant in grants:
        target=denies if grant.deny else allows
        target.setdefault(grant.scope_id,set()).update(actions if '*' in grant.actions else actions.intersection(grant.actions))
    result={}
    for key,scope in scopes.items():
        lineage,permitted=scope_lineage(scope,scopes)
        effective=set().union(*(allows.get(i,()) for i in permitted))
        for i in lineage:effective.difference_update(denies.get(i,()))
        if effective:result[key]=effective
    return result


def iteration_status(iteration):
    """Older drafts remain drafts when another iteration is checked in.

    This keeps a signed draft packet stable. Once the revision advances to
    review or release, only its actual head may inherit that state.
    """
    revision=iteration.revision
    return revision.status if revision.head_id==iteration.pk or revision.status=='DRAFT' else 'HISTORICAL'


def visible_iteration(user, iteration, *, permission_check=None):
    check=permission_check or can
    doc = iteration.revision.document
    if doc.verification=='DRAFT_WITHDRAWN' or not check(user,'view',doc): return False
    if role(user)!='production' and check(user,'history',doc):return True
    current_release = bool(doc.current_release_id and doc.current_release.snapshot.iteration_id == iteration.pk
                           and iteration.revision.status == 'RELEASED')
    if role(user) == 'production': return current_release
    if check(user,'history',doc): return True
    if current_release: return True
    # The head of a superseded revision is historical too. Only the document's
    # active work head can be read with ordinary view access.
    latest = doc.revisions.order_by('-number').values('head_id','status').first()
    return bool(latest and latest['head_id'] == iteration.pk and latest['status'] != 'VOID')

def grant_condition(user,action='view'):
    """A predicate on Document. The caller still has to enforce the document lifecycle."""
    if action not in actions_for(user): return Q(pk__in=[])
    grants=list(Grant.objects.filter(group__user=user,active=True).filter(Q(expires=None)|Q(expires__gt=timezone.now())))
    grants=[g for g in grants if action in g.actions or '*' in g.actions]
    scopes={s.pk:s for s in Scope.objects.all()};allows=[];denies=[]
    for scope in scopes.values():
        ancestors,allow_from=scope_lineage(scope,scopes)
        if not ancestors:denies.append(scope.pk);continue
        matching=[g for g in grants if g.scope_id in ancestors]
        if any(g.deny for g in matching): denies.append(scope.pk)
        if any(not g.deny and g.scope_id in allow_from for g in matching):allows.append(scope.pk)
    allow_docs=[g.document_id for g in grants if g.document_id and not g.deny]
    deny_docs=[g.document_id for g in grants if g.document_id and g.deny]
    return ((Q(scope_id__in=allows)|Q(pk__in=allow_docs)) &
            ~(Q(scope_id__in=denies)|Q(pk__in=deny_docs)))


def granted_documents(user,action='view',*,include_withdrawn=False):
    """Scope/object grants only. Content callers must also enforce lifecycle visibility."""
    qs=Document.objects.filter(grant_condition(user,action)).exclude(verification='IMPORT_RETRACTED')
    return qs if include_withdrawn else qs.exclude(verification='DRAFT_WITHDRAWN')

def visible_documents(user,action='view'):
    qs=granted_documents(user,action)
    if role(user)=='production':qs=qs.filter(current_release__revision__status='RELEASED')
    return qs
