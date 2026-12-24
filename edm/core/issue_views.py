from .views import api,body
from .models import DrawingIssue
from . import drawing_issues as issues

def payload(request):
    data=body(request)
    if not isinstance(data,dict):raise ValueError('请求须为对象')
    return data

@api(('GET','POST'))
def saved_filters(request):
    from .issue_filters import listing,write
    return listing(request.user) if request.method=='GET' else write(request.user,payload(request))

@api()
def saved_filter(request,filter_id):
    from .issue_filters import get
    return get(request.user,filter_id)

@api()
def options(request,doc_id):return issues.options(request.user,doc_id)

@api()
def template(request,doc_id,template_id):
    import re
    from .issue_templates import prefill
    value=request.GET.get('version','')
    if set(request.GET)!={'version'} or len(request.GET.getlist('version'))!=1 or not re.fullmatch(r'[1-9][0-9]{0,8}',value):
        raise ValueError('请提供所选模板的当前版本')
    return prefill(request.user,doc_id,template_id,int(value))

@api(('GET','POST'))
def index(request):
    return issues.listing(request.user,request.GET) if request.method=='GET' else issues.create(request.user,payload(request))

@api()
def detail(request,issue_id):
    issue=DrawingIssue.objects.select_related('release__revision__document','release__snapshot','creator').get(pk=issue_id)
    return issues.serialize(request.user,issue,True)

@api(('POST',))
def event(request,issue_id):return issues.act(request.user,issue_id,payload(request))

@api(('POST',))
def watch(request,issue_id):
    from .issue_watch import change
    return change(request.user,issue_id,payload(request))

@api(('POST',))
def batch_options(request):
    from .issue_batch import options
    return options(request.user,payload(request))

@api(('POST',))
def batch_preview(request):
    from .issue_batch import preview
    return preview(request.user,payload(request))

@api(('POST',))
def batch_commit(request):
    from .issue_batch import commit
    return commit(request.user,payload(request))

@api()
def resolution_option(request,issue_id):
    from .issue_resolution import option
    return option(request.user,issue_id)

@api(('GET','POST'))
def changes(request,issue_id):
    from .issue_changes import options,write
    if request.method=='POST':return write(request.user,issue_id,payload(request))
    if set(request.GET)-{'q'} or len(request.GET.getlist('q'))>1:raise ValueError('变更查询条件无效')
    return options(request.user,issue_id,request.GET.get('q',''))

@api()
def change_resolution(request,issue_id,link_id):
    from .issue_changes import resolution_option
    return resolution_option(request.user,issue_id,link_id)

@api(('GET','POST'))
def change_drafts(request,issue_id):
    from .issue_change_drafts import options,write
    if request.method=='POST':return write(request.user,issue_id,payload(request))
    if request.GET:raise ValueError('草稿候选不接受附加查询条件')
    return options(request.user,issue_id)

@api()
def placement(request,issue_id):
    from .issue_placement import view
    return view(request.user,issue_id)

@api()
def export(request):
    from .issue_reports import export as export_report
    return export_report(request.user,request.GET)

@api()
def report(request,issue_id):
    import re
    from .issue_pdf import export as export_report
    value=request.GET.get('sequence','')
    if set(request.GET)!={'sequence'} or len(request.GET.getlist('sequence'))!=1 or not re.fullmatch(r'0|[1-9][0-9]{0,2}',value):
        raise ValueError('请从当前问题详情导出报告')
    return export_report(request.user,issue_id,int(value))

@api()
def notices(request):
    from .issue_notices import feed
    return feed(request.user,request.GET)

@api()
def unread_notices(request):
    from .issue_notices import unread
    return unread(request.user)

@api(('POST',))
def read_notices(request):
    from .issue_notices import mark_read
    return mark_read(request.user,payload(request).get('ids'))

@api(('POST',))
def evidence_upload(request,issue_id):
    from .issue_evidence import upload,MAX_IMAGE_BYTES
    if int(request.META.get('CONTENT_LENGTH') or 0)>MAX_IMAGE_BYTES+65536:raise ValueError('单张证据图片不能超过 10 MiB')
    if set(request.FILES)!={'file'} or len(request.FILES.getlist('file'))!=1:raise ValueError('每次请选择一张证据图片')
    return upload(request.user,issue_id,{'key':request.POST.get('key'),'sequence':int(request.POST.get('sequence','-1')),'text':request.POST.get('text')},request.FILES['file'])

@api(('POST',))
def evidence_withdraw(request,issue_id,evidence_id):
    from .issue_evidence import withdraw
    return withdraw(request.user,issue_id,evidence_id,payload(request))

@api(('GET','HEAD'))
def evidence_file(request,evidence_id,kind):
    from pathlib import PurePosixPath
    from urllib.parse import quote
    from django.http import FileResponse,HttpResponse
    from .models import DrawingIssueEvidence
    from .services import Forbidden,audit
    from .access import can
    from .storage import verify,path_for
    from .file_formats import validate_image
    row=DrawingIssueEvidence.objects.select_related('blob','event__issue__release__revision__document').get(pk=evidence_id)
    doc,_=issues.access(request.user,row.event.issue)
    if hasattr(row,'withdrawal'):raise Forbidden()
    if kind not in {'preview','download'}:raise ValueError('图片读取方式无效')
    if kind=='download' and not (can(request.user,'download',doc) or can(request.user,'download_pdf',doc)):raise Forbidden()
    verify(row.blob);mime=validate_image(row.blob,PurePosixPath(row.name).suffix.lower())
    response=HttpResponse(content_type=mime) if request.method=='HEAD' else FileResponse(path_for(row.blob).open('rb'),content_type=mime)
    response['Content-Length']=str(row.blob.size);response['X-Content-SHA256']=row.blob.sha256
    response['Content-Disposition']=f'{"inline" if kind=="preview" else "attachment"}; filename*=UTF-8\'\'{quote(row.name)}'
    response['Content-Security-Policy']="sandbox; default-src 'none'"
    audit(request.user,'drawing.issue.evidence.'+kind,doc.pk,issue=str(row.event.issue_id),evidence=str(row.pk),sha256=row.blob.sha256)
    return response
