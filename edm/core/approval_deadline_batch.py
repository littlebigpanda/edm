"""Preview and apply current-stage deadlines on independent approvals started by the caller."""
from uuid import uuid4

from django.core import signing
from django.db import transaction

from . import approval_deadlines as deadlines
from . import flow_tracking as flows
from .document_bundles import actor
from .flow_handover import current_version
from .models import Approval, AuditEvent, Document
from .services import Conflict, Forbidden, audit

SALT = 'edm.approval.deadline.batch.v1'
MAX_ITEMS = 30
PREVIEW_SECONDS = 900
AUDIT_ACTION = 'approval.deadline.batch'


def selection(items):
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError('请勾选本页 1—30 条单图审批')
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {'id', 'stage', 'snapshot_hash', 'version', 'assignment_version'}:
            raise ValueError('请刷新列表后重新选择审批')
        if any(type(item[k]) is not int or not 0 <= item[k] < 2**63 for k in ('id', 'version', 'assignment_version')):
            raise ValueError('审批编号或版本无效')
        if not item['id'] or item['id'] in seen or item['stage'] not in deadlines.STAGES:
            raise ValueError('审批重复或环节无效')
        if not isinstance(item['snapshot_hash'], str) or len(item['snapshot_hash']) != 64:
            raise ValueError('审批快照标识无效')
        seen.add(item['id'])
    return items


def authorize(user, approvals):
    for obj in approvals:
        if 'engineering' in obj.snapshot.manifest or not deadlines.may_manage(user, obj):
            raise Forbidden()


def load(user, refs, *, lock=False):
    query = Approval.objects.filter(pk__in=[r['id'] for r in refs], change_binding__isnull=True,
                                    snapshot__manifest__workflow__submitted_by=user.pk)
    if lock:
        # Single-date changes and approval decisions lock the document before its approval.
        doc_ids = query.values('snapshot__iteration__revision__document_id')
        list(Document.objects.filter(pk__in=doc_ids).order_by('pk').select_for_update().values_list('pk', flat=True))
        query = query.select_for_update(of=('self',))
    approvals = {a.pk: a for a in query.select_related('snapshot__iteration__revision__document', 'snapshot__release').order_by('pk')}
    if len(approvals) != len(refs):
        raise Forbidden()
    ordered = [approvals[r['id']] for r in refs]
    authorize(user, ordered)
    return ordered


def plan(approvals, refs, day, *, mode):
    rows = []
    for obj, ref in zip(approvals, refs):
        if (flows.state('document', obj) != ref['stage'] or obj.snapshot.sha256 != ref['snapshot_hash']
                or current_version('document', obj) != ref['assignment_version']):
            raise Conflict('所选审批的环节或处理人已变化，请刷新后重新勾选')
        latest = obj.deadline_events.filter(stage=obj.status).order_by('-pk').first()
        old_day = latest.due_on if latest else None
        if (old_day is not None) != (mode != 'fill') or (latest.pk if latest else 0) != ref['version']:
            raise Conflict('所选审批的办理期限已调整，请刷新后重新勾选')
        row = {'id': obj.pk, 'code': obj.snapshot.iteration.revision.document.code, 'stage': obj.status,
               'stage_label': flows.LABELS[obj.status], 'due_on': day.isoformat() if day else None}
        if mode != 'fill':
            row['old_due_on'] = old_day.isoformat()
        rows.append(row)
    return rows


def preview(user, data):
    if not isinstance(data, dict):
        raise ValueError('期限预览请求无效')
    mode = data.get('mode', 'fill')
    fields = {'fill': {'items', 'due_on'}, 'adjust': {'items', 'due_on', 'mode', 'reason'},
              'clear': {'items', 'mode', 'reason'}}
    if not isinstance(mode, str) or mode not in fields or set(data) != fields[mode]:
        raise ValueError('请核对所选期限操作、日期和原因')
    reason = None
    if mode != 'fill':
        reason = deadlines.adjustment_reason(data['reason'], '清除' if mode == 'clear' else '调整')
    refs = selection(data['items'])
    day = deadlines.parse_day(data.get('due_on'))
    if mode != 'clear' and day is None:
        raise ValueError('请选择新办理期限')
    user = actor(user)
    approvals = load(user, refs)
    rows = plan(approvals, refs, day, mode=mode)
    authorize(actor(user), approvals)
    claim = {'user': user.pk, 'batch': str(uuid4()), 'refs': refs, 'due_on': day.isoformat() if day else None,
             'mode': mode, 'rows': rows}
    if mode != 'fill':
        claim['reason'] = reason
    result = {'items': rows, 'token': signing.dumps(claim, salt=SALT, compress=True)}
    if mode != 'fill':
        result.update(reason=reason, changed_count=sum(row['old_due_on'] != row['due_on'] for row in rows))
    return result


@transaction.atomic
def commit(user, data):
    if not isinstance(data, dict) or set(data) != {'token'} or not isinstance(data['token'], str) or len(data['token']) > 65536:
        raise ValueError('请先预览本次办理期限')
    try:
        claim = signing.loads(data['token'], salt=SALT, max_age=PREVIEW_SECONDS)
    except signing.BadSignature:
        raise Conflict('期限预览已过期或无效，请重新预览') from None
    user = actor(user)
    if user.pk != claim['user']:
        raise Forbidden()
    approvals = load(user, claim['refs'], lock=True)
    receipt = AuditEvent.objects.filter(actor=user, action=AUDIT_ACTION, object_id=claim['batch']).first()
    if receipt:
        return {'updated': receipt.detail['updated'], 'replayed': True}
    day = deadlines.parse_day(claim['due_on'])
    mode = claim.get('mode', 'fill')
    rows = plan(approvals, claim['refs'], day, mode=mode)
    if rows != claim['rows']:
        raise Conflict('图纸信息已变化，请重新预览')
    reason = claim.get('reason', '批量补设当前环节办理期限')
    events = [deadlines.record(user, obj, obj.status, day, reason).pk for obj, row in zip(approvals, rows)
              if row.get('old_due_on') != row['due_on']]
    if not events:
        raise ValueError('所选审批的期限均与新期限相同')
    authorize(actor(user), approvals)
    audit(user, AUDIT_ACTION, claim['batch'], mode=mode, updated=len(events), event_ids=events)
    return {'updated': len(events), 'replayed': False}
