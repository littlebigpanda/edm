"""Permission-filtered metadata queries anchored to one explicit iteration per document."""
import json,re
from collections import defaultdict
from pathlib import PurePosixPath
from decimal import Decimal,InvalidOperation
from django.db.models import F,Q,OuterRef,Subquery,Exists,Case,When,Value,DecimalField,Func,TextField,Window,Count
from django.db.models.fields.json import KeyTransform,KeyTextTransform
from django.db.models.functions import Length,Coalesce
from django.utils import timezone
from .access import visible_documents,role,actions_for,scope_permissions,grant_condition
from .models import Revision,Iteration,Attachment,Scope,Favorite,DocumentWatch,RecentDocument,Approval
from .query_tools import text,number,apply_dates,csv_response
from .services import Forbidden,Conflict,audit,canonical

from .file_formats import ORIGINAL_FORMATS
FORMATS=ORIGINAL_FORMATS
STATES={'DRAFT','REVIEW','APPROVED','RELEASED','SUPERSEDED','VOID','PENDING_REVIEW','APPROVAL'}
SEARCH_KEYS={'q','scope','status','basis','owner','namespace','category','format','verification',
    'created_from','created_to','lock','sort','attributes','personal','match','subtree','author',
    'checked_from','checked_to','released_from','released_to'}
SORTS={
    'newest':('-created_at','pk'), 'oldest':('created_at','pk'),
    'code':('namespace','code','pk'), 'code_desc':('-namespace','-code','pk'),
    'title':('display_title','pk'), 'title_desc':('-display_title','pk'),
    'checked_desc':(F('checked_at').desc(nulls_last=True),'pk'),
    'checked_asc':(F('checked_at').asc(nulls_last=True),'pk'),
    'released_desc':(F('current_release__created_at').desc(nulls_last=True),'pk'),
    'released_asc':(F('current_release__created_at').asc(nulls_last=True),'pk'),
    'recent':(F('visited_at').desc(nulls_last=True),'pk'),
    'status':('active_status','pk'), 'status_desc':('-active_status','pk'),
}


def search_order(params):
    default='recent' if params.get('personal')=='recent' else 'newest'
    return text(params.get('sort',default),'排序',20)


def scope_ids(user,scope_id):
    """Expand only through readable folders. Never infer a hidden parent from a query."""
    by_id={s.pk:s for s in Scope.objects.all()}
    allowed=scope_permissions(user,{'view'},scopes=by_id)
    if scope_id not in allowed:return []
    children=defaultdict(list)
    for scope in by_id.values():
        children[scope.parent_id].append(scope)
    found=set()
    stack=[by_id[scope_id]]
    while stack:
        current=stack.pop()
        if current.pk in found or current.pk not in allowed:
            continue
        found.add(current.pk)
        stack.extend(children[current.pk])
    return found


def personal_filter(qs,user,personal,iteration):
    if not personal:return qs
    if personal=='created':return qs.filter(created_by=user)
    if personal=='authored':return qs.filter(Exists(iteration.filter(author=user)))
    sources={'favorites':Favorite,'watching':DocumentWatch,'recent':RecentDocument}
    if personal not in sources:raise ValueError('个人范围无效')
    return qs.filter(Exists(sources[personal].objects.filter(document=OuterRef('pk'),user=user)))

def attribute_rules(params):
    try:rules=json.loads(params.get('attributes','[]'))
    except (ValueError,TypeError):raise ValueError('属性查询条件须为 JSON 列表') from None
    if not isinstance(rules,list) or len(rules)>5:raise ValueError('最多组合 5 项属性条件')
    for row in rules:
        if not isinstance(row,dict) or set(row)!={'key','op','value'}:raise ValueError('属性条件须包含 key、op 和 value')
        if not isinstance(row['key'],str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,99}',row['key']):raise ValueError('属性字段标识无效')
        if row['op'] not in {'eq','contains','number_eq','gte','lte'}:raise ValueError('属性比较方式无效')
        if type(row['value']) not in {str,bool,int,float} or len(str(row['value']))>100:raise ValueError('属性查询值无效或过长')
        if type(row['value']) is float and not Decimal(str(row['value'])).is_finite():raise ValueError('属性查询值不能为 NaN 或 Infinity')
    return rules

