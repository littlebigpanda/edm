"""Same-origin administration, resume and migration APIs."""
from django.conf import settings
from django.db import IntegrityError
from django.db.models import Q,OuterRef,Subquery
from .views import api,body
from .models import Configuration,UploadSession,MigrationJob,MigrationRow,Revision
from .access import visible_documents,can
from .services import require,audit,Forbidden
from . import administration,configuration,transfers,migration_jobs

@api(('GET','POST'))
def organizations(request):
    if request.method=='POST':
        data=body(request);entry=administration.save(request.user,data.get('kind'),data)
        return {'id':entry.pk}
    return administration.data(request.user)

@api(('GET','POST'))
def configurations(request):
    require(request.user,'manage')
    if request.method=='POST':
        entry=configuration.save(request.user,body(request));return {'id':entry.pk,'version':entry.version}
    return {'items':[{'id':entry.pk,'kind':entry.kind,'key':entry.key,'active':entry.active,'version':entry.version,
        'content':entry.head.content,'sha256':entry.head.sha256,
        'history':list(entry.head.__class__.objects.filter(kind=entry.kind,key=entry.key).order_by('-number').values('number','sha256','content','actor__username','created_at'))}
        for entry in Configuration.objects.exclude(kind__in=['cad_dictionary','cad_view']).select_related('head') if entry.head_id],
        'builtin_attributes':__import__('edm.core.attributes',fromlist=['TEMPLATES']).TEMPLATES}

@api()
def upload_documents(request):
    query=request.GET.get('q','')[:100]
    docs=visible_documents(request.user,'edit').filter(Q(title__icontains=query)|Q(code__icontains=query))
    latest=Revision.objects.filter(document_id=OuterRef('pk')).order_by('-number')
    docs=docs.annotate(working_status=Subquery(latest.values('status')[:1])).filter(working_status='DRAFT')
    return {'items':[{'id':str(doc.pk),'code':doc.code,'title':doc.title,'version':doc.version,'category':doc.category}
        for doc in docs.order_by('-created_at')[:50]]}

@api(('GET','POST'))
def uploads(request):
    if request.method=='POST':return transfers.status(request.user,transfers.begin(request.user,body(request)))
    result=[]
    for session in UploadSession.objects.filter(actor=request.user).select_related('document').order_by('-created_at')[:100]:
        if can(request.user,'edit',session.document):result.append({'id':str(session.pk),'document_id':str(session.document_id),'code':session.document.code,
            'status':session.status,'expires':session.expires,'files':len(session.manifest),'receipt_iteration_id':str(session.receipt_id) if session.receipt_id else None})
    return {'items':result,'file_bytes':transfers.FILE_BYTES,'packet_bytes':transfers.PACKET_BYTES,'chunk_bytes':transfers.CHUNK_BYTES,
        'preview_source_bytes':settings.MAX_FILE_BYTES,'original_extensions':sorted(transfers.ORIGINAL_FORMATS)}

@api()
def upload_source(request,doc_id):
    return transfers.source(request.user,doc_id)

@api(('GET','POST'))
def upload_detail(request,session_id):
    if request.method=='POST':
        data=body(request);action=data.get('operation')
        if action=='verify':return transfers.verify_chunk(request.user,session_id,data.get('file_index'),data.get('offset'),data.get('sha256'))
        elif action=='commit':session=transfers.commit(request.user,session_id)
        elif action=='cancel':session=transfers.cancel(request.user,session_id)
        elif action=='rebind':session=transfers.rebind(request.user,session_id,data)
        else:raise ValueError('上传操作无效')
    else:session=UploadSession.objects.select_related('document').get(pk=session_id)
    return transfers.status(request.user,session)

@api(('POST',))
def upload_chunk(request,session_id,index,offset):
    if request.content_type!='application/octet-stream':raise ValueError('分块须使用二进制请求')
    length=request.META.get('CONTENT_LENGTH')
    if length and int(length)>transfers.CHUNK_BYTES:raise ValueError('分块超过 8 MB')
    # Authorize before reading candidate bytes, then recheck under locks in receive().
    session=UploadSession.objects.select_related('document').get(pk=session_id);transfers.authorize(request.user,session)
    payload=request.read(transfers.CHUNK_BYTES+1)
    return transfers.receive(request.user,session_id,index,offset,payload,request.headers.get('X-Chunk-SHA256',''))

@api(('GET','POST'))
def migrations(request):
    if request.method=='POST':
        data=body(request)
        if data.get('operation')=='preview':return migration_jobs.inspect(request.user,data.get('rows'))
        return migration_jobs.data(request.user,migration_jobs.plan(request.user,data))
    result=[]
    for job in MigrationJob.objects.filter(actor=request.user).order_by('-created_at')[:100]:
        try:migration_jobs.authorized(request.user,job)
        except Forbidden:continue
        result.append({'id':str(job.pk),'key':job.key,'created_at':job.created_at,'rows':job.rows.count()})
    return {'items':result}

@api(('GET','POST'))
def migration_detail(request,job_id):
    job=MigrationJob.objects.get(pk=job_id);migration_jobs.authorized(request.user,job)
    if request.method=='POST':
        data=body(request);row=job.rows.get(pk=data['row_id'])
        if data.get('operation')=='create':
            try:migration_jobs.create_row(request.user,row.pk)
            except (ValueError,IntegrityError) as error:
                message='图号冲突，未覆盖任何已有资料' if isinstance(error,IntegrityError) else str(error)
                MigrationRow.objects.filter(pk=row.pk).update(error=message[:500])
                audit(request.user,'migration.row.failed',row.pk,message=message[:500])
                raise ValueError(message)
        elif data.get('operation')=='retract':migration_jobs.retract(request.user,row.pk,data.get('reason',''))
        elif data.get('operation')=='prepare_upload':
            return transfers.status(request.user,migration_jobs.prepare_upload(request.user,row.pk,data.get('files')))
        else:raise ValueError('迁移行操作无效')
    return migration_jobs.data(request.user,job)
