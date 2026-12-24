"""Permission-filtered progress, a complete cross-sheet check and a frozen CSV register."""
from collections import defaultdict
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Count, Exists, Func, OuterRef, Q, Subquery, Value
from django.db.models.functions import Trim, Upper

from .. import access
from ..configuration import attribute_templates
from ..models import TitleCapture, TitleSet, TitleSetRecord
from ..query_tools import csv_response
from ..services import Conflict, Forbidden, audit
from . import panels, set_checks, set_quality, sets, standards
from .schema import FAILURES, FIELDS, number
from .service import clean_text, editor, intake_scopes, identifier
from .standards import digest

WARNINGS = {
    'attribute_mismatch':'块属性标记与提示文字不一致，请核实字段对应关系',
    'dwg_warning':'DWG 解析有简化项，请对照 CAD 原图核实',
    'match_ambiguous':'多个企业模板匹配，已改用自动定位',
    'match_none':'没有匹配的企业模板，已改用自动定位',
    'paper_unknown':'无法核实原件物理图幅',
    'conflict':'同一字段存在不同候选值',
    'ocr_off':'扫描识别未启用',
    'ocr_timeout':'扫描识别超时',
    'ocr_unavailable':'扫描识别不可用',
}
PAGE_SIZE=20


def info(batch):
    config=batch.config
    return {'id':str(batch.pk),'name':batch.name,'scope':batch.scope_id,'scope_name':batch.scope.name,
            'version':batch.version,'status':batch.status,'at':batch.updated.isoformat(),
            'template':config.get('standard') or config.get('personal'),
            'smart':bool(config.get('smart')),'matching':len(config.get('match',[])), 'vendor':config.get('vendor','')}


VIEWS=('all','reading','failed','panel','paused','open','sealed','drafted','split')


