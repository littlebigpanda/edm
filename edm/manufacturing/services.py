"""Finite declarative sample rules; all content and effective units bind fixed versions."""
import hashlib
import io
import itertools
import json
import re
import uuid
from copy import deepcopy
from decimal import Decimal, localcontext
from django.contrib.auth.models import User
from django.db import transaction
from edm.core.access import role
from edm.core.services import Forbidden, Conflict, canonical, audit
from edm.core.storage import store, verify
from edm.engineering.access import require, visible_iteration,checked_read
from edm.engineering.bom import walk, quantity
from edm.engineering.catalog import text, expected
from edm.engineering.models import Item, ItemIteration, BOM, BOMLine, BOMIteration, EngineeringRelease
from .models import Plan, PlanIteration, PlanReference, PlanReview, PlanDecision, PlanRelease, Effectivity, BuildBaseline, StopRequest, StopDecision

MAX_NUMBER = 999999999999

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def integer(value, name, maximum=MAX_NUMBER):
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not re.fullmatch(r'[0-9]{1,12}', str(value)):
        raise ValueError(name + '须为正整数')
    number = int(value)
    if not 1 <= number <= maximum:
        raise ValueError(name + '超出范围')
    return number

def key(value, name):
    value = text(value, name, 40)
    if not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError(name + '仅允许字母、数字、下划线和短横线')
    return value

def rows(value, name, maximum, minimum=0):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum or any(not isinstance(row, dict) for row in value):
        raise ValueError(name + '须为有界的记录列表')
    return value

def published(user, iteration, strict=True):
    if not visible_iteration(user, iteration, bound=True):
        raise Forbidden()
    if strict and (iteration.revision.status not in {'RELEASED', 'SUPERSEDED'} or iteration.revision.head_id != iteration.pk):
        raise Conflict('来源或候选尚未发布或已经作废')

def source_rows(user, source, strict=True):
    published(user, source, strict)
    if source.revision.bom.usage != 'EBOM' or source.revision.bom.item.kind != 'assembly':
        raise ValueError('制造方案须引用装配物料的固定 EBOM')
    tree = walk(user, source, bound=True)
    result = []
    def visit(nodes, path):
        for node in nodes:
            here = path + [node['position']]
            child = ItemIteration.objects.select_related('revision__item').get(pk=node['iteration_id'])
            published(user, child, strict)
            if node['children']:
                sub = BOMIteration.objects.select_related('revision__bom').get(pk=node['bom_iteration_id'])
                published(user, sub, strict)
                visit(node['children'], here)
            else:
                result.append({'path': here, **{field: node[field] for field in ['item_id', 'iteration_id', 'namespace', 'code', 'name', 'revision', 'configuration', 'quantity', 'unit']}})
    published(user, source.parent_iteration, strict)
    visit(tree, [])
    if not 1 <= len(result) <= 500:
        raise ValueError('制造样例限 1—500 个叶子出现位置')
    return sorted(result, key=lambda row: canonical(row['path']))

def candidate(user, identity, strict=True):
    item = ItemIteration.objects.select_related('revision__item').get(pk=identity)
    published(user, item, strict)
    if item.revision.item.kind == 'assembly':
        raise ValueError('选配候选须为零件，装配选配需独立结构设计')
    return {'item_id': str(item.revision.item_id), 'iteration_id': str(item.pk),
        'namespace': item.revision.item.namespace, 'code': item.revision.item.code,
        'name': item.content['name'], 'revision': item.revision.label,
        'configuration': item.revision.configuration, 'unit': item.revision.item.unit,
        'attributes': item.content.get('attributes', {})}

def references(user, iteration, strict=True):
    return checked_read(('manufacturing-references',user.pk,user.is_active,iteration.pk,iteration.sha256,strict),
        lambda:_references(user,iteration,strict))

