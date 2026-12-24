"""Company title-block layouts. Only geometry and explicit rules cross users."""
from hashlib import sha256
import unicodedata

from django.db import transaction

from .. import access
from ..document_bundles import actor
from ..models import Scope, TitleLayout, TitleStandard, TitleStandardRevision
from ..services import Conflict, Forbidden, audit, canonical
from . import standard_workflow as workflow
from .schema import CORE, DEFAULT_CONFIG, FIELDS, configuration, number
from .service import CREATE, clean_text, editor, identifier, intake_scopes, layouts, object_data

PAPERS = ('A0', 'A1', 'A2', 'A3', 'A4', 'A5')


def digest(value):
    return sha256(canonical(value)).hexdigest()


def label(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def required_fields(keys):
    if not isinstance(keys, list) or any(not isinstance(k, str) or k not in FIELDS for k in keys):
        raise ValueError('请选择标题栏中已定义的必填字段')
    return [k for k in FIELDS if k in keys or k in ('code', 'title', 'revision')]


def rights(user):
    user = actor(user)
    company = user.profile.company_id
    actions = access.actions_for(user)
    manage = {'publish', 'view', 'preview'}
    if not company or not (CREATE <= actions or manage <= actions or 'manage' in actions):
        raise Forbidden()
    scopes = {s.pk: s for s in Scope.objects.filter(company_id__in=[company])}
    all_scopes = {s.pk: s for s in Scope.objects.all()}
    scopes.update({i: s for i, s in all_scopes.items() if s.company_id is None})
    grants = access.scope_permissions(user, CREATE | manage, scopes=all_scopes)
    allowed = {}
    for key, scope in scopes.items():
        permitted = grants.get(key, set())
        # Configuration administrators have no access here to the drawing used to design a layout.
        can_manage = manage <= permitted or ('manage' in actions and not any(
            all_scopes[i].private for i in access.scope_lineage(scope, all_scopes)[0]))
        use = CREATE <= permitted
        if use or can_manage:
            allowed[key] = {'id': key, 'name': scope.name, 'use': use, 'manage': can_manage,
                            'can_review': manage <= permitted,
                            'can_configure': can_manage and 'manage' in actions}
    return user, allowed


def checked_content(row):
    data = row.content
    if digest([str(row.standard_id), row.number, data, row.actor_id, row.reason]) != row.sha256:
        raise Conflict('企业模板版本校验失败，请联系管理员')
    return data


def serialize(row, user, allowed):
    entry = row.standard
    context = allowed[entry.scope_id]
    data = checked_content(row)
    return {**data, 'id': str(entry.pk), 'version': row.number, 'sha256': row.sha256,
            'scope': entry.scope_id, 'scope_name': context['name'], 'owner': entry.creator.username,
            'actor': row.actor.username, 'at': row.created_at.isoformat(), 'reason': row.reason,
            'can_change': context['manage'] or (context['use'] and entry.creator_id == user.pk),
            'can_use': context['use'] and data['active'],
            'approval': workflow.trace(row)}


def revisions(user, scopes):
    return TitleStandardRevision.objects.filter(standard__company_id=user.profile.company_id,
        standard__scope_id__in=scopes).select_related('actor', 'standard__creator', 'approval__actor')


def latest(user, scopes):
    return revisions(user, scopes).order_by('standard_id', '-number').distinct('standard_id')


def _list(user, pk=None):
    user, allowed = rights(user)
    if pk is not None:
        history = list(revisions(user, allowed).filter(standard_id=pk).order_by('-number'))
        if not history:
            raise Forbidden()
        return {'id': str(pk), 'items': [serialize(r, user, allowed) for r in history]}
    workflow.attach_policies(user, allowed)
    items = [serialize(r, user, allowed) for r in latest(user, allowed)]
    items.sort(key=lambda r: (not r['active'], r['scope_name'], r['name'], r['id']))
    return {'items': items, 'scopes': sorted(allowed.values(), key=lambda s: s['id']),
            'company': user.profile.company.name, 'papers': PAPERS,
            'personal': layouts(user) if any(s['use'] for s in allowed.values()) else []}


def listing(user, pk=None):
    result = _list(user, pk)
    if result != _list(user, pk):
        raise Conflict('模板或权限已经变化，请刷新')
    return result


def personal(user, data):
    entry = TitleLayout.objects.get(owner=user, pk=identifier(data.get('id')))
    if type(data.get('version')) is not int or data['version'] != entry.version:
        raise Conflict('个人模板已更新，请重新选择')
    return entry


def template_data(user, fields):
    keys = {'name', 'vendor', 'paper', 'required', 'description', 'config', 'personal','block','tags'}
    if set(object_data(fields))-keys or ('config' in fields) == ('personal' in fields):
        raise ValueError('企业模板仅可共享读图设置和位置，不可包含图纸或字段读数')
    if 'personal' in fields:
        source = personal(user, object_data(fields['personal'])).config
    else:
        source = fields['config']
    config = configuration(source, layout=True)
    paper = fields.get('paper', '')
    if paper not in ('', *PAPERS):
        raise ValueError('图幅须选择 A0 至 A5，或不限图幅')
    block=clean_text(fields.get('block',''),'CAD 块名',100,True)
    raw=fields.get('tags',[])
    if not isinstance(raw,list) or len(raw)>16:raise ValueError('最多指定 16 个 CAD 属性标记')
    tags=[clean_text(t,'属性标记',100) for t in raw]
    if len(set(map(label,tags)))!=len(tags):raise ValueError('请移除重复标记')
    return {**({'block':block,'tags':tags} if block or tags else {}),
            'name': clean_text(fields.get('name'), '企业模板名称', 60),
            'vendor': clean_text(fields.get('vendor', ''), '供应商或版式标识', 60, True),
            'description': clean_text(fields.get('description', ''), '模板说明', 200, True),
            'paper': paper, 'config': config, 'active': True,
            'required': required_fields(fields.get('required', list(CORE)))}


def _require_change(user, allowed, standard):
    room = allowed.get(standard.scope_id)
    if not room or user.profile.company_id != standard.company_id or not (
            room['manage'] or room['use'] and standard.creator_id == user.pk):
        raise Forbidden()


@transaction.atomic
def save(user, data):
    known = {'key', 'operation', 'scope', 'id', 'version', 'fields', 'reason', 'restore', 'review', 'policy_version'}
    if set(object_data(data))-known:
        raise ValueError('企业模板参数无效')
    user, allowed = rights(user)
    operation = data.get('operation')
    if operation not in ('create', 'update', 'disable', 'enable', 'restore'):
        raise ValueError('请选择模板操作')
    key = identifier(data.get('key'))
    reason = clean_text(data.get('reason'), '变更依据', 500)
    where = number(data.get('scope'), 1, 2147483647, '资料区')
    if where not in allowed:
        raise Forbidden()
    scope = Scope.objects.select_for_update().get(pk=where)
    user, allowed = rights(user)
    if where not in allowed:
        raise Forbidden()
    request_hash = digest(data)
    pending = workflow.replay(user, key, request_hash, where, 'SUBMIT')
    if pending:
        return pending
    prior = TitleStandardRevision.objects.select_related('standard').filter(actor=user, key=key).first()
    if prior:
        _require_change(user, allowed, prior.standard)
        if prior.request_hash != request_hash:
            raise Conflict('请求标识已用于其他模板操作')
        return {'id': str(prior.standard_id), 'version': prior.number}
    requested = data.get('review', False)
    if type(requested) is not bool or operation == 'disable' and requested:
        raise ValueError('停用可立即执行，其他操作请明确是否需要文控复核')
    workflow.attach_policies(user, allowed)
    room = allowed[where]
    if 'policy_version' in data and (type(data['policy_version']) is not int or data['policy_version'] != room['policy_version']):
        raise Conflict('资料区复核要求已变化，请刷新后重试')
    if operation != 'disable' and room['review_required'] and not requested:
        raise Conflict('本资料区须由文控独立复核，请刷新后提交申请')
    if operation == 'create':
        if not allowed[where]['use'] or data.get('id') or data.get('version'):
            raise Forbidden()
        if TitleStandard.objects.filter(scope=scope, company_id=user.profile.company_id).count() >= 100:
            raise Conflict('本资料区模板已达 100 份，请更新现有模板')
        standard = TitleStandard(company_id=user.profile.company_id, scope=scope, creator=user)
        content = template_data(user, data.get('fields'))
        version = 1
    else:
        standard = TitleStandard.objects.select_for_update().get(pk=identifier(data.get('id')), scope=scope)
        _require_change(user, allowed, standard)
        last = standard.revisions.order_by('-number').first()
        if not last or type(data.get('version')) is not int or last.number != data['version']:
            raise Conflict('模板已更新，请按新版本核对后再操作')
        old = checked_content(last)
        version = last.number+1
        if operation == 'update':
            content = {**template_data(user, data.get('fields')), 'active': old['active']}
        elif operation == 'restore':
            source = standard.revisions.get(number=number(data.get('restore'), 1, last.number, '历史版本'))
            content = {**checked_content(source), 'active': old['active']}
        else:
            content = {**old, 'active': operation == 'enable'}
        if content == old:
            raise Conflict('模板内容或启用状态没有变化')
    check_name(user, standard, content)
    if operation != 'disable':
        workflow.check_pending(user, standard, content)
    if requested:
        return workflow.submit(user, standard, operation, content, version,
            last.sha256 if version > 1 else '', data.get('restore') if operation=='restore' else None,
            reason, key, request_hash, room['policy_version'])
    row = publish(user, standard, version, content, reason, key, request_hash, operation)
    return {'id': str(row.standard_id), 'version': row.number}


def check_name(user, standard, content):
    for other in latest(user, [standard.scope_id]).exclude(standard_id=standard.pk):
        if label(checked_content(other)['name']) == label(content['name']):
            raise Conflict('同一资料区已有同名模板，请换名或更新原模板')


def publish(user, standard, version, content, reason, key, request_hash, operation):
    """Called only inside a scope-locked transaction after checking the request or direct policy."""
    if standard._state.adding:
        standard.save(force_insert=True)
    proof = digest([str(standard.pk), version, content, user.pk, reason])
    row = TitleStandardRevision.objects.create(standard=standard, number=version, actor=user, content=content,
        reason=reason, sha256=proof, key=key, request_hash=request_hash)
    audit(user, 'title.standard.'+operation, standard.pk, scope=standard.scope_id, version=version, sha256=proof, reason=reason)
    fresh, visible = rights(user)
    _require_change(fresh, visible, standard)
    return row


def config_for(row):
    content = checked_content(row)
    return {**content['config'], 'standard': {
        'id': str(row.standard_id), 'version': row.number, 'sha256': row.sha256,
        'name': content['name'], 'vendor': content['vendor'], 'paper': content['paper'],
        'required': content['required'],**{k:content[k] for k in ('block','tags') if k in content}}}


def resolve(user, scope, choice, *, allow_match=False):
    """Bind named templates on the server. New jobs always require a live, current revision."""
    user = editor(user)
    if scope not in intake_scopes(user):
        raise Forbidden()
    kind = object_data(choice).get('kind')
    if kind == 'auto' and set(choice) == {'kind'}:
        return DEFAULT_CONFIG.copy()
    if kind=='smart' and allow_match and set(choice)=={'kind'}:
        options=[config_for(row) for row in latest(user,[scope]) if checked_content(row)['active']]
        if not options:raise ValueError('当前资料区没有可用的企业模板')
        if len(options)>60:raise ValueError('可用模板超过 60 个，请按供应商缩小范围')
        return {**DEFAULT_CONFIG,'match':options,'smart':True}
    if kind == 'match' and allow_match and set(choice) <= {'vendor','kind'}:
        vendor = clean_text(choice.get('vendor',''), '供应商或版式标识', 60, True)
        options = [config_for(row) for row in latest(user, [scope])
                   if checked_content(row)['active'] and label(row.content['vendor']) == label(vendor)]
        if not options:
            raise ValueError('该资料区和版式标识下没有启用的企业模板')
        if len(options) > 30:
            raise ValueError('匹配模板过多，请按供应商或版式标识缩小范围')
        return {**DEFAULT_CONFIG, 'match': options, 'vendor': vendor}
    if set(choice) != {'kind', 'id', 'version'} or kind not in ('standard','personal'):
        raise ValueError('模板选择无效，请重新选择')
    if kind == 'personal':
        saved = personal(user, choice)
        return {**configuration(saved.config, layout=True), 'personal': {'id': str(saved.pk),
                'name': saved.name, 'version': saved.version}}
    selected = latest(user, [scope]).filter(standard_id=identifier(choice['id'])).first()
    if not selected:
        raise Forbidden()
    if (not checked_content(selected)['active'] or type(choice['version']) is not int
            or choice['version'] != selected.number):
        raise Conflict('企业模板已停用或换版，请重新选择')
    return config_for(selected)
