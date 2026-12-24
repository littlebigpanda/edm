"""Endpoints for the controlled drawing desk."""
import json
from django.http import FileResponse
from django.urls import path

from ..services import Conflict, Forbidden, audit
from ..storage import path_for, verify
from ..views import api, body
from . import queries, review, service, set_actions, set_drafts, set_reports, sets, standards, standard_workflow


@api()
def index(request):
    return queries.listing(request.user,request.GET)


@api(('POST',))
def queue(request):
    return service.queue(request.user,body(request))


@api(('POST',))
def intake(request):
    if len(request.FILES.getlist('file'))!=1 or set(request.FILES)!={'file'}:
        raise ValueError('请一次提交一份原件')
    return service.intake(request.user,request.POST,request.FILES['file'])


@api(('POST',))
def layouts(request):
    return service.save_layout(request.user,body(request))


@api()
def detail(request,pk):
    return queries.detail(request.user,pk)


@api()
def sheet(request,pk):
    job=service.get_job(request.user,pk)
    service.current_generation(job,dict(generation=request.GET.get('generation')))
    if job.status!='READY' or not job.preview_id:raise Conflict('核对图尚未生成')
    verify(job.source)
    verify(job.preview)
    audit(request.user,'title.sheet',pk,page=job.page,generation=str(job.generation))
    current=service.get_job(request.user,pk)
    if queries.stamp(current)!=queries.stamp(job):raise Conflict('核对图已更新，请刷新')
    reply=FileResponse(path_for(job.preview).open('rb'),content_type='image/png',filename='sheet.png')
    reply['X-Content-Type-Options']='nosniff'
    return reply


@api(('POST',))
def reread(request,pk):
    return service.reread(request.user,pk,body(request))


@api(('POST',))
def preview(request,pk):
    return review.preview(request.user,pk,body(request))


@api(('POST',))
def commit(request,pk):
    return review.commit(request.user,pk,body(request))


@api()
def history(request,attachment_id):
    return queries.history(request.user,attachment_id)


@api(('GET','POST'))
def enterprise(request):
    if request.method=='GET':return standards.listing(request.user)
    return standards.save(request.user,body(request))


@api()
def versions(request,pk):
    return standards.listing(request.user,pk)


@api(('GET','POST'))
def standard_review(request):
    if request.method=='GET':return standard_workflow.listing(request.user,request.GET)
    return standard_workflow.change(request.user,body(request))


def register(request,pk=None):
    if request.content_type=='multipart/form-data':
        if set(request.POST)!={'data'} or len(request.POST.getlist('data'))!=1 or set(request.FILES)-{'files'}:
            raise ValueError('请核对全部成套原件')
        data=json.loads(request.POST['data'])
        files=request.FILES.getlist('files')
    else:
        data=body(request)
        files=()
    return sets.register(request.user,data,files,pk)


@api(('GET','POST'))
def batches(request):
    if request.method=='GET':return set_reports.listing(request.user,request.GET)
    return register(request)


@api(('POST',))
def add(request,pk):
    return register(request,pk)


@api()
def report(request,pk):return set_reports.detail(request.user,pk)


@api(('POST',))
def change(request,pk):return set_actions.change(request.user,pk,body(request))


@api(('POST',))
def seal_preview(request,pk):return set_actions.preview(request.user,pk,body(request))


@api(('POST',))
def seal(request,pk):return set_actions.seal(request.user,pk,body(request))


@api(('POST',))
def draft_preview(request,pk):return set_drafts.preview(request.user,pk,body(request))


@api(('POST',))
def drafts(request,pk):return set_drafts.commit(request.user,pk,body(request))


@api()
def register_csv(request,pk):
    if set(request.GET)-{'mode'} or len(request.GET.getlist('mode'))>1:
        raise ValueError('成套检查表按本套全部保留页导出')
    return set_reports.export(request.user,pk,request.GET.get('mode','pages'))


def _original(user,pk,source,params):
    user,batch,sources=sets.open_set(user,pk)
    if batch.status!='SEALED' or not set_reports.exportable(user,batch,sources):
        raise Forbidden()
    item=next((s for s in sources if s.pk==source),None)
    if not item or not item.filename.lower().endswith('.pdf') or not getattr(item,'_derived_files',None):
        raise Forbidden()
    plan=set_reports.verify_record(batch.events.get(kind='DRAFT'))
    links=[m for m in plan.get('derivatives',[]) if m['source']==str(item.pk)]
    if not links:raise Forbidden()
    if {str(f.pk) for f in item._derived_files}!={d['attachment'] for d in links}:
        raise Conflict('合订件与拆页台账不一致')
    if params['sha256']!=item.source_hash or str(batch.version)!=params['version']:
        raise Conflict('套图记录或原件已变化，请重新核对')
    return item


