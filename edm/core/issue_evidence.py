"""Issue-only image evidence; immutable originals with append-only withdrawal."""
import hashlib,io,warnings
from pathlib import PurePosixPath
from uuid import UUID
from PIL import Image
from django.db.models import Sum
from .models import DrawingIssueEvidence,DrawingIssueEvidenceWithdrawal
from .file_formats import INLINE_IMAGES
from .access import can
from .services import Forbidden,Conflict
from . import drawing_issues as issues

MAX_IMAGE_BYTES=10*1024*1024
MAX_IMAGES=20
MAX_TOTAL_BYTES=100*1024*1024

def prepare(upload):
    name=str(upload.name)
    if not name or len(name)>180 or '/' in name or '\\' in name or any(ord(c)<32 for c in name):raise ValueError('图片文件名无效')
    suffix=PurePosixPath(name).suffix.lower()
    if suffix not in INLINE_IMAGES:raise ValueError('问题证据仅支持 PNG、JPEG 或 WebP 图片')
    if upload.size>MAX_IMAGE_BYTES:raise ValueError('单张证据图片不能超过 10 MiB')
    data=bytearray()
    for chunk in upload.chunks():
        data.extend(chunk)
        if len(data)>MAX_IMAGE_BYTES:raise ValueError('单张证据图片不能超过 10 MiB')
    if not data:raise ValueError('证据图片不能为空')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format!=INLINE_IMAGES[suffix][0] or image.width*image.height>20_000_000 or getattr(image,'n_frames',1)!=1:
                    raise ValueError('证据图片须为单帧且不超过 2000 万像素，格式须与扩展名一致')
                image.verify()
            with Image.open(io.BytesIO(data)) as image:image.load()
    except (OSError,Image.DecompressionBombError,Image.DecompressionBombWarning) as exc:
        raise ValueError('证据图片损坏或无法安全读取') from exc
    return {'kind':'ADD','name':name,'mime':INLINE_IMAGES[suffix][1],'size':len(data),
            'sha256':hashlib.sha256(data).hexdigest(),'content':bytes(data)}

def validate_append(user,issue,state,doc,data):
    if data['kind']=='ADD':
        qs=DrawingIssueEvidence.objects.filter(event__issue=issue)
        total=qs.aggregate(size=Sum('blob__size'))['size'] or 0
        if qs.count()>=MAX_IMAGES or total+data['size']>MAX_TOTAL_BYTES:
            raise Conflict('每个问题最多保留 20 张、合计 100 MiB 的证据，含已撤下记录')
    elif data['kind']=='WITHDRAW':
        row=DrawingIssueEvidence.objects.select_related('event').get(pk=data['id'],event__issue=issue)
        if hasattr(row,'withdrawal'):raise Conflict('此证据已撤下，请刷新问题')
        if user.pk!=row.event.actor_id and not can(user,'publish',doc):raise Forbidden()
    else:raise ValueError('证据操作无效')

def persist(event,data):
    if data['kind']=='ADD':
        from .storage import store
        blob=store(io.BytesIO(data['content']),max_bytes=MAX_IMAGE_BYTES)
        DrawingIssueEvidence.objects.create(event=event,blob=blob,name=data['name'],mime=data['mime'])
    else:DrawingIssueEvidenceWithdrawal.objects.create(event=event,evidence_id=data['id'])

def upload(user,issue_id,data,file):
    # Reject inaccessible issues before decoding the image, then reload identity after I/O.
    from .models import DrawingIssue
    issue=DrawingIssue.objects.select_related('release__revision__document').get(pk=issue_id)
    issues.access(user,issue)
    prepared=prepare(file)
    from .document_bundles import actor
    return issues.act(actor(user),issue_id,{**data,'action':'COMMENT'},_evidence=prepared)

def withdraw(user,issue_id,evidence_id,data):
    return issues.act(user,issue_id,{**data,'action':'COMMENT'},_evidence={'kind':'WITHDRAW','id':str(UUID(str(evidence_id)))})

def listing(user,issue,state,doc):
    can_comment=issues.capabilities(user,issue,state,doc)['comment']
    downloadable=can(user,'download',doc) or can(user,'download_pdf',doc)
    result=[]
    for row in DrawingIssueEvidence.objects.filter(event__issue=issue).select_related('blob','event__actor','withdrawal__event__actor').order_by('event__sequence'):
        withdrawn=hasattr(row,'withdrawal')
        value={'id':str(row.pk),'name':row.name,'mime':row.mime,'size':row.blob.size,'sha256':row.blob.sha256,
               'sequence':row.event.sequence,'actor':issues.person(row.event.actor),'created_at':row.event.created_at,'description':row.event.text,
               'withdrawn':withdrawn,'can_withdraw':not withdrawn and can_comment and (row.event.actor_id==user.pk or can(user,'publish',doc)),
               'preview_url':None if withdrawn else f'/api/issue-evidence/{row.pk}/preview',
               'download_url':f'/api/issue-evidence/{row.pk}/download' if not withdrawn and downloadable else None}
        if withdrawn:value['withdrawal']={'actor':issues.person(row.withdrawal.event.actor),'text':row.withdrawal.event.text,'created_at':row.withdrawal.event.created_at,'sequence':row.withdrawal.event.sequence}
        result.append(value)
    return result

def event_payload(event):
    if hasattr(event,'evidence'):
        row=event.evidence
        return {'kind':'ADD','name':row.name,'mime':row.mime,'size':row.blob.size,'sha256':row.blob.sha256}
    if hasattr(event,'evidence_withdrawal'):return {'kind':'WITHDRAW','id':str(event.evidence_withdrawal.evidence_id)}
    return None
