"""Reversible withdrawal of an author's ordinary, never-submitted drafts."""
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from edm.engineering.models import CADTask, ChangeMember, DependencyManifest, ItemDocumentLink
from . import access
from .configuration import text
from .document_bundles import actor
from .models import Attachment, Document, Snapshot, UploadSession, Iteration
from .services import Conflict, Forbidden, audit, expected, require
from .views import api, body

WITHDRAWN = 'DRAFT_WITHDRAWN'


def in_scope(user):
    allowed = access.granted_documents(user, 'edit', include_withdrawn=True)
    viewed = access.granted_documents(user, 'view', include_withdrawn=True)
    return allowed.filter(pk__in=viewed.values('pk'), created_by=user, verification=WITHDRAWN)


@api()
def listing(request):
    user = actor(request.user)
    qs = in_scope(user)
    query = text(request.GET.get('q',''), '检索词', 100, True)
    if query:
        qs = qs.filter(Q(code__icontains=query) | Q(title__icontains=query) | Q(legacy_code__icontains=query))
    page = int(request.GET.get('page',1))
    if not 1 <= page <= 100000: raise ValueError('页码无效')
    fields = ('id','namespace','code','legacy_code','title','version')
    return {'total':qs.count(),'page':page,'items':list(qs.order_by('namespace','code','pk').values(*fields)[(page-1)*25:page*25])}


def linked(doc):
    if (ItemDocumentLink.objects.filter(document_iteration__revision__document=doc).exists()
            or ChangeMember.objects.filter(document_revision__document=doc).exists()
            or CADTask.objects.filter(attachment__iteration__revision__document=doc).exists()
            or Iteration.objects.filter(metadata__copied_from__document_id=str(doc.pk)).exists()):
        return True
    return DependencyManifest.objects.filter(content__entries__contains=[{'document_id':str(doc.pk)}]).exists() or any(
        DependencyManifest.objects.filter(content__entries__contains=[{'attachment_id':str(pk)}]).exists()
        for pk in Attachment.objects.filter(iteration__revision__document=doc).values_list('pk',flat=True))


@api(('POST',))
@transaction.atomic
def withdraw(request):
    return withdraw_one(request.user,body(request))


@transaction.atomic
def withdraw_one(principal,data):
    user = actor(principal)
    doc = Document.objects.select_for_update().get(pk=UUID(str(data['id'])))
    require(user,'edit',doc)
    require(user,'view',doc)
    if doc.created_by_id != user.pk: raise Forbidden()
    expected(doc,data.get('version'))
    reason = text(data.get('reason',''),'撤销原因',500)
    if (doc.verification != 'NEW' or doc.current_release_id or doc.lock_owner_id
            or list(doc.revisions.values_list('number','status')) != [(1,'DRAFT')]
            or Snapshot.objects.filter(iteration__revision__document=doc).exists()
            or UploadSession.objects.filter(document=doc,status='OPEN').exists() or linked(doc)):
        raise Conflict('仅可撤销本人未锁定、未送审、未被工程引用且无进行中上传的普通草稿')
    doc.verification = WITHDRAWN
    doc.version += 1
    doc.save(update_fields=['version','verification'])
    if not in_scope(actor(user)).filter(pk=doc.pk).exists(): raise Forbidden()
    audit(user,'draft.withdraw',doc.pk,reason=reason,version=doc.version)
    return {'id':str(doc.pk),'version':doc.version}


@api(('POST',))
@transaction.atomic
def restore(request):
    data = body(request)
    user = actor(request.user)
    reason = text(data.get('reason',''),'恢复原因',500)
    rows = data.get('items')
    if not isinstance(rows,list) or not 1 <= len(rows) <= 50: raise ValueError('请选择 1—50 份已撤销草稿')
    versions = {UUID(str(r['id'])):r['version'] for r in rows}
    if len(versions) != len(rows): raise ValueError('重复选择')
    docs = list(Document.objects.select_for_update().filter(created_by=user,pk__in=versions).order_by('pk'))
    if len(docs) != len(rows): raise Forbidden()
    if in_scope(user).filter(pk__in=versions).count()!=len(docs): raise Forbidden()
    for doc in docs:
        expected(doc,versions[doc.pk])
        doc.verification='NEW'
        doc.version+=1
        doc.save(update_fields=['version','verification'])
        audit(user,'draft.restore',doc.pk,reason=reason,version=doc.version)
    current=actor(user)
    for action in ('view','edit'):
        if access.visible_documents(current,action).filter(pk__in=versions).count()!=len(docs):raise Forbidden()
    return {'items':[{'id':str(d.pk),'version':d.version} for d in docs]}
