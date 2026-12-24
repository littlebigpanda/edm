"""Append-only PDF discussion anchored to an immutable attachment and page."""
import math
from pathlib import Path
from django.db import transaction
from pypdf import PdfReader
from .models import Attachment, DrawingComment, DrawingCommentEvent
from .views import api, body
from .services import require, audit, Forbidden, Conflict
from .access import visible_iteration, can
from .configuration import text
from .storage import path_for


def target(user, attachment_id):
    a=Attachment.objects.select_related('blob','iteration__revision__document').get(pk=attachment_id)
    if not visible_iteration(user,a.iteration):raise Forbidden()
    require(user,'preview',a.iteration.revision.document)
    if Path(a.name).suffix.lower()!='.pdf':raise ValueError('图面批注目前支持 PDF')
    return a

def writable(user, attachment):
    return any(can(user,action,attachment.iteration.revision.document) for action in ('edit','review','approve'))

def serialize(comment,user,attachment):
    events=list(comment.events.select_related('author').order_by('pk'))
    state='OPEN'
    for event in events:
        if event.action in {'RESOLVE','REOPEN'}:state='RESOLVED' if event.action=='RESOLVE' else 'OPEN'
    return {'id':str(comment.pk),'page':comment.page,'x':comment.x,'y':comment.y,'text':comment.text,
        'author':comment.author.first_name or comment.author.username,'created_at':comment.created_at.isoformat(),'state':state,
        'can_resolve':writable(user,attachment) and (comment.author_id==user.pk or any(can(user,action,attachment.iteration.revision.document) for action in ('review','approve'))),
        'events':[{'id':e.pk,'action':e.action,'text':e.text,'author':e.author.first_name or e.author.username,'created_at':e.created_at.isoformat()} for e in events],
        'version':events[-1].pk if events else 0}

@api(('GET','POST'))
def comments(request,attachment_id):
    a=target(request.user,attachment_id)
    if request.method=='GET':
        rows=list(DrawingComment.objects.filter(attachment=a).select_related('author').order_by('created_at','pk')[:201])
        return {'items':[serialize(row,request.user,a) for row in rows[:200]],'limited':len(rows)>200,'can_write':writable(request.user,a),'source_hash':a.blob.sha256}
    if not writable(request.user,a):raise Forbidden()
    data=body(request)
    page=data.get('page');x=data.get('x');y=data.get('y')
    if type(page)!=int or page<1 or page>2000 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in (x,y)):
        raise ValueError('页码或图面位置无效')
    if a.blob.size>100*1024*1024:raise ValueError('PDF 超出批注解析限额')
    try:
        reader=PdfReader(path_for(a.blob),strict=True)
        if reader.is_encrypted or page>len(reader.pages):raise ValueError('页码不存在')
    except Exception as exc:
        # Reader diagnostics are not returned to clients.
        raise ValueError('无法核对 PDF 页码，请先确认原件可正常预览') from exc
    with transaction.atomic():
        Attachment.objects.select_for_update().get(pk=a.pk)
        if DrawingComment.objects.filter(attachment=a).count()>=200:raise ValueError('每个附件版本最多 200 条图面批注')
        row=DrawingComment.objects.create(attachment=a,author=request.user,source_hash=a.blob.sha256,page=page,x=x,y=y,text=text(data.get('text',''),'批注',2000))
        audit(request.user,'drawing.comment',a.iteration.revision.document_id,attachment=str(a.pk),comment=str(row.pk),page=page)
    return serialize(row,request.user,a)

@api(('POST',))
def event(request,comment_id):
    data=body(request)
    with transaction.atomic():
        row=DrawingComment.objects.select_for_update().select_related('author').get(pk=comment_id)
        a=target(request.user,row.attachment_id)
        if not writable(request.user,a):raise Forbidden()
        current=serialize(row,request.user,a)
        if type(data.get('version'))!=int or data['version']!=current['version']:raise Conflict('批注已有新的回复或处理结果，请刷新')
        action=data.get('action')
        if action not in {'REPLY','RESOLVE','REOPEN'}:raise ValueError('批注操作无效')
        if action!='REPLY' and not current['can_resolve']:raise Forbidden()
        if action=='RESOLVE' and current['state']=='RESOLVED' or action=='REOPEN' and current['state']=='OPEN':raise Conflict('批注状态已经变化')
        if row.events.count()>=100:raise ValueError('单条批注最多 100 次处理记录')
        entry=DrawingCommentEvent.objects.create(comment=row,author=request.user,action=action,text=text(data.get('text',''),'处理说明',2000))
        audit(request.user,'drawing.comment.'+action.lower(),a.iteration.revision.document_id,comment=str(row.pk),event=entry.pk)
    return serialize(row,request.user,a)
