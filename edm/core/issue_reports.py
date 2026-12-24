"""Permission-filtered issue overview and bounded, revalidated metadata exports."""
from datetime import timedelta
from django.contrib.auth.models import User
from django.db.models import Count,Q,OuterRef,Subquery,F
from django.db.models.functions import Coalesce
from django.utils import timezone
from . import drawing_issues as issues
from .access import granted_documents
from .document_bundles import actor
from .query_tools import csv_response
from .services import Conflict,Forbidden,audit
from .models import DrawingIssueEvent
from .issue_query_options import ordered

MAX_EXPORT=1000
STATE_LABELS={'OPEN':'待处理','IN_PROGRESS':'处理中','RESOLVED':'待确认','CLOSED':'已关闭'}

def code_cell(value):
    return "'"+value if value.isdigit() and (value.startswith('0') or len(value)>15) else value


def overview(qs):
    today=timezone.localdate();opened=~Q(effective_state='CLOSED')
    overdue=opened&Q(effective_due__lt=today)
    counts=qs.aggregate(total=Count('pk'),overdue=Count('pk',filter=overdue),
        due_today=Count('pk',filter=opened&Q(effective_due=today)),
        due_soon=Count('pk',filter=opened&Q(effective_due__gt=today,effective_due__lte=today+timedelta(days=7))),
        no_due=Count('pk',filter=opened&Q(effective_due__isnull=True)),
        high_active=Count('pk',filter=opened&Q(priority='HIGH')),
        **{key:Count('pk',filter=Q(effective_state=key)) for key in STATE_LABELS})
    people=list(qs.values('effective_assignee').annotate(total=Count('pk'),active=Count('pk',filter=opened),
        overdue=Count('pk',filter=overdue)).order_by('-active','-overdue','effective_assignee')[:10])
    names=User.objects.in_bulk(row['effective_assignee'] for row in people)
    return {**counts,'as_of':timezone.now(),'due_date_timezone':timezone.get_current_timezone_name(),
            'assignees':[{'id':row['effective_assignee'],'name':names[row['effective_assignee']].first_name or names[row['effective_assignee']].username,
                'active_account':names[row['effective_assignee']].is_active,'total':row['total'],'active':row['active'],'overdue':row['overdue']} for row in people],
            'assignee_limit':10,'export_limit':MAX_EXPORT}


def export_documents(user,document_ids):
    return set(granted_documents(user,'download').filter(pk__in=document_ids).values_list('pk',flat=True))|set(granted_documents(user,'download_pdf').filter(pk__in=document_ids).values_list('pk',flat=True))


def records(user,query):
    last=DrawingIssueEvent.objects.filter(issue_id=OuterRef('pk')).order_by('-sequence')
    resolved=DrawingIssueEvent.objects.filter(issue_id=OuterRef('pk'),action='RESOLVE').order_by('-sequence')
    rows=list(ordered(issues.filtered(user,query).annotate(report_text=Subquery(last.values('text')[:1]),
        report_basis_revision=Subquery(resolved.values('resolution_release__revision__label')[:1]),
        report_basis_release=Subquery(resolved.values('resolution_release_id')[:1]),
        report_basis_hash=Subquery(resolved.values('resolution_sha256')[:1]),
        report_at=Coalesce(Subquery(last.values('created_at')[:1]),F('created_at'))).select_related(
        'creator','release__snapshot','release__revision__document'),query)[:MAX_EXPORT+1])
    if len(rows)>MAX_EXPORT:raise ValueError('一次最多导出 1000 条问题，请缩小筛选范围')
    allowed=export_documents(user,{row.release.revision.document_id for row in rows})
    if any(row.release.revision.document_id not in allowed for row in rows):
        raise Forbidden('部分问题缺少图纸下载或 PDF 下载授权，不能导出整份台账')
    return rows


def signature(rows):
    return [(str(row.pk),row.effective_sequence,row.effective_assignee,row.effective_due,row.effective_state) for row in rows]


def export(user,query):
    user=actor(user);rows=records(user,query);stamp=timezone.now();today=timezone.localdate(stamp)
    people=User.objects.in_bulk(row.effective_assignee for row in rows)
    columns=['问题 ID','命名空间','图号','反馈修订','正式发布 ID','快照 SHA-256','问题标题','原始描述','优先级','状态','反馈人',
             '当前负责人','处理期限','已逾期','处理记录序号','最近处理说明','最近处理时间','反馈时间','导出时间','统计时区',
             '最近处理结果依据修订','最近处理结果依据发布 ID','最近处理结果依据快照 SHA-256',
             '反馈定位附件 ID','反馈定位文件 SHA-256','反馈定位页码','反馈定位横向比例','反馈定位纵向比例']
    values=[]
    for row in rows:
        doc=row.release.revision.document;person=people[row.effective_assignee]
        values.append([str(row.pk),doc.namespace,code_cell(doc.code),row.release.revision.label,str(row.release_id),row.release.snapshot.sha256,
            row.title,row.description,'优先处理' if row.priority=='HIGH' else '一般',STATE_LABELS[row.effective_state],
            row.creator.first_name or row.creator.username,person.first_name or person.username,row.effective_due,
            '是' if row.effective_due and row.effective_due<today and row.effective_state!='CLOSED' else '否',row.effective_sequence,row.report_text,
            timezone.localtime(row.report_at).isoformat(),
            timezone.localtime(row.created_at).isoformat(),timezone.localtime(stamp).isoformat(),timezone.get_current_timezone_name(),
            row.report_basis_revision,str(row.report_basis_release) if row.report_basis_release else '',row.report_basis_hash,
            *[row.placement.get(key,'') for key in ('attachment_id','sha256','page','x','y')]])
    response=csv_response(columns,values,'drawing-issues.csv')
    # Re-read effective events and grants after preparing all output. Never hand out a partial report.
    fresh=records(actor(user),query)
    if signature(fresh)!=signature(rows):raise Conflict('生成期间问题或筛选结果已变化，请刷新后重新导出')
    response['X-EDM-Row-Count']=str(len(rows));response['X-EDM-Generated-At']=stamp.isoformat()
    audit(user,'drawing.issue.export','issues',count=len(rows),sha256=response['X-Content-SHA256'],
          issues=[{'id':str(row.pk),'sequence':row.effective_sequence} for row in rows])
    return response