def _references(user, iteration, strict=True):
    require(user, 'view', iteration.plan.item)
    current = source_rows(user, iteration.source_bom, strict)
    if digest(current) != digest(iteration.content['source_rows']):
        raise Conflict('制造来源清单与固定 EBOM 不一致')
    source_release = EngineeringRelease.objects.get(pk=iteration.content['source_release_id'])
    if not source_release.snapshot.members.filter(bom_iteration=iteration.source_bom).exists():
        raise Conflict('来源工程发布不包含该 EBOM')
    for group in iteration.content['groups']:
        for choice in group['options']:
            for effect in choice['effects']:
                fixed = candidate(user, effect['item']['iteration_id'], strict)
                if digest(fixed) != digest(effect['item']):
                    raise Conflict('选配候选固定内容不一致')
    from .structure import fixed_item
    for node in iteration.content.get('nodes',[]):
        if node.get('item') and digest(fixed_item(user,node['item']['iteration_id'],strict))!=digest(node['item']):
            raise Conflict('制造层级半成品固定内容不一致')
    if digest(iteration.content) != iteration.sha256:
        raise Conflict('制造工作内容摘要不一致')
    items, boms, candidates = fixed_reference_ids(iteration.source_bom_id, iteration.content)
    actual = list(iteration.references.values('kind', 'item_iteration_id', 'bom_iteration_id'))
    if ({str(row['item_iteration_id']) for row in actual if row['kind'] == 'SOURCE' and row['item_iteration_id']} != {str(value) for value in items}
        or {str(row['bom_iteration_id']) for row in actual if row['kind'] == 'SOURCE' and row['bom_iteration_id']} != {str(value) for value in boms}
        or {str(row['item_iteration_id']) for row in actual if row['kind'] == 'CANDIDATE' and row['item_iteration_id']} != {str(value) for value in candidates}):
        raise Conflict('制造固定引用索引与快照不一致')

def fixed_reference_ids(source_id, content):
    items, boms = set(), set()
    pending = [source_id]
    visited = set()
    while pending:
        identity = pending.pop()
        if identity in visited:
            continue
        visited.add(identity)
        if len(visited) > 10000:
            raise ValueError('来源结构超限')
        source = BOMIteration.objects.select_related('revision__bom').get(pk=identity)
        boms.add(source.pk)
        items.add(source.parent_iteration_id)
        for line in BOMLine.objects.filter(iteration=source).select_related('child_iteration__revision'):
            items.add(line.child_iteration_id)
            if line.child_bom_iteration_id:
                pending.append(line.child_bom_iteration_id)
    candidates = set()
    items.update(uuid.UUID(node['item']['iteration_id']) for node in content.get('nodes',[]) if node.get('item'))
    for group in content['groups']:
        for option in group['options']:
            candidates.update(effect['item']['iteration_id'] for effect in option['effects'])
    return items, boms, candidates

def lock_references(iteration):
    """Use engineering's Item -> BOM lock order against concurrent void/publication."""
    source_items, source_boms, candidate_items = fixed_reference_ids(iteration.source_bom_id, iteration.content)
    item_ids = ItemIteration.objects.filter(pk__in=source_items | candidate_items).values_list('revision__item_id', flat=True)
    bom_ids = BOMIteration.objects.filter(pk__in=source_boms).values_list('revision__bom_id', flat=True)
    list(Item.objects.select_for_update().filter(pk__in=item_ids).order_by('pk'))
    list(BOM.objects.select_for_update().filter(pk__in=bom_ids).order_by('pk'))

def selection_for(content, selection):
    if not isinstance(selection, dict) or len(selection) != len(content['groups']):
        raise ValueError('请为每个配置维度选择且只选择一个选项')
    vocabulary = {group['key']: {option['key'] for option in group['options']} for group in content['groups']}
    if set(selection) != set(vocabulary) or any(not isinstance(value, str) or value not in vocabulary[group] for group, value in selection.items()):
        raise ValueError('配置包含未知维度或选项')
    for rule in content['constraints']:
        if selection[rule['if_group']] != rule['if_option']:
            continue
        matches = selection[rule['then_group']] == rule['then_option']
        if (rule['kind'] == 'requires' and not matches) or (rule['kind'] == 'excludes' and matches):
            raise ValueError('配置不满足条件：' + rule['message'])
    return dict(sorted(selection.items()))

