"""Read-only duplicate checks between the current versions of different documents."""
from django.db import transaction
from django.db.models import Count,Q,Subquery

from .access import can,visible_documents,visible_iteration
from .document_bundles import actor
from .document_queries import query
from .models import Attachment
from .query_tools import number
from .services import Forbidden,Conflict,audit
from .views import api

PAGE_SIZE = 25


def collect(user,attachment_id,basis,kind,page):
    source=Attachment.objects.select_related(
        'blob','iteration__revision__document__current_release__snapshot'
    ).get(pk=attachment_id)
    origin=source.iteration.revision.document
    if not visible_iteration(user,source.iteration) or not can(user,'download',origin):
        raise Forbidden()
    documents,mode=query(user,{'basis':basis})
    documents=documents.filter(pk__in=visible_documents(user,'download').values('pk')).exclude(pk=origin.pk)
    same=Q(blob__sha256=source.blob.sha256,blob__size=source.blob.size)
    conflict=Q(name__iexact=source.name)&~same
    matches=Attachment.objects.filter(same|conflict,iteration_id__in=Subquery(documents.order_by().values('active_head')))
    counts=matches.aggregate(content=Count('pk',filter=same),name=Count('pk',filter=conflict))
    selected=matches.filter(same if kind=='content' else conflict).select_related(
        'blob','iteration__revision__document','iteration__revision__document__scope')
    rows=selected.order_by('iteration__revision__document__namespace',
                           'iteration__revision__document__code','path','pk')
    items=[]
    for item in rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE]:
        it=item.iteration
        doc=it.revision.document
        items.append({'id':str(doc.pk),'iteration':it.number,'revision':it.revision.label,
                      'status':it.revision.status,'selected_iteration_id':str(it.pk),'query_basis':mode,
                      'code':doc.code,'namespace':doc.namespace,'title':it.metadata.get('title') or doc.code,
                      'scope':doc.scope.name,'attachment_id':str(item.pk),'path':item.path,'role':item.role,
                      'size':item.blob.size,'sha256':item.blob.sha256})
    return {'source':str(source.pk),'document_id':str(origin.pk),'iteration_id':str(source.iteration_id),
            'basis':mode,'kind':kind,'counts':counts,'items':items,'page':page,'page_size':PAGE_SIZE}


@api()
@transaction.atomic
def matches(request,attachment_id):
    params=request.GET
    if (set(params)-{'kind','page','basis'} or any(len(params.getlist(k))!=1 for k in params)
        or params.get('kind','content') not in {'content','name'}):
        raise ValueError('查重条件无效或重复')
    user=actor(request.user)
    args=(attachment_id,params.get('basis','active'),params.get('kind','content'),number(params.get('page','1'),'页码'))
    result=collect(user,*args)
    fresh=actor(user)
    if result!=collect(fresh,*args):raise Conflict('查重期间文件、版本或授权已变化，请重新核对')
    audit(fresh,'file.matches',result['document_id'],attachment=result['source'],
          kind=result['kind'],basis=result['basis'],page=result['page'],counts=result['counts'])
    return result
