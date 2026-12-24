"""Scoped template proposals. An approval publishes the exact submitted geometry and field rules."""
from django.db import transaction
from django.db.models import Q

from ..models import Scope, TitleStandard, TitleStandardAction as Action, TitleStandardRevision
from ..services import Conflict, Forbidden, audit
from . import standards
from .schema import number
from .service import clean_text, identifier, object_data

PAGE_SIZE = 20
DECISIONS = ('APPROVE', 'RETURN', 'WITHDRAW')


def proof(entry):
    return standards.digest([str(entry.pk), entry.company_id, entry.scope_id, entry.actor_id, entry.kind,
        entry.policy_number, str(entry.standard_id or ''), str(entry.request_id or ''), entry.revision_id,
        entry.content, entry.reason, str(entry.key), entry.request_hash])


def checked(entry):
    if entry.sha256 != proof(entry):
        raise Conflict('复核记录校验失败，请联系管理员')
    return entry.content


def trace(revision):
    event = getattr(revision, 'approval', None)
    if event is None:
        return None
    if checked(event).get('revision_hash') != revision.sha256:
        raise Conflict('模板和复核凭据不一致')
    return {'actor': event.actor.username, 'at': event.created_at.isoformat(), 'reason': event.reason,
            'request': str(event.request_id), 'sha256': event.sha256}


def attach_policies(user, allowed):
    policies = Action.objects.filter(company_id=user.profile.company_id, scope_id__in=allowed,
        kind='POLICY').order_by('scope_id', '-policy_number').distinct('scope_id').select_related('actor')
    for room in allowed.values():
        room.update(review_required=False, policy_version=0)
    for item in policies:
        room = allowed[item.scope_id]
        room.update(review_required=checked(item)['required'], policy_version=item.policy_number,
                    policy_at=item.created_at.isoformat(), policy_by=item.actor.username)


def receipt(event):
    checked(event)
    result = {'event': str(event.pk), 'action': event.kind, 'scope': event.scope_id, 'proof': event.sha256}
    if event.kind=='POLICY':
        result.update(policy_version=event.policy_number, review_required=event.content['required'])
    elif event.kind=='SUBMIT':
        result.update(submitted=True, proposal=str(event.pk))
    else:
        result.update(proposal=str(event.request_id))
        if event.revision_id:
            result.update(id=str(event.standard_id), version=event.revision.number)
    return result


def replay(user, key, fingerprint, where, kind):
    prior = Action.objects.filter(actor=user, key=key).select_related('revision').first()
    if prior:
        if (prior.kind!=kind or prior.scope_id!=where or prior.company_id!=user.profile.company_id
                or prior.request_hash!=fingerprint):
            raise Conflict('操作标识已使用，请刷新后重新核对')
        return receipt(prior)


def append_event(user, scope_id, kind, reason, key, fingerprint, content, **extra):
    event = Action(company_id=user.profile.company_id, scope_id=scope_id, actor=user, kind=kind,
        reason=reason, key=key, request_hash=fingerprint, content=content, **extra)
    event.sha256 = proof(event)
    event.save(force_insert=True)
    audit(user, 'title.standard.review.'+kind.lower(), event.pk, scope=scope_id,
          request=str(event.request_id or ''), sha256=event.sha256)
    return receipt(event)


def check_pending(user, standard, content):
    pending = Action.objects.filter(kind='SUBMIT', decision__isnull=True, company_id=user.profile.company_id,
                                    scope_id=standard.scope_id)
    for item in pending:
        if item.standard_id==standard.pk or standards.label(checked(item)['template']['name'])==standards.label(content['name']):
            raise Conflict('该模板或名称已有待复核申请，请先办理、撤回或更换名称')
    if pending.count() >= 100:
        raise Conflict('该资料区待复核申请已达 100 项，请先处理已有申请')


def submit(user, standard, operation, content, version, base_hash, restore, reason, key, fingerprint, policy):
    detail = {'operation': operation, 'template': content, 'base_version': version-1,
              'base_hash': base_hash, 'restore': restore, 'policy_version': policy}
    result = append_event(user, standard.scope_id, 'SUBMIT', reason, key, fingerprint, detail,
                          standard=None if operation=='create' else standard)
    fresh, allowed = standards.rights(user)
    standards._require_change(fresh, allowed, standard)
    if operation=='create' and not allowed[standard.scope_id]['use']:
        raise Forbidden()
    return result


def authorized(user, where, operation):
    user, rooms = standards.rights(user)
    room = rooms.get(where)
    if not room or (operation=='POLICY' and not room['can_configure']) or (
            operation in ('APPROVE','RETURN') and not room['can_review']):
        raise Forbidden()
    return user, rooms


