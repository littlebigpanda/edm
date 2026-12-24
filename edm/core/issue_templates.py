"""Scoped, versioned form defaults. Applying a template never creates an issue."""
from datetime import timedelta
from django.contrib.auth.models import User
from django.utils import timezone
from .models import Configuration,Scope
from .configuration import text
from .access import actions_for
from .services import Conflict,Forbidden

KIND='issue_template'
MAX_ACTIVE=50


def validate(value):
    fields={'name','scope_id','title','description','priority','assignee_id','due_days'}
    if not isinstance(value,dict) or set(value)-fields:raise ValueError('问题模板包含无效字段')
    scope=value.get('scope_id');days=value.get('due_days');assignee=value.get('assignee_id')
    if type(scope) is not int or scope<1:raise ValueError('请选择模板适用的资料区')
    if days is not None and (type(days) is not int or not 0<=days<=365):raise ValueError('办理天数限 0—365，留空表示不指定期限')
    if assignee is not None and (type(assignee) is not int or assignee<1):raise ValueError('默认负责人无效')
    if value.get('priority') not in {'NORMAL','HIGH'}:raise ValueError('模板优先级无效')
    return {'name':text(value.get('name'),'模板名称',100),'scope_id':scope,
            'title':text(value.get('title',''),'预填标题',160,True),
            'description':text(value.get('description',''),'预填描述',4000,True),
            'priority':value['priority'],'assignee_id':assignee,'due_days':days}


def check_save(entry,content,active):
    Scope.objects.get(pk=content['scope_id'])
    if content['assignee_id']:
        user=User.objects.get(pk=content['assignee_id'])
        if active and not (actions_for(user)&{'edit','review','approve','publish'}):raise ValueError('默认负责人须为有效的技术处理岗位')
    # configuration.save already holds the administration transaction advisory lock.
    others=Configuration.objects.filter(kind=KIND,active=True,head__content__scope_id=content['scope_id']).exclude(pk=entry.pk)
    if active and others.count()>=MAX_ACTIVE:raise Conflict('每个资料区最多启用 50 个问题模板，请先停用不再使用的条目')
    if active and others.filter(head__content__name=content['name']).exists():raise Conflict('该资料区已有同名启用模板')


def listing(doc):
    # Exact scope only: templates never inherit across a private boundary or project.
    return [{'id':row.pk,'name':row.head.content['name'],'version':row.version}
            for row in Configuration.objects.filter(kind=KIND,active=True,head__content__scope_id=doc.scope_id)
            .select_related('head').order_by('head__content__name','pk')[:MAX_ACTIVE]]


def prefill(user,doc_id,template_id,version):
    from .drawing_issues import options
    from .document_bundles import actor
    user=actor(user)
    context=options(user,doc_id)
    eligible=next((row for row in context['templates'] if row['id']==template_id),None)
    if not eligible:raise Forbidden()
    row=Configuration.objects.select_related('head').get(pk=template_id,kind=KIND,active=True)
    if type(version) is not int or version!=row.version or row.version!=eligible['version']:
        raise Conflict('问题模板已更新，请重新核对后选择')
    content=validate(row.head.content)
    # A scope move may have raced the initial list; do not release another scope's text.
    from .models import Document
    if content['scope_id']!=Document.objects.values_list('scope_id',flat=True).get(pk=doc_id):raise Forbidden()
    assignee=content['assignee_id']
    available=any(person['id']==assignee for person in context['assignees'])
    due=timezone.localdate()+timedelta(days=content['due_days']) if content['due_days'] is not None else None
    if due and due.year>2100:raise ValueError('模板计算出的期限超出支持范围')
    return {'document_id':context['document_id'],'iteration_id':context['iteration_id'],'release_id':context['release_id'],
            'template':{'id':row.pk,'name':content['name'],'version':row.version,'sha256':row.head.sha256},
            'fields':{'title':content['title'],'description':content['description'],'priority':content['priority'],
                      'assignee_id':assignee if available else None,'due_date':due.isoformat() if due else None},
            'assignee_unavailable':bool(assignee and not available)}
