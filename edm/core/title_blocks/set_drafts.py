"""Explicit whole-batch draft creation from a sealed check, including verified PDF page derivatives."""
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from django.core import signing
from django.db import connection, transaction

from .. import access, services
from ..attributes import iteration_metadata, template_for
from ..configuration import attribute_templates
from ..models import Document, TitleCapture, TitleReview
from ..services import Conflict, Forbidden
from . import derivatives, review, set_actions, set_checks, set_reports, sets
from .service import clean_text, editor, object_data
from .standards import digest

SALT='edm.title-set.create.v1'


def plan_for(batch, sources, category, split=False):
    if batch.status!='SEALED' or batch.events.filter(kind='DRAFT').exists():
        raise Conflict('请选择已确认且尚未建档的整套记录')
    if category not in {item['category'] for item in attribute_templates()}:
        raise ValueError('请核对资料分类')
    event=batch.events.get(kind='SEAL')
    report=set_reports.verify_record(event)['report']
    if not report['can_seal'] or report['rules']!=batch.rules:
        raise Conflict('整套核对凭据不一致')
    if any(source.attachment_id for source in sources):
        raise Conflict('本套含既有草稿。可导出检查表，原档案须在文档库逐份核对，不能在这里重复建档')
    template=template_for(category)
    writable={field['key'] for field in template['fields'] if field['type']=='text'}
    namespace=batch.rules['namespace']
    by_file=defaultdict(list)
    for row in report['items']:
        by_file[row['source']].append(row)
    grouped=defaultdict(list)
    split_sources=split_pages=split_files=0
    if set(by_file)!={str(s.pk) for s in sources}:
        raise Conflict('原件范围与确认记录不符')
    for source in sources:
        rows=by_file[str(source.pk)]
        if not rows or [r['page'] for r in rows]!=list(range(1,source.pages+1)):
            raise Conflict('原件页码与确认记录不符')
        if source.intake_id and source.intake.status!='READY':
            raise Conflict('原待建档任务已结束或还未读图成功，请核对来源')
        codes=defaultdict(list)
        for row in rows:
            codes[row['values']['code']].append(row)
        separate=len(codes)>1
        if separate:
            if Path(source.filename).suffix.lower()!='.pdf':
                raise Conflict(f'{source.filename} 含多个图号，只有独立静态 PDF 可以自动拆页')
            if not split:
                raise Conflict(f'{source.filename} 含多个图号，未确认自动拆页。请选择按图号拆分合订 PDF')
            if any(row.get('pdf_static_issue') for row in rows):
                raise Conflict(f'{source.filename} · '+derivatives.ERRORS['interactive'])
            split_sources+=1
            split_pages+=len(rows)
            split_files+=len(codes)
        for code,pages in codes.items():
            grouped[code].append((source,pages,separate))
    if split and not split_sources:
        raise Conflict('本套没有需要按图号拆分的 PDF')
    if len(grouped)!=len({set_checks.norm(code) for code in grouped}):
        raise Conflict('同一图号的原始写法不一致，请核对后再建档')
    if set_reports.matching_codes(Document.objects.filter(namespace=namespace),grouped).exists():
        raise Conflict('该编号空间中有不可用的图号，整批未建档。请核对既有档案')
    groups=[]
    for code,items in sorted(grouped.items()):
        files=[derivatives.file_entry(source,rows,sep,code) for source,rows,sep in items]
        paths=[file['name'].casefold() for file in files]
        if len(paths)!=len(set(paths)):
            raise Conflict(f'{code} 的不同原件存在同名文件，不自动改名。请核对原始文件')
        pages=[r for _,part,_ in items for r in part]
        titles={r['values']['title'] for r in pages}
        if len(titles)!=1:
            raise Conflict(f'{code} 各页名称不同，不能自动选其中一个作为档案名称')
        if len({r['values']['revision'] for r in pages})!=1:
            raise Conflict(f'{code} 各页的版本写法不一致，请核对后再建档')
        title=titles.pop()
        attributes={}
        for k in ('material','surface_finish','reference_standard'):
            values={r['values'].get(k,'') for r in pages}
            if k in writable and len(values)==1 and not set_checks.empty(next(iter(values))):
                attributes[k]=values.pop()
        metadata=iteration_metadata(Document(title=title,category=category),attributes)
        groups.append({'code':code,'title':title,'revision':pages[0]['values']['revision'],
            'attributes':metadata['attributes'],'template':digest(metadata['attribute_template']),
            'files':files,'pages':len(pages)})
    return {'groups':groups,'seal':event.sha256,'namespace':namespace,'category':category,
            'scope':batch.scope.name,'scope_id':batch.scope_id,'company':batch.company_id,
            'split_sources':split_sources,'split_files':split_files,'split_pages':split_pages}


