"""Personal fixed selections and group-owned queries; neither grants document access."""
import hashlib
from django.contrib.auth.models import User, Group
from django.db import transaction, connection
from django.db.models import Count
from .models import DocumentCollection, CollectionEntry, TeamSearch, Iteration
from .access import visible_documents, visible_iteration, actions_for
from .configuration import text
from .document_bundles import actor, selection
from .saved_queries import validate as validate_search
from .services import Forbidden, Conflict, canonical, audit


def write_actor(user):
    # Coordinate with account/role/membership changes without serializing unrelated readers.
    with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock_shared(872103820)')
    return actor(user)


def expected(entry,data):
    if type(data.get('version')) is not int or data['version']!=entry.version:
        raise Conflict('记录已变化，请刷新后重新操作；未覆盖他人的修改')


def identity(value):
    if type(value) is not int or not 1<=value<=2147483647:raise ValueError('记录标识无效')
    return value


def names(data):
    return {'name':text(data.get('name',''),'名称',80),
            'description':text(data.get('description',''),'说明',300,empty=True)}


def collection_refs(entry):
    return [{'document_id':str(item.iteration.revision.document_id),'iteration_id':str(item.iteration_id)}
            for item in entry.entries.select_related('iteration__revision').order_by('position')]


def resolved(user,refs):
    from .access import iteration_status
    ids=[row['document_id'] for row in refs]
    allowed={action:set(map(str,visible_documents(user,action).filter(pk__in=ids).values_list('pk',flat=True))) for action in ('view','history')}
    def check(_user,action,doc):return str(doc.pk) in allowed[action]
    iterations={str(it.pk):it for it in Iteration.objects.filter(pk__in=[r['iteration_id'] for r in refs]).select_related('revision__document__current_release__snapshot')}
    rows=[]
    for ref in refs:
        it=iterations.get(ref['iteration_id'])
        if not it or str(it.revision.document_id)!=ref['document_id'] or not visible_iteration(user,it,permission_check=check):continue
        doc=it.revision.document
        rows.append({**ref,'namespace':doc.namespace,'code':doc.code,'title':it.metadata.get('title') or doc.code,
                     'version':it.revision.label+'.'+str(it.number),'status':iteration_status(it),
                     'current_release':bool(it.revision.status=='RELEASED' and doc.current_release_id and str(doc.current_release.snapshot.iteration_id)==ref['iteration_id'])})
    return rows


def summary(entry):
    return {'id':entry.pk,'name':entry.name,'description':entry.description,'version':entry.version,
            'count':entry.entry_count if hasattr(entry,'entry_count') else entry.entries.count(),
            'updated_at':entry.updated_at.isoformat()}


def collections(user):
    user=actor(user)
    return {'items':[summary(entry) for entry in DocumentCollection.objects.filter(user=user).annotate(entry_count=Count('entries')).order_by('-updated_at','pk')]}


@transaction.atomic
def collection_detail(user,identity):
    user=actor(user);entry=DocumentCollection.objects.select_for_update().get(pk=identity,user=user)
    refs=collection_refs(entry);rows=resolved(user,refs)
    return {**summary(entry),'items':rows,'unavailable_count':len(refs)-len(rows)}


@transaction.atomic
def collection_write(user,data,entry_id=None):
    user=write_actor(user)
    User.objects.select_for_update().get(pk=user.pk)
    entry=DocumentCollection.objects.select_for_update().get(pk=entry_id,user=user) if entry_id else None
    if entry:expected(entry,data)
    action=data.get('action','save')
    if action=='use' and entry:
        refs=collection_refs(entry);rows=resolved(user,refs)
        if len(rows)!=len(refs):raise Conflict('资料集中有版本不可访问，请先处理权限或另建资料集；未加入部分清单')
        return {'items':rows,'version':entry.version}
    if action=='delete' and entry:
        audit(user,'collection.delete',entry.pk,version=entry.version,count=entry.entries.count())
        entry.delete();return {'ok':True}
    if action!='save':raise ValueError('资料集操作无效')
    values=names(data)
    refs,_=selection({'items':data.get('items'),'mode':'all'})
    if len(resolved(user,refs))!=len(refs):raise Forbidden()
    if not entry:
        duplicate=DocumentCollection.objects.filter(user=user,name=values['name']).first()
        if duplicate:
            if duplicate.description==values['description'] and collection_refs(duplicate)==refs:return summary(duplicate)
            raise Conflict('已有同名资料集，请打开后明确更新或使用新名称')
        if DocumentCollection.objects.filter(user=user).count()>=30:raise ValueError('每人最多保存 30 个资料集')
        entry=DocumentCollection.objects.create(user=user,**values)
    else:
        if DocumentCollection.objects.filter(user=user,name=values['name']).exclude(pk=entry.pk).exists():raise Conflict('已有同名资料集')
        entry.name=values['name'];entry.description=values['description'];entry.version+=1;entry.save()
        entry.entries.all().delete()
    CollectionEntry.objects.bulk_create([CollectionEntry(collection=entry,iteration_id=ref['iteration_id'],position=index) for index,ref in enumerate(refs)])
    audit(user,'collection.save',entry.pk,version=entry.version,count=len(refs),selection_sha256=hashlib.sha256(canonical(refs)).hexdigest())
    return summary(entry)


