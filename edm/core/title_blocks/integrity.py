"""Verify the immutable review, the precise target file, and the reviewed page after a restore."""
from ..models import Blob, TitleCapture, TitleReview, TitlePageOrigin
from .queries import digest


def inspect_titles():
    total=0
    checked=0
    errors=[]
    for j in TitleCapture.objects.select_related('source','attachment').iterator(chunk_size=200):
        total+=1
        if (j.source_hash!=j.source.sha256 or j.attachment_id and
            (j.attachment.blob_id!=j.source_id or j.filename!=j.attachment.name) or
            j.status in ('READY','ACCEPTED') and
            (not j.preview_id or j.result.get('page')!=j.page or not j.result.get('version'))):
            errors.append({'title_capture':str(j.pk),'error':'title source mismatch'})
    query=TitleReview.objects.select_related('capture__source','attachment__iteration__revision','attachment__blob')
    for row in query.iterator(chunk_size=100):
        checked+=1
        e=row.evidence
        file=row.attachment
        target=e.get('target',{})
        if (row.sha256!=digest(e) or row.capture.source_hash!=e.get('source') or file.blob.sha256!=e.get('source')
                or row.capture.source_id!=file.blob_id or file.name!=e.get('file') or e.get('page')!=row.page
                or e.get('actor')!=row.actor_id or e.get('generation')!=str(row.generation)
                or target.get('generation')!=str(row.target_generation) or target.get('attachment')!=str(file.pk)
                or target.get('iteration')!=str(file.iteration_id) or target.get('document')!=str(file.iteration.revision.document_id)
                or e.get('reading_hash')!=digest([e.get('engine'),e.get('config'),e.get('reading')])
                or not Blob.objects.filter(pk=e.get('preview_blob'),sha256=e.get('preview_hash')).exists()):
            errors.append({'title_review':str(row.pk),'error':'title review hash or binding mismatch'})
    from .set_integrity import inspect_sets
    inventory=inspect_sets()
    errors.extend(inventory.pop('errors'))
    from .standard_workflow import inspect_actions
    actions=inspect_actions()
    errors.extend(actions.pop('errors'))
    return {'captures':total,'reviews':checked,**inventory,**actions,'errors':errors}


def checked_origin(origin):
    """Verify the split at first check-in, even when a later reading superseded the fields."""
    from .derivatives import page_hash
    from ..services import Conflict
    row=origin.review
    src=origin.source_capture
    info=row.evidence.get('derivation',{})
    if (origin.attachment_id!=row.attachment_id or origin.page!=row.page or digest(row.evidence)!=row.sha256
            or page_hash(row,src,origin.seal)!=origin.sha256 or origin.seal.kind!='SEAL'
            or origin.seal.batch_id!=src.batch_source.batch_id
            or row.evidence.get('set_review',{}).get('sha256')!=origin.seal.sha256
            or info.get('source_capture')!=str(src.pk) or info.get('source_file')!=str(src.batch_source_id)
            or info.get('original_sha256')!=src.source_hash or info.get('source_page')!=src.page
            or info.get('source_count')!=src.batch_source.pages or info.get('page')!=row.page
            or info.get('original_generation')!=str(src.generation)
            or info.get('original_reading')!=digest([src.engine,src.config,src.result])
            or info.get('pages')!=row.evidence.get('reading',{}).get('pages')
            or info.get('derived_sha256')!=origin.attachment.blob.sha256
            or row.evidence.get('source')!=info.get('derived_sha256')):
        raise Conflict('拆页与合订原件的对应凭据不一致，请联系管理员')
    return info


def fixed_reviews(iteration):
    """Last accepted evidence per file/page, independent of pending or failed rereads."""
    from ..services import Conflict
    rows=TitleReview.objects.filter(attachment__iteration=iteration).select_related(
        'attachment__blob').order_by('attachment_id','page','-created_at','-id').distinct('attachment_id','page')
    origins={(o.attachment_id,o.page):checked_origin(o) for o in
        TitlePageOrigin.objects.filter(attachment__iteration=iteration)
        .select_related('review','source_capture__batch_source','seal','attachment__blob').defer('seal__payload')}
    result=[]
    for row in rows.iterator(chunk_size=100):
        evidence=row.evidence
        target=evidence.get('target',{})
        file=row.attachment
        if (digest(evidence)!=row.sha256 or str(file.id)!=target.get('attachment') or
                str(iteration.pk)!=target.get('iteration') or file.blob.sha256!=evidence.get('source')
                or row.page!=evidence.get('page') or file.name!=evidence.get('file')):
            raise Conflict('标题栏核对凭据与送审文件不符，请联系管理员')
        origin=origins.pop((file.pk,row.page),None)
        if 'derivation' in evidence and (not origin or evidence['derivation']!=origin):
            raise Conflict('缺少拆页与合订件的对应凭据，请联系管理员')
        result.append({'review':str(row.pk),'sha256':row.sha256,'file':file.path,
                 'attachment':str(file.pk),'page':row.page,'values':evidence['values'],
                 'warnings':evidence['warnings'],'reason':evidence['reason'],'actor':row.actor_id,
                 'edits':evidence['edits'],'at':row.created_at.isoformat(),
                 **({'standard':evidence['reading']['standard']} if evidence.get('reading',{}).get('standard') else {}),
                 **({'set_review':evidence['set_review']} if evidence.get('set_review') else {}),
                 **({'derivation':origin} if origin else {}),
                 **({'panel_origin':evidence['reading']['panel_origin']} if evidence.get('reading',{}).get('panel_origin') else {}),
                 **{k:evidence['reading'][k] for k in ('dictionary','cad_origin') if evidence.get('reading',{}).get(k)},
                 **({'cad':evidence['reading']['cad']} if evidence.get('reading',{}).get('cad') else {})})
    if origins:raise Conflict('拆页凭据与核对页不匹配，请联系管理员')
    return result