def pending_target(entry):
    """Re-read the author's active authority. A rights change never grants a new transfer."""
    author, rooms = standards.rights(entry.actor)
    where = entry.scope_id
    if where not in rooms or entry.company_id!=author.profile.company_id:
        raise Forbidden()
    data = checked(entry)
    if entry.standard_id:
        standard = TitleStandard.objects.select_for_update().get(pk=entry.standard_id,
                company_id=entry.company_id, scope_id=where)
        standards._require_change(author, rooms, standard)
        last = standard.revisions.order_by('-number').first()
        if not last or last.number!=data['base_version'] or last.sha256!=data['base_hash']:
            raise Conflict('原模板已变化，不能按旧申请生效。请退回并重新提交')
        standards.checked_content(last)
    else:
        if not rooms[where]['use']:
            raise Forbidden()
        if TitleStandard.objects.filter(scope_id=where,company_id=entry.company_id).count() >= 100:
            raise Conflict('该资料区企业模板数量已达上限')
        standard = TitleStandard(company_id=entry.company_id, scope_id=where, creator=author)
    standards.check_name(author, standard, data['template'])
    return author, standard


@transaction.atomic
def change(user, data):
    op = object_data(data).get('action')
    if op not in (*DECISIONS, 'POLICY'):
        raise ValueError('未知复核操作')
    suffix = {'required','version'} if op=='POLICY' else {'proposal','proof'}
    if set(data)!={'scope','action','key','reason'} | suffix:
        raise ValueError('请核对本次操作的范围和依据')
    where = number(data['scope'], 1, 2147483647, '资料区')
    key = identifier(data['key'])
    reason = clean_text(data['reason'], '办理依据', 500)
    fingerprint = standards.digest(data)
    authorized(user, where, op)
    Scope.objects.select_for_update().get(pk=where)
    user, rooms = authorized(user, where, op)
    prior = replay(user, key, fingerprint, where, op)
    if prior:
        return prior
    if TitleStandardRevision.objects.filter(actor=user, key=key).exists():
        raise Conflict('操作标识已使用')
    if op=='POLICY':
        attach_policies(user, rooms)
        room = rooms[where]
        if type(data['version']) is not int or data['version']!=room['policy_version']:
            raise Conflict('复核要求已变化，请重新确认')
        required = data['required']
        if type(required) is not bool or required==room['review_required']:
            raise ValueError('请明确变更复核要求')
        result = append_event(user, where, op, reason, key, fingerprint, {'required':required},
                              policy_number=room['policy_version']+1)
    else:
        item = Action.objects.select_for_update(of=('self',)).select_related('actor').get(
            pk=identifier(data['proposal']), scope_id=where, company_id=user.profile.company_id, kind='SUBMIT')
        if (op=='WITHDRAW') != (item.actor_id==user.pk):
            raise Forbidden()
        proposal = checked(item)
        if data['proof']!=item.sha256 or Action.objects.filter(request=item).exists():
            raise Conflict('申请已办理或核对依据不符，请刷新')
        standard_id = item.standard_id
        revision = None
        if op=='APPROVE':
            try:
                author, standard = pending_target(item)
            except Forbidden:
                raise Conflict('提交人已不具备该资料区的模板权限，请退回申请') from None
            revision = standards.publish(author, standard, proposal['base_version']+1, proposal['template'],
                item.reason, item.key, item.request_hash, proposal['operation'])
            standard_id = standard.pk
        result = append_event(user, where, op, reason, key, fingerprint,
            {'request_hash': item.sha256, 'revision_hash': revision.sha256 if revision else ''},
            request=item, standard_id=standard_id, revision=revision)
    if op=='APPROVE':
        author, author_rooms = standards.rights(author)
        standards._require_change(author, author_rooms, standard)
        if proposal['operation']=='create' and not author_rooms[where]['use']:
            raise Forbidden()
    fresh, _ = authorized(user, where, op)
    if fresh.profile.company_id!=user.profile.company_id:
        raise Forbidden()
    return result