def preview(user,pk,data):
    if set(object_data(data))-{'category','reason','version','split'} or type(data.get('split',False)) is not bool:
        raise ValueError('请核对建档选项')
    user,batch,sources=sets.open_set(user,pk)
    if type(data.get('version')) is not int or data['version']!=batch.version:
        raise Conflict('套内记录已变化，请刷新')
    reason=clean_text(data['reason'],'建档说明',500)
    split=data.get('split',False)
    plan=plan_for(batch,sources,data['category'],split)
    base=digest(plan)
    for source in sources:
        sets.verify_source(source.source)
    with derivatives.prepared(plan,sources):
        who,latest,files=sets.open_set(user,pk)
        if latest.version!=batch.version or digest(plan_for(latest,files,data['category'],split))!=base:
            raise Conflict('预览期间原件或资料范围已变化，请刷新')
        if split:
            for source in files:sets.verify_source(source.source)
        claim={'batch':str(pk),'actor':who.pk,'key':str(uuid4()),'category':data['category'],
               'version':batch.version,'reason':reason,'split':split,'base':base,'proof':digest(plan)}
        return {**plan,'reason':reason,'token':signing.dumps(claim,salt=SALT),'valid_seconds':set_actions.AGE}


def attach_reviews(user,batch,source,file,group,report,reason,first_id,entry,seal):
    original_pages=entry.get('source_pages') or list(range(1,source.pages+1))
    jobs=source.captures.filter(page__in=original_pages).select_related('preview','source').order_by('page')
    visited=[]
    doc=file.iteration.revision.document
    for page,original_job in enumerate(jobs,1):
        row=report.get(str(original_job.pk))
        if (not row or original_job.status!='READY' or row['generation']!=str(original_job.generation)
                or original_job.source_id!=source.source_id or row['values']['code']!=doc.code
                or row['page']!=original_job.page or original_job.page!=original_pages[page-1]):
            raise Conflict('已确认图面与目标原件不匹配')
        visited.append(original_job.page)
        sets.verify_source(original_job.preview)
        origin=None
        if entry.get('split'):
            dest,origin=derivatives.destination(user,original_job,file,entry,page)
            job=dest
        else:
            if original_job.source_id!=file.blob_id:raise Conflict('原件关联已改变')
            job=original_job
            dest=review._destination(user,job,file)
        original=set_reports.reading(job)
        values=row['values']
        changes=[{'key':k,'before':'','after':v} for k,v in
                 {'code':doc.code,'title':doc.title,**group['attributes']}.items()]
        edits=[{'key':k,'before':original.get(k,''),'after':values.get(k,'')} for k in sorted(set(original)|set(values))
               if original.get(k,'')!=values.get(k,'')]
        warnings=[] if values['revision']=='A' else ['图面版本与系统首个修订 A 分别保留']
        if origin:warnings.append(f'合订 PDF 拆页件，原第 {original_job.page} 页对应本件第 {page} 页')
        evidence={'action':'create','from':None,'values':values,'reason':reason,'changes':changes,'edits':edits,
            'warnings':warnings,'actor':user.pk,'engine':job.engine,'reading':job.result,'config':job.config,
            'file':file.name,'source':file.blob.sha256,'page':page,'generation':str(job.generation),
            'preview_hash':job.preview.sha256,'preview_blob':str(job.preview_id),'capture':str(job.pk),
            'reading_hash':digest([job.engine,job.config,job.result]),
            'set_review':{'batch':str(batch.pk),'sha256':seal.sha256},
            **({'derivation':origin} if origin else {}),
            'target':{'document':str(doc.pk),'iteration':str(file.iteration_id),'attachment':str(file.pk),
                      'generation':str(dest.generation),'label':'A.1'}}
        rid=first_id if page==1 and first_id else uuid4()
        bound=TitleReview.objects.create(id=rid,capture=job,generation=job.generation,attachment=file,
            target_generation=dest.generation,page=page,actor=user,key=uuid4(),
            request_hash=digest([str(job.pk),str(job.generation),reason,values]),evidence=evidence,sha256=digest(evidence))
        if origin:derivatives.link(bound,original_job,seal)
        services.audit(user,'title.review',doc.pk,review=str(bound.pk),sha256=bound.sha256,operation='create',
                       iteration=str(file.iteration_id),page=page,batch=str(batch.pk))
    if visited!=original_pages:raise Conflict('拆页凭据不完整，整批未建档')


def commit(user,pk,data):
    user=editor(user)
    params=dict(object_data(data))
    acknowledged=params.pop('confirm_split',False)
    claim=set_actions.verified_claim(user,pk,params,SALT)
    if type(acknowledged) is not bool or acknowledged!=claim.get('split',False):
        raise ValueError('请明确核实合订原页、派生 PDF 和每个目标图号之间的对应关系')
    if not claim.get('base'):
        raise Conflict('建档预览版本已变化，请重新预览')
    # Idempotence even when the original intake was completed by our previous request.
    previous=sets.replay(user,claim['key'],digest(claim))
    if previous:return previous
    if not acknowledged:
        return _persist(user,pk,params,claim,None,{},[])
    try:
        user,batch,sources=sets.open_set(user,pk)
        plan=plan_for(batch,sources,claim['category'],True)
        if batch.version!=claim['version'] or digest(plan)!=claim['base']:
            raise Conflict('拆页预览已变化，请重新核对')
        with derivatives.prepared(plan,sources) as paths:
            if digest(plan)!=claim['proof']:raise Conflict('生成的拆页 PDF 与预览不一致')
            with derivatives.new_outputs() as created:
                return _persist(user,pk,params,claim,plan,paths,created)
    except Conflict:
        prior=sets.replay(user,claim['key'],digest(claim))
        if prior:return prior
        raise


