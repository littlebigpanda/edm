"""Personal shortcuts never grant document access."""
from django.db import transaction
from .models import Favorite, SavedSearch, Document, RecentDocument
from .views import api, body, doc_summary
from .services import require, audit
from .access import visible_documents
from .configuration import text
from .document_queries import query

from .saved_queries import validate as validate_search

@api(('GET','POST'))
def recent(request):
    if request.method=='POST':
        if body(request).get('action')!='clear':raise ValueError('请选择清空最近查看记录')
        from django.contrib.auth.models import User
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            RecentDocument.objects.filter(user=request.user).delete()
        return {'ok':True}
    qs,_=query(request.user,{})
    qs=qs.filter(recentdocument__user=request.user).order_by('-recentdocument__opened_at','-pk')[:20]
    return {'items':[doc_summary(request.user,doc) for doc in qs]}

@api(('GET','POST'))
def favorites(request):
    if request.method=='POST':
        data=body(request)
        if type(data.get('enabled')) is not bool:raise ValueError('请明确收藏或取消收藏')
        doc=visible_documents(request.user).get(pk=data['document_id'])
        if data['enabled']:
            if Favorite.objects.filter(user=request.user).count()>=500 and not Favorite.objects.filter(user=request.user,document=doc).exists():
                raise ValueError('最多收藏 500 份资料')
            Favorite.objects.get_or_create(user=request.user,document=doc)
        else:Favorite.objects.filter(user=request.user,document=doc).delete()
        return {'ok':True}
    # Use the same version-aware summaries as the library, including production's released basis.
    qs,_=query(request.user,{})
    return {'items':[doc_summary(request.user,doc) for doc in qs.filter(favorite__user=request.user)[:500]]}

@api(('GET','POST'))
def searches(request):
    if request.method=='GET':
        return {'items':list(SavedSearch.objects.filter(user=request.user).order_by('name').values('id','name','parameters'))}
    data=body(request)
    if data.get('action')=='delete':
        SavedSearch.objects.get(user=request.user,pk=data['id']).delete()
        return {'ok':True}
    name=text(data.get('name',''),'搜索名称',80)
    params=validate_search(request.user,data.get('parameters'))
    with transaction.atomic():
        from django.contrib.auth.models import User
        User.objects.select_for_update().get(pk=request.user.pk)
        if SavedSearch.objects.filter(user=request.user).count()>=30 and not SavedSearch.objects.filter(user=request.user,name=name).exists():
            raise ValueError('最多保存 30 个查询')
        entry,_=SavedSearch.objects.update_or_create(user=request.user,name=name,defaults={'parameters':params})
    return {'id':entry.pk}