def apply_attributes(iterations,rules):
    for index,row in enumerate(rules):
        if row['op']=='eq':iterations=iterations.filter(metadata__attributes__contains={row['key']:row['value']});continue
        alias='searched_attribute_'+str(index)
        value=KeyTextTransform(row['key'],KeyTransform('attributes','metadata'))
        iterations=iterations.annotate(**{alias:value})
        if row['op']=='contains':iterations=iterations.filter(**{alias+'__icontains':str(row['value'])});continue
        try:
            if type(row['value']) is bool:raise ValueError()
            limit=Decimal(str(row['value']))
            if not limit.is_finite() or abs(limit)>Decimal('1e1000'):raise ValueError()
        except (InvalidOperation,ValueError):raise ValueError('数值条件须为限额内的有限数值，不自动换算单位') from None
        numeric='searched_number_'+str(index)
        length='searched_length_'+str(index)
        iterations=iterations.annotate(**{length:Length(value)})
        # CASE prevents casting nonnumeric metadata; ::numeric has no precision truncation.
        iterations=iterations.annotate(**{numeric:Case(
            When(Q(**{alias+'__regex':r'^[+-]?[0-9]+(\.[0-9]{1,6})?$'})&Q(**{length+'__lte':1008}),then=Func(value,template='(%(expressions)s)::numeric',output_field=DecimalField(max_digits=1006,decimal_places=6))),
            default=Value(None),output_field=DecimalField(max_digits=1006,decimal_places=6))})
        iterations=iterations.filter(**{numeric+{'number_eq':'__exact','gte':'__gte','lte':'__lte'}[row['op']]:limit})
    return iterations

