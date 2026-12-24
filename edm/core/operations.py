"""Administrative operational status, without business file contents or credentials."""
from datetime import timedelta
import shutil
from django.conf import settings
from django.db import connection
from django.db.models import Count
from django.utils import timezone
from .models import AuditEvent,PreviewJob,TextIndexFile,Attachment

def data():
    now=timezone.now()
    with connection.cursor() as cursor:cursor.execute('SELECT 1')
    disk=shutil.disk_usage(settings.RUNTIME)
    jobs={row['status']:row['count'] for row in PreviewJob.objects.values('status').annotate(count=Count('pk'))}
    expired=PreviewJob.objects.filter(status='RUNNING',lease_until__lt=now).count()
    completed=AuditEvent.objects.filter(action='backup.completed').order_by('-pk').first()
    latest=AuditEvent.objects.filter(action__in=['backup.started','backup.completed','backup.failed','backup.schedule.failed','backup.schedule.completed']).order_by('-pk').first()
    integrity=AuditEvent.objects.filter(action__in=['integrity.completed','integrity.failed']).order_by('-pk').first()
    warnings=[]
    from . import backup_center
    with backup_center.LOCK:
        warnings.extend(item['title']+'。'+item['message'] for item in backup_center.state().get('backup_alerts',[])
                        if not item.get('resolved_at'))
    processing={
        'limits': settings.EDM_PROCESSING.public(),
        'dedicated': settings.EDM_SEPARATE_INDEX,
        'ocr_enabled': settings.EDM_OCR_ENABLED,
        'ocr_engine': settings.EDM_OCR_ENGINE if settings.EDM_OCR_ENABLED else '',
        'ocr_language': settings.EDM_OCR_LANGUAGE if settings.EDM_OCR_ENABLED else '',
        'converted_by_reuse':PreviewJob.objects.filter(status='SUCCESS',reused=True).count(),
        'retrying_previews':PreviewJob.objects.filter(status='PENDING',next_attempt__isnull=False).count(),
    }
    from .title_blocks.status import stats
    titles=processing['titles']=stats(now)
    if titles['expired'] or titles['oldest_seconds']>=300:
        warnings.append('标题栏识别已有超时或等待超过 5 分钟的任务，请检查识别服务')
    if titles['failed']:
        warnings.append('有标题栏识别未完成，请由图纸负责人核对失败原因')
    from .indexed_search import current_index
    processing['reused_scans']=Attachment.objects.filter(current_index('pdf'),text_index__status='READY',
                                                           text_index__progress__reused=True).count()
    from edm.processing import MESSAGES
    for name,query in [('step',PreviewJob.objects.filter(status__in=['PENDING','FAILED'])),
                       ('text',TextIndexFile.objects.filter(attachment__in=Attachment.objects.filter(current_index()),status__in=['FAILED','PENDING']))]:
        processing[name+'_failures']=[{'code':row['failure_code'],'label':MESSAGES[row['failure_code']],'count':row['n']}
                                      for row in query.filter(failure_code__in=MESSAGES.keys()).values('failure_code').annotate(n=Count('pk')).order_by('failure_code')]
    if disk.free<1024**3:warnings.append('数据卷可用空间不足 1 GB')
    if jobs.get('FAILED',0):warnings.append('存在转换失败任务，请按资料权限检查并处理')
    if expired:warnings.append('存在过期转换租约，Worker 应自动重新领取')
    engineering={}
    from edm.engineering.models import DrawingJob,CADTask,ERPDelivery
    tables=set(connection.introspection.table_names())
    for label,model in [('DXF',DrawingJob),('CAD',CADTask),('ERP',ERPDelivery)]:
        if model._meta.db_table not in tables:continue
        counts={row['status']:row['count'] for row in model.objects.values('status').annotate(count=Count('pk'))}
        stale=model.objects.filter(status='RUNNING',lease_until__lt=now).count();engineering[label]={'counts':counts,'expired_leases':stale}
        paused=label=='ERP' and not settings.ERP_INTEGRATION_ENABLED
        engineering[label]['paused']=paused
        if counts.get('FAILED',0) and not paused:warnings.append(label+' 存在失败任务，请由相应资料负责人检查后重试')
        if stale and not paused:warnings.append(label+' 存在过期租约，请检查工程 Worker 或受控 CAD 节点')
    if not completed:warnings.append('尚无成功备份记录')
    elif completed.created_at<now-timedelta(hours=24):warnings.append('最近成功备份已超过 24 小时，请检查备份安排')
    if latest and latest.action in {'backup.failed','backup.schedule.failed'}:warnings.append('最近一次备份或副本校验失败，请检查日志并使用新目录重试')
    if not integrity:warnings.append('尚无登记的文件完整性检查，请按运维手册执行')
    elif integrity.action=='integrity.failed':warnings.append('最近一次文件完整性检查失败，请停止相关资料放行并按恢复手册处理')
    elif integrity.created_at<now-timedelta(hours=24):warnings.append('文件完整性检查记录已超过 24 小时，请按运维安排复查')
    maintenance=(settings.RUNTIME/'maintenance.lock').exists()
    if maintenance:warnings.append('系统处于备份维护窗口')
    from .index_health import summary as index_summary
    text_index=index_summary(now) if 'core_textindexfile' in tables else None
    if text_index and text_index['stopped']:warnings.append('部分文档正文索引已停止自动重试，请核对提取环境')
    if text_index and text_index['expired']:warnings.append('有正文索引处理超时，请检查正文索引服务')
    from .worker_health import snapshot,queue_snapshot
    workers=snapshot(now=now);queues=queue_snapshot(now=now)
    for service in workers['services']:
        if service['status'] in {'unknown','stopped','stale','degraded'}:
            warnings.append(service['label']+'尚无可用进程，请查看后台服务诊断')
    for queue in queues:
        if queue['warning'] and not maintenance:
            warnings.append(queue['label']+'存在创建较早的待领取任务，请核对服务和任务状态')
    return {'status':'warning' if warnings else 'ok','checked_at':now,'database':True,
            'disk':{'total_bytes':disk.total,'free_bytes':disk.free},'preview_jobs':jobs,'expired_leases':expired,
            'engineering_jobs':engineering,
            'workers':workers,'queues':queues,'text_index':text_index,'processing':processing,
            'erp_integration_enabled':settings.ERP_INTEGRATION_ENABLED,
            'maintenance':maintenance,'warnings':warnings,
            'integrity':{'checked_at':integrity.created_at if integrity else None,'status':integrity.result if integrity else None,
                         'checked_blobs':integrity.detail.get('checked_blobs') if integrity else None,
                         'error_count':integrity.detail.get('error_count') if integrity else None,
                         'seconds':integrity.detail.get('seconds') if integrity else None},
            'backup':{'last_completed_at':completed.created_at if completed else None,
                      'last_completed_target':completed.detail.get('target',completed.object_id) if completed else None,
                      'last_event':latest.action if latest else None,'last_event_at':latest.created_at if latest else None,
                      'files':completed.detail.get('files') if completed else None,
                      'seconds':completed.detail.get('seconds') if completed else None},
            'limits':['站内状态检查；外部告警需接入企业运维。可在管理中的备份与恢复页面设置自动备份',
                      '备份超过 24 小时、后台空闲超过 90 秒或排队超过 5 分钟时提醒。处理中的任务按各自截止时间判断。',
                      '待领取年龄按任务创建时间计算；三维任务按源迭代时间估算，重试不重置，不代表准确排队耗时',
                      '后台实例明细仅展示最近 20 个，汇总含全部保留的诊断记录；运行进展不代替业务验收']}