def materialize(content, selection, count=1):
    selection = selection_for(content, selection)
    materials = [dict(row) for row in content['allocations']]
    sources = {canonical(row['path']): row for row in content['source_rows']}
    replacements = {}
    extra = []
    for group in content['groups']:
        choice = next(option for option in group['options'] if option['key'] == selection[group['key']])
        for effect in choice['effects']:
            if effect['kind'] == 'replace':
                path = canonical(effect['source_path'])
                if path in replacements:
                    raise ValueError('同一配置对一个来源位置重复替换')
                replacements[path] = effect['item']
            else:
                extra.append({'source_path': None, 'operation': effect['operation'], 'quantity': effect['quantity'],
                    'item': effect['item'], 'selection_origin': group['key'] + '=' + choice['key']})
    result = []
    for allocation in materials:
        path = canonical(allocation['source_path'])
        fixed = replacements.get(path, sources[path])
        result.append({'source_path': allocation['source_path'], 'operation': allocation['operation'],
            'quantity': allocation['quantity'], 'item': {k: v for k, v in fixed.items() if k not in {'path', 'quantity'}},
            'selection_origin': 'replacement' if path in replacements else 'EBOM'})
    result.extend(extra)
    nodes={node['key']:node for node in content.get('nodes',[])}
    operations={operation['code']:operation for operation in content['operations']} if nodes else {}
    for row in result:
        with localcontext() as context:
            context.prec = 200
            if nodes:
                node=nodes[operations[row['operation']]['node']]
                row['node_path']=node['path']
                row['node_quantity']=format(Decimal(node['quantity_per_product'])*count,'f')
                # Keep an exact ratio; no rounded quantity is used as a manufacturing instruction.
                row['quantity_per_node']={'numerator':row['quantity'],'denominator':node['quantity_per_product']}
            row['quantity'] = format(Decimal(row['quantity']) * count, 'f')
    return result

def vocabulary(content):
    return {group['key']: sorted(option['key'] for option in group['options']) for group in content['groups']}

def editable_content(content):
    result = deepcopy({name: content[name] for name in ['title', 'source_bom_id', 'operations', 'allocations', 'groups', 'constraints', 'windows']})
    from .structure import editable
    result['nodes']=editable(content.get('nodes',[]))
    for group in result['groups']:
        for option in group['options']:
            for effect in option['effects']:
                effect['iteration_id'] = effect.pop('item')['iteration_id']
    for window in result['windows']:
        window.pop('configuration_key', None)
    return result

