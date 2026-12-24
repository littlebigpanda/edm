"""Organization maintenance preserves existing ownership and permission identities."""
from django.contrib.auth.models import User,Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.db import transaction,connection
from django.utils.crypto import salted_hmac,constant_time_compare
from .models import Company,Department,Project,Scope,Profile,Configuration
from .services import require,audit,Conflict,canonical
from .access import ROLES,role
from .configuration import text

ROLE_NAMES={'engineer':'研发设计','reviewer':'校对 / 审核','approver':'技术批准','controller':'文控发布',
    'production':'生产查阅','admin':'系统管理','auditor':'审计'}


def change_guard(user):
    # Serialize account, membership and role changes before rechecking the actor.
    # Two administrators must not disable each other using stale authenticated objects.
    with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock(872103820)')
    actor=User.objects.select_related('profile').get(pk=user.pk)
    require(actor,'manage')
    return actor


def user_state(user):
    profile=Profile.objects.filter(user=user).values('role','company_id','department_id','must_change_password').first()
    return _account_proof(user,profile,list(user.groups.order_by('pk').values_list('pk',flat=True)))


def _account_proof(user,profile,groups):
    value={'id':user.pk,'username':user.username,'name':user.first_name,'active':user.is_active,
           'password':user.password,'profile':profile,'groups':groups}
    return salted_hmac('edm.account-state',canonical(value),algorithm='sha256').hexdigest()


def expected_user(user,data):
    state=data.get('expected_state')
    if not isinstance(state,str) or not constant_time_compare(state,user_state(user)):
        raise Conflict('账号或成员关系已变化，请刷新后核对再保存')


def user_rows():
    rows=[]
    for user in User.objects.filter(profile__isnull=False).select_related('profile').prefetch_related('groups').order_by('username'):
        # Sign precisely the rows displayed, without an extra pair of queries per account.
        groups=list(user.groups.all())
        profile={k:getattr(user.profile,k) for k in ('role','company_id','department_id','must_change_password')}
        rows.append({'id':user.pk,'username':user.username,'first_name':user.first_name,'is_active':user.is_active,
            'profile__role':user.profile.role,'profile__company_id':user.profile.company_id,
            'profile__department_id':user.profile.department_id,'must_change_password':user.profile.must_change_password,
            'groups':[{'id':group.pk,'name':group.name} for group in groups],
            'expected_state':_account_proof(user,profile,sorted(group.pk for group in groups))})
    return rows


@transaction.atomic
def membership(user,data):
    actor=change_guard(user)
    from . import role_pilot
    if role_pilot.enabled():role_pilot.admin_write_lock(int(data['user_id']))
    entry=User.objects.select_for_update().get(pk=int(data['user_id']));expected_user(entry,data)
    if data.get('operation')=='active':
        if entry.pk==actor.pk:raise ValueError('不能在此禁用当前自己')
        if type(data.get('active'))!=bool:raise ValueError('账号启用状态无效')
        entry.is_active=data['active'];entry.save(update_fields=['is_active'])
        if not entry.is_active:role_pilot.clear_on_transfer(actor,entry,'账号停用，附加岗位撤回')
        audit(actor,'user.active',entry.pk,active=entry.is_active)
    else:
        group=Group.objects.get(pk=int(data['group_id']))
        if data.get('remove'):entry.groups.remove(group)
        else:entry.groups.add(group)
        audit(actor,'membership.change',entry.pk,group=group.pk,remove=bool(data.get('remove')))
    return entry