@transaction.atomic
def _persist(user,pk,params,claim,prepared_plan,paths,created):
    key=sets.request_key(user,claim)
    previous=sets.replay(user,key,digest(claim))
    if previous:return previous
    user,batch,sources=sets.open_set(user,pk,lock=True)
    if set_actions.verified_claim(user,pk,params,SALT)!=claim:
        raise Conflict('预览已过期，请重新核对')
    intake_ids=[s.intake_id for s in sources if s.intake_id]
    if intake_ids:
        originals=list(TitleCapture.objects.select_for_update().filter(pk__in=intake_ids).order_by('pk'))
        if len(originals)!=len(set(intake_ids)) or any(j.status!='READY' or j.requested_by_id!=user.pk for j in originals):
            raise Conflict('待建档原件不再可用')
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s,hashtext(%s))',[872106702,batch.rules['namespace']])
    current=plan_for(batch,sources,claim['category'],claim['split'])
    plan=prepared_plan or current
    if (batch.version!=claim['version'] or digest(current)!=claim['base'] or digest(plan)!=claim['proof']):
        raise Conflict('预览后建档条件已变化，整批未提交')
    by_id={str(s.pk):s for s in sources}
    for source in sources:sets.verify_source(source.source)
    seal=batch.events.get(kind='SEAL')
    frozen=set_reports.verify_record(seal)['report']
    report={r['id']:r for r in frozen['items']}
    documents=[]
    mappings=[]
    for group in plan['groups']:
        doc=services.create_document(user,batch.scope,{'code':group['code'],'title':group['title'],
            'namespace':plan['namespace'],'category':plan['category']})
        doc=services.checkout(user,doc.pk,doc.version)
        prepared=[]
        for entry in group['files']:
            if entry.get('split'):
                blob=derivatives.materialize(entry,paths,created)
                note='合订 PDF 按核对图号拆页，原页映射见标题栏凭据'
            else:
                blob=by_id[entry['id']].source
                note='成套图框已核对，按原件建档'
            prepared.append((blob,entry['name'],entry['role'],note))
        first_id=uuid4()
        summary={'review':str(first_id),'file':prepared[0][1],'page':1,'sha256':prepared[0][0].sha256,
                 'batch':str(batch.pk),'seal':plan['seal'],'applied':['code','title',*group['attributes']]}
        doc=services.checkin(user,doc.pk,doc.version,doc.lock_token,prepared,claim['reason'],
            {'attributes':group['attributes']},title_evidence=summary)
        it=services.active_revision(doc).head
        if digest(it.metadata['attribute_template'])!=group['template'] or it.metadata['attributes']!=group['attributes']:
            raise Conflict('技术属性模板已变更，未提交任何建档')
        targets={f.name:f for f in it.attachments.select_related(*review.FILE_RELS)}
        for n,entry in enumerate(group['files']):
            source=by_id[entry['id']]
            target=targets[entry['name']]
            attach_reviews(user,batch,source,target,group,report,claim['reason'],first_id if n==0 else None,entry,seal)
            if entry.get('split'):
                mappings.append({'source':entry['id'],'source_pages':entry['source_pages'],
                    'document':str(doc.pk),'code':doc.code,'name':target.name,'attachment':str(target.pk),
                    'iteration':str(it.pk),'sha256':target.blob.sha256,'size':target.blob.size})
        documents.append({'id':str(doc.pk),'iteration':str(it.pk),'code':doc.code,'title':doc.title,'version':'A.1'})
    if len(mappings)!=plan['split_files'] or sum(len(m['source_pages']) for m in mappings)!=plan['split_pages']:
        raise Conflict('派生页对应关系不完整，整批未建档')
    if intake_ids:
        from django.utils import timezone
        TitleCapture.objects.filter(pk__in=intake_ids).update(status='ACCEPTED',updated=timezone.now())
    fresh=editor(user)
    for doc in Document.objects.filter(pk__in=[d['id'] for d in documents]):
        if not {'view','edit','preview'}<=access.document_actions(fresh,doc):
            raise Forbidden()
    if mappings:
        for source in sources:sets.verify_source(source.source)
        services.audit(fresh,'title.set.split',batch.pk,sources=plan['split_sources'],
            outputs=len(mappings),pages=plan['split_pages'],proof=digest(mappings),seal=plan['seal'])
    return sets.record(batch,fresh,'DRAFT',key,digest(claim),claim['reason'],{'documents':documents,
        'seal':plan['seal'],**({'derivatives':mappings} if mappings else {})})
