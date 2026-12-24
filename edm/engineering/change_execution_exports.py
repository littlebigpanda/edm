"""Text-only implementation register with complete result and download-action rechecks."""
from uuid import UUID
from django.db import connection,transaction
from django.utils import timezone
from edm.core.access import can
from edm.core.document_bundles import actor
from edm.core.query_tools import csv_response
from edm.core.flow_exports import text_cell,date_cell
from edm.core.services import Conflict,Forbidden,audit
from edm.core.models import Iteration
from . import change_execution as tasks
from .models import ChangeExecutionTask
from .access import require

MAX_TASKS=1000

def parameters(params):
    if hasattr(params,'getlist') and any(len(params.getlist(k))!=1 for k in params):raise ValueError('导出条件不能重复')
    if 'page' in params:raise ValueError('导出按当前完整条件，请勿提供页码')
    if 'change_id' in params:
        if set(params)!={'change_id'}:raise ValueError('固定变更导出不接受其他筛选条件')
        return {'change_id':str(UUID(str(params['change_id'])))}
    if set(params)-{'box','state','overdue'}:raise ValueError('导出条件无效')
    return dict(params.items())

def export_access(user,snapshot):
    for member in snapshot.members.select_related('item_iteration__revision__item','bom_iteration__revision__bom'):
        require(user,'download',member.item_iteration.revision.item if member.item_iteration_id else member.bom_iteration.revision.bom)
    ids=[row['iteration_id'] for row in snapshot.manifest['referenced_documents']]
    for it in Iteration.objects.filter(pk__in=ids).select_related('revision__document'):
        if not (can(user,'download',it.revision.document) or can(user,'download_pdf',it.revision.document)):raise Forbidden()

def snapshot(user,query,stamp):
    if 'change_id' in query:
        rows=tasks.context(user,query['change_id'])['items']
    else:rows=tasks.listing(user,query,all_rows=True,as_of=timezone.localtime(stamp).date(),max_items=MAX_TASKS)['items']
    if len(rows)>MAX_TASKS:raise ValueError('一次最多导出 1000 个落实任务')
    result=[]
    for row in rows:
        row['overdue']=bool(row['due_on'] and row['due_on']<timezone.localtime(stamp).date() and row['state'] in {'OPEN','READY'})
        task=ChangeExecutionTask.objects.select_related('snapshot__change').get(pk=row['id']);export_access(user,task.snapshot)
        last=task.events.select_related('actor').order_by('-sequence').first()
        if (last.sequence if last else 0)!=row['sequence']:raise Conflict('任务在核对期间已变化，请刷新后导出')
        result.append([row['id'],row['change_id'],row['change_title'],row['snapshot_id'],row['snapshot_sha256'],row['title'],row['instructions'],
            {'OPEN':'待落实','READY':'待确认','ACCEPTED':'已确认','CANCELLED':'已取消'}[row['state']],row['sequence'],
            row['creator']['name'],row['creator']['id'],row['assignee']['name'],row['assignee']['id'],
            row['due_on'].isoformat() if row['due_on'] else '', '是' if row['overdue'] else '否',
            '当前正式内容' if row['source_current'] else '已被替代或作废',date_cell(row['created_at']),
            last.action if last else '',last.actor.first_name or last.actor.username if last else '',last.text if last else '',date_cell(last.created_at) if last else ''])
    return result

@transaction.atomic
def export(user,params):
    query=parameters(params);user=actor(user);stamp=timezone.now()
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s,%s)',[741044,user.pk])
        if not cursor.fetchone()[0]:raise Conflict('当前账号正在生成另一份落实台账，请稍后重试')
    rows=snapshot(user,query,stamp)
    columns=['任务 ID','工程变更 ID','固定变更标题','工程快照 ID','快照 SHA-256','任务标题','落实要求','状态','处理序号',
        '发起人','发起账号 ID','当前负责人','负责账号 ID','办理期限','是否逾期','固定依据当前状态','创建时间','最近动作','最近办理人','最近说明','最近办理时间']
    response=csv_response(columns+['导出时间','统计时区'],[[text_cell(v) for v in row]+[date_cell(stamp),timezone.get_current_timezone_name()] for row in rows],'change-execution-register.csv')
    if snapshot(actor(user),query,stamp)!=rows:raise Conflict('生成期间任务、权限或完整筛选结果已变化，请刷新后重新导出')
    response['X-EDM-Row-Count']=str(len(rows));response['X-EDM-Generated-At']=stamp.isoformat()
    audit(user,'change.execution.export','execution-tasks',filters=query,count=len(rows),sha256=response['X-Content-SHA256'])
    return response