def normalize(user, plan, data):
    if not isinstance(data, dict) or len(canonical(data)) > 1024 * 1024:
        raise ValueError('制造方案输入过大或无效')
    source = BOMIteration.objects.select_related('revision__bom__item', 'parent_iteration__revision').get(pk=data['source_bom_id'])
    if source.revision.bom.item_id != plan.item_id:
        raise ValueError('来源 EBOM 与制造产品不匹配')
    require(user, 'view', source.revision.bom)
    leaves = source_rows(user, source)
    source_release = EngineeringRelease.objects.filter(snapshot__members__bom_iteration=source).order_by('created_at').first()
    if not source_release:
        raise Conflict('来源 EBOM 缺少受控工程发布')
    from .structure import normalize as normalize_structure
    nodes=normalize_structure(user,data.get('nodes',[]));node_keys={node['key'] for node in nodes}
    operations = []
    seen = set()
    for row in rows(data.get('operations'), '工序', 100, 1):
        code = key(row.get('code'), '工序编号')
        if code in seen:
            raise ValueError('工序编号重复')
        seen.add(code)
        minutes = str(row.get('minutes', '0'))
        if not re.fullmatch(r'[0-9]{1,6}(\.[0-9]{1,4})?', minutes):
            raise ValueError('参考分钟须为非负数，最多 4 位小数')
        operations.append({'code': code, 'name': text(row.get('name'), '工序名称', 100),
            'station': text(row.get('station', ''), '工位', 100, False), 'minutes': format(Decimal(minutes), 'f')})
        if nodes:
            node=row.get('node','ROOT')
            if node not in node_keys:raise ValueError('工序引用未知制造节点')
            operations[-1]['node']=node
    sources = {canonical(row['path']): row for row in leaves}
    allocations = []
    used = {path: Decimal(0) for path in sources}
    for row in rows(data.get('allocations'), '工序用料', 1000, 1):
        path = canonical(row.get('source_path'))
        if path not in sources or row.get('operation') not in seen:
            raise ValueError('工序用料引用未知位置或工序')
        amount = quantity(row.get('quantity'))
        with localcontext() as context:
            context.prec = 50
            used[path] += amount
        allocations.append({'source_path': sources[path]['path'], 'operation': row['operation'], 'quantity': format(amount, 'f')})
    if any(used[path] != Decimal(sources[path]['quantity']) for path in sources):
        raise ValueError('工序分配须完整且恰好等于固定 EBOM 的逐位置用量')
    groups = []
    group_keys = set()
    combinations = 1
    for group in rows(data.get('groups', []), '配置维度', 10):
        group_key = key(group.get('key'), '配置维度标识')
        if group_key in group_keys:
            raise ValueError('配置维度重复')
        group_keys.add(group_key)
        options = []
        option_keys = set()
        for option in rows(group.get('options'), '配置选项', 20, 1):
            option_key = key(option.get('key'), '配置选项标识')
            if option_key in option_keys:
                raise ValueError('配置选项重复')
            option_keys.add(option_key)
            effects = []
            for effect in rows(option.get('effects', []), '选配用料', 30):
                fixed = candidate(user, effect['iteration_id'])
                kind = effect.get('kind')
                entry = {'kind': kind, 'item': fixed, 'qualification': text(effect.get('qualification'), '候选核验依据', 500)}
                if kind == 'replace':
                    path = canonical(effect.get('source_path'))
                    if path not in sources or fixed['unit'] != sources[path]['unit']:
                        raise ValueError('替换位置或候选单位不兼容')
                    entry['source_path'] = sources[path]['path']
                elif kind == 'add':
                    if effect.get('operation') not in seen:
                        raise ValueError('选配新增物料的工序不存在')
                    entry.update(operation=effect['operation'], quantity=format(quantity(effect.get('quantity')), 'f'))
                else:
                    raise ValueError('选配用料只支持固定零件替换或新增')
                effects.append(entry)
            options.append({'key': option_key, 'label': text(option.get('label'), '选项名称', 100), 'effects': effects})
        combinations *= len(options)
        if combinations > 1000:
            raise ValueError('配置组合超过样例 1000 种上限')
        groups.append({'key': group_key, 'label': text(group.get('label'), '配置名称', 100), 'options': options})
    words = {group['key']: {option['key'] for option in group['options']} for group in groups}
    constraints = []
    for rule in rows(data.get('constraints', []), '配置条件', 100):
        for prefix in ['if', 'then']:
            if rule.get(prefix + '_group') not in words or rule.get(prefix + '_option') not in words[rule[prefix + '_group']]:
                raise ValueError('配置条件引用未知维度或选项')
        if rule.get('kind') not in {'requires', 'excludes'}:
            raise ValueError('配置条件只支持 requires/excludes')
        constraints.append({field: rule[field] for field in ['kind', 'if_group', 'if_option', 'then_group', 'then_option']} | {'message': text(rule.get('message'), '配置条件说明', 200)})
    content = {'schema': 'rt.manufacturing/1', 'sample_rules': True, 'title': text(data.get('title'), '制造方案名称', 200),
        'source_bom_id': str(source.pk), 'source_release_id': str(source_release.pk), 'source_rows': leaves,
        'operations': operations, 'allocations': allocations, 'groups': groups, 'constraints': constraints, 'windows': []}
    if nodes:content['nodes']=nodes
    valid = 0
    for combination in itertools.product(*(group['options'] for group in groups)):
        selected = {group['key']: choice['key'] for group, choice in zip(groups, combination)}
        try:
            selection_for(content, selected)
        except ValueError:
            continue
        materialize(content, selected)
        valid += 1
    if not valid:
        raise ValueError('配置条件没有任何可满足组合')
    if plan.latest_release_id:
        old = plan.latest_release.review.iteration.content
        if vocabulary(old) != vocabulary(content):
            raise Conflict('已发布方案的配置标识固定；新配置词汇须建立明确的新制造方案')
    for window in rows(data.get('windows'), '生效区间', 100, 1):
        selected = selection_for(content, window.get('selection'))
        first = integer(window.get('first'), '起始批次/序列号')
        last = integer(window.get('last'), '结束批次/序列号')
        if first > last:
            raise ValueError('生效区间首尾颠倒')
        normalized = {'selection': selected, 'configuration_key': digest(selected), 'first': first, 'last': last}
        if any(other['configuration_key'] == normalized['configuration_key'] and other['first'] <= last and other['last'] >= first for other in content['windows']):
            raise ValueError('同一配置的生效区间重叠')
        content['windows'].append(normalized)
    return source, content

