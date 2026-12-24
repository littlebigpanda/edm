"""Evaluate backup observations without database, filesystem or network access."""
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4


CST = timezone(timedelta(hours=8))
GRACE = timedelta(minutes=30)
MIB = 1024**2
RESERVE = 512 * MIB
HISTORY_LIMIT = 100

# Messages are deliberately independent of filenames, credentials and exception text.
FAULTS = {
    'service': ('备份服务异常', '请查看备份日志，检查服务运行状态及备份目录的读写权限。'),
    'auto': ('自动备份失败', '请在备份日志中检查失败原因和重试安排，确认下一份备份通过校验。'),
    'local': ('手动备份失败', '请在备份日志中检查失败原因，排除故障后重试。'),
    'integrity': ('备份校验失败', '请核对恢复点和文件完整性，重新校验通过前请勿使用该备份恢复。'),
    'drill': ('恢复演练失败', '请检查演练日志、恢复空间和备份完整性，排除故障后重新演练。'),
    'replica': ('外部复制失败', '请核对目标挂载、写入权限及剩余空间，再查看补传结果。'),
    'cleanup': ('外部备份清理未完成', '请核对目标目录、保留策略和文件完整性。不要手动删除共享分片。'),
}
EXTERNAL = {'replica', 'cleanup'}
LEGACY_LABELS = {
    '自动备份': 'auto', '手动备份': 'local', '校验': 'integrity',
    '恢复演练': 'drill', '外部副本': 'replica',
}


def _legacy_faults(recent):
    """0.76 stores public job labels in reverse completion order, without action codes."""
    latest = {}
    for row in recent:
        kind = LEGACY_LABELS.get(row.get('label'))
        if kind and row.get('status') in ('成功', '失败'):
            latest.setdefault(kind, row)
    faults = {k for k, v in latest.items() if v['status'] == '失败'}
    if '清理未完成' in (latest.get('replica', {}).get('message') or ''):
        faults.add('cleanup')
    return faults


def _overdue(s, now):
    """Check the last scheduled slot past grace, including the previous day at midnight."""
    policy = s.get('policy') or {}
    if not policy.get('enabled'):
        return False
    try:
        slot = time.fromisoformat(policy['time'])
        local = now.astimezone(CST) if now.tzinfo else now.replace(tzinfo=CST)
        cutoff = local - GRACE
        due = datetime.combine(cutoff.date(), slot, tzinfo=CST)
        if due > cutoff:
            due -= timedelta(days=1)
        if s.get('enabled_at'):
            enabled = datetime.fromisoformat(s['enabled_at'])
            if enabled.tzinfo is None:
                enabled = enabled.replace(tzinfo=CST)
            if enabled > due:
                return False
        elif not s.get('done'):
            # There is no evidence that the plan was enabled at this slot.
            return False
        return not s.get('done') or date.fromisoformat(s['done']) < due.date()
    except (KeyError, ValueError, TypeError, OverflowError):
        # Bad schedule input is not proof that a backup was missed.
        return False


def _size(value):
    return value if type(value) is int and value >= 0 else 0


def evaluate(s, *, roots, disk, db_free, now):
    """Return one safe-to-display observation per active fault, with no state changes."""
    result = []

    def add(code, title, message, severity='critical'):
        result.append(dict(code=code, title=title, message=message, severity=severity))

    def capacity(code, volume, free, estimate):
        if type(free) is not int or free < 0:
            return
        if free < RESERVE:
            add(code, volume + '空间不足', '可用空间不足 512 MiB，请尽快扩容或释放空间。')
        elif estimate and free < RESERVE + estimate:
            amount = (estimate + MIB - 1) // MIB
            add(code, volume + '空间预警',
                f'预计需要约 {amount} MiB，另需预留 512 MiB。请检查可用空间。', 'warning')

    replica = s.get('replica') or {}
    target = replica.get('target')
    faults = s.get('backup_faults')
    if faults is None:
        faults = _legacy_faults(s.get('recent', []))
    else:
        faults = {key for key, record in faults.items() if record}
    if replica.get('failure') or any(
            item.get('status') == '失败' and item.get('label') == '外部副本'
            and item.get('point') in (replica.get('pending') or {})
            for item in s.get('recent', [])):
        faults.add('replica')
    for key, (title, message) in FAULTS.items():
        if key in faults and (target or key not in EXTERNAL):
            add(key + '_failed', title, message, 'warning' if key == 'cleanup' else 'critical')

    if _overdue(s, now):
        add('backup_overdue', '自动备份逾期',
            '已超过计划时间 30 分钟，尚未确认本次自动备份成功。请检查运行中的任务和备份日志。', 'warning')

    # A full standalone copy is the safe planning estimate, including the first incremental run.
    estimate = _size(s.get('backup_estimate')) or _size((replica.get('last') or {}).get('size'))
    capacity('local_space', '本机数据卷', disk.free, estimate or 128 * MIB)
    capacity('database_space', '数据库卷', db_free, _size(s.get('database_estimate')))
    if not target:
        return result
    if roots is None:
        add('discovery_offline', '目录发现服务未响应',
            '暂时无法确认监测的外部存储状态，请检查飞牛目录发现服务。')
        return result
    root = next((r for r in roots if r.get('id') == target['root']), None)
    if root is None:
        add('target_offline', '监测的外部存储离线',
            '未找到监测的外部硬盘或网络共享。请核对设备身份、连接及挂载状态。')
    elif root.get('unavailable') is True or root.get('capacity_unavailable') is True:
        add('target_unavailable', '监测的外部存储不可用',
            '无法访问存储目录或读取容量，请检查挂载状态和目录权限。')
    else:
        capacity('target_space', '监测的外部存储', root.get('free'), estimate)
    return result


def reconcile(s, alerts, now):
    """Keep the active incident ID until recovery. A recurrence gets a fresh ID."""
    previous = s.get('backup_alerts', [])
    current = {alert['code']: alert for alert in alerts}
    stamp = now.isoformat()
    active, resolved, history = [], [], []
    for item in previous:
        if item.get('resolved_at'):
            history.append(item)
        elif item['code'] in current:
            active.append({**item, **current.pop(item['code'])})
        else:
            resolved.append(dict(item, resolved_at=stamp))
    opened = [dict(item, id=uuid4().hex, opened_at=stamp, resolved_at=None)
              for item in current.values()]
    merged = opened + active + (resolved + history)[:HISTORY_LIMIT]
    if previous == merged:
        return False
    s['backup_alerts'] = merged
    return True