@api()
def original(request,pk,source):
    if set(request.GET)!={'version','sha256'} or any(len(request.GET.getlist(k))!=1 for k in request.GET):
        raise ValueError('请从已建档的拆页记录中下载合订原件')
    item=_original(request.user,pk,source,request.GET)
    sets.verify_source(item.source)
    current=_original(request.user,pk,source,request.GET)
    if current.source_id!=item.source_id:raise Conflict('合订原件已变化')
    audit(request.user,'title.set.original',pk,source=str(source),sha256=item.source_hash)
    response=FileResponse(path_for(item.source).open('rb'),as_attachment=True,filename=item.filename,
                          content_type='application/pdf')
    response['X-Content-SHA256']=item.source_hash
    response['X-Content-Type-Options']='nosniff'
    return response


@api()
def page(request,pk,sheet):return set_reports.sheet(request.user,pk,sheet)


@api()
def page_image(request,pk,sheet):
    if set(request.GET)!={'generation'} or len(request.GET.getlist('generation'))!=1:
        raise ValueError('页码或核对版本无效')
    batch,job=set_reports.get_sheet(request.user,pk,sheet)
    service.current_generation(job,{'generation':request.GET.get('generation')})
    if job.status!='READY' or not job.preview_id:raise Conflict('核对图尚未生成')
    sets.verify_source(job.source)
    sets.verify_source(job.preview)
    fresh,active=set_reports.get_sheet(request.user,pk,sheet)
    if (batch.version,job.generation,job.status,job.preview_id)!=(fresh.version,active.generation,active.status,active.preview_id):
        raise Conflict('核对图已更新，请刷新批次')
    audit(request.user,'title.set.sheet',pk,capture=str(sheet),page=job.page,generation=str(job.generation))
    reply=FileResponse(path_for(job.preview).open('rb'),content_type='image/png',filename='sheet.png')
    reply['X-Content-Type-Options']='nosniff'
    return reply


from . import cad_dictionary,cad_output,cad_styles


@api(('GET','POST'))
def dictionary(request):
    if request.method=='POST':return cad_dictionary.save(request.user,body(request))
    scope=int(request.GET.get('scope',''))
    result=cad_dictionary.listing(request.user,scope)
    if result!=cad_dictionary.listing(request.user,scope):raise Conflict('字典或授权已变化')
    return result


@api(('GET','POST'))
def styles(request):
    if request.method=='POST':return cad_styles.save(request.user,body(request))
    scope=int(request.GET.get('scope',''))
    response=cad_styles.listing(request.user,scope)
    if response!=cad_styles.listing(request.user,scope):raise Conflict('显示设置或权限已变化')
    return response


@api(('POST',))
def vector(request,pk):return cad_output.vector(request.user,pk,body(request))


@api(('POST',))
def file_vector(request,pk):return cad_output.vector(request.user,pk,body(request),library=True)


@api(('POST',))
def output_preview(request):return cad_output.preview(request.user,body(request))


@api(('POST',))
def output_download(request):return cad_output.export(request.user,body(request))


@api(('POST',))
def output_jobs(request):return cad_output.export(request.user,body(request),enqueue=True)


@api(('POST',))
def compare_cad(request,pk):
    from .cad_compare import compare
    return compare(request.user,pk,body(request))


urlpatterns=[
    path('cad/documents/<uuid:pk>/compare',compare_cad),
    path('cad/files/<uuid:pk>/vector',file_vector),
    path('cad/styles',styles),path('cad/dictionary',dictionary),path('<uuid:pk>/vector',vector),
    path('cad/preview',output_preview),path('cad/download',output_download),path('cad/jobs',output_jobs),
    path('standard-reviews',standard_review),
    path('standards',enterprise),path('standards/<uuid:pk>',versions),
    path('sets',batches),path('sets/<uuid:pk>',report),path('sets/<uuid:pk>/add',add),
    path('sets/<uuid:pk>/change',change),path('sets/<uuid:pk>/export',register_csv),
    path('sets/<uuid:pk>/preview',seal_preview),path('sets/<uuid:pk>/seal',seal),
    path('sets/<uuid:pk>/draft-preview',draft_preview),path('sets/<uuid:pk>/drafts',drafts),
    path('sets/<uuid:pk>/sources/<uuid:source>/original',original),
    path('sets/<uuid:pk>/pages/<uuid:sheet>',page), path('sets/<uuid:pk>/pages/<uuid:sheet>/sheet',page_image),
    path('',index),path('queue',queue),path('intake',intake),path('layouts',layouts),
    path('history/<uuid:attachment_id>',history),
    path('<uuid:pk>',detail),path('<uuid:pk>/sheet',sheet),path('<uuid:pk>/reread',reread),
    path('<uuid:pk>/preview',preview),path('<uuid:pk>/commit',commit),
]
