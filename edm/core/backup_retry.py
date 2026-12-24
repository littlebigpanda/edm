"""Construct a new, narrowly scoped job from a server-side failure log.

The caller authenticates the current administrator, rechecks under backup_center.LOCK
and persists the job before releasing the lock. The executor still checks credentials,
the on-disk manifest and current mount identity before touching any backup bytes.
"""
import hashlib
import json
import re

from . import backup_center as b


POINT_ACTIONS = {'check', 'drill', 'export', 'replicate'}
LOCAL = {'auto', 'manual'}
RETRYABLE = LOCAL | POINT_ACTIONS | {'probe_target'}
SHA = re.compile('[a-f0-9]{64}')


def _destination(target):
    """Compare location without persisting a mount path, folder or credentials."""
    if not isinstance(target, dict):
        return None
    identity = [target.get(k) for k in ('root', 'folder')]
    if not all(isinstance(x, str) and x for x in identity):
        return None
    return hashlib.sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest()


def context(j, s):
    """Safe for the private log only. Never copy a raw job into the log."""
    op = j.get('action')
    if op not in RETRYABLE:
        return {}
    result = {'v': 1}
    if op in ('export', 'probe_target'):
        result['actor'] = j.get('user') if type(j.get('user')) is int else None
    if op == 'auto':
        result.update(revision=s.get('revision', 0), initial=bool(j.get('initial')))
    if op in ('replicate', 'probe_target'):
        result['target'] = _destination(j.get('target'))
    if op in POINT_ACTIONS:
        record = s.get('points', {}).get(j.get('point'), {})
        sha = j.get('hash') or record.get('hash')
        if isinstance(sha, str) and SHA.fullmatch(sha):
            result['hash'] = sha
        if op == 'replicate':
            result['automatic'] = (j.get('retry_automatic', j.get('user') is None) is True
                                   and record.get('kind') == 'auto')
    return result


def _stale(s, entry):
    """Logs are newest first. Each failed attempt can be superseded only once."""
    action = entry['action']
    for row in s.get('logs', []):
        if row.get('id') == entry['id']:
            return row != entry
        if row.get('retry_of') == entry['id']:
            return True
        if row.get('action') != action:
            continue
        if action in LOCAL or (action in POINT_ACTIONS and row.get('point') == entry.get('point')):
            return True
        if action == 'probe_target' and row.get('context') == entry['context']:
            return True
    return True


def plan(s, entry, user, *, now):
    """Return (new job, '') or (None, human-readable reason), without database I/O."""
    if not isinstance(entry, dict) or entry.get('status') != '失败':
        return None, '仅失败任务可重试'
    op = entry.get('action')
    if op not in RETRYABLE:
        return None, '此操作需要重新选择并确认，请从原入口办理'
    ctx = entry.get('context')
    if not entry.get('id') or not isinstance(ctx, dict) or ctx.get('v') != 1:
        return None, '历史记录缺少重试依据，请从原入口重新操作'
    if not user or not user.pk or not user.is_active:
        return None, '请使用有效管理员账号'
    if s.get('job'):
        return None, '已有任务在执行，请完成后刷新'
    if _stale(s, entry):
        return None, '已重试或记录已过时，请查看最新任务'
    if op in ('probe_target', 'export') and ctx.get('actor') != user.pk:
        return None, '请由原操作人重试，或从原入口重新确认'
    args = {}
    key = entry.get('point', '')
    if op in LOCAL:
        if key and s.get('points', {}).get(key, {}).get('hash'):
            return None, '已生成恢复点，请核对后续处理结果'
        if entry.get('mode') not in ('full', 'incremental'):
            return None, '原备份方式不明，请重新选择'
        # A failed partial directory is never reused.
        key = ''
        args['mode'] = entry['mode']
    if op == 'auto':
        if ctx.get('initial'):
            return None, '首次计划未完成，请从自动备份设置核查'
        if not s.get('policy', {}).get('enabled') or not s.get('retry'):
            return None, '没有待重试的自动备份'
        if ctx.get('revision') != s.get('revision', 0):
            return None, '自动计划已变化，请按新计划执行'
        if s.get('done') == now.astimezone(b.CST).date().isoformat():
            return None, '今天已完成自动备份'
    if op in POINT_ACTIONS:
        if not isinstance(key, str) or not b.NAME.fullmatch(key) or key not in s.get('points', {}):
            return None, '原恢复点已不存在'
        point = s['points'][key]
        sha = ctx.get('hash')
        if not isinstance(sha, str) or not SHA.fullmatch(sha) or point.get('hash') != sha:
            return None, '原恢复点缺少有效校验依据或已变化，请重新校验'
        if point.get('bad') and op != 'check':
            return None, '请先校验原恢复点'
        args['hash'] = sha
        if op == 'export' and s.get('export'):
            return None, '已有下载包，请先核对原下载包'
        if op == 'drill' and s.get('stage'):
            return None, '请先处理当前隔离副本'
    if op in ('probe_target', 'replicate'):
        replica = s.get('replica') or {}
        target = replica.get('target')
        if not ctx.get('target') or _destination(target) != ctx['target']:
            return None, '原外部目录未启用或已变化，请重新核对存储位置'
        args['target'] = dict(target)
        if op == 'replicate':
            if key not in replica.get('pending', {}):
                return None, '该恢复点已复制或不再待传'
            args['retry_automatic'] = ctx.get('automatic') is True and point.get('kind') == 'auto'
    return b.make_job(op, key, user, retry_of=entry['id'], auth=user.get_session_auth_hash(), **args), ''
