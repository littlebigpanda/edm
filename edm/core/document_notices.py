"""Opt-in metadata notices for formal releases; never a file-access capability."""
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import F,Max,Exists,OuterRef,Subquery
from django.utils import timezone
from .models import Document,DocumentWatch,DocumentNotice,DocumentNoticeRead
from .access import granted_documents,visible_documents,visible_iteration
from .document_bundles import actor
from .document_queries import query
from .services import audit,Forbidden


def record(user,release,kind):
    # Called inside the publication/void transaction. A rollback also removes the notice.
    return DocumentNotice.objects.get_or_create(release=release,kind=kind,defaults={'actor':user})[0]


@transaction.atomic
def follow_many(user,identities):
    user=actor(user)
    if not isinstance(identities,list) or not 1<=len(identities)<=50:raise ValueError('每次关注 1—50 份图纸')
    ids=[UUID(str(value)) for value in identities]
    if len(set(ids))!=len(ids):raise ValueError('批量关注包含重复图纸')
    docs=list(Document.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    User.objects.select_for_update().get(pk=user.pk);user=actor(user)
    if len(docs)!=len(ids) or visible_documents(user).filter(pk__in=ids).count()!=len(ids):raise Forbidden()
    existing=set(DocumentWatch.objects.filter(user=user,document_id__in=ids).values_list('document_id',flat=True))
    if DocumentWatch.objects.filter(user=user).count()+len(ids)-len(existing)>100:raise ValueError('关注后超过 100 份，请先取消不再需要的关注；未部分添加')
    latest=dict(DocumentNotice.objects.filter(release__revision__document_id__in=ids).values('release__revision__document_id').annotate(value=Max('pk')).values_list('release__revision__document_id','value'))
    for doc in docs:
        if doc.pk in existing:continue
        entry=DocumentWatch.objects.create(user=user,document=doc,start_after_id=latest.get(doc.pk,0))
        audit(user,'document.watch',doc.pk,watch_id=entry.pk)
    return {'watching':len(ids),'added':len(ids)-len(existing)}


@transaction.atomic
def follow(user,data):
    user=actor(user)
    if type(data.get('enabled')) is not bool:raise ValueError('请明确关注或取消关注')
    document_id=UUID(str(data.get('document_id')))
    # Same document lock as publication: establish an unambiguous starting event boundary.
    if data['enabled']:
        doc=Document.objects.select_for_update().get(pk=document_id)
        User.objects.select_for_update().get(pk=user.pk);user=actor(user)
        if not visible_documents(user).filter(pk=doc.pk).exists():raise Forbidden()
        old=DocumentWatch.objects.filter(user=user,document=doc).first()
        if old:return {'id':old.pk,'watching':True}
        if DocumentWatch.objects.filter(user=user).count()>=100:raise ValueError('每人最多关注 100 份图纸，请先取消不再需要的关注')
        latest=DocumentNotice.objects.filter(release__revision__document=doc).aggregate(value=Max('pk'))['value'] or 0
        entry=DocumentWatch.objects.create(user=user,document=doc,start_after_id=latest)
        audit(user,'document.watch',doc.pk,watch_id=entry.pk)
        return {'id':entry.pk,'watching':True}
    User.objects.select_for_update().get(pk=user.pk)
    DocumentWatch.objects.filter(user=user,document_id=document_id).delete()
    audit(user,'document.unwatch',document_id)
    return {'watching':False}


@transaction.atomic
def remove_watch(user,identity):
    user=actor(user);User.objects.select_for_update().get(pk=user.pk)
    entry=DocumentWatch.objects.filter(user=user,pk=identity).first()
    if entry:
        audit(user,'document.unwatch',entry.document_id,watch_id=entry.pk);entry.delete()
    return {'ok':True}


def watches(user):
    from .views import doc_summary
    user=actor(user);entries=list(DocumentWatch.objects.filter(user=user).order_by('-pk'))
    qs,_=query(user,{})
    documents={doc.pk:doc for doc in qs.filter(pk__in=[entry.document_id for entry in entries])}
    return {'items':[{'id':entry.pk,'created_at':entry.created_at.isoformat(),'available':entry.document_id in documents,
                      'document':doc_summary(user,documents[entry.document_id]) if entry.document_id in documents else None} for entry in entries]}


def readable(user):
    # Formal event metadata remains useful after replacement/void, especially for production.
    # Current grants still apply. Actual files and history retain visible_iteration checks.
    allowed=granted_documents(user).values('pk')
    reads=DocumentNoticeRead.objects.filter(user=user,notice_id=OuterRef('pk'))
    return DocumentNotice.objects.filter(release__revision__document_id__in=allowed,
        release__revision__document__watches__user=user,
        pk__gt=F('release__revision__document__watches__start_after_id')).annotate(
            is_read=Exists(reads),read_at=Subquery(reads.values('read_at')[:1]))


def unread_count(user):
    return {'unread':readable(actor(user)).filter(is_read=False).count()}


def feed(user,page=1,box='unread',kind='',upper=None):
    user=actor(user)
    if box not in {'unread','all'} or kind not in {'','RELEASED','VOID'}:raise ValueError('动态筛选无效')
    base=readable(user);unread=base.filter(is_read=False).count()
    if upper is None:upper=base.aggregate(value=Max('pk'))['value'] or 0
    qs=base.filter(pk__lte=upper)
    if box=='unread':qs=qs.filter(is_read=False)
    if kind:qs=qs.filter(kind=kind)
    total=qs.count();size=30
    rows=list(qs.select_related('actor','release__snapshot__iteration__revision__document__current_release__snapshot').order_by('-pk')[(page-1)*size:page*size])
    ids=[row.release.snapshot.iteration.revision.document_id for row in rows]
    allowed={action:set(granted_documents(user,action).filter(pk__in=ids).values_list('pk',flat=True)) for action in ('view','history')}
    def check(_user,action,doc):return doc.pk in allowed[action]
    items=[]
    for row in rows:
        iteration=row.release.snapshot.iteration;revision=iteration.revision;doc=revision.document
        exact=visible_iteration(user,iteration,permission_check=check)
        items.append({'id':row.pk,'document_id':str(doc.pk),'kind':row.kind,'code':doc.code,'namespace':doc.namespace,
            'title':iteration.metadata.get('title') or doc.code,'revision':revision.label,'iteration':iteration.number,
            'iteration_id':str(iteration.pk) if exact else None,'can_open':exact,'current_status':revision.status,
            'current_release':doc.current_release_id==row.release_id and revision.status=='RELEASED',
            'created_at':row.created_at.isoformat(),'actor':row.actor.first_name or row.actor.username,
            'read_at':row.read_at.isoformat() if row.read_at else None})
    return {'items':items,'total':total,'unread':unread,'page':page,'page_size':size,'upper':upper}


@transaction.atomic
def mark_read(user,ids):
    user=actor(user)
    if not isinstance(ids,list) or not 1<=len(ids)<=30 or any(type(value) is not int or not 1<=value<=9223372036854775807 for value in ids) or len(set(ids))!=len(ids):
        raise ValueError('每次标记 1—30 条不重复动态')
    User.objects.select_for_update().get(pk=user.pk);user=actor(user)
    if readable(user).filter(pk__in=ids).count()!=len(ids):raise Forbidden()
    count=0
    for identity in ids:
        _,created=DocumentNoticeRead.objects.get_or_create(user=user,notice_id=identity);count+=int(created)
    return {'ok':True,'marked':count}
