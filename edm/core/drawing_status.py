"""Recheck the exact production preview context without recording a file read."""
from uuid import UUID
from .models import Attachment
from .services import Forbidden


def requested_context(query):
    keys={'attachment','baseline','rework','cad_task'}
    if set(query)-keys:raise ValueError('图纸核对参数无效')
    result={}
    for key in sorted(query):
        if len(query.getlist(key))!=1:raise ValueError('图纸核对参数不能重复')
        result[key]=str(UUID(query[key]))
    if (result.get('baseline') or result.get('cad_task')) and not result.get('attachment'):
        raise ValueError('须指定正在查阅的文件')
    if result.get('rework') and not result.get('baseline'):
        raise ValueError('返工查图须指定原领用基线')
    return result


def authorize_context(user,doc,release,context):
    if not context:return
    # A matching document status alone cannot authorize a different file or CAD task.
    attachment=Attachment.objects.select_related('iteration__revision__document','blob').get(pk=context['attachment'])
    if attachment.iteration.revision.document_id!=doc.pk or attachment.iteration_id!=release.snapshot.iteration_id:
        raise Forbidden()
    if context.get('cad_task'):
        from edm.engineering.models import CADTask
        from edm.engineering.cad_renditions import authorize_preview
        task=CADTask.objects.select_related('attachment__iteration__revision__document','output').get(pk=context['cad_task'],attachment=attachment)
        authorize_preview(user,task,context.get('baseline'),context.get('rework'),record_access=False)
    elif context.get('baseline'):
        from edm.manufacturing.context import authorize_file
        authorize_file(user,attachment,context['baseline'],context.get('rework'),record_access=False)
