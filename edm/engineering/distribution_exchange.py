"""Preview and atomically recall stopped drawing issues, optionally sending current PDFs."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
from uuid import UUID, uuid4

from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from edm.core.document_bundles import actor
from edm.core.models import AuditEvent, Document
from edm.core.services import Conflict, Forbidden, audit, canonical

from . import distribution as service, distribution_state as lifecycle
from .access import read_permissions
from .catalog import text
from .distribution_deadlines import change, due_date
from .distribution_tracking import drawing_summary
from .models import ControlledCopy, Distribution, DistributionExchange, DistributionRecipient, PaperCopy

SALT = 'edm.drawing-distribution.exchange.v1'
MAX_AGE = 900
MAX_ISSUES = 25
MAX_RECIPIENTS = 100
ACTION = 'distribution.exchange'


def digest(data):
    return sha256(canonical(data)).hexdigest()


def source_ids(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ISSUES:
        raise ValueError('请勾选 1 至 25 份停用或到期的图纸分发单')
    ids = sorted(str(UUID(str(i))) for i in raw)
    if len(ids) != len(set(ids)):
        raise ValueError('请勿重复勾选同一份分发单')
    return ids


def load(user, ids, *, lock=False):
    values = Distribution.objects.filter(pk__in=ids, document_release__isnull=False)
    if lock:
        # Publish and all drawing distribution writes use document before distribution.
        docs = values.values_list('document_release__revision__document_id', flat=True)
        list(Document.objects.select_for_update().filter(pk__in=docs).order_by('pk'))
        list(values.select_for_update().order_by('pk'))
        user = actor(user)
    rows = list(lifecycle.annotated(values).select_related(
        'document_release__revision__document__current_release__snapshot__iteration__revision__document__scope',
        'document_release__revision__document__current_release__revision',
        'document_release__snapshot__iteration__revision__document__scope',
        'document_release__revision__document__scope'
    ).prefetch_related('recipients__user__profile', 'receipts', 'deadline_events').order_by('pk'))
    if len(rows) != len(ids):
        raise Forbidden()
    for row in rows:
        service.issuer(user, row)
        service.metadata_access(user, row)
    return rows


def paper_progress(ids):
    """Electronic confirmation must never close a numbered physical handover."""
    counts = Counter()
    for copy in PaperCopy.objects.filter(member__distribution_id__in=ids).select_related('member').prefetch_related('events'):
        last = max(copy.events.all(), key=lambda e: e.pk, default=None)
        if last and last.stage in ('ISSUED', 'SIGNED'):
            counts[(copy.member.distribution_id, 'out')] += 1
        elif not last:
            counts[(copy.member.distribution_id, 'registered')] += 1
    return counts


def available_target(user, row, now):
    doc = row.document_release.revision.document
    target = doc.current_release
    if row.expires and row.expires <= now:
        return None, '已到期，只可回收。如需延长使用，请另建分发'
    if not target or target.pk == row.document_release_id or target.revision.status != 'RELEASED':
        return None, '没有可换发的当前正式版'
    drawing = drawing_summary(user, target)
    if not drawing or not drawing['current'] or not drawing['pdf_names']:
        return None, '当前没有可分发的正式 PDF'
    return {**drawing, 'id': str(target.pk), 'snapshot_sha256': target.snapshot.sha256}, ''


def options(user, rows):
    now = timezone.now()
    if any(row.status != 'ACTIVE' or lifecycle.state(row, now) not in ('EXPIRED', 'STOPPED') for row in rows):
        raise Conflict('选中的分发单已被回收或仍在使用，请刷新后只选择停用、到期的图纸分发单')
    if sum(len(r.recipients.all()) for r in rows) > MAX_RECIPIENTS:
        raise ValueError('每次最多核对 100 人次，请减少勾选的分发单')
    ids = [row.pk for row in rows]
    paper = paper_progress(ids)
    prepared = {(item['distribution_id'], item['actor_id']): item['total']
                for item in ControlledCopy.objects.filter(distribution_id__in=ids)
                .values('distribution_id', 'actor_id').annotate(total=Count('pk'))}
    targets = {row.document_release.revision.document.current_release_id for row in rows}
    issued = set(DistributionRecipient.objects.filter(
        distribution__document_release_id__in=targets, distribution__status='ACTIVE'
    ).filter(Q(distribution__expires__isnull=True) | Q(distribution__expires__gt=now))
                 .values_list('distribution__document_release_id', 'user_id'))
    result = []
    for row in rows:
        doc = row.document_release.revision.document
        target, blocked = available_target(user, row, now)
        recipients = []
        signed = {item.actor_id for item in row.receipts.all() if item.stage == 'RECEIVED'}
        for member in sorted(row.recipients.all(), key=lambda m: m.user_id):
            reason = blocked or service.receiver_restriction(member.user, doc)
            if not reason and (doc.current_release_id, member.user_id) in issued:
                reason = '已有本版的有效分发单'
            recipients.append({'id': member.user_id, 'username': member.user.username,
                               'received': member.user_id in signed, 'blocked': reason,
                               'copies': prepared.get((row.pk, member.user_id), 0)})
        result.append({
            'source_id': str(row.pk), 'title': row.title,
            'source': drawing_summary(user, row.document_release),
            'basis_label': lifecycle.BASIS_LABELS[row.basis],
            'status': lifecycle.state(row, now),
            'expires': row.expires.isoformat() if row.expires else None,
            'deadline_version': max((e.number for e in row.deadline_events.all()), default=0),
            'target': target, 'blocked': blocked, 'recipients': recipients,
            'paper_out': paper[(row.pk, 'out')], 'paper_registered': paper[(row.pk, 'registered')],
        })
    return result


def snapshot(user, ids):
    with read_permissions():
        user = actor(user)
        return options(user, load(user, ids))


def assess(user, data):
    if not isinstance(data, dict) or set(data) != {'source_ids'}:
        raise ValueError('请选择要处理的分发单')
    ids = source_ids(data['source_ids'])
    rows = snapshot(user, ids)
    if rows != snapshot(user, ids):
        raise Conflict('分发依据、接收范围或权限已变化，请重新核对')
    return {'items': rows, 'state_sha256': digest(rows)}


def parse(data):
    fields = {'items', 'reason', 'return_due_on', 'receive_due_on', 'state_sha256'}
    if not isinstance(data, dict) or set(data) != fields or not isinstance(data['items'], list):
        raise ValueError('请核对回收和换发选项')
    if not 1 <= len(data['items']) <= MAX_ISSUES:
        raise ValueError('请选择 1 至 25 份分发单')
    items = {}
    for row in data['items']:
        if not isinstance(row, dict) or set(row) != {'source_id', 'recipient_ids'}:
            raise ValueError('每份原单都须确认换发对象，仅回收时留空')
        recipients = row['recipient_ids']
        if (not isinstance(recipients, list) or len(recipients) > MAX_RECIPIENTS
                or any(type(i) is not int or i <= 0 for i in recipients)
                or len(set(recipients)) != len(recipients)):
            raise ValueError('接收人必须是原单中不同的账号')
        items[str(UUID(str(row['source_id'])))] = sorted(recipients)
    ids = source_ids([row['source_id'] for row in data['items']])
    reason = text(data['reason'], '办理依据', 500)
    dates = {k: due_date(data[k]) for k in ['receive_due_on', 'return_due_on']}
    if dates['receive_due_on'] and not any(items.values()):
        raise ValueError('仅回收时请留空新单签收期限')
    return {'selection': {pk: items[pk] for pk in ids}, 'reason': reason,
            'state_sha256': data['state_sha256'],
            **{k: v.isoformat() if v else None for k, v in dates.items()}}


def validate(request, rows):
    due_date(request['return_due_on'])
    receive_by = due_date(request['receive_due_on'])
    if digest(rows) != request['state_sha256']:
        raise Conflict('图纸、分发、收件人或权限发生变化，请重新核对')
    seen = set()
    for row in rows:
        chosen = request['selection'][row['source_id']]
        if not chosen:
            continue
        allowed = {m['id'] for m in row['recipients'] if not m['blocked']}
        if not row['target'] or not set(chosen) <= allowed:
            raise Conflict('只能向原单中仍有权限、尚未收到当前版的接收人换发')
        if (request['receive_due_on'] and row['expires'] and
                timezone.localdate(datetime.fromisoformat(row['expires'])) < receive_by):
            raise ValueError('新单签收期限不能晚于原单到期日')
        for target in chosen:
            pair = (row['target']['id'], target)
            if pair in seen:
                raise Conflict('多份旧单选中了相同图纸的同一接收人，请只在其中一份换发')
            seen.add(pair)


def preview(user, data):
    request = parse(data)
    ids = list(request['selection'])
    rows = snapshot(user, ids)
    validate(request, rows)
    if rows != snapshot(user, ids):
        raise Conflict('预览期间分发依据或权限已变化，请重新核对')
    token = signing.dumps({'actor': user.pk, 'key': str(uuid4()), 'request': request},
                          salt=SALT, compress=True)
    for row in rows:
        row['recipient_ids'] = request['selection'][row['source_id']]
    return {'items': rows, 'reason': request['reason'], 'receive_due_on': request['receive_due_on'],
            'return_due_on': request['return_due_on'], 'token': token, 'valid_seconds': MAX_AGE}


def issue_one(user, row, request):
    recipients = request['selection'][str(row.pk)]
    service.revoke_distribution(user, row.pk, request['reason'])
    if request['return_due_on']:
        change(user, row.pk, {'stage': 'RETURNED', 'due_on': request['return_due_on'],
                              'reason': request['reason'], 'key': str(uuid4()),
                              'expected_version': max((e.number for e in row.deadline_events.all()), default=0)})
    new = None
    if recipients:
        doc = row.document_release.revision.document
        release = doc.current_release
        new = service.create_distribution(user, {
            'document_release_id': str(release.pk),
            'title': f'{doc.code} · {release.revision.label}.{release.snapshot.iteration.number} 换发',
            'reason': request['reason'], 'recipient_ids': recipients,
            'expires': row.expires.isoformat() if row.expires else None,
            'receive_due_on': request['receive_due_on'],
        })
    return {'source_id': str(row.pk), 'source_release': str(row.document_release_id),
            'replacement_id': str(new.pk) if new else None,
            'replacement_release': str(new.document_release_id) if new else None,
            'recipient_ids': recipients}


def receipt(user, event, *, recheck=False):
    result = event.detail['rows']
    # Even a replay is scoped to the entire batch. No historical file access is conferred.
    with read_permissions():
        user = actor(user)
        ids = [r[k] for r in result for k in ('source_id', 'replacement_id') if r[k]]
        by_id = {str(row.pk): row for row in load(user, ids)}
        for record in result:
            source = by_id[record['source_id']]
            if source.status != 'RECALLED':
                raise Conflict('回收记录不完整，请核对原单')
            if not record['replacement_id']:
                continue
            new = by_id[record['replacement_id']]
            members = list(new.recipients.all())
            if sorted(m.user_id for m in members) != record['recipient_ids']:
                raise Conflict('换发接收范围不一致')
            if recheck:
                lifecycle.require_open(new)
                service.files_for(user, new, verify_bytes=False)
                for item in members:
                    if service.receiver_restriction(item.user, new.document_release.revision.document):
                        raise Conflict('接收账号或授权发生变化，整批未提交')
                    service.files_for(item.user, new, verify_bytes=False)
    return {'items': result, 'recalled': len(result),
            'issued': sum(bool(r['replacement_id']) for r in result),
            'deliveries': sum(len(r['recipient_ids']) for r in result)}


@transaction.atomic
def commit(user, data):
    if not isinstance(data, dict) or set(data) != {'token'} or not isinstance(data['token'], str) or len(data['token']) > 32768:
        raise ValueError('请先核对换发预览')
    try:
        payload = signing.loads(data['token'], salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:
        raise Conflict('换发预览已失效，请重新核对') from None
    if user.pk != payload['actor']:
        raise Forbidden()
    request = payload['request']
    ids = list(request['selection'])
    rows = load(actor(user), ids, lock=True)
    previous = AuditEvent.objects.filter(action=ACTION, object_id=payload['key'], actor=user).first()
    if previous:
        if previous.detail['request_sha256'] != digest(request):
            raise Conflict('办理回执与预览不一致')
        return receipt(user, previous)
    user = actor(user)
    validate(request, options(user, rows))
    result = [issue_one(user, row, request) for row in rows]
    event = audit(user, ACTION, payload['key'], request_sha256=digest(request), rows=result,
                  state_sha256=request['state_sha256'], reason=request['reason'],
                  receive_due_on=request['receive_due_on'], return_due_on=request['return_due_on'])
    DistributionExchange.objects.bulk_create([
        DistributionExchange(source_id=r['source_id'], replacement_id=r['replacement_id'], audit=event)
        for r in result])
    return receipt(user, event, recheck=True)


def inspect():
    """Validate immutable replacement links without imposing today's permissions on history."""
    errors = []
    count = 0
    for event in AuditEvent.objects.filter(action=ACTION).prefetch_related(
            'distribution_exchanges__source__recipients', 'distribution_exchanges__replacement__recipients').iterator(chunk_size=50):
        rows = event.detail.get('rows', [])
        saved = {r['source_id']: r for r in rows}
        links = list(event.distribution_exchanges.all())
        count += len(links)
        if not links or len(links) != len(rows):
            errors.append({'distribution_exchange': event.pk, 'error': 'incomplete set'})
        request = {'selection': {s: r['recipient_ids'] for s, r in saved.items()},
                   **{k: event.detail.get(k) for k in ('state_sha256', 'reason', 'receive_due_on', 'return_due_on')}}
        if digest(request) != event.detail.get('request_sha256'):
            errors.append({'distribution_exchange': event.pk, 'error': 'request mismatch'})
        for link in links:
            source, new = link.source, link.replacement
            expected = saved.get(str(source.pk))
            ids = sorted(m.user_id for m in new.recipients.all()) if new else []
            if (not expected or source.status != 'RECALLED' or expected['source_release'] != str(source.document_release_id)
                    or expected['replacement_id'] != (str(new.pk) if new else None)
                    or expected['replacement_release'] != (str(new.document_release_id) if new else None)
                    or expected['recipient_ids'] != ids or not set(ids) <= {m.user_id for m in source.recipients.all()}
                    or (new and (source.expires != new.expires or event.actor_id != new.created_by_id
                                 or new.document_release.revision.document_id != source.document_release.revision.document_id))):
                errors.append({'distribution_exchange': event.pk, 'error': 'source or recipient mismatch'})
    return {'exchanges': count, 'errors': errors}