def can_edit_team(user):
    actions=actions_for(user)
    return 'view' in actions and bool(actions & {'edit','publish'})


def team_group(user,group_id,write=False):
    if 'view' not in actions_for(user) or (write and not can_edit_team(user)):raise Forbidden()
    group=user.groups.get(pk=group_id)
    return group


def team_summary(entry,editable):
    return {'id':entry.pk,'group_id':entry.group_id,'group':entry.group.name,'name':entry.name,'description':entry.description,
            'parameters':entry.parameters,'version':entry.version,'editable':editable,'updated_at':entry.updated_at.isoformat(),
            'updated_by':entry.updated_by.first_name or entry.updated_by.username}


def team_list(user,page=1,group_id=None):
    user=actor(user);editable=can_edit_team(user)
    groups=user.groups.order_by('name') if 'view' in actions_for(user) else Group.objects.none()
    qs=TeamSearch.objects.filter(group__in=groups).select_related('group','updated_by').order_by('-updated_at','pk')
    if group_id:team_group(user,group_id);qs=qs.filter(group_id=group_id)
    size=20
    return {'items':[team_summary(entry,editable) for entry in qs[(page-1)*size:page*size]],'total':qs.count(),'page':page,'page_size':size,
            'groups':[{'id':group.pk,'name':group.name,'editable':editable} for group in groups]}


@transaction.atomic
def team_write(user,data,entry_id=None):
    user=write_actor(user)
    prior=TeamSearch.objects.get(pk=entry_id) if entry_id else None
    group_id=prior.group_id if prior else identity(data.get('group_id'))
    action=data.get('action','save')
    group=team_group(user,group_id,write=action!='use')
    Group.objects.select_for_update().get(pk=group.pk)
    entry=TeamSearch.objects.select_for_update().get(pk=entry_id) if prior else None
    if entry:expected(entry,data)
    if entry and 'group_id' in data and identity(data['group_id'])!=group.pk:
        raise ValueError('共用查询不能更换所属组，请在目标组另建')
    if action=='use' and entry:
        return {'parameters':validate_search(user,entry.parameters),'version':entry.version}
    if action=='delete' and entry:
        audit(user,'team_search.delete',entry.pk,group_id=group.pk,version=entry.version)
        entry.delete();return {'ok':True}
    if action!='save':raise ValueError('共用查询操作无效')
    values=names(data);parameters=validate_search(user,data.get('parameters'))
    if not entry:
        duplicate=TeamSearch.objects.filter(group=group,name=values['name']).first()
        if duplicate:
            if duplicate.description==values['description'] and duplicate.parameters==parameters:return team_summary(duplicate,True)
            raise Conflict('团队中已有同名查询，请打开后明确更新或使用新名称')
        if TeamSearch.objects.filter(group=group).count()>=50:raise ValueError('每个用户组最多保存 50 个共用查询')
        entry=TeamSearch.objects.create(group=group,parameters=parameters,created_by=user,updated_by=user,**values)
    else:
        if TeamSearch.objects.filter(group=group,name=values['name']).exclude(pk=entry.pk).exists():raise Conflict('团队中已有同名查询')
        entry.name=values['name'];entry.description=values['description'];entry.parameters=parameters;entry.updated_by=user;entry.version+=1;entry.save()
    audit(user,'team_search.save',entry.pk,group_id=group.pk,version=entry.version,query_sha256=hashlib.sha256(canonical(parameters)).hexdigest())
    return team_summary(entry,True)
