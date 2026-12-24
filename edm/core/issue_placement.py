"""Optional immutable PDF point on the original formal feedback snapshot."""
import math,re
from uuid import UUID
from .models import Attachment,DrawingIssue
from .services import Forbidden,Conflict
from .access import visible_iteration,can
from .storage import verify,path_for


def payload(value):
    if value is None or value=={}:return {}
    if not isinstance(value,dict) or set(value)!={'attachment_id','sha256','page','x','y'}:
        raise ValueError('图面定位须包含具体 PDF、摘要、页码和位置')
    page,x,y=value['page'],value['x'],value['y']
    if type(page)!=int or not 1<=page<=2000 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in (x,y)):
        raise ValueError('图面页码或位置无效')
    sha=value['sha256']
    if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha):raise ValueError('PDF 源文件摘要无效')
    return {'attachment_id':str(UUID(str(value['attachment_id']))),'sha256':sha,'page':page,'x':round(float(x),6),'y':round(float(y),6)}


def attachment(release,point):
    file=Attachment.objects.select_related('blob','iteration__revision__document').get(pk=point['attachment_id'])
    if file.iteration_id!=release.snapshot.iteration_id or not file.name.lower().endswith('.pdf') or file.blob.sha256!=point['sha256']:
        raise Conflict('定位文件与反馈正式版本不一致，请重新选择')
    return file


def validate(release,point):
    file=attachment(release,point)
    if file.blob.size>100*1024*1024:raise ValueError('PDF 超出图面定位解析限额')
    verify(file.blob)
    from pypdf import PdfReader
    try:
        reader=PdfReader(path_for(file.blob),strict=True)
        if reader.is_encrypted or point['page']>len(reader.pages):raise ValueError()
    except Exception as exc:raise ValueError('无法核对 PDF 页码，请确认原件可预览且定位页存在') from exc
    return file


def describe(user,issue):
    if not issue.placement:return None
    file=attachment(issue.release,issue.placement)
    return {**issue.placement,'path':file.path,'iteration_id':str(file.iteration_id),
            'can_open':visible_iteration(user,file.iteration) and can(user,'preview',file.iteration.revision.document)}


def view(user,issue_id):
    from .drawing_issues import access
    issue=DrawingIssue.objects.select_related('release__snapshot','release__revision__document').get(pk=issue_id)
    access(user,issue)
    point=describe(user,issue)
    if not point or not point['can_open']:raise Forbidden()
    return {'issue_id':str(issue.pk),'document_id':str(issue.release.revision.document_id),'title':issue.title,
            'placement':point,'preview_url':'/api/files/'+point['attachment_id']+'/preview'}