def query(user,params,*,as_of=None,only_docs=None):
    basis=text(params.get('basis','active'),'版本依据',20)
    if basis not in {'active','released'}:raise ValueError('版本依据须为当前工作头或当前正式版')
    production=role(user)=='production'
    if production:basis='released'
    qs=visible_documents(user).select_related('scope','owner','current_release__revision')
    # This optional restriction only narrows an already authorized query.
    # It is internal to list pagination, never taken from request parameters.
    if only_docs is not None:
        qs=qs.filter(pk__in=only_docs)
    if basis=='released':
        qs=qs.filter(current_release__revision__status='RELEASED',
            current_release__revision__document_id=F('pk'),
            current_release__revision__head_id=F('current_release__snapshot__iteration_id')).annotate(
            active_label=F('current_release__revision__label'),active_status=F('current_release__revision__status'),
            active_iteration=F('current_release__snapshot__iteration__number'),active_head=F('current_release__snapshot__iteration_id'))
    else:
        # revision_number is unique per document. A revision with no newer sibling
        # is its sole work revision. Use a relational anti-join instead of a
        # separate ORDER BY/LIMIT lookup per candidate and per selected column.
        qs=qs.alias(active_number=F('revisions__number')).filter(active_number__isnull=False)
        newer=Revision.objects.filter(document_id=OuterRef('pk'),number__gt=OuterRef('active_number'))
        qs=qs.filter(~Exists(newer)).annotate(
            active_label=F('revisions__label'),active_status=F('revisions__status'),
            active_head=F('revisions__head_id'),active_iteration=F('revisions__head__number'))
    chosen_metadata=Iteration.objects.filter(pk=OuterRef('active_head'))
    def display(key):
        if basis=='active':
            return Coalesce(KeyTextTransform(key,'revisions__head__metadata'),key,output_field=TextField())
        # A legacy release may have no title or category in its iteration JSON.
        # Never fall back to mutable draft fields for an explicit formal-basis query.
        frozen=KeyTextTransform(key,'current_release__snapshot__iteration__metadata')
        manifest=KeyTextTransform(key,KeyTransform('document','current_release__snapshot__manifest'))
        return Coalesce(frozen,manifest,F('code') if key=='title' else Value(''),output_field=TextField())
    qs=qs.annotate(display_title=display('title'),display_category=display('category'))
    # Advanced predicates must never match an iteration hidden from this principal.
    if basis!='released':
        # The outer query already enforces visibility and withdrawal conditions.
        history=grant_condition(user,'history')
        qs=qs.filter(history|Q(active_status__in=['DRAFT','REVIEW','APPROVED','RELEASED','SUPERSEDED'])|Q(active_head__isnull=True))
    qs=personal_filter(qs,user,text(params.get('personal',''),'个人范围',20),chosen_metadata)
    author=text(params.get('author',''),'检入人',150)
    if author:
        by_author=chosen_metadata.filter(Q(author__first_name__icontains=author)|Q(author__username__icontains=author))
        qs=qs.filter(Exists(by_author))
    sort=search_order(params)
    if sort not in SORTS:raise ValueError('排序方式无效')
    if sort=='recent':
        recent=RecentDocument.objects.filter(document=OuterRef('pk'),user=user)
        qs=qs.annotate(visited_at=Subquery(recent.values('opened_at')[:1]))
    if sort in {'checked_asc','checked_desc'} or params.get('checked_from') or params.get('checked_to'):
        qs=qs.annotate(checked_at=Subquery(chosen_metadata.values('created_at')[:1]))
        qs=apply_dates(qs,{'created_from':params.get('checked_from',''),'created_to':params.get('checked_to','')},field='checked_at')
    keyword=text(params.get('q',''),'检索词')
    match=text(params.get('match',''),'检索方式',20)
    if match not in {'','all','exact','title','file','reason'}:raise ValueError('检索方式无效')
    words=list(dict.fromkeys(keyword.split())) if match=='all' else [keyword] if keyword else []
    if len(words)>6:raise ValueError('一次最多组合 6 个关键词')
    for word in words:
        if match=='exact':
            qs=qs.filter(Q(code__iexact=word)|Q(legacy_code__iexact=word))
        elif match=='title':
            qs=qs.filter(display_title__icontains=word)
        elif match=='reason':
            qs=qs.filter(Exists(chosen_metadata.filter(reason__icontains=word)))
        else:
            files=Attachment.objects.filter(name__icontains=word)
            # Otherwise a small candidate page can still scan every filename
            # for each word. The exact allowed iteration is checked below.
            if only_docs is not None:
                files=files.filter(iteration__revision__document_id__in=only_docs)
            current=Q(active_head__in=files.order_by().values('iteration_id'))
            if match=='file':
                qs=qs.filter(current)
                continue
            if basis=='active' and match!='all':
                # Match visible historical names only for documents with history
                # permission. Both other sources are exact, visible iterations.
                past=Q(pk__in=files.order_by().values('iteration__revision__document_id'))
                formal=Q(current_release__revision__status='RELEASED',
                         current_release__snapshot__iteration_id__in=files.order_by().values('iteration_id'))
                current=(history & past) | (~history & (current | formal))
            qs=qs.filter(Q(code__icontains=word)|Q(display_title__icontains=word)|Q(legacy_code__icontains=word)|current)
    subtree=text(params.get('subtree',''),'子资料区',1)
    if subtree not in {'','1'}:raise ValueError('子资料区条件无效')
    if params.get('scope'):
        scope=number(params['scope'],'资料区',maximum=2147483647)
        qs=qs.filter(scope_id__in=scope_ids(user,scope)) if subtree else qs.filter(scope_id=scope)
    if params.get('owner'):qs=qs.filter(owner_id=number(params['owner'],'归属公司',maximum=2147483647))
    for key,limit in [('namespace',40),('category',80)]:
        if params.get(key):qs=qs.filter(**{('display_category' if key=='category' else key):text(params[key],key,limit)})
    if params.get('status'):
        state=text(params['status'],'状态',20)
        if state not in STATES:raise ValueError('文档状态无效')
        if state in {'PENDING_REVIEW','APPROVAL'}:
            approval=Approval.objects.filter(snapshot__iteration_id=OuterRef('active_head'),
                status='REVIEW' if state=='PENDING_REVIEW' else 'APPROVAL')
            qs=qs.filter(Exists(approval),active_status='REVIEW')
        else:qs=qs.filter(active_status=state)
    if params.get('verification'):
        value=text(params['verification'],'来源核验状态',30)
        if value not in {'NEW','UNVERIFIED','VERIFIED'}:raise ValueError('来源核验状态无效')
        qs=qs.filter(verification=value)
    qs=apply_dates(qs,params)
    if params.get('released_from') or params.get('released_to'):
        if basis!='released':raise ValueError('请先切换到当前正式版再筛选发布日期')
        qs=apply_dates(qs,{'created_from':params.get('released_from',''),'created_to':params.get('released_to','')},
                       field='current_release__created_at')
    lock=params.get('lock','')
    stamp=as_of or timezone.now()
    if lock and production:raise ValueError('生产查阅不提供工作稿检出条件')
    if lock=='mine':qs=qs.filter(lock_owner=user,lock_until__gt=stamp)
    elif lock=='locked':qs=qs.filter(lock_owner__isnull=False,lock_until__gt=stamp)
    elif lock=='expired':qs=qs.filter(lock_owner__isnull=False).filter(Q(lock_until__lte=stamp)|Q(lock_until__isnull=True))
    elif lock:raise ValueError('检出筛选无效')
    file_format=text(params.get('format',''),'文件格式',20).lower()
    if file_format:
        if not file_format.startswith('.'):file_format='.'+file_format
        if file_format not in FORMATS:raise ValueError('文件格式尚未纳入查询范围')
        qs=qs.annotate(format_match=Exists(Attachment.objects.filter(iteration_id=OuterRef('active_head'),name__iendswith=file_format))).filter(format_match=True)
    rules=attribute_rules(params)
    if rules:
        chosen=apply_attributes(Iteration.objects.filter(pk=OuterRef('active_head')),rules)
        qs=qs.annotate(attribute_match=Exists(chosen)).filter(attribute_match=True)
    return qs.order_by(*SORTS[sort]),basis