def check_windows(plan, content):
    for window in content['windows']:
        if Effectivity.objects.filter(plan=plan, configuration_key=window['configuration_key'], first__lte=window['last'], last__gte=window['first']).exclude(
                release__withdrawals__decision__approve=True).exists():
            raise Conflict('该配置的生效区间与现有制造发布重叠')

def check_review(user, review, strict=True):
    references(user, review.iteration, strict)
    if digest(review.manifest) != review.sha256 or review.manifest['content'] != review.iteration.content or review.manifest['iteration_sha256'] != review.iteration.sha256:
        raise Conflict('审批快照与制造工作内容不一致')

def editable(plan):
    if plan.head_id and PlanReview.objects.filter(iteration=plan.head, status__in=['REVIEWING', 'APPROVAL', 'APPROVED']).exists():
        raise Conflict('制造方案已送审冻结，请撤回或完成流程')

def new_content(user, plan, data):
    source, content = normalize(user, plan, data)
    number = plan.iterations.count() + 1
    iteration = PlanIteration.objects.create(plan=plan, number=number, source_bom=source, content=content, sha256=digest(content),
        author=user, reason=text(data.get('reason'), '修改依据', 1000))
    item_ids, bom_ids, candidate_ids = fixed_reference_ids(source.pk, content)
    PlanReference.objects.bulk_create([PlanReference(iteration=iteration, item_iteration_id=identity, kind='SOURCE') for identity in item_ids] +
        [PlanReference(iteration=iteration, bom_iteration_id=identity, kind='SOURCE') for identity in bom_ids] +
        [PlanReference(iteration=iteration, item_iteration_id=identity, kind='CANDIDATE') for identity in candidate_ids])
    plan.head = iteration
    plan.version += 1
    plan.save(update_fields=['head', 'version'])
    return iteration

@transaction.atomic
def create_plan(user, data):
    source = BOMIteration.objects.select_related('revision__bom__item').get(pk=data['source_bom_id'])
    require(user, 'create', source.revision.bom.item)
    axis = data.get('axis', 'LOT')
    if axis not in {'LOT', 'SERIAL'}:
        raise ValueError('生效轴须为 LOT 或 SERIAL')
    plan = Plan.objects.create(item=source.revision.bom.item, code=text(data.get('code'), '制造方案编号', 100), axis=axis, created_by=user)
    new_content(user, plan, data)
    audit(user, 'manufacturing.create', plan.pk, sample_rules=True)
    return plan

@transaction.atomic
def save_plan(user, plan_id, version, data):
    plan = Plan.objects.select_for_update().get(pk=plan_id)
    require(user, 'edit', plan.item)
    expected(plan, version)
    editable(plan)
    iteration = new_content(user, plan, data)
    audit(user, 'manufacturing.save', plan.pk, iteration=str(iteration.pk), sha256=iteration.sha256)
    return iteration

