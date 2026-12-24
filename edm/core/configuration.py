"""Versioned business configuration; published content always keeps its own copy."""
from copy import deepcopy
from decimal import Decimal,DecimalException
import hashlib
import re
from django.db import transaction
from django.utils import timezone
from .models import Configuration, ConfigurationRevision, NumberAllocation, NumberSequence, Document
from .services import canonical, audit, Conflict
from .access import ROLES

KINDS={'role','number','attributes','workflow','issue_template'}

def text(value,label,limit=100,empty=False):
    if not isinstance(value,str) or len(value.strip())>limit or (not empty and not value.strip()):
        raise ValueError(label+'无效')
    return value.strip()

def definition(kind,key):
    entry=Configuration.objects.filter(kind=kind,key=key,active=True).select_related('head').first()
    return deepcopy(entry.head.content) if entry and entry.head_id else None

def attribute_definition(category):
    for entry in Configuration.objects.filter(kind='attributes',active=True).select_related('head').order_by('pk'):
        if entry.head_id and entry.head.content['category']==category:
            return {**deepcopy(entry.head.content),'id':entry.key,'version':entry.head.number,'configuration_sha256':entry.head.sha256}
    return None

def attribute_templates():
    from .attributes import TEMPLATES,GENERAL
    result={entry['category']:deepcopy(entry) for entry in TEMPLATES+[GENERAL]}
    for entry in Configuration.objects.filter(kind='attributes',active=True).select_related('head'):
        if entry.head_id:
            result[entry.head.content['category']]={**deepcopy(entry.head.content),'id':entry.key,'version':entry.head.number,'configuration_sha256':entry.head.sha256}
    return list(result.values())

def workflow_definition(category):
    for entry in Configuration.objects.filter(kind='workflow',active=True).select_related('head').order_by('pk'):
        if entry.head_id and category in entry.head.content['categories']:
            return {'version':entry.key+'-v'+str(entry.head.number),'definition':deepcopy(entry.head.content),'sha256':entry.head.sha256}
    return {'version':'RT-M1-2stage-v1'}

def validate(kind,key,value):
    if kind not in KINDS or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,80}',key) or not isinstance(value,dict):
        raise ValueError('配置类型、标识或内容无效')
    name=text(value.get('name',''),'配置名称')
    if len(canonical(value))>65536:raise ValueError('配置内容过大')
    if kind=='issue_template':
        from .issue_templates import validate as validate_template
        return validate_template(value)
    if kind=='role':
        if len(key)>30:raise ValueError('角色标识限 30 字符')
        if key in ROLES:raise ValueError('内置岗位不能覆盖；请使用新的角色标识')
        base=value.get('base_role');actions=value.get('actions')
        if base not in ROLES or not isinstance(actions,list) or not actions or not set(actions)<=ROLES[base]:
            raise ValueError('自定义角色只能选择一个内置岗位的动作子集')
        return {'name':name,'base_role':base,'actions':sorted(set(actions))}
    if kind=='number':
        object_type=value.get('object_type');namespace=text(value.get('namespace',''),'命名空间',40)
        if object_type not in {'document','item'} or key!=object_type+':'+namespace:
            raise ValueError('编号规则标识须为 document:命名空间 或 item:命名空间')
        width=value.get('width',6)
        if type(width)!=int or not 3<=width<=12:raise ValueError('流水位数限 3—12')
        prefix=text(value.get('prefix',''),'编号前缀',35,True);suffix=text(value.get('suffix',''),'编号后缀',20,True)
        if any(ord(char)<32 or char in '/\\:{}' for char in prefix+suffix):raise ValueError('编号前后缀含非法字符')
        return {'name':name,'object_type':object_type,'namespace':namespace,'prefix':prefix,'suffix':suffix,
            'width':width,'year':value.get('year') is True,'yearly_reset':False}
    if kind=='workflow':
        if len(key)>24:raise ValueError('流程标识限 24 字符')
        categories=value.get('categories')
        if not isinstance(categories,list) or not 1<=len(categories)<=30:raise ValueError('请选择适用分类')
        return {'name':name,'categories':[text(item,'分类',80) for item in categories],
            'stages':['review','approve'],'distinct_final_approver':True,'independent_publisher':True,
            'reviewer_id':int(value['reviewer_id']) if value.get('reviewer_id') else None,
            'approver_id':int(value['approver_id']) if value.get('approver_id') else None}
    fields=value.get('fields')
    if not isinstance(fields,list) or not 1<=len(fields)<=40:raise ValueError('属性模板限 1—40 个字段')
    result=[];seen=set()
    for field in fields:
        if not isinstance(field,dict):raise ValueError('属性字段无效')
        field_key=field.get('key','')
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,39}',field_key) or field_key in seen:raise ValueError('字段标识无效或重复')
        seen.add(field_key);kind_value=field.get('type','text')
        if kind_value not in {'text','decimal','choice','date','boolean'}:raise ValueError('属性字段类型无效')
        item={'key':field_key,'label':text(field.get('label',''),'字段名称',80),'type':kind_value,'required':field.get('required') is True}
        if kind_value=='decimal':
            if any(len(str(field.get(bound,0)))>40 for bound in ['min','max']):raise ValueError('数值上下限过长')
            try:low=Decimal(str(field.get('min',0)));high=Decimal(str(field.get('max',1000000000)))
            except DecimalException:raise ValueError('数值上下限无效')
            if not low.is_finite() or not high.is_finite() or low>high or low.copy_abs()>Decimal('1e15') or high.copy_abs()>Decimal('1e15'):
                raise ValueError('数值上下限无效')
            item.update(min=str(low),max=str(high))
        elif kind_value=='choice':
            choices=field.get('choices',[])
            if not isinstance(choices,list) or not 1<=len(choices)<=100:raise ValueError('枚举限 1—100 个选项')
            item['choices']=list(dict.fromkeys(text(choice,'枚举选项',80) for choice in choices))
        elif kind_value=='text':
            length=field.get('max_length',200)
            if type(length)!=int or not 1<=length<=2000:raise ValueError('文本长度限 1—2000')
            item['max_length']=length
        result.append(item)
    return {'name':name,'category':text(value.get('category',''),'分类',80),'fields':result}

