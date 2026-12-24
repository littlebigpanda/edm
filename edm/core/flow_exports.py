"""Personal approval register: same filtered scope, fresh delivery authorization."""
from django.db import connection,transaction
from django.utils import timezone
from edm.engineering import workflow
from edm.engineering import access as engineering_access
from . import flow_tracking as flows,reminder_targets as targets
from .access import can
from .approval_deadlines import BEIJING
from .document_bundles import actor
from .query_tools import csv_response
from .services import Forbidden,Conflict,audit

MAX_ITEMS=1000
LOCK_NAMESPACE=872103826


def parameters(params):
    if 'page' in params:raise ValueError('导出按完整筛选范围，请勿传入页码')
    query=flows.filters(params);query.pop('page')
    return query


def export_access(user,kind,obj):
    targets.readable(user,kind,obj)
    if kind in {'document','document_void'}:
        doc=obj.snapshot.iteration.revision.document if kind=='document' else obj.release.revision.document
        if not (can(user,'download',doc) or can(user,'download_pdf',doc)):raise Forbidden()
    elif kind=='change':workflow.permitted(user,obj,'download')
    elif kind=='engineering_void':
        from .void_flows import target
        engineering_access.require(user,'download',target(kind,obj))
    else:
        from edm.manufacturing.handover import plan_for
        engineering_access.require(user,'manufacturing_export',plan_for(kind,obj).item)


def date_cell(value):return timezone.localtime(value,BEIJING).isoformat() if value else ''


def text_cell(value):
    return "'"+value if isinstance(value,str) and value.isdigit() and (value.startswith('0') or len(value)>15) else value


@engineering_access.read_permissions()
def snapshot(user,query,stamp):
    rows=flows.listing(user,query,as_of=stamp,all_rows=True,max_items=MAX_ITEMS)['items'];result=[]
    for row in rows:
        kind=row['kind'];obj=targets.load(kind,row['id']);export_access(user,kind,obj)
        # Reject a transition between list serialization and explicit source checks.
        if targets.source(kind,obj)!=row['snapshot_hash'] or targets.version(kind,obj)!=row['assignment_version'] or targets.state(kind,obj)!=row['status']:
            raise Conflict('流程在核对期间已变化，请刷新后重新导出')
        last=row.get('last_decision') or {}
        result.append([targets.LABELS[kind],kind,row['id'],row.get('namespace',''),row.get('code',''),row['title'],row.get('revision',''),
            row['status_label'],row['status'],date_cell(row['submitted_at']),date_cell(row['stage_started_at']),row['waiting_seconds'],
            '；'.join(f"{person['name']} (#{person['id']})"+('' if person['active'] else '（停用）') for person in row['assignees']),
            '；'.join(row['blockers']),row['assignment_version'],row['handover_count'],
            last.get('actor',''),last.get('stage',''),{'APPROVE':'通过','REJECT':'驳回'}.get(last.get('result'),last.get('result','')),
            last.get('comment',''),date_cell(last.get('at')),row['snapshot_hash'],
            '我发起的' if query['view']=='started' else '待我处理',date_cell(stamp),BEIJING.key,
            row.get('current_due_on'),row.get('overdue_days')])
    return result


@transaction.atomic
def export(user,params):
    query=parameters(params);user=actor(user);stamp=timezone.now()
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s,%s)',[LOCK_NAMESPACE,user.pk])
        if not cursor.fetchone()[0]:raise Conflict('当前账号正在生成另一份审批台账，请稍后重试')
    rows=snapshot(user,query,stamp)
    columns=['流程类型','流程类型代码','流程 ID','命名空间','图号 / 方案号','名称','固定修订 / 迭代','状态','状态代码',
        '发起时间','当前节点开始时间','本节点等待秒数','当前处理人','处理阻碍','指派序号','转办次数',
        '最近决定人','最近决定节点','最近决定结果','最近意见','最近决定时间','固定快照 SHA-256']
    response=csv_response(columns+['查询范围','导出时间','统计时区','当前环节办理期限','逾期天数'],
        [[text_cell(value) for value in row] for row in rows],
        'approval-register.csv')
    # New account and a separate permission scope: no cached grants cross generation.
    if snapshot(actor(user),query,stamp)!=rows:raise Conflict('生成期间流程、权限或筛选结果已变化，请重新查询后导出')
    response['X-EDM-Row-Count']=str(len(rows));response['X-EDM-Generated-At']=stamp.isoformat()
    audit(user,'flow.export','flows',filters=query,count=len(rows),sha256=response['X-Content-SHA256'],generated_at=stamp.isoformat())
    return response
