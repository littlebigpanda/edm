"""Authorized work list and immutable reading evidence for a particular attachment."""
import hashlib

from django.conf import settings
from django.db.models import Case, CharField, Count, Exists, F, OuterRef, Q, Subquery, Value, When
from django.db.models.fields.json import KT
from django.utils import timezone

from .. import access
from ..configuration import attribute_templates
from ..document_bundles import actor
from ..models import Attachment, Revision, TitleCapture, TitleReview
from ..services import Conflict, Forbidden, canonical
from .schema import FAILURES, FIELDS, SUPPORTED, number
from .service import JOB_RELS, clean_text, editor, file_limit, get_job, intake_scopes, layouts

BUCKETS=('processing','failed','attention','review','reviewed','unread')
PAGE_SIZE=20


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def attachment_info(file):
    if not file:return None
    it=file.iteration
    rev=it.revision
    doc=rev.document
    return {'id':str(doc.pk),'version':doc.version,'iteration':str(it.pk),'label':f'{rev.label}.{it.number}',
            'revision':rev.label,'code':doc.code,'namespace':doc.namespace,'title':doc.title,'category':doc.category,
            'attributes':it.metadata.get('attributes',{}),'locked':bool(doc.lock_owner_id and doc.lock_until
            and doc.lock_until>timezone.now()),'scope':doc.scope.name}


def compact(job):
    from .panels import codes
    result=job.result
    fields=result.get('fields',{})
    return {'id':str(job.pk),'generation':str(job.generation),'filename':job.filename,'page':job.page,
            'attachment':str(job.attachment_id) if job.attachment_id else None,
            'path':job.attachment.path if job.attachment else job.filename,
            'scope':job.intake_scope.name if job.intake_scope_id else job.attachment.iteration.revision.document.scope.name,
            'scope_id':job.intake_scope_id or job.attachment.iteration.revision.document.scope_id,
            'document':attachment_info(job.attachment),'updated':job.updated.isoformat(),
            'status':job.status,'failure':FAILURES.get(job.failure,''),
            'retry_at':job.due_at.isoformat() if job.status=='PENDING' and job.due_at else None,
            'attempts':job.attempts,'missing':result.get('missing',[]),'notes':result.get('notes',[]),
            'panel_codes':codes(result),'cad':result.get('cad'),'panel_origin':result.get('panel_origin'),
            'panel_count':len(result.get('panels',[])),'values':{k:v['value'] for k,v in fields.items()}}


def _active_files(user):
    docs=access.visible_documents(user,'edit').filter(
         access.grant_condition(user,'preview'),access.grant_condition(user,'view'))
    latest=Revision.objects.filter(document_id=OuterRef('iteration__revision__document_id')).order_by('-number')
    return Attachment.objects.filter(iteration__revision__document__in=docs,
        iteration__revision__status='DRAFT',iteration__revision__head_id=F('iteration_id'),
        iteration__revision_id=Subquery(latest.values('pk')[:1]))