@transaction.atomic
def submit_plan(user, plan_id, version, reviewer_id, approver_id):
    plan = Plan.objects.select_for_update().get(pk=plan_id)
    require(user, 'submit', plan.item)
    expected(plan, version)
    editable(plan)
    if PlanReview.objects.filter(iteration=plan.head).exists():
        raise Conflict('此内容已经送审；须保存新工作内容后再送审')
    reviewer = User.objects.get(pk=reviewer_id)
    approver = User.objects.get(pk=approver_id)
    if approver.pk in {plan.head.author_id, user.pk} or reviewer.pk == approver.pk:
        raise ValueError('编制、审核和最终批准须按岗位分离')
    for actor, action in [(user, 'submit'), (reviewer, 'review'), (approver, 'approve')]:
        require(actor, action, plan.item)
        references(actor, plan.head)
    check_windows(plan, plan.head.content)
    manifest = {'schema': 'rt.manufacturing-review/1', 'plan_id': str(plan.pk), 'product_id': str(plan.item_id), 'axis': plan.axis,
        'iteration_id': str(plan.head_id), 'iteration_sha256': plan.head.sha256, 'content': plan.head.content,
        'previous_release_id': str(plan.latest_release_id) if plan.latest_release_id else None,
        'reviewer_id': reviewer.pk, 'approver_id': approver.pk, 'submitted_by': user.pk, 'sample_rules': True}
    review = PlanReview.objects.create(iteration=plan.head, reviewer=reviewer, approver=approver, manifest=manifest, sha256=digest(manifest))
    plan.version += 1
    plan.save(update_fields=['version'])
    audit(user, 'manufacturing.submit', plan.pk, review=str(review.pk), sha256=review.sha256)
    return review

@transaction.atomic
def decide_plan(user, review_id, approve, comment):
    # All manufacturing transitions lock the plan first, then the review.
    identity = PlanReview.objects.values_list('iteration__plan_id', flat=True).get(pk=review_id)
    plan = Plan.objects.select_for_update().get(pk=identity)
    review = PlanReview.objects.select_for_update().get(pk=review_id)
    from .handover import actor_ids
    reviewer_id,approver_id=actor_ids(review)
    stage = 'review' if reviewer_id == user.pk else 'approve' if approver_id == user.pk else None
    if stage is None:
        raise Forbidden()
    require(user, stage, plan.item)
    check_review(user, review)
    if type(approve) is not bool:
        raise ValueError('审批决定须为明确布尔值')
    old = review.decisions.filter(stage=stage).first()
    if old:
        if old.approve == approve:
            return review
        raise Conflict('审批决定不可改写')
    if plan.head_id != review.iteration_id or review.status != ('REVIEWING' if stage == 'review' else 'APPROVAL'):
        raise Conflict('未轮到此节点或工作内容已变化')
    PlanDecision.objects.create(review=review, stage=stage, approve=approve, actor=user, comment=text(comment, '审批意见', 500, not approve))
    review.status = 'REJECTED' if not approve else 'APPROVAL' if stage == 'review' else 'APPROVED'
    review.save(update_fields=['status'])
    plan.version += 1
    plan.save(update_fields=['version'])
    audit(user, 'manufacturing.decide', plan.pk, review=str(review.pk), stage=stage, approve=approve)
    return review

@transaction.atomic
def withdraw_review(user, review_id, reason):
    identity = PlanReview.objects.values_list('iteration__plan_id', flat=True).get(pk=review_id)
    plan = Plan.objects.select_for_update().get(pk=identity)
    review = PlanReview.objects.select_for_update().get(pk=review_id)
    require(user, 'submit', plan.item)
    references(user, review.iteration)
    if user.pk != review.iteration.author_id or review.status not in {'REVIEWING', 'APPROVAL', 'APPROVED'}:
        raise Conflict('当前制造审批不能撤回')
    review.status = 'CANCELLED'
    review.save(update_fields=['status'])
    plan.version += 1
    plan.save(update_fields=['version'])
    audit(user, 'manufacturing.withdraw', plan.pk, review=str(review.pk), reason=text(reason, '撤回原因', 500))
    return review

