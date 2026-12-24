"""Check frozen sheet and template references without relying on today's visibility or active revision."""
from collections import defaultdict

from django.db.models import Q

from ..models import Blob, TitlePageOrigin, TitleReview, TitleSet, TitleStandard, TitleStandardRevision
from ..services import Conflict
from . import set_reports, standards
from .schema import configuration
from .standards import digest


def inspect_sets():
    errors=[]
    versions={}
    heads=defaultdict(int)
    for row in TitleStandardRevision.objects.select_related('standard').order_by('standard_id','number').iterator():
        try:
            data=standards.checked_content(row)
            if (row.number!=heads[row.standard_id]+1 or configuration(data['config'],layout=True)!=data['config']
                    or standards.required_fields(data['required'])!=data['required']):
                raise ValueError()
            versions[(str(row.standard_id),row.number)]=standards.config_for(row)
        except (Conflict,ValueError,KeyError,TypeError):
            errors.append({'title_standard_version':row.pk,'error':'invalid version hash, geometry or sequence'})
        heads[row.standard_id]=row.number
    if len(heads)!=TitleStandard.objects.count():
        errors.append({'error':'enterprise title layout has no version'})

    def valid(config):
        if not isinstance(config,dict):return False
        if 'standard' not in config:return True
        meta=config['standard']
        return versions.get((meta['id'],meta['version']))==config

    entries=events=pages=files=sealed=origins=0
    for batch in TitleSet.objects.iterator():
        entries+=1
        try:
            options=batch.config.get('match') or [batch.config]
            if any(not valid(cfg) for cfg in options):
                raise ValueError('template')
            rules=None;status='OPEN';sources={};removed=set();seal=None;latest={};draft=None
            history=list(batch.events.order_by('number'))
            events+=len(history)
            if not history or len(history)!=batch.version:raise ValueError('version')
            for n,e in enumerate(history,1):
                payload=set_reports.verify_record(e)
                if (e.actor_id!=batch.owner_id or n!=e.number or (n==1)!=(e.kind=='START')
                        or (seal and e.kind!='DRAFT')):
                    raise ValueError('order')
                if e.kind in ('ADD','START'):
                    for s in payload['files']:
                        if s['id'] in sources:raise ValueError('duplicated source')
                        sources[s['id']]=s
                    if e.kind=='START':
                        rules=payload['rules']
                        if (batch.name,batch.config,batch.scope_id,batch.company_id)!=(
                                payload['name'],payload['config'],payload['scope'],payload['company']):
                            raise ValueError('start')
                elif e.kind=='RULES':
                    if payload['old']!=rules:raise ValueError('rules')
                    rules=payload['new']
                elif e.kind=='REMOVE':removed.add(payload['id'])
                elif e.kind=='EDIT':
                    if not Blob.objects.filter(id=payload['preview_id'],sha256=payload['preview_hash']).exists():
                        raise ValueError('edit image')
                    latest[e.capture_id,e.generation]=e
                elif e.kind in ('PAUSE','RESUME'):status='PAUSED' if e.kind=='PAUSE' else 'OPEN'
                elif e.kind=='SEAL':
                    if status!='OPEN' or digest(payload['report'])!=payload['proof'] or not payload['report']['can_seal']:
                        raise ValueError('seal')
                    status='SEALED';seal=e;sealed+=1
                elif e.kind=='DRAFT':
                    if not seal or payload['seal']!=seal.sha256:raise ValueError('draft')
                    draft=payload
            if batch.rules!=rules or batch.status!=status:raise ValueError('head')
            if not removed.issubset(sources):raise ValueError('removed file')
            actual={};count=0
            for s in batch.files.select_related('source','intake','attachment').order_by('position'):
                files+=1
                linked=sources.pop(str(s.pk))
                if (s.source_hash!=s.source.sha256 or s.excluded!=(str(s.pk) in removed)
                        or (s.position,s.filename,s.source_hash,str(s.attachment_id or ''),str(s.intake_id or ''))!=(
                            linked['position'],linked['name'],linked['sha256'],linked['attachment'],linked['intake'])
                        or s.attachment_id and s.source_id!=s.attachment.blob_id
                        or s.intake_id and s.source_id!=s.intake.source_id):
                    raise ValueError('source')
                numbers=[]
                for job in s.captures.order_by('page').iterator():
                    pages+=1
                    numbers.append(job.page)
                    if ((job.source_id,job.filename,job.requested_by_id,job.intake_scope_id)!=(
                         s.source_id,s.filename,batch.owner_id,batch.scope_id) or not valid(job.config)
                            or job.status=='READY' and job.result['pages']!=s.pages):
                        raise ValueError('binding')
                    template=job.result.get('standard')
                    if template and not any(template==item.get('standard') for item in [job.config,*options]):
                        raise ValueError('page template')
                    if seal and not s.excluded:
                        if job.status!='READY':raise ValueError('incomplete record')
                        actual[str(job.pk)]=set_reports.page_row(job,s,latest.get((job.pk,job.generation)))
                        count+=1
                if numbers!=list(range(1,max(1,s.pages)+1)):raise ValueError('page coverage')
            if sources:raise ValueError('missing files')
            if seal:
                report=seal.payload['report']
                if len(report['items'])!=count or report['rules']!=rules:raise ValueError('sheet list')
                for item in report['items']:
                    materialized=actual.pop(item['id'])
                    if any(materialized[k]!=item[k] for k in ('proof','page','source','values','generation','standard')):
                        raise ValueError('sealed page')
            if draft:
                from .derivatives import page_hash
                bound=TitleReview.objects.filter(Q(capture__batch_source__batch=batch)|Q(page_origin__seal=seal))
                mappings=draft.get('derivatives',[])
                expected={(entry['attachment'],page):(entry['source'],source_page,entry['sha256'],entry['code'])
                    for entry in mappings for page,source_page in enumerate(entry['source_pages'],1)}
                for origin in TitlePageOrigin.objects.filter(seal=seal).select_related('source_capture','review','attachment__blob'):
                    origins+=1
                    src=origin.source_capture
                    e=origin.review.evidence
                    info=e['derivation']
                    actual_item=(str(src.batch_source_id),src.page,origin.attachment.blob.sha256,e['values']['code'])
                    if (expected.pop((str(origin.attachment_id),origin.page))!=actual_item or
                        page_hash(origin.review,src,seal)!=origin.sha256 or
                        info['original_sha256']!=src.source_hash or info['source_page']!=src.page or
                        info['original_reading']!=digest([src.engine,src.config,src.result]) or
                        info['original_generation']!=str(src.generation) or info['source_capture']!=str(src.pk) or
                        info['derived_sha256']!=e['source'] or info['page']!=origin.page):
                        raise ValueError('invalid PDF page origin')
                if expected:raise ValueError('missing PDF page origin')
                if bound.count()!=count or set(map(str,bound.values_list('attachment__iteration_id',flat=True)))!={
                        item['iteration'] for item in draft['documents']}:
                    raise ValueError('review binding')
        except (Conflict,KeyError,TypeError,ValueError,AttributeError):
            errors.append({'title_set':str(batch.pk),'error':'set, sheet, history or draft mismatch'})
    if origins!=TitlePageOrigin.objects.count() or origins!=TitleReview.objects.filter(evidence__has_key='derivation').count():
        errors.append({'error':'missing or unbound PDF origin'})
    return {'standards':len(heads),'standard_versions':len(versions),'sets':entries,'set_files':files,'derived_pages':origins,
            'set_pages':pages,'set_events':events,'sealed_sets':sealed,'errors':errors}