def _list(user,params):
    scopes=intake_scopes(user)
    active=_active_files(user)
    query=clean_text(params.get('q',''),'检索词',120,True)
    scope=params.get('scope','')
    if scope:
        scope=number(scope,1,2147483647,'资料区')
        active=active.filter(iteration__revision__document__scope_id=scope)
    group=params.get('group','all')
    if group not in ('all','intake','draft'):raise ValueError('任务类型无效')
    page=number(params.get('page',1),1,100000,'页码')
    bucket=params.get('state','all')
    if bucket not in ('all',*BUCKETS):raise ValueError('筛选状态无效')
    intake=Q(requested_by=user,intake_scope_id__in=scopes,attachment=None,batch_source=None)
    if scope:intake&=Q(intake_scope_id=scope)
    selected=Q(attachment__in=active)
    jobs=TitleCapture.objects.filter({'intake':intake,'draft':selected,'all':intake|selected}[group]
        ).exclude(status__in=['ACCEPTED','DISMISSED'])
    allowed=Q(pk__in=[])
    for suffix in SUPPORTED:
        allowed|=Q(name__iendswith=suffix,blob__size__lte=file_limit('file'+suffix))
    unprocessed=active.filter(allowed).exclude(Exists(TitleCapture.objects.filter(attachment_id=OuterRef('pk'),page=1)))
    if group=='intake':unprocessed=unprocessed.none()
    evidence=TitleReview.objects.filter(attachment_id=OuterRef('attachment_id'),page=OuterRef('page'),
                                       target_generation=OuterRef('generation'))
    jobs=jobs.annotate(review_values=Subquery(evidence.values('evidence__values')[:1]))
    if query:
        from .panels import LIMIT
        candidates=Q(result__cad__name__icontains=query)
        for i in range(LIMIT):
            for field in ('code','title','material'):
                candidates|=Q(**{f'result__panels__{i}__values__{field}__icontains':query})
        jobs=jobs.filter(candidates|Q(review_values__code__icontains=query)|Q(review_values__title__icontains=query)|
             Q(review_values__material__icontains=query)|Q(filename__icontains=query)|Q(attachment__iteration__revision__document__code__icontains=query)|
             Q(attachment__iteration__revision__document__title__icontains=query)|
             Q(result__fields__code__value__icontains=query)|Q(result__fields__title__value__icontains=query)|
             Q(result__fields__material__value__icontains=query)|Q(attachment__iteration__metadata__attributes__material__icontains=query))
        unprocessed=unprocessed.filter(Q(name__icontains=query)|Q(iteration__revision__document__code__icontains=query)|
                Q(iteration__revision__document__title__icontains=query)|Q(iteration__metadata__attributes__material__icontains=query))
    mismatch=Q(attachment__isnull=False)&(
        ~Q(read_code=F('attachment__iteration__revision__document__code'))|
        ~Q(read_revision=F('attachment__iteration__revision__label')))
    jobs=jobs.annotate(checked=Exists(evidence),read_code=KT('result__fields__code__value'),
                       read_revision=KT('result__fields__revision__value')).annotate(bucket=Case(
        When(status__in=('RUNNING','PENDING'),then=Value('processing')),
        When(status='FAILED',then=Value('failed')),
        When(checked=True,then=Value('reviewed')),
        When(~Q(result__missing=[])|Q(result__notes__contains=['conflict'])|Q(result__notes__contains=['panel_limit'])|
             Q(result__notes__contains=['attribute_mismatch'])|mismatch,then=Value('attention')),
        default=Value('review'),output_field=CharField()))
    counts={k:0 for k in BUCKETS}
    counts.update(dict(jobs.values_list('bucket').annotate(n=Count('pk'))))
    counts['unread']=unprocessed.count()
    counts['all']=sum(counts.values())
    total=counts[bucket]
    page=min(page,max(1,(total+PAGE_SIZE-1)//PAGE_SIZE))
    start=(page-1)*PAGE_SIZE
    end=start+PAGE_SIZE
    from_tasks=counts['all']-counts['unread'] if bucket=='all' else (0 if bucket=='unread' else total)
    items=[]
    if start<from_tasks:
        if bucket!='all':jobs=jobs.filter(bucket=bucket)
        for job in jobs.select_related(*JOB_RELS).order_by('-updated','pk')[start:end]:
            items.append({**compact(job),'state':job.bucket,'review_values':job.review_values})
    if bucket in ('all','unread') and end>from_tasks:
        files=unprocessed.select_related('iteration__revision__document__scope').order_by('-iteration__created_at','pk')
        for file in files[max(0,start-from_tasks):end-from_tasks]:
            info=attachment_info(file)
            items.append({'state':'unread','attachment':str(file.pk),'page':1,'filename':file.name,'path':file.path,
                'scope':info['scope'],'scope_id':file.iteration.revision.document.scope_id,'document':info,'status':'NEW','values':{},'notes':[],'missing':[],
                'updated':file.iteration.created_at.isoformat()})
    return {'items':items,'counts':counts,'page':page,'page_size':PAGE_SIZE,'total':total,
            'intake_scopes':[{'id':i,'name':s.name} for i,s in sorted(scopes.items())],
            'trial_owner':False,'auto':settings.EDM_TITLE_BLOCK_AUTO,'ocr':settings.EDM_OCR_ENABLED}


def listing(user,params):
    if set(params)-{'page','state','q','group','scope'}:raise ValueError('未知筛选条件')
    # A processing job may advance during either read. Return only a stable result and grant set.
    result=_list(editor(user),params)
    for _ in range(2):
        fresh=_list(editor(user),params)
        if fresh==result and len(fresh['items'])==max(0,min(PAGE_SIZE,fresh['total']-(fresh['page']-1)*PAGE_SIZE)):
            return fresh
        result=fresh
    raise Conflict('识别任务正在变化，请刷新列表')


def record(row):
    e=row.evidence
    if digest(e)!=row.sha256:
        raise Conflict('核对凭据校验不通过，请联系管理员')
    return {'id':str(row.pk),'at':row.created_at.isoformat(),'user':row.actor.first_name or row.actor.username,
            'sha256':row.sha256,'page':row.page,'action':e['action'],'values':e['values'],'edits':e['edits'],
            'reason':e['reason'],'changes':e['changes'],'warnings':e['warnings'],
            'target_generation':str(row.target_generation),'generation':str(row.generation),'from':e['from'],
            'standard':e.get('reading',{}).get('standard'),'set_review':e.get('set_review'),
            'dictionary':e.get('reading',{}).get('dictionary'),'cad_origin':e.get('reading',{}).get('cad_origin'),
            'panel_origin':e.get('reading',{}).get('panel_origin'),'cad':e.get('reading',{}).get('cad'),
            'derivation':e.get('derivation')}


def stamp(job):
    return (job.generation,job.status,job.updated,job.preview_id,job.source_hash,attachment_info(job.attachment))


def detail(user,pk):
    user=editor(user)
    job=get_job(user,pk)
    history=[]
    if job.attachment_id:
        query=TitleReview.objects.filter(attachment_id=job.attachment_id,page=job.page).select_related('actor')
        history=[record(row) for row in query.order_by('-created_at')[:20]]
    from ..models import AuditEvent
    origin=AuditEvent.objects.filter(action='cad.split.child',object_id=str(job.pk)).values_list('detail',flat=True).first()
    data={**compact(job),'cad_origin':origin,'config':job.config,'result':job.result,'engine':job.engine,'sha256':job.source_hash,
          'bytes':job.source.size,'ocr':settings.EDM_OCR_ENABLED,'layouts':layouts(user),'history':history,
          'reviewed':next((r for r in history if r['target_generation']==str(job.generation)),None),
          'attributes':attribute_templates(),'preview':bool(job.preview_id),
          'fields':[{'key':k,'label':v[0],'limit':v[1]} for k,v in FIELDS.items()]}
    if stamp(job)!=stamp(get_job(user,pk)):raise Conflict('任务状态已变化，请刷新')
    return data


def _history(user,file_id):
    file=Attachment.objects.select_related('iteration__revision__document__scope').get(pk=file_id)
    doc=file.iteration.revision.document
    if (access.role(user)=='production' or doc.verification=='IMPORT_RETRACTED'
        or not access.visible_iteration(user,file.iteration) or not access.can(user,'preview',doc)):
        raise Forbidden()
    items=TitleReview.objects.filter(attachment=file).select_related('actor').order_by('-created_at')
    return {'id':str(file.pk),'iteration':str(file.iteration_id),'items':[record(row) for row in items[:100]]}


def history(user,file_id):
    data=_history(actor(user),file_id)
    if data!=_history(actor(user),file_id):raise Conflict('核对记录已变化，请刷新')
    return data