@transaction.atomic
def publish_plan(user, review_id):
    identity = PlanReview.objects.values_list('iteration__plan_id', flat=True).get(pk=review_id)
    plan = Plan.objects.select_for_update().get(pk=identity)
    review = PlanReview.objects.select_for_update().get(pk=review_id)
    require(user, 'publish', plan.item)
    lock_references(review.iteration)
    check_review(user, review)
    old = PlanRelease.objects.filter(review=review).first()
    if old:
        return old
    from .handover import independent,actors
    if not independent(user,'manufacturing',review):raise Forbidden('制造快照须由未参与编制、审批或转办的独立文控发布')
    if review.status != 'APPROVED' or plan.head_id != review.iteration_id:
        raise Conflict('必须完成当前制造快照的两级审批')
    if review.manifest['previous_release_id'] != (str(plan.latest_release_id) if plan.latest_release_id else None):
        raise Conflict('制造发布基线已变化，须重新送审')
    submitter = User.objects.get(pk=review.manifest['submitted_by'])
    reviewer,approver=actors(review)
    for actor, action in [(submitter, 'submit'), (reviewer, 'review'), (approver, 'approve')]:
        require(actor, action, plan.item)
        check_review(actor, review)
    check_windows(plan, review.iteration.content)
    blob = store(io.BytesIO(canonical({'review_id': str(review.pk), 'sha256': review.sha256, 'manifest': review.manifest})))
    release = PlanRelease.objects.create(review=review, manifest_blob=blob, actor=user)
    for position, window in enumerate(review.iteration.content['windows']):
        Effectivity.objects.create(release=release, plan=plan, position=position, **window)
    review.status = 'RELEASED'
    review.save(update_fields=['status'])
    plan.latest_release = release
    plan.version += 1
    plan.save(update_fields=['latest_release', 'version'])
    audit(user, 'manufacturing.publish', plan.pk, release=str(release.pk), sha256=review.sha256)
    return release

def blocked(release):
    return StopDecision.objects.filter(request__release=release, approve=True).exists()

def release_access(user, release, strict=True):
    require(user, 'view', release.review.iteration.plan.item)
    if strict and blocked(release):
        raise Conflict('该制造发布已撤销，停止新的查用和领用')
    if not strict and blocked(release) and not can_history(user, release.review.iteration.plan):
        raise Forbidden()
    check_review(user, release.review, strict)
    verify(release.manifest_blob)

def can_history(user, plan):
    from edm.engineering.access import can
    return can(user, 'history', plan.item)

def resolve(user, plan, data):
    require(user, 'view', plan.item)
    number = integer(data.get('unit_number'), '批次/序列号')
    count = integer(data.get('quantity', 1), '领用数量', 1000000)
    if plan.axis == 'SERIAL' and count != 1:
        raise ValueError('序列号一次只能对应一件')
    selection = data.get('selection')
    if not isinstance(selection, dict) or len(selection) > 10 or len(canonical(selection)) > 2000:
        raise ValueError('配置选择无效')
    key_hash = digest(selection)
    windows = list(plan.windows.filter(configuration_key=key_hash, first__lte=number, last__gte=number).exclude(
        release__withdrawals__decision__approve=True).select_related('release__review__iteration__plan')[:2])
    if len(windows) != 1:
        raise Conflict('没有唯一匹配的已发布制造生效区间')
    window = windows[0]
    release_access(user, window.release)
    return window, manifest_for(window, selection, number, count)