@transaction.atomic
def save(user,kind,data):
    user=change_guard(user);reason=text(data.get('reason',''),'维护依据',500)
    identity=data.get('id')
    models={'company':Company,'department':Department,'project':Project,'scope':Scope,'group':Group,'user':User}
    if kind not in models:raise ValueError('组织对象类型无效')
    from . import role_pilot
    if kind=='user' and identity and role_pilot.enabled():role_pilot.admin_write_lock(int(identity))
    model=models[kind];entry=model.objects.select_for_update().get(pk=identity) if identity else None
    if kind=='user':
        if entry:expected_user(entry,data)
        username=text(data.get('username',''),'账号',150)
        try:UnicodeUsernameValidator()(username)
        except ValidationError:raise ValueError('账号仅允许字母、数字及 @ . + - _')
        selected_role=data.get('role','engineer')
        if selected_role not in ROLES and not Configuration.objects.filter(kind='role',key=selected_role,active=True).exists():raise ValueError('岗位不存在或已停用')
        company=Company.objects.get(pk=data['company_id']) if data.get('company_id') else None
        department=Department.objects.get(pk=data['department_id']) if data.get('department_id') else None
        if department and (not company or department.company_id!=company.pk):raise ValueError('部门与公司不一致')
        if entry and entry.username!=username:raise ValueError('已建账号不能改登录标识')
        if entry and entry.pk==user.pk and (selected_role!=entry.profile.role or data.get('active',True) is not True):raise ValueError('不能修改当前自己的岗位或禁用自己')
        if not entry:entry=User(username=username)
        entry.first_name=text(data.get('name',''),'姓名',150);entry.is_active=data.get('active',True) is True
        password=data.get('password','')
        if password:
            if not isinstance(password,str) or len(password)<12 or len(password)>128:raise ValueError('密码长度限 12—128')
            try:validate_password(password,entry)
            except ValidationError as error:raise ValueError('；'.join(error.messages))
            entry.set_password(password)
        elif not identity:raise ValueError('新账号须设置密码')
        entry.save()
        profile,_=Profile.objects.get_or_create(user=entry,defaults={'role':selected_role,'company':company,'department':department})
        groups_cleared=[]
        if identity and (profile.company_id!=(company.pk if company else None) or profile.department_id!=(department.pk if department else None)):
            groups_cleared=list(entry.groups.values_list('pk',flat=True))
            entry.groups.clear()  # Organizational reassignment requires explicit grants for the new assignment.
        post_changed=profile.role!=selected_role or profile.company_id!=(company.pk if company else None) or profile.department_id!=(department.pk if department else None) or not entry.is_active
        if password:profile.must_change_password=True
        profile.company=company;profile.department=department;profile.role=selected_role;profile.save()
        if post_changed:
            entry.profile=profile
            role_pilot.clear_on_transfer(user,entry,'主岗位、组织或启用状态变化，附加岗位撤回')
        audit(user,'organization.user.save',entry.pk,role=selected_role,company=profile.company_id,department=profile.department_id,active=entry.is_active,reason=reason,password_changed=bool(password),groups_cleared=groups_cleared)
        return entry
    name=text(data.get('name',''),'名称',100 if kind!='department' else 80)
    if kind=='group':
        if len(name)>150:raise ValueError('用户组名称过长')
        if entry:entry.name=name;entry.save(update_fields=['name'])
        else:entry=Group.objects.create(name=name)
    elif entry:
        if kind=='scope' and Scope.objects.filter(parent_id=entry.parent_id,name=name).exclude(pk=entry.pk).exists():raise Conflict('同层级已有同名资料区')
        # Moving a scope or department can silently change the access of existing records.
        for field in (['parent_id','company_id','project_id','private'] if kind=='scope' else ['company_id','group_id'] if kind=='department' else ['group_id'] if kind=='project' else []):
            if field in data and data[field] not in [getattr(entry,field),str(getattr(entry,field))]:raise ValueError('已建立的组织归属和权限边界不能原地改写；请新建并明确授权')
        entry.name=name;entry.save(update_fields=['name'])
    elif kind=='company':entry=Company.objects.create(name=name)
    elif kind in {'department','project'}:
        group=Group.objects.create(name=('部门' if kind=='department' else '项目')+' · '+name+' · '+__import__('uuid').uuid4().hex[:8])
        entry=Department.objects.create(name=name,company=Company.objects.get(pk=data['company_id']),group=group) if kind=='department' else Project.objects.create(name=name,group=group)
    else:
        parent=Scope.objects.get(pk=data['parent_id']) if data.get('parent_id') else None
        company=Company.objects.get(pk=data['company_id']) if data.get('company_id') else None
        project=Project.objects.get(pk=data['project_id']) if data.get('project_id') else None
        if Scope.objects.filter(parent=parent,name=name).exists():raise Conflict('同层级已有同名资料区')
        if parent and parent.company_id and parent.company_id!=(company.pk if company else None):raise ValueError('子资料区须保持父级公司边界')
        entry=Scope.objects.create(name=name,parent=parent,company=company,project=project,private=data.get('private') is True)
    audit(user,'organization.'+kind+'.save',entry.pk,name=name,created=not bool(identity),reason=reason)
    return entry

def data(user):
    require(user,'manage')
    return {'companies':list(Company.objects.values()),'departments':list(Department.objects.values()),
        'projects':list(Project.objects.values()),'scopes':list(Scope.objects.values()),'groups':list(Group.objects.values('id','name')),
        'users':user_rows(),
        'roles':[{ 'key':key,'name':ROLE_NAMES[key],'base_role':key,'actions':sorted(actions),'builtin':True} for key,actions in ROLES.items()]+
            [{'key':entry.key,**entry.head.content,'builtin':False} for entry in Configuration.objects.filter(kind='role',active=True).select_related('head') if entry.head_id],
        'action_choices':sorted(set().union(*ROLES.values()))}
