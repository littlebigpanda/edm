"""Bounded transmittal registers; metadata only, with fresh delivery authorization."""
from collections import defaultdict
from django.db import connection,transaction
from django.db.models import Count, Q
from django.utils import timezone
from edm.core.access import can
from edm.core.models import AuditEvent
from .models import ControlledCopy, PaperCopy
from edm.core.document_bundles import actor
from edm.core.query_tools import csv_response
from edm.core.services import Forbidden,Conflict,audit
from .distribution import metadata_access
from .distribution_tracking import filters,selected

MAX_DISTRIBUTIONS=1000
MAX_ROWS=5000
STATES={'ACTIVE':'有效分发','EXPIRED':'已到期','RECALLED':'已发起回收','STOPPED':'已停用待回收'}


def date_cell(value):return timezone.localtime(value).isoformat() if value else ''


def text_cell(value):
    return "'"+value if isinstance(value,str) and value.isdigit() and (value.startswith('0') or len(value)>15) else value


def parameters(params):
    if hasattr(params,'getlist') and any(len(params.getlist(key))!=1 for key in params):raise ValueError('导出条件不能重复')
    mode=params.get('mode','summary')
    if mode not in {'summary','recipients'}:raise ValueError('导出类型无效')
    # Pages are intentionally not an export scope: require an explicit filter-only request.
    if 'page' in params:raise ValueError('导出按完整筛选范围，请勿传入页码')
    query=filters({key:params[key] for key in params if key!='mode'});query.pop('page')
    return query,mode


BASE_COLUMNS=['分发编号','分发标题','分发依据','当前状态','发出账号','发出时间','到期时间','基线类型','固定发布 ID','进度可见范围',
             '签收期限','回收确认期限','当前办理期限状态','期限调整序号','图号命名空间','图号','固定修订与迭代','发布时名称','配套 PDF 路径','图纸版本状态','换发来源单号','换发新单号']
DUE_STATE_COLUMN=BASE_COLUMNS.index('当前办理期限状态')


COPY_COLUMNS = ['已生成受控 PDF 份数', '其中打印用 PDF 份数', '副本下载请求次数', '已发放未收回纸本份数']


def copy_totals(user, matches):
    """Exact counts on the visible recipient scope, without opening any files."""
    ids = [row['id'] for _, row in matches]
    managed = [row['id'] for _, row in matches if row['issuer']]
    statistics = defaultdict(lambda: [0, 0, 0, 0])

    def add(key, person, index, total):
        statistics[str(key), person][index] += total
        statistics[str(key), None][index] += total

    copies = ControlledCopy.objects.filter(distribution_id__in=ids).filter(
        Q(distribution_id__in=managed) | Q(actor=user))
    for item in copies.values('distribution_id', 'actor_id').annotate(
            total=Count('pk'), printed=Count('pk', filter=Q(purpose='PRINT'))):
        add(item['distribution_id'], item['actor_id'], 0, item['total'])
        add(item['distribution_id'], item['actor_id'], 1, item['printed'])
    downloads = AuditEvent.objects.filter(action='distribution.download', result='ok', object_id__in=ids,
                                         actor_id__isnull=False).filter(Q(object_id__in=managed) | Q(actor=user))
    for item in downloads.values('object_id', 'actor_id').annotate(total=Count('pk')):
        add(item['object_id'], item['actor_id'], 2, item['total'])
    outstanding = PaperCopy.objects.filter(member__distribution_id__in=ids, events__stage='ISSUED').exclude(
        events__stage='RETURNED').filter(Q(member__distribution_id__in=managed) | Q(member__user=user))
    for item in outstanding.values('member__distribution_id', 'member__user_id').annotate(total=Count('pk')):
        add(item['member__distribution_id'], item['member__user_id'], 3, item['total'])
    return statistics