def iteration_details(documents):
    """Resolve only the selected immutable iterations, in one query per page or export."""
    ids=[d.active_head for d in documents if d.active_head]
    return {pk:(date.isoformat(),name or login) for pk,date,name,login in
        Iteration.objects.filter(pk__in=ids).values_list('pk','created_at','author__first_name','author__username')}


def approval_stages(documents):
    ids=[d.active_head for d in documents if d.active_status=='REVIEW' and d.active_head]
    return dict(Approval.objects.filter(snapshot__iteration_id__in=ids,status__in=['REVIEW','APPROVAL'])
                .values_list('snapshot__iteration_id','status'))


def page_rows(user,documents,basis,stamp):
    from .views import doc_summary
    meta=iteration_details(documents)
    stages=approval_stages(documents)
    files=defaultdict(list)
    for it,name in Attachment.objects.filter(iteration_id__in=meta.keys()).order_by('path','pk').values_list('iteration_id','name'):
        files[it].append(PurePosixPath(name).suffix[1:].upper())
    ids=[d.pk for d in documents]
    favorites=set(Favorite.objects.filter(user=user,document_id__in=ids).values_list('document_id',flat=True))
    watching=set(DocumentWatch.objects.filter(user=user,document_id__in=ids).values_list('document_id',flat=True))
    production=role(user)=='production'
    result=[]
    for doc in documents:
        checked_at,author=meta.get(doc.active_head,(None,''))
        formats=files[doc.active_head]
        checkout=None
        if basis=='active' and doc.lock_owner_id:
            checkout={'owner':doc.lock_owner.first_name or doc.lock_owner.username,'mine':doc.lock_owner_id==user.pk,
                'expired':not doc.lock_until or doc.lock_until<=stamp,'until':doc.lock_until.isoformat() if doc.lock_until else None}
        result.append({**doc_summary(user,doc,production=production),'query_basis':basis,
            'selected_iteration_id':str(doc.active_head) if doc.active_head else None,
            'checked_at':checked_at,'author':author,'created_at':doc.created_at.isoformat(),
            'approval_stage':stages.get(doc.active_head),
            'released_at':doc.current_release.created_at.isoformat() if doc.current_release_id else None,
            'formats':sorted(set(formats)),'file_count':len(formats),'checkout':checkout,
            'favorite':doc.pk in favorites,'watching':doc.pk in watching})
    return result


def word_page(user,qs,params,window,stamp):
    """Return the page and whether the final check should use a window count."""
    # A complete first page from this ordered prefix cannot be displaced by a
    # later match. Use the exact same order (including the PK tie breaker).
    # An underfilled prefix says nothing about the rest of the library.
    sort=search_order(params)
    if not window.start and sort in {'newest','oldest','code','code_desc'}:
        prefix=list(visible_documents(user).order_by(*SORTS[sort]).values_list('pk',flat=True)[:2*window.stop])
        preview,_=query(user,params,as_of=stamp,only_docs=prefix)
        first=list(preview.select_related('lock_owner')[window])
        if len(first)==window.stop:
            return first,False
    # LIMIT alone can force two random index reads per candidate for sparse
    # keywords. Use the filtered window over narrow keys before loading details.
    keys=[pk for pk,_ in counted_page(qs,window,'pk')]
    selected,_=query(user,params,as_of=stamp,only_docs=keys)
    docs=list(selected.select_related('lock_owner'))
    if keys!=[doc.pk for doc in docs]:
        raise Conflict('查询期间图纸或权限已变化，请重新查询')
    return docs,True


