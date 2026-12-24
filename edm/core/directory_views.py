"""Dedicated organization screens. Account and group changes are one audited transaction."""
from django.contrib.auth.models import Group,User
from django.db.models import Q,Count
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from django.utils.crypto import salted_hmac,constant_time_compare

from . import administration,access,role_pilot
from .configuration import text
from .grant_guard import grant_actor
from .models import Company,Department,Profile,ConfigurationRevision,Grant,Configuration,Scope
from .services import Conflict,audit,canonical
from .views import api,body


def signed(data):
    return salted_hmac('edm.directory.v1',canonical(data),algorithm='sha256').hexdigest()


def check_state(data,tag):
    if not isinstance(data.get('state'),str) or not constant_time_compare(data['state'],tag):
        raise Conflict('组织或权限设置已变化，请刷新后核对')


def pk(value):
    if type(value)!=int or not 1<=value<2**63:raise ValueError('请选择有效的条目')
    return value


def reason(data):
    return text(data.get('reason',''),'操作原因',500)


def companies():
    result={c.id:{'id':c.id,'name':c.name,'counts':{}} for c in Company.objects.order_by('name','pk')}
    labels={'core.Department':'部门','core.Profile':'用户','core.Scope':'资料区','core.Document':'图纸','engineering.Item':'物料'}
    for ref in Company._meta.related_objects:
        model=ref.related_model
        field=ref.field.attname
        label=labels.get(model._meta.label,model._meta.label)
        for key,count in model.objects.exclude(**{field:None}).values_list(field).annotate(n=Count('pk')):
            if key in result:result[key]['counts'][label]=count
    for row in result.values():
        row['state']=signed(row)
    return list(result.values())


@api(('GET','POST'))
def company(request):
    with grant_actor(request.user) as actor:
        if request.method=='GET':
            return {'items':companies()}
        data=body(request)
        if not isinstance(data,dict):raise ValueError('表单格式无效')
        op=data.get('operation')
        why=reason(data)
        if op not in ('add','edit','delete'):raise ValueError('未知公司操作')
        identity=None
        if op!='add':
            identity=pk(data.get('id'))
            target=Company.objects.select_for_update().get(pk=identity)
            row=next(c for c in companies() if c['id']==identity)
            check_state(data,row['state'])
            if op=='delete':
                if data.get('confirm')!=target.name:raise ValueError('请输入完整的公司名称')
                if Company.objects.count()<=1:raise Conflict('不能删除最后一家公司')
                if row['counts']:raise Conflict('公司仍有关联资料，请先完成移交')
                try:target.delete()
                except ProtectedError:raise Conflict('公司仍被使用，停止删除') from None
                audit(actor,'organization.company.delete',identity,name=row['name'],reason=why)
                return {'deleted':True}
        name=text(data.get('name',''),'公司名称',100)
        if Company.objects.exclude(pk=identity).filter(name=name).exists():raise Conflict('已存在同名公司')
        item=administration.save(actor,'company',{'id':identity,'name':name,'reason':why})
        if identity:audit(actor,'company.rename',identity,previous=row['name'],name=name,reason=why)
        return {'id':item.pk}


def directory_data(actor):
    data=administration.data(actor)
    now=timezone.now()
    rules=Grant.objects.filter(active=True).filter(Q(expires=None)|Q(expires__gt=now)).order_by('pk')
    by_group={g['id']:g for g in data['groups']}
    for g in by_group.values():g.update(rules=[],objects=0)
    basis=[]
    for row in rules:
        g=by_group[row.group_id]
        basis.append([row.pk,row.group_id,row.actions,row.deny,row.scope_id,str(row.document_id),str(row.expires)])
        if row.document_id:g['objects']+=1
        else:g['rules'].append({'scope':row.scope_id,'allow':not row.deny,'actions':row.actions})
    data['state']=signed([basis,*[sorted(data[k],key=lambda a:a['id']) for k in ('companies','departments','groups','scopes')],
                          sorted((r['key'],sorted(r['actions'])) for r in data['roles'])])
    logged=dict(User.objects.values_list('id','last_login'))
    for row in data['users']:
        row['used']=logged.get(row['id']) is not None
        row['self']=row['id']==actor.pk
    return data


