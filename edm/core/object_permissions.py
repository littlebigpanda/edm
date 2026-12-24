"""Explain only the caller's current authorization on an already visible object."""
from django.db.models import Q
from django.utils import timezone
from edm.engineering import access as engineering_access
from edm.engineering.models import Item, BOM, EngineeringGrant
from . import access
from .role_pilot import effective_key
from .document_bundles import actor
from .models import Grant
from .services import Conflict

MAX_SOURCES = 200
DOCUMENT_ACTIONS = ('view', 'preview', 'download', 'download_pdf', 'history', 'edit',
                    'submit', 'review', 'approve', 'publish', 'void')
ENGINEERING_ACTIONS = tuple(action for action in DOCUMENT_ACTIONS if action not in {'preview', 'download_pdf'})


def _source(grant, *, origin, scope, allow_from, actions, explicit=False):
    if not grant.active:
        status = 'inactive'
    elif grant.expires and grant.expires <= timezone.now():
        status = 'expired'
    elif not grant.deny and not explicit and grant.scope_id not in allow_from:
        status = 'private_cutoff'
    else:
        status = 'effective'
    return {
        'id': f'{origin}:{grant.pk}', 'group': grant.group.name,
        'kind': origin if explicit else 'scope',
        'scope': None if explicit else {'id': scope.pk, 'name': scope.name},
        'deny': grant.deny, 'wildcard': '*' in grant.actions,
        'actions': [action for action in actions if action in grant.actions or '*' in grant.actions],
        'expires': grant.expires.isoformat() if grant.expires else None, 'status': status,
    }


def _snapshot(user, kind, object_id, checked_at):
    user = actor(user)
    # Each pass has its own read context; no grant/result cache crosses the final recheck.
    with engineering_access.read_permissions():
        if kind == 'document':
            obj = access.visible_documents(user).select_related('scope', 'current_release__snapshot__iteration').get(pk=object_id)
            scope = obj.scope
            title = obj.title
            if access.role(user) == 'production':
                snapshot = obj.current_release.snapshot
                # The master title follows the active draft. Production may only
                # see the title fixed in its currently released content.
                title = (snapshot.iteration.metadata.get('title')
                         or snapshot.manifest.get('document', {}).get('title') or obj.code)
            label = f'{obj.code} · {title}'
            actions = DOCUMENT_ACTIONS
            check = access.can
        else:
            model = Item if kind == 'item' else BOM
            obj = engineering_access.visible(user, model).select_related('scope' if kind == 'item' else 'item__scope').get(pk=object_id)
            scope = obj.scope if kind == 'item' else obj.item.scope
            label = obj.code if kind == 'item' else f'{obj.item.code} · {obj.usage} / {obj.configuration}'
            actions = ENGINEERING_ACTIONS
            check = engineering_access.can
        ancestors, allow_from = access.scope_lineage(scope)
        if kind == 'document':
            query = Q(document=obj) | Q(scope_id__in=ancestors, document__isnull=True)
        else:
            # Engineering scope rules read scope grants. Never expose any linked drawing.
            query = Q(scope_id__in=ancestors)
        grants = list(Grant.objects.filter(query, group__user=user).select_related('group', 'scope').order_by('pk')[:MAX_SOURCES + 1])
        explicit = [] if kind == 'document' else list(EngineeringGrant.objects.filter(
            **{kind: obj}, group__user=user).select_related('group').order_by('pk')[:MAX_SOURCES + 1])
        if len(grants) + len(explicit) > MAX_SOURCES:
            raise Conflict('匹配的授权记录超过 200 条，请联系管理员整理后重试；未省略任何记录')
        sources = [_source(g, origin='document' if g.document_id and kind == 'document' else 'grant',
                           scope=g.scope, allow_from=allow_from, actions=actions,
                           explicit=bool(kind == 'document' and g.document_id)) for g in grants]
        sources += [_source(g, origin=kind, scope=None, allow_from=allow_from, actions=actions, explicit=True) for g in explicit]
        role_actions = access.actions_for(user)
        results = []
        for action in actions:
            matched = [source for source in sources if source['status'] == 'effective' and action in source['actions']]
            allows = [source['id'] for source in matched if not source['deny']]
            denies = [source['id'] for source in matched if source['deny']]
            allowed = check(user, action, obj)
            reason = ('allowed' if allowed else 'role_missing' if action not in role_actions else
                      'explicit_deny' if denies else 'no_current_allow' if not allows else 'object_rule')
            results.append({'action': action, 'allowed': allowed, 'role_allowed': action in role_actions,
                            'allow_sources': allows, 'deny_sources': denies, 'reason': reason})
        return {
            'subject': {'id': user.pk, 'role_key': effective_key(user), 'base_role': access.role(user),
                        'actions': sorted(role_actions & set(actions))},
            'target': {'kind': kind, 'id': str(obj.pk), 'label': label, 'scope': {'id': scope.pk, 'name': scope.name}},
            'checked_at': checked_at, 'actions': results, 'sources': sources,
            'constraints': ['workflow'] + (['production_current'] if access.role(user) == 'production' else [])
                           + (['bom_parent'] if kind == 'bom' else []),
        }


def explain(user, kind, object_id):
    if kind not in {'document', 'item', 'bom'}:
        raise ValueError('仅支持图纸、物料和 BOM 的本人权限说明')
    checked_at = timezone.now().isoformat()
    first = _snapshot(user, kind, object_id, checked_at)
    second = _snapshot(user, kind, object_id, checked_at)
    actor(user)
    if first != second:
        raise Conflict('权限或资料信息已变化，请刷新后重新查看权限来源')
    return second