def manifest_for(window, selection, number, count):
    plan = window.plan
    if selection!=window.selection or not window.first<=number<=window.last or (plan.axis=='SERIAL' and count!=1):
        raise Conflict('批次、配置或数量与固定生效区间不匹配')
    key_hash = digest(selection)
    content = window.release.review.iteration.content
    selected = selection_for(content, selection)
    manifest = {'schema': 'rt.manufacturing-build/1', 'sample_rules': True, 'plan_id': str(plan.pk),
        'product_id': str(plan.item_id), 'product_code': plan.item.code, 'axis': plan.axis,
        'unit_number': number, 'quantity': count, 'selection': selected, 'configuration_key': key_hash,
        'release_id': str(window.release_id), 'review_sha256': window.release.review.sha256,
        'iteration_id': str(window.release.review.iteration_id), 'source_bom_id': content['source_bom_id'],
        'source_release_id': content['source_release_id'], 'window_id': window.pk,
        'first': window.first, 'last': window.last, 'operations': content['operations'],
        'materials': materialize(content, selected, count)}
    if content.get('nodes'):manifest['nodes']=content['nodes']
    return manifest

@transaction.atomic
def issue(user, plan_id, data):
    plan = Plan.objects.select_for_update().get(pk=plan_id)
    require(user, 'manufacturing_use', plan.item)
    window, manifest = resolve(user, plan, data)
    lock_references(window.release.review.iteration)
    # Refresh referenced lifecycle state after waiting for engineering row locks.
    window, manifest = resolve(user, plan, data)
    existing = BuildBaseline.objects.filter(plan=plan, configuration_key=manifest['configuration_key'], unit_number=manifest['unit_number']).first()
    if existing:
        if existing.sha256 != digest(manifest):
            raise Conflict('该批次/序列号已有固定领用基线，不能改变数量或悄悄换版')
        return existing
    baseline = BuildBaseline.objects.create(plan=plan, window=window, configuration_key=manifest['configuration_key'],
        unit_number=manifest['unit_number'], quantity=manifest['quantity'], manifest=manifest, sha256=digest(manifest), actor=user)
    audit(user, 'manufacturing.issue', plan.pk, baseline=str(baseline.pk), release=str(window.release_id), sha256=baseline.sha256)
    return baseline

@transaction.atomic
def request_stop(user, release_id, approver_id, reason):
    identity = PlanRelease.objects.values_list('review__iteration__plan_id', flat=True).get(pk=release_id)
    plan = Plan.objects.select_for_update().get(pk=identity)
    release = PlanRelease.objects.get(pk=release_id)
    require(user, 'void', plan.item)
    release_access(user, release)
    approver = User.objects.get(pk=approver_id)
    require(approver, 'approve', plan.item)
    release_access(approver, release)
    if user.pk == approver.pk:
        raise ValueError('撤销申请人与批准人须分离')
    reason = text(reason, '撤销原因', 1000)
    manifest = {'release_id': str(release.pk), 'review_sha256': release.review.sha256,
        'reason': reason, 'approver_id': approver.pk}
    request = StopRequest.objects.create(release=release, requester=user, approver=approver,
        reason=reason, manifest=manifest, sha256=digest(manifest))
    audit(user, 'manufacturing.stop.request', plan.pk, request=str(request.pk))
    return request

@transaction.atomic
def decide_stop(user, request_id, approve, comment):
    identity = StopRequest.objects.values_list('release__review__iteration__plan_id', flat=True).get(pk=request_id)
    plan = Plan.objects.select_for_update().get(pk=identity)
    request = StopRequest.objects.get(pk=request_id)
    require(user, 'approve', plan.item)
    require(request.requester, 'void', plan.item)
    from .handover import actor_ids
    if user.pk != actor_ids(request)[1]:
        raise Forbidden()
    release_access(user, request.release, strict=False)
    if type(approve) is not bool or digest(request.manifest) != request.sha256:
        raise ValueError('撤销决定或快照无效')
    old = StopDecision.objects.filter(request=request).first()
    if old:
        if old.approve == approve:
            return old
        raise Conflict('撤销决定不可改写')
    decision = StopDecision.objects.create(request=request, actor=user, approve=approve, comment=text(comment, '撤销意见', 500))
    audit(user, 'manufacturing.stop.decide', plan.pk, request=str(request.pk), approve=approve)
    return decision