def unused(entry):
    if entry.last_login or entry.is_staff or entry.is_superuser or entry.user_permissions.exists():
        return False
    # Include CASCADE relations (favorites, templates, etc.) as well as protected references.
    for ref in User._meta.related_objects:
        if ref.many_to_many or ref.related_model is Profile:continue
        if ref.related_model._base_manager.filter(**{ref.field.attname:entry.pk}).exists():
            return False
    if Configuration.objects.filter(kind=role_pilot.KIND,key=str(entry.pk)).exists():return False
    if ConfigurationRevision.objects.filter(
            Q(content__reviewer_id=entry.pk)|Q(content__approver_id=entry.pk)|Q(content__assignee_id=entry.pk)).exists():
        return False
    return True


def selected_groups(data):
    ids=data.get('groups')
    if not isinstance(ids,list) or any(type(i)!=int or i<=0 or i>=2**63 for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('用户组列表无效')
    if Group.objects.filter(pk__in=ids).count()!=len(ids):
        raise Conflict('用户组已发生变化')
    return sorted(ids)


def scope_preview(data,context):
    ids=selected_groups(data)
    role=next((r for r in context['roles'] if r['key']==data.get('role')),None)
    if not role:raise Conflict('岗位已停用或不存在')
    actions=set(role['actions']) & access.ROLES[role['base_role']]
    grants=Grant.objects.filter(active=True,group_id__in=ids).filter(Q(expires=None)|Q(expires__gt=timezone.now()))
    scopes={s.pk:s for s in Scope.objects.all()}
    matrix=access.resolve_scope_permissions(actions,scopes,grants.filter(document=None,scope__isnull=False))
    return {'scopes':[{'id':key,'name':scopes[key].name,'actions':sorted(values)} for key,values in matrix.items()],
            'object_rules':grants.exclude(document=None).count()}


@api(('GET','POST'))
def users(request):
    with grant_actor(request.user) as actor:
        directory=directory_data(actor)
        if request.method=='GET':return directory
        data=body(request)
        if not isinstance(data,dict):raise ValueError('表单格式无效')
        op=data.get('operation')
        if op not in ('add','edit','groups','active','delete','preview'):raise ValueError('未知用户操作')
        check_state(data,directory['state'])
        if op=='preview':return scope_preview(data,directory)
        why=reason(data)
        old=[]
        if op!='add':
            identity=pk(data.get('id'))
            if identity==actor.pk:raise ValueError('不能在这里修改或删除当前登录账号')
            if role_pilot.enabled():role_pilot.admin_write_lock(identity)
            entry=User.objects.select_for_update().get(pk=identity,profile__isnull=False)
            administration.expected_user(entry,data)
            if entry.is_staff or entry.is_superuser:raise ValueError('不支持维护平台特权账号')
            old=list(entry.groups.order_by('pk').values_list('pk',flat=True))
            if op=='delete':
                if data.get('confirm')!=entry.username:raise ValueError('请准确输入要删除的登录账号')
                if not unused(entry):raise Conflict('账号已有使用记录或业务关联，请改用停用，以保留历史')
                name=entry.username
                try:
                    entry.profile.delete()
                    entry.delete()
                except ProtectedError:raise Conflict('账号仍被使用，请改用停用') from None
                audit(actor,'organization.user.delete',identity,username=name,previous_groups=old,reason=why)
                return {'deleted':True}
            if op=='active':
                administration.membership(actor,{'operation':'active','user_id':identity,'active':data.get('active'),
                                                  'expected_state':data.get('expected_state')})
                audit(actor,'directory.user.status',identity,active=data['active'],reason=why)
                return {'id':identity}
        ids=selected_groups(data)
        if op in ('add','edit'):
            if type(data.get('active'))!=bool:raise ValueError('启用状态无效')
            if not isinstance(data.get('password',''),str):raise ValueError('密码格式不正确')
            if op=='add' and data.get('id') is not None:raise ValueError('新增用户不能指定已有账号')
            username=text(data.get('username',''),'登录账号',150)
            if op=='add' and User.objects.filter(username__iexact=username).exists():raise Conflict('该登录账号已存在')
            if not isinstance(data.get('role'),str) or not data.get('role'):raise ValueError('请选择岗位')
            if data.get('company_id') is not None:pk(data['company_id'])
            if data.get('department_id') is not None:pk(data['department_id'])
            if op=='edit' and (entry.profile.company_id,entry.profile.department_id)!=(data.get('company_id'),data.get('department_id')):
                if ids and data.get('confirm_reassignment') is not True:raise ValueError('调动后需要重新确认所选用户组')
            entry=administration.save(actor,'user',data)
        # Recheck the target after every stale-state check and only use validated IDs.
        entry.groups.set(ids)
        audit(actor,'directory.user.groups',entry.pk,previous=old,selected=ids,reason=why)
        return {'id':entry.pk}