def _listing(user, mode, page, scope_id):
    user, rooms = standards.rights(user)
    visible = {k:r for k,r in rooms.items() if scope_id is None or k==scope_id}
    if scope_id and not visible:
        raise Forbidden()
    reviewers = [k for k,r in visible.items() if r['can_review']]
    entries = Action.objects.filter(scope_id__in=visible, company_id=user.profile.company_id)
    eligible = entries.filter(Q(actor=user) | Q(scope_id__in=reviewers), kind='SUBMIT')
    pending = eligible.filter(decision__isnull=True)
    counts = {'waiting':pending.exclude(actor=user).count(), 'mine':pending.filter(actor=user).count(),
              'done':eligible.filter(decision__isnull=False).count(), 'policy':entries.filter(kind='POLICY').count()}
    if mode=='policy':
        chosen = entries.filter(kind='POLICY')
    elif mode=='mine':
        chosen = pending.filter(actor=user)
    elif mode=='done':
        chosen = eligible.filter(decision__isnull=False)
    else:
        chosen = pending.exclude(actor=user)
    pages = max(1, (counts[mode]+PAGE_SIZE-1)//PAGE_SIZE)
    page = min(pages, page)
    order = '-decision__created_at' if mode=='done' else '-created_at'
    chosen = chosen.select_related('actor','decision__actor','decision__revision').order_by(order,'-pk')
    batch = list(chosen[(page-1)*PAGE_SIZE:page*PAGE_SIZE])
    ids = [r.standard_id for r in batch if r.standard_id]
    latest = {r.standard_id:r for r in standards.latest(user, visible).filter(standard_id__in=ids)}
    anchors = {(v.standard_id, v.number):v for v in TitleStandardRevision.objects.filter(
        standard_id__in=ids, number__in={r.content.get('base_version') for r in batch if r.standard_id})}
    rows = []
    for item in batch:
        content = checked(item)
        row = {'id':str(item.pk),'scope':item.scope_id,'scope_name':rooms[item.scope_id]['name'],
               'proof':item.sha256,'reason':item.reason,'actor':item.actor.username,'at':item.created_at.isoformat()}
        if mode=='policy':
            row.update(version=item.policy_number, required=content['required'])
        else:
            base = None
            stale = False
            if item.standard_id:
                old = anchors.get((item.standard_id,content['base_version']))
                current = latest.get(item.standard_id)
                if not old or old.sha256!=content['base_hash'] or not current:
                    raise Conflict('找不到原模板版本，请联系管理员')
                base = standards.checked_content(old)
                stale = current.sha256!=old.sha256
            answer = getattr(item,'decision',None)
            result = None
            if answer:
                if checked(answer)['request_hash']!=item.sha256:
                    raise Conflict('复核记录与申请不匹配')
                result = {'action':answer.kind,'actor':answer.actor.username,'at':answer.created_at.isoformat(),
                          'reason':answer.reason, 'version':answer.revision.number if answer.revision_id else None}
            row.update(**content,base=base,stale=stale and not answer,
                       own=item.actor_id==user.pk, decision=result)
        rows.append(row)
    return {'counts':counts, 'page':page, 'pages':pages, 'mode':mode, 'scope':scope_id, 'items':rows}


def listing(user, params):
    if set(params)-{'mode','page','scope'} or hasattr(params,'getlist') and any(
            len(params.getlist(k))!=1 for k in params):
        raise ValueError('请核对模板复核查询条件')
    mode = params.get('mode','waiting')
    if mode not in ('waiting','mine','done','policy'):
        raise ValueError('复核范围无效')
    page = number(params.get('page',1),1,100000,'页码')
    scope_id = number(params['scope'],1,2147483647,'资料区') if 'scope' in params else None
    result = _listing(user,mode,page,scope_id)
    if result!=_listing(user,mode,page,scope_id):
        raise Conflict('复核清单或权限已变化，请刷新')
    return result


def inspect_actions():
    from .schema import configuration
    errors=[]
    counts={'POLICY':0,'SUBMIT':0,'APPROVE':0,'RETURN':0,'WITHDRAW':0}
    policies={}
    for item in Action.objects.select_related('request','revision','standard').order_by(
            'company_id','scope_id','policy_number','created_at').iterator():
        try:
            counts[item.kind]+=1
            content=checked(item)
            if item.standard_id and (item.standard.company_id,item.standard.scope_id)!=(item.company_id,item.scope_id):
                raise ValueError()
            if item.kind=='POLICY':
                k=item.company_id,item.scope_id
                old=policies.get(k,(0,False))
                if (item.policy_number!=old[0]+1 or type(content['required']) is not bool
                        or content['required']==old[1]):
                    raise ValueError()
                policies[k]=(item.policy_number,content['required'])
            elif item.kind=='SUBMIT':
                data=content['template']
                if configuration(data['config'],layout=True)!=data['config'] or standards.required_fields(data['required'])!=data['required']:
                    raise ValueError()
                if item.standard_id:
                    if not item.standard.revisions.filter(number=content['base_version'],sha256=content['base_hash']).exists():
                        raise ValueError()
                elif content['operation']!='create' or content['base_version'] or content['base_hash']:
                    raise ValueError()
            else:
                p=item.request
                if (not p or content['request_hash']!=p.sha256 or (item.kind=='WITHDRAW')!=(p.actor_id==item.actor_id)
                        or (item.scope_id,item.company_id)!=(p.scope_id,p.company_id)):
                    raise ValueError()
                if item.kind=='APPROVE':
                    rev=item.revision
                    if (not rev or rev.standard_id!=item.standard_id or rev.actor_id!=p.actor_id
                        or rev.content!=p.content['template'] or rev.number!=p.content['base_version']+1
                        or rev.key!=p.key or rev.request_hash!=p.request_hash or rev.sha256!=content['revision_hash']):
                        raise ValueError()
        except (TypeError,ValueError,KeyError,AttributeError,Conflict):
            errors.append({'title_standard_action':str(item.pk),'error':'template approval evidence mismatch'})
    return {'template_actions':sum(counts.values()),'template_approvals':counts['APPROVE'],
        'template_requests_open':counts['SUBMIT']-sum(counts[k] for k in DECISIONS),'errors':errors}