@transaction.atomic
def save(user,data):
    from .administration import change_guard
    user=change_guard(user)
    kind=data.get('kind');key=data.get('key','');content=validate(kind,key,data.get('content'))
    entry,_=Configuration.objects.get_or_create(kind=kind,key=key)
    entry=Configuration.objects.select_for_update().get(pk=entry.pk)
    if type(data.get('version'))!=int or entry.version!=data['version']:raise Conflict('配置已变化，请刷新后再保存')
    if user.profile.role==key and kind=='role':raise ValueError('不能在当前会话修改自己的自定义管理员角色')
    if kind=='issue_template':
        from .issue_templates import check_save
        check_save(entry,content,data.get('active',True) is True)
    if kind in {'attributes','workflow'}:
        for other in Configuration.objects.filter(kind=kind,active=True).exclude(pk=entry.pk).select_related('head'):
            if not other.head_id:continue
            old=other.head.content
            if (kind=='attributes' and old['category']==content['category']) or (kind=='workflow' and set(old['categories'])&set(content['categories'])):
                raise Conflict('同一分类已有活动配置，请修改原配置或先停用它')
    if kind=='workflow':
        from django.contrib.auth.models import User
        from .access import actions_for
        for field,action in [('reviewer_id','review'),('approver_id','approve')]:
            if content[field] and action not in actions_for(User.objects.get(pk=content[field])):raise ValueError('默认流程人员岗位或启用状态无效')
        if content['reviewer_id'] and content['reviewer_id']==content['approver_id']:raise ValueError('审核与批准默认人员须不同')
    revision=ConfigurationRevision.objects.create(kind=kind,key=key,number=entry.version+1,content=content,
        sha256=hashlib.sha256(canonical(content)).hexdigest(),actor=user)
    entry.head=revision;entry.version+=1;entry.active=data.get('active',True) is True;entry.save()
    audit(user,'configuration.save',entry.pk,kind=kind,key=key,revision=revision.number,sha256=revision.sha256,active=entry.active)
    return entry

@transaction.atomic
def allocate(namespace,kind):
    from edm.engineering.models import Item
    sequence_key=namespace if kind=='document' else 'I'+hashlib.sha256(namespace.encode()).hexdigest()[:39]
    NumberSequence.objects.get_or_create(namespace=sequence_key)
    sequence=NumberSequence.objects.select_for_update().get(namespace=sequence_key)
    config=Configuration.objects.filter(kind='number',key=kind+':'+namespace,active=True).select_related('head').first()
    rule=config.head if config and config.head_id else None
    content=rule.content if rule else {'prefix':'DWG-' if kind=='document' else 'MAT-','suffix':'','width':6,'year':False}
    model=Document if kind=='document' else Item
    for _ in range(1000):
        sequence.value+=1
        code=content['prefix']+(str(timezone.localdate().year)+'-' if content['year'] else '')+str(sequence.value).zfill(content['width'])+content['suffix']
        if len(code)>100 or sequence.value>2147483647:raise Conflict('编号流水已达到上限')
        if not model.objects.filter(namespace=namespace,code=code).exists() and not NumberAllocation.objects.filter(kind=kind,namespace=namespace,code=code).exists():break
    else:raise Conflict('连续编号冲突过多，请管理员调整规则')
    sequence.save(update_fields=['value'])
    NumberAllocation.objects.create(kind=kind,namespace=namespace,value=sequence.value,code=code,rule=rule)
    return code