def counted_page(qs,window,*fields):
    """Count the filtered rows before slicing, returning only the requested keys."""
    return list(qs.annotate(page_total=Window(Count('*'))).values_list(*fields,'page_total')[window])


def results(user,params):
    from .document_bundles import actor
    stamp=timezone.now()
    qs,basis=query(user,params,as_of=stamp)
    page=number(params.get('page','1'),'页码')
    size=50
    window=slice((page-1)*size,page*size)
    search_text=params.get('match','').strip() in {'all','title',''} and bool(params.get('q','').strip())
    use_window_count=False
    if search_text:
        docs,use_window_count=word_page(user,qs,params,window,stamp)
    else:
        docs=list(qs.select_related('lock_owner')[window])
    items=page_rows(user,docs,basis,stamp)
    # Additional attachment/author queries must not turn a page into a stale file listing.
    fresh=actor(user)
    check,new_basis=query(fresh,params,as_of=stamp)
    # Re-read the ordered window. A new document can shift a later page even if
    # every old member is still visible. Only the fresh scope supplies the total.
    fields=('pk','version','active_head','current_release_id','scope__name','owner__name')
    expected=[(d.pk,d.version,d.active_head,d.current_release_id,d.scope.name,d.owner.name) for d in docs]
    if use_window_count:
        verified=counted_page(check,window,*fields)
        current=[row[:-1] for row in verified]
        # A page past the end has no row carrying the window count.
        total=verified[0][-1] if verified else (check.count() if page>1 else 0)
    else:
        total=check.count()
        current=list(check.values_list(*fields)[window])
    if new_basis!=basis or role(fresh)!=role(user) or current!=expected or len(current)!=max(0,min(size,total-(page-1)*size)):
        raise Conflict('查询期间图纸或权限已变化，请重新查询')
    return {'items':items,'total':total,'page':page,'page_size':size,'basis':basis}

def export_rows(user,params,stamp):
    if 'download' not in actions_for(user):raise Forbidden()
    qs,basis=query(user,params,as_of=stamp);documents=list(qs[:5001])
    if len(documents)>5000:raise ValueError('一次最多导出 5000 份元数据，请缩小查询范围')
    identities=[doc.pk for doc in documents]
    if visible_documents(user,'download').filter(pk__in=identities).count()!=len(identities):raise Forbidden()
    meta=iteration_details(documents)
    stages=approval_stages(documents)
    return [(str(doc.pk),doc.namespace,doc.code,doc.legacy_code,doc.display_title,doc.owner.name,doc.scope.name,doc.display_category,
        doc.active_label,doc.active_iteration,str(doc.active_head) if doc.active_head else '',doc.active_status,doc.verification,
        doc.created_at.isoformat(),basis,stages.get(doc.active_head,''),*meta.get(doc.active_head,('','')),
        doc.current_release.created_at.isoformat() if doc.current_release_id else '') for doc in documents],basis


def export(user,params):
    import hashlib
    from .metadata_exports import parameters,generation,identifier
    from .document_bundles import actor
    params=parameters(params,SEARCH_KEYS)
    with generation(user) as user:
        stamp=timezone.now();rows,basis=export_rows(user,params,stamp)
        columns=['document_id','namespace','code','legacy_code','title','owner','scope','category','revision','iteration','iteration_id','status','verification','created_at','query_basis','approval_stage','checked_at','author','current_release_at']
        values=[tuple(identifier(value) if index in {2,3} else value for index,value in enumerate(row)) for row in rows]
        response=csv_response(columns,values,'EDM-document-metadata.csv')
        # Re-run the whole query in the same order, including all output fields.
        fresh=actor(user)
        if export_rows(fresh,params,stamp)!=(rows,basis):raise Conflict('生成期间图纸、权限或完整查询结果已变化，请重新查询后导出')
        response['X-EDM-Row-Count']=str(len(rows));response['X-EDM-Generated-At']=stamp.isoformat()
        audit(fresh,'document.metadata.export',count=len(rows),basis=basis,query_hash=hashlib.sha256(canonical(params)).hexdigest(),sha256=response['X-Content-SHA256'],generated_at=stamp.isoformat())
        return response