def snapshot(user,query,mode):
    matches,_=selected(user,query,timezone.now(),limit=MAX_DISTRIBUTIONS)
    statistics=copy_totals(user,matches)
    result=[]
    for value,row in matches:
        # Tracking old distribution text does not permit downloading old drawings.
        # Export the text only when every referenced document also has a download action.
        for iteration in metadata_access(user,value):
            doc=iteration.revision.document
            if not (can(user,'download',doc) or can(user,'download_pdf',doc)):raise Forbidden()
        common=[row['id'],row['title'],row['reason'],STATES[row['effective_status']],row['sender'],
            date_cell(row['created_at']),date_cell(row['expires']),
            '图纸' if row['document_release_id'] else '工程配套',row['document_release_id'] or row['engineering_release_id'],
            '全部接收人' if row['issuer'] else '仅本人',
            row['receive_due_on'].isoformat() if row['receive_due_on'] else '',row['return_due_on'].isoformat() if row['return_due_on'] else '',
            {'overdue':'逾期','today':'今天到期','unset':'未设期限','upcoming':'期限内','':'无待办'}[row['due_state']],row['deadline_version']]
        drawing=row.get('drawing') or {}
        common.extend([drawing.get('namespace',''),drawing.get('code',''),drawing.get('version',''),
                       drawing.get('title',''),' | '.join(drawing.get('pdf_names',[])),
                       row['basis_label'] if row['document_release_id'] else '',row['replaces_id'] or '', row['replacement_id'] or ''])
        if mode=='summary':
            result.append(common+[row[key] for key in ['recipient_count','received_count','returned_count','pending_receive','pending_return']]+statistics[row['id'],None])
        else:
            receipts={(entry.actor_id,entry.stage):entry for entry in value.receipts.all()}
            for recipient in sorted(value.recipients.all(),key=lambda entry:entry.user_id):
                if not row['issuer'] and recipient.user_id!=user.pk:continue
                received=receipts.get((recipient.user_id,'RECEIVED'));returned=receipts.get((recipient.user_id,'RETURNED'))
                personal_common=list(common)
                if row['effective_status'] in {'EXPIRED','STOPPED'} or (returned if row['effective_status']=='RECALLED' else received):personal_common[DUE_STATE_COLUMN]='无待办'
                result.append(personal_common+[recipient.user_id,recipient.user.username,'启用' if recipient.user.is_active else '已禁用',
                    '已签收' if received else '待签收' if row['effective_status']=='ACTIVE' else '未签收',
                    date_cell(received.created_at) if received else '',received.comment if received else '',
                    '已确认回收' if returned else '待确认回收' if row['effective_status']=='RECALLED' else '尚未发起回收',
                    date_cell(returned.created_at) if returned else '',returned.comment if returned else '']+statistics[row['id'],recipient.user_id])
                if len(result)>MAX_ROWS:raise ValueError('一次最多导出 5000 条接收人记录，请缩小筛选范围')
    return result


@transaction.atomic
def export(user,params):
    query,mode=parameters(params);user=actor(user)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s,%s)',[872103823,user.pk])
        if not cursor.fetchone()[0]:raise Conflict('当前账号正在生成另一份分发台账，请稍后重试')
    rows=snapshot(user,query,mode);stamp=timezone.now()
    columns=list(BASE_COLUMNS)
    columns+=['接收人数','已签收人数','已确认回收人数','待签收人数','待确认回收人数'] if mode=='summary' else [
        '接收账号 ID','接收账号','账号状态','签收状态','签收时间','签收依据','回收状态','回收确认时间','回收依据']
    response=csv_response(columns+COPY_COLUMNS+['导出时间','统计时区'],[[text_cell(value) for value in row]+[date_cell(stamp),timezone.get_current_timezone_name()] for row in rows],
                          'distribution-'+mode+'.csv')
    # Separate read scopes and fresh actor; no grant cache survives across generation.
    if snapshot(actor(user),query,mode)!=rows:raise Conflict('生成期间分发、签收或筛选结果已变化，请刷新后重新导出')
    response['X-EDM-Row-Count']=str(len(rows));response['X-EDM-Generated-At']=stamp.isoformat()
    audit(user,'distribution.export','distributions',mode=mode,count=len(rows),filters=query,sha256=response['X-Content-SHA256'],generated_at=stamp.isoformat())
    return response