def _list(user,query,page,view='all'):
    user=editor(user)
    scopes=intake_scopes(user)
    result=[]
    active={}
    base=TitleSet.objects.filter(owner=user,company_id=user.profile.company_id,scope_id__in=scopes)
    if query:
        # Search only active sources. A superseded reading must not reappear as a corrected drawing.
        edit=TitleSetRecord.objects.filter(capture_id=OuterRef('pk'),generation=OuterRef('generation'),
            kind='EDIT').order_by('-number')
        candidates=Q(filename__icontains=query)|Q(result__cad__name__icontains=query)
        for field in ('code','title'):
            candidates|=Q(**{f'last_values__{field}__icontains':query})
            candidates|=Q(last_values__isnull=True,**{f'result__fields__{field}__value__icontains':query})
            for n in range(panels.LIMIT):
                candidates|=Q(**{f'result__panels__{n}__values__{field}__icontains':query})
        hit=TitleCapture.objects.filter(batch_source__batch_id=OuterRef('pk'),batch_source__excluded=False
            ).annotate(last_values=Subquery(edit.values('payload__values')[:1])).filter(candidates)
        base=base.filter(Q(name__icontains=query)|Q(rules__namespace__icontains=query)|Exists(hit))
    for batch in base.select_related('scope').prefetch_related('files__source','files__intake',
            'files__attachment__blob','files__attachment__iteration__revision__document__scope').order_by('-updated','pk'):
        sources=[s for s in batch.files.all() if not s.excluded]
        try:
            for source in sources:
                sets.check_source(user,batch,source)
        except (Forbidden,Conflict):
            continue
        active[str(batch.pk)]=(batch,sources)
        result.append({**info(batch),'files':len(sources),'pages':sum(s.pages for s in sources),
                       'unknown':sum(s.pages==0 for s in sources)})
    # Aggregate only authorized, retained originals. A set can need several actions at once.
    counts={str(item['batch_source__batch']):item for item in TitleCapture.objects.filter(
        batch_source__batch_id__in=active,batch_source__excluded=False
    ).values('batch_source__batch').annotate(ready=Count('pk',filter=Q(status='READY')),
        failed=Count('pk',filter=Q(status='FAILED')), pending=Count('pk',filter=Q(status__in=['PENDING','RUNNING'])),
        panel=Count('pk',filter=Q(status='READY') & (Q(result__panels__1__isnull=False)|
                    Q(result__notes__contains=['panel_limit']))))}
    done_ids={str(pk):split for pk,split in TitleSetRecord.objects.filter(
        batch_id__in=active,kind='DRAFT').annotate(has_split=Q(payload__has_key='derivatives')
        ).values_list('batch_id','has_split')}
    totals=dict.fromkeys(VIEWS,0)
    matches=[]
    for item in result:
        pk=item['id']
        for key in ('ready','failed','pending','panel'):
            item[key]=counts.get(pk,{}).get(key,0)
        tags=['all']
        if pk in done_ids:
            tags.append('drafted')
            if done_ids[pk]:tags.append('split')
        elif item['status']=='SEALED':tags.append('sealed')
        else:
            tags.append('open')
            if item['status']=='PAUSED':tags.append('paused')
            elif item['pending']:tags.append('reading')
            if item['failed']:tags.append('failed')
            if item['panel']:tags.append('panel')
        for tag in tags:totals[tag]+=1
        if view in tags:matches.append(item)
    pages=max(1,(len(matches)+PAGE_SIZE-1)//PAGE_SIZE)
    page=min(pages,page)
    rows=matches[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
    processed={str(e.batch_id):verify_record(e) for e in TitleSetRecord.objects.filter(
        batch_id__in=[r['id'] for r in rows],kind='DRAFT')}
    complete={}
    for row in rows:
        done=processed.get(row['id'],{})
        row.update(drafts=len(done.get('documents',[])),split_files=len(done.get('derivatives',[])))
        if not row['pending'] and row['status']!='SEALED':
            complete[row['id']]=active[row['id']]
    if complete:
        statuses=page_summaries(user,complete)
        for row in rows:
            row.update(statuses.get(row['id'],{}))
    return {'items':rows,'total':len(matches),'page':page,'pages':pages,'view':view,'totals':totals,
            'scopes':[{'id':s.pk,'name':s.name} for s in sorted(scopes.values(),key=lambda s:s.pk)]}


def listing(user, params):
    if set(params)-{'q','page','view'} or hasattr(params,'getlist') and any(len(params.getlist(k))!=1 for k in params):
        raise ValueError('成套任务查询条件无效')
    q=clean_text(params.get('q',''),'套图检索词',120,True)
    page=number(params.get('page',1),1,100000,'页码')
    view=params.get('view','all')
    if view not in VIEWS:raise ValueError('请选择有效的套图筛选条件')
    prior=_list(user,q,page,view)
    for _ in range(2):
        result=_list(user,q,page,view)
        if prior==result:return result
        prior=result
    raise Conflict('识别进度正在变化，请刷新')


def verify_record(event):
    actual=sets.event_digest(event.batch_id,event.number,event.actor_id,event.kind,event.capture_id,
                             event.generation,event.reason,event.payload)
    if actual!=event.sha256:raise Conflict('成套核对记录校验不通过')
    return event.payload


def reading(job):
    return {k:item.get('value','') for k,item in job.result.get('fields',{}).items() if k in FIELDS}


def corrected(job,edit):
    if edit is None:return reading(job)
    values=verify_record(edit)
    if values['reading_hash']!=digest([job.engine,job.config,job.result]):
        raise Conflict('修正记录与当前图面不符，请重新识别')
    return values['values']


def latest_edits(batch):
    return {(event.capture_id,event.generation):event for event in batch.events.filter(
        kind='EDIT').order_by('capture_id','generation','-number').distinct('capture_id','generation')}


def page_row(job,source,edit,*,summary=False):
    result=job.result
    warnings=[WARNINGS[v] for v in result.get('notes',[]) if v in WARNINGS]
    if result.get('panel_origin'):
        warnings.append('选栏只确定字段，仍保留整页。请核实整页内容与所选图号及权限一致')
    if any(v.get('source') in ('ocr','latin') for v in result.get('fields',{}).values()):
        warnings.append('含扫描识别值，请对照原图')
    claimed=set_checks.norm(result.get('fields',{}).get('format',{}).get('value',''))
    if claimed in standards.PAPERS and result.get('paper') and claimed!=result['paper']:
        warnings.append(f'图签标注 {claimed}，PDF 实际为 {result["paper"]}')
    doc=None
    if source.attachment_id:
        rev=source.attachment.iteration.revision
        doc={'namespace':rev.document.namespace,'code':rev.document.code,'revision':rev.label}
    return {'id':str(job.pk),'generation':str(job.generation),'source':str(source.pk),'filename':source.filename,
            'page':job.page,'document':doc,'status':job.status,'failure':FAILURES.get(job.failure,''),
            'values':corrected(job,edit),'confirmed':bool(edit),'edit':edit.number if edit else None,
            'standard':result.get('standard') or job.config.get('standard'), 'paper':result.get('paper',''),
            'warnings':warnings,'medium':result.get('medium',''),
            **({'panel_count':len(result.get('panels',[])),'panel_codes':panels.codes(result),'needs_panel':True} if panels.unresolved(result) else {}),
            **({'panel_origin':result['panel_origin']} if result.get('panel_origin') else {}),
            **({'pdf_static_issue':True} if result.get('pdf_static_issue') else {}),
            **({'cad':result['cad']} if result.get('cad') else {}),
            **({'personal':job.config['personal']} if job.config.get('personal') else {}),
            'width':result.get('width'),'height':result.get('height'),'rotation':result.get('rotation',0),
            'paper_measured':bool(result.get('paper_mm')),
            'matched':'matched' in result.get('notes',[]),
            'proof':'' if summary else digest([job.source_hash, str(job.generation), str(job.preview_id or ''), job.engine, job.config, result,
                            edit.sha256 if edit else None])}


def matching_codes(documents, codes):
    """Normalize for this lookup only. Keep every original library identifier unchanged."""
    text=Func('code',template='NORMALIZE(%(expressions)s, NFKC)')
    text=Func(Upper(text),Value('‐‑‒–—−'),Value('------'),function='TRANSLATE')
    text=Trim(Func(text,Value('[[:space:]]+'),Value(' '),Value('g'),function='REGEXP_REPLACE'))
    text=Func(text,Value(r' *([-./_]) *'),Value(r'\1'),Value('g'),function='REGEXP_REPLACE')
    return documents.alias(title_code_key=text).filter(title_code_key__in={set_checks.norm(c) for c in codes})


def existing_codes(user, selections):
    codes={set_checks.norm(row['values'].get('code','')) for rows in selections.values() for row in rows}-{''}
    found=defaultdict(dict)
    if codes:
        visible=access.visible_documents(user).filter(namespace__in=selections)
        matches=matching_codes(visible,codes)
        for namespace,code,revision,state in matches.values_list('namespace','code','current_release__revision__label',
                                                                 'current_release__revision__status'):
            identity=set_checks.norm(code)
            previous=found[namespace].setdefault(identity,'')
            if state=='RELEASED':
                found[namespace][identity]=revision if not previous or set_checks.norm(previous)==set_checks.norm(revision) else '（多份正式修订）'
    return found


def page_summaries(user, batches):
    """Batch the list-page lookups. Large result bodies and previews stay off the list response."""
    files={s.pk:s for batch,sources in batches.values() for s in sources}
    corrections=TitleSetRecord.objects.filter(batch_id__in=batches,kind='EDIT').order_by(
        'capture_id','generation','-number').distinct('capture_id','generation')
    edits={(e.capture_id,e.generation):e for e in corrections}
    grouped=defaultdict(list)
    by_namespace=defaultdict(list)
    for job in TitleCapture.objects.filter(batch_source_id__in=files).iterator(chunk_size=100):
        source=files[job.batch_source_id]
        pk=str(source.batch_id)
        record=page_row(job,source,edits.get((job.pk,job.generation)),summary=True)
        grouped[pk].append(record)
        by_namespace[batches[pk][0].rules['namespace']].append(record)
    existing=existing_codes(user,by_namespace)
    result={}
    for pk,(batch,sources) in batches.items():
        report=set_checks.inspect(grouped[pk],batch.rules,existing[batch.rules['namespace']])
        result[pk]={'blocked':report['blocked'],'flagged':report['flagged'],'missing_sheets':report['missing_sheets'],
                    'unresolved':report['unresolved'],'stale':any(not sets.is_current(source) for source in sources)}
    return result


def compute(user,batch,sources):
    files={s.pk:s for s in sources}
    jobs=TitleCapture.objects.filter(batch_source_id__in=files).order_by('batch_source__position','page')
    edits=latest_edits(batch)
    rows=[]
    for job in jobs:
        source=files[job.batch_source_id]
        if (job.source_id!=source.source_id or job.source_hash!=source.source_hash or job.requested_by_id!=user.pk
                or job.intake_scope_id!=batch.scope_id or job.filename!=source.filename):
            raise Conflict('原件与识别页关联不一致')
        rows.append(page_row(job,source,edits.get((job.pk,job.generation))))
    details=[]
    for source in sources:
        same=[r for r in rows if r['source']==str(source.pk)]
        if [r['page'] for r in same]!=list(range(1,max(1,source.pages)+1)):
            raise Conflict('识别页登记不完整，请联系管理员')
        stale=not sets.is_current(source)
        details.append({'id':str(source.pk),'name':source.filename,'sha256':source.source_hash,
            'position':source.position,'pages':source.pages,'ready':sum(r['status']=='READY' for r in same),
            'type':'draft' if source.attachment_id else 'intake' if source.intake_id else 'upload','stale':stale})
    ns=batch.rules['namespace']
    data=set_checks.inspect(rows,batch.rules,existing_codes(user,{ns:rows})[ns])
    data['sources']=details
    data['ready']=sum(r['status']=='READY' for r in rows)
    data['running']=sum(r['status']=='RUNNING' for r in rows)
    data['unknown']=sum(not s.pages for s in sources)
    data['stale']=any(item['stale'] for item in details)
    data['can_seal']=data['can_seal'] and not data['unknown'] and not data['stale']
    data['rules']=batch.rules
    return data


def draft_notes(report,sources):
    """Explain structural limits before the owner freezes the set. No lookup of hidden documents."""
    if any(s.attachment_id for s in sources):
        return ['含既有档案草稿。本套仅用于核对，原草稿需回文档库办理。']
    if report['pending'] or report['counts']['failed']:
        return []
    notes=[]
    codes=defaultdict(set)
    spellings=defaultdict(set)
    titles=defaultdict(set)
    names=defaultdict(set)
    revisions=defaultdict(set)
    for row in report['items']:
        code=row['values'].get('code','')
        if not code:continue
        name=set_checks.norm(code)
        codes[row['source']].add(name)
        spellings[name].add(code)
        titles[name].add(row['values'].get('title',''))
        revisions[name].add(row['values'].get('revision',''))
        names[name,row['filename'].casefold()].add(row['source'])
    if any(len(codes[str(s.pk)])>1 and not s.filename.lower().endswith('.pdf') for s in sources):
        notes.append('非 PDF 原件包含多个图号，可留存核对结果。建档需要各图号的独立原件。')
    if any(r.get('pdf_static_issue') and len(codes[r['source']])>1 for r in report['items']):
        notes.append('合订 PDF 含表单、签名、批注、图层、附件或打开动作，不能自动拆页。需建档时请在封存前换成经核实的静态 PDF。')
    if any(len(group)>1 for group in spellings.values()):
        notes.append('同一图号有多种原始写法。请对照图面核实图号，系统不会擅自统一编号。')
    if any(len(group)>1 for group in titles.values()):
        notes.append('同一图号有不同名称。请核实各张名称后再按图号合并。')
    if any(len(group)>1 for group in revisions.values()):
        notes.append('同一图号的版本写法不一致，请对照各页原图核实版本。')
    if any(sum(len(codes.get(key,()))==1 for key in group)>1 for group in names.values()):
        notes.append('同一图号的多份原件存在同名文件，无法自动合并。')
    if any(f['kind']=='duplicate' and not f['blocking'] for f in report['findings']):
        notes.append('所选编号空间已有可见图号，不能重复建为新档案。')
    return notes


def _detail(user,pk):
    user,batch,sources=sets.open_set(user,pk)
    if batch.status=='SEALED':
        event=batch.events.get(kind='SEAL')
        report=verify_record(event)['report']
        seal={'proof':event.sha256,'reason':event.reason,'at':event.created_at.isoformat()}
        report={**report,'can_seal':False}
    else:
        report=compute(user,batch,sources)
        seal=None
    events=list(batch.events.defer('payload').order_by('-number')[:60])
    edit_numbers=[r['edit'] for r in report['items'] if r.get('edit')]
    edits={e.number:e for e in batch.events.filter(kind='EDIT',number__in=edit_numbers)}
    for edit in edits.values():verify_record(edit)
    quality=set_quality.metrics(report,edits)
    draft=batch.events.filter(kind='DRAFT').first()
    completed=[]
    mappings=[]
    split_sources=[]
    for source in sources:
        if source.attachment_id or not source.filename.lower().endswith('.pdf'):continue
        codes={r['values'].get('code') for r in report['items'] if r['source']==str(source.pk)
               and r['status']=='READY' and r['values'].get('code')}
        if len(codes)>1:
            split_sources.append({'id':str(source.pk),'name':source.filename,'codes':len(codes),'pages':source.pages})
    if draft:
        payload=verify_record(draft)
        docs=payload['documents']
        mappings=payload.get('derivatives',[])
        visible=set(map(str,access.visible_documents(user).filter(pk__in=[d['id'] for d in docs]).values_list('pk',flat=True)))
        completed=[d for d in docs if d['id'] in visible]
        if any(m['document'] not in visible for m in mappings):raise Forbidden()
    return {**info(batch), **report, 'quality':quality, 'seal':seal, 'drafted':bool(draft), 'documents':completed,
            'can_export':exportable(user,batch,sources),'draft_notes':[] if draft else draft_notes(report,sources),
            'split_sources':split_sources,'derivatives':mappings,
            'categories':[t['category'] for t in attribute_templates()],
            'history':[{'kind':e.kind,'number':e.number,'at':e.created_at.isoformat(),'reason':e.reason,
                        'id':str(e.capture_id or ''),'sha256':e.sha256} for e in events],
            'check_hash':digest(report)}


def detail(user,pk):
    data=_detail(user,pk)
    for _ in range(2):
        fresh=_detail(user,pk)
        if data==fresh:return data
        data=fresh
    raise Conflict('批次或权限在读取时变化，请刷新')


def get_sheet(user,pk,sheet):
    user,batch,sources=sets.open_set(user,pk)
    job=TitleCapture.objects.select_related('source','preview').get(
        pk=identifier(sheet),batch_source_id__in=[s.pk for s in sources])
    return batch,job


def _sheet(user,pk,sheet):
    batch, job=get_sheet(user,pk,sheet)
    history=list(job.set_events.filter(kind='EDIT').order_by('-number')[:50])
    current=next((event for event in history if event.generation==job.generation),None)
    config=job.config
    if config.get('match') and job.result.get('standard'):
        config=next((c for c in batch.config['match'] if c.get('standard')==job.result['standard']),config)
    return {'id':str(job.pk),'generation':str(job.generation),'filename':job.filename,'page':job.page,
            'scope_id':job.intake_scope_id,'config':config,'ocr':settings.EDM_OCR_ENABLED,
            'status':job.status,'preview':bool(job.preview_id),'failure':FAILURES.get(job.failure,''),
            'result':job.result,'values':corrected(job,current),'original':reading(job),
            'sha256':job.source_hash,'engine':job.engine,'batch_version':batch.version,'batch_id':str(batch.pk),
            'history':[{'number':r.number,'reason':r.reason,'at':r.created_at.isoformat(),
                        'current':r.generation==job.generation,'changes':verify_record(r)['changes']} for r in history],
            'image_url':f'/api/title-blocks/sets/{batch.pk}/pages/{job.pk}/sheet?generation={job.generation}'}


def sheet(user,pk,sheet):
    original=_sheet(user,pk,sheet)
    if original!=_sheet(user,pk,sheet):raise Conflict('本页或权限已经变化，请刷新')
    return original


def exportable(user,batch,sources):
    if not sources:return False
    actions=('download','download_pdf')
    if any(not source.attachment_id for source in sources):
        if not any(access.can(user,action,scope=batch.scope) for action in actions):
            return False
    docs={s.attachment.iteration.revision.document_id:s.attachment.iteration.revision.document
          for s in sources if s.attachment_id}
    for source in sources:
        for child in getattr(source,'_derived_files',()):
            doc=child.iteration.revision.document
            docs[doc.pk]=doc
    return all(set(actions)&access.document_actions(user,doc) for doc in docs.values())


def export_snapshot(user,pk,mode='pages'):
    user,batch,sources=sets.open_set(user,pk)
    if not exportable(user,batch,sources):raise Forbidden()
    data=_detail(user,pk)
    if not data['can_export']:raise Forbidden()
    if mode=='quality':return set_quality.table(data),data['check_hash'],data['status']
    if mode=='origins':
        if not data['derivatives'] or not data['seal']:raise Conflict('本套尚无已建档的拆页记录')
        index={s['id']:s for s in data['sources']}
        rows=[]
        for mapping in data['derivatives']:
            original=index[mapping['source']]
            for new_page,old_page in enumerate(mapping['source_pages'],1):
                rows.append([data['name'],data['scope_name'],data['rules']['namespace'],mapping['code'],'A.1',
                             original['name'],old_page,original['sha256'],mapping['name'],new_page,
                             mapping['sha256'],mapping['iteration'],data['seal']['proof']])
        rows.sort(key=lambda r:(r[5],r[6],r[3]))
        return rows,digest([data['check_hash'],data['derivatives']]),data['status']
    rows=[]
    corrections={e.number:e for e in batch.events.filter(kind='EDIT',number__in=[
        item['edit'] for item in data['items'] if item.get('edit')])}
    for row in data['items']:
        standard=row.get('standard') or {}
        findings=[data['findings'][i-1] for i in row['issues']]
        state='识别失败' if row['status']=='FAILED' else '尚未完成' if row['status']!='READY' else (
            '需处理' if any(f['blocking'] for f in findings) else '已核实' if row['confirmed'] else '已识别')
        common=[data['name'],data['scope_name'],data['rules']['namespace'],data['version'],
            '已确认' if data['seal'] else '核对中',row['filename'],row['page'],state]
        fields=[row['values'].get(k,'') for k in FIELDS]
        stamp=[row['proof'],data['seal']['proof'] if data['seal'] else '']
        if mode=='issues':
            if row['status'] in ('PENDING','RUNNING'):
                rows.append(common+['','尚未完成','等待读图','本页还未完成识别，不能据此判定齐套','','','','']+stamp)
            for f in findings:
                rows.append(common+[f['id'],set_checks.LABELS[f['kind']],'待处理' if f['blocking'] else '已提示',
                    f['message'],row['values'].get('code',''),row['values'].get('sheet',''),
                    row['values'].get('revision',''),set_checks.ranges(f['missing'])]+stamp)
            continue
        event=corrections.get(row['edit'])
        raw=verify_record(event)['original'] if event else {}
        changed=' / '.join(FIELDS[k][0]+' '+(raw.get(k) or '空')+' → '+(row['values'].get(k) or '空')
                           for k in FIELDS if event and raw.get(k,'')!=row['values'].get(k,''))
        rows.append(common+fields+[row['sheet'] or '',row['total'] or '',standard.get('name',''),standard.get('version',''),
            row['paper'],' / '.join(f['message'] for f in findings),event.reason if event else '',changed,
            (row.get('cad') or {}).get('name',''),(row.get('cad') or {}).get('signature',''),
            row.get('panel_count') or (row.get('panel_origin') or {}).get('count',''),
            (row.get('panel_origin') or {}).get('index','')]+stamp)
    if mode=='issues':
        for item in data['findings']:
            if item['pages']:continue
            expected=item['expected']
            rows.append([data['name'],data['scope_name'],data['rules']['namespace'],data['version'],
                '已确认' if data['seal'] else '核对中','','','尚未匹配' if data.get('unresolved') else '应收未到',
                item['id'],set_checks.LABELS[item['kind']],
                '待处理',item['message'],expected['code'],'',expected['revision'],set_checks.ranges(item['missing']),'',''])
    return rows,data['check_hash'],data['status']


@transaction.atomic
def export(user,pk,mode='pages'):
    if mode not in ('pages','issues','quality','origins'):raise ValueError('请选择逐页清单、问题明细、识别统计或拆页对照表')
    user=editor(user)
    with connection.cursor() as cur:
        cur.execute('SELECT pg_try_advisory_xact_lock(%s,%s)',[872106701,user.pk])
        if not cur.fetchone()[0]:raise Conflict('当前账号正在导出另一份套图检查表')
    rows,proof,status=export_snapshot(user,pk,mode)
    columns=['套图','资料区','编号空间','核对序号','确认状态','原文件名','物理页码','页状态']
    if mode=='issues':
        columns+=['问题序号','问题类型','处理要求','检查结果','图号','张次','版本','缺少张次']
    else:
        columns+=[*[f[0] for f in FIELDS.values()],'解析张次','图面总张数','企业模板','模板版本',
                  'PDF 实际图幅','检查结果','本页核对依据','相对原读数修正','DWG 空间','DWG 版本码','候选栏数','采用栏位']
    columns+=['本页摘要','确认凭据']
    if mode=='quality':columns=set_quality.COLUMNS
    if mode=='origins':
        columns=['套图','资料区','编号空间','图号','建档迭代','合订原件','原件物理页','原件摘要','派生 PDF',
                 '派生页','派生摘要','目标迭代标识','整套确认凭据']
    def cell(value):
        if isinstance(value,str) and value.isdigit() and (value.startswith('0') or len(value)>15):
            return "'"+value
        return value
    response=csv_response(columns,[[cell(c) for c in row] for row in rows],'drawing-set-'+mode+'-'+str(pk)+'.csv')
    if (rows,proof,status)!=export_snapshot(user,pk,mode):
        raise Conflict('准备台账期间识别结果、范围或权限已变化，请刷新后重新导出')
    response['X-EDM-Row-Count']=str(len(rows))
    audit(user,'title.set.export',pk,mode=mode,rows=len(rows),proof=proof,sha256=response['X-Content-SHA256'])
    return response
