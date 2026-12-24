"""Private query preferences; never snapshots of results or grants to issues."""
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from .models import IssueSavedFilter
from .document_bundles import actor
from .services import Conflict,Forbidden,audit
from .query_tools import text,number,dates
from .drawing_issues import STATES
from .issue_query_options import DEFAULTS as ORDER_DEFAULTS,validate as validate_order

DEFAULTS={'box':'all','state':'active','priority':'','overdue':'','q':'','assignee_id':'','created_from':'','created_to':'',**ORDER_DEFAULTS}
MAX_FILTERS=30


def validate(value):
    if not isinstance(value,dict) or set(value)-set(DEFAULTS):raise ValueError('常用筛选包含无效条件')
    params={**DEFAULTS,**value}
    if any(not isinstance(v,str) for v in params.values()):raise ValueError('筛选条件须为文本')
    if params['box'] not in {'all','created','assigned','watched'} or params['state'] not in STATES|{'','active'}:
        raise ValueError('问题范围或状态无效')
    if params['priority'] not in {'','HIGH','NORMAL'} or params['overdue'] not in {'','1'}:raise ValueError('问题优先级或期限筛选无效')
    validate_order(params)
    params['q']=text(params['q'],'问题关键词',160)
    if params['assignee_id']:params['assignee_id']=str(number(params['assignee_id'],'负责人',maximum=2147483647))
    interval=dates(params)
    for key in ['created_from','created_to']:
        params[key]=interval[key].isoformat() if key in interval else ''
        if key in interval and not 2000<=interval[key].year<=2100:raise ValueError('反馈日期须在 2000—2100 年之间')
    return params


def serialize(row):
    return {'id':str(row.pk),'name':row.name,'parameters':validate(row.parameters),'version':row.version,'updated_at':row.updated_at}


def listing(user):
    user=actor(user)
    return {'items':[serialize(row) for row in IssueSavedFilter.objects.filter(user=user,deleted_at=None).order_by('-updated_at','pk')], 'limit':MAX_FILTERS}


def get(user,filter_id):
    user=actor(user)
    return serialize(IssueSavedFilter.objects.get(pk=filter_id,user=user,deleted_at=None))


@transaction.atomic
def write(user,data):
    if not isinstance(data,dict):raise ValueError('请求须为对象')
    operation=data.get('action')
    if operation not in {'create','update','rename','delete'}:raise ValueError('常用筛选操作无效')
    identity=UUID(str(data.get('id')))
    User.objects.select_for_update().get(pk=user.pk)
    user=actor(user)
    # Same-user serialization covers duplicate names, quota and response-loss retries.
    row=IssueSavedFilter.objects.select_for_update().filter(pk=identity,user=user).first()
    if operation!='create' and row is None:raise Forbidden()
    name=text(data.get('name',''),'筛选名称',80) if operation in {'create','update','rename'} else None
    if name is not None and not name:raise ValueError('请填写筛选名称')
    params=validate(data.get('parameters')) if operation in {'create','update'} else None
    if operation=='create':
        if row:
            if row.deleted_at or row.version!=1 or row.name!=name or validate(row.parameters)!=params:raise Conflict('此次创建标识已使用，请刷新核对')
            return serialize(row)
        if IssueSavedFilter.objects.filter(user=user,deleted_at=None).count()>=MAX_FILTERS:raise Conflict('最多保存 30 个常用筛选，请先删除不再使用的条目')
    else:
        expected=data.get('version')
        if type(expected) is not int or expected<1:raise ValueError('请提供当前筛选版本')
        # A repeated delete of this exact version is safe; it cannot delete a new row.
        if row.deleted_at and operation=='delete' and row.version==expected+1:return {'ok':True,'id':str(row.pk)}
        if row.deleted_at or row.version!=expected:raise Conflict('常用筛选已在其他页面变化，请刷新后重试')
    if name is not None and IssueSavedFilter.objects.filter(user=user,name=name,deleted_at=None).exclude(pk=identity).exists():
        raise Conflict('已有同名常用筛选，请使用其他名称')
    if operation=='create':
        row=IssueSavedFilter.objects.create(id=identity,user=user,name=name,parameters=params)
    else:
        if operation=='delete':row.deleted_at=timezone.now()
        else:
            row.name=name
            if operation=='update':row.parameters=params
        row.version+=1;row.save(update_fields=['name','parameters','version','deleted_at','updated_at'])
    audit(user,'issue.filter.'+operation,row.pk,version=row.version)
    return {'ok':True,'id':str(row.pk)} if operation=='delete' else serialize(row)
