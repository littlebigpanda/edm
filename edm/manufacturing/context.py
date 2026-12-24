"""Exact drawing versions reached through a frozen manufacturing baseline."""
from urllib.parse import urlencode
from edm.core.access import can as document_can,role,visible_iteration
from edm.core.services import Forbidden, Conflict, audit
from edm.core.models import Attachment, Release
from edm.engineering.access import require
from edm.engineering.models import ItemDocumentLink
from .models import BuildBaseline, ReworkRelease
from . import services as s

def baseline_integrity(user, fixed):
    require(user,'view',fixed.plan.item)
    if s.digest(fixed.manifest)!=fixed.sha256 or fixed.window.plan_id!=fixed.plan_id:
        raise Conflict('原领用基线摘要或归属不一致')
    expected=s.manifest_for(fixed.window,fixed.manifest['selection'],fixed.unit_number,fixed.quantity)
    if s.digest(expected)!=fixed.sha256:
        raise Conflict('原领用内容与固定制造版本不一致')

def drawings(user, window, manifest, strict=False):
    """No latest-document lookup, including when an old revision is superseded."""
    s.release_access(user,window.release,strict)
    expected=s.manifest_for(window,manifest['selection'],manifest['unit_number'],manifest['quantity'])
    if s.digest(expected)!=s.digest(manifest):raise Conflict('制造查图内容与固定版本不一致')
    item_ids={str(row['item']['iteration_id']) for row in manifest['materials']}
    item_ids.update(node['item']['iteration_id'] for node in manifest.get('nodes',[]) if node.get('item'))
    # Only structural assemblies and selected materials; unselected option drawings stay private.
    from edm.engineering.models import BOMIteration
    _,bom_ids,_=s.fixed_reference_ids(window.release.review.iteration.source_bom_id,window.release.review.iteration.content)
    item_ids.update(str(value) for value in BOMIteration.objects.filter(pk__in=bom_ids).values_list('parent_iteration_id',flat=True))
    links=ItemDocumentLink.objects.filter(iteration_id__in=item_ids).select_related('document_iteration__revision__document','iteration__revision__item').order_by('iteration_id','document_iteration_id','role','configuration','pk')
    result=[]
    for link in links:
        it=link.document_iteration;doc=it.revision.document
        if not document_can(user,'view',doc):raise Forbidden()
        if role(user)=='production' and not visible_iteration(user,it):
            raise Conflict('此批次的固定图纸已不是当前正式版，生产查用已停止，请文控确认配套版本')
        if strict and not document_can(user,'preview',doc):raise Forbidden()
        if it.revision.status not in {'RELEASED','SUPERSEDED'} or not Release.objects.filter(snapshot__iteration=it).exists():
            raise Conflict('固定配套图纸尚未发布或已作废，停止查用')
        for attachment in it.attachments.select_related('blob').order_by('path'):
            preview=(attachment.name.lower().endswith('.pdf') or
                (attachment.name.lower().endswith(('.step','.stp')) and hasattr(attachment,'preview') and attachment.preview.status=='SUCCESS'))
            result.append({'item_code':link.iteration.revision.item.code,'item_iteration_id':str(link.iteration_id),
                'document_id':str(doc.pk),'document_code':doc.code,'revision':it.revision.label,'iteration_id':str(it.pk),
                'id':str(attachment.pk),'path':attachment.path,'name':attachment.name,'role':attachment.role,
                'sha256':attachment.blob.sha256,'size':attachment.blob.size,'status':it.revision.status,
                'preview':preview and document_can(user,'preview',doc),
                'preview_allowed':document_can(user,'preview',doc),
                'download':document_can(user,'download',doc) or (attachment.name.lower().endswith('.pdf') and document_can(user,'download_pdf',doc))})
    return result

def selection(user, baseline_id, rework_id=None):
    fixed=BuildBaseline.objects.select_related('plan__item','window__release__review__iteration').get(pk=baseline_id)
    baseline_integrity(user,fixed)
    latest=fixed.rework_releases.order_by('-number').first()
    if latest and not s.can_history(user,fixed.plan) and str(latest.pk)!=str(rework_id):
        raise Forbidden('该批次已有后续返工，请使用当前返工配套图')
    if rework_id:
        release=ReworkRelease.objects.select_related('request__target__release__review__iteration').get(pk=rework_id,baseline=fixed)
        from .rework import check
        check(user,release.request,strict=False)
        from edm.core.storage import verify
        verify(release.manifest_blob)
        return fixed,release.request.target,release.request.manifest['target'],release
    return fixed,fixed.window,fixed.manifest,None

def data(user,baseline_id,rework_id=None):
    fixed,window,manifest,rework=selection(user,baseline_id,rework_id)
    files=drawings(user,window,manifest)
    query=urlencode({'baseline':str(fixed.pk),**({'rework':str(rework.pk)} if rework else {})})
    for row in files:
        row['preview_url']='/api/files/'+row['id']+'/preview?'+query if row['preview'] else None
        row['download_url']='/api/files/'+row['id']+'/download?'+query if row['download'] else None
    audit(user,'manufacturing.drawings.read',fixed.plan_id,baseline=str(fixed.pk),rework=str(rework.pk) if rework else None)
    return {'id':str(fixed.pk),'sha256':s.digest(manifest),'original_sha256':fixed.sha256,'manifest':manifest,
        'rework_release_id':str(rework.pk) if rework else None,'files':files,'sample_rules':True}

def authorize_file(user,attachment,baseline_id,rework_id=None,*,record_access=True):
    fixed,window,manifest,_=selection(user,baseline_id,rework_id)
    if not any(row['id']==str(attachment.pk) for row in drawings(user,window,manifest)):
        raise Forbidden()
    # Normal preview/download permissions are also checked by the file endpoint.
    if record_access:
        audit(user,'manufacturing.file.context',fixed.plan_id,baseline=str(fixed.pk),attachment=str(attachment.pk),rework=str(rework_id) if rework_id else None)
