"""Finite M1 attribute templates; definitions are copied into immutable iterations."""
from copy import deepcopy
from decimal import Decimal,InvalidOperation

TEMPLATES = [
    {'id':'mechanical-v1','version':1,'category':'机械零件','fields':[
        {'key':'material','label':'材料','type':'text','max_length':80},
        {'key':'surface_finish','label':'表面处理','type':'text','max_length':80},
        {'key':'reference_standard','label':'引用标准','type':'text','max_length':120}]},
    {'id':'electrical-v1','version':1,'category':'电气图纸','fields':[
        {'key':'rated_voltage','label':'额定电压（V）','type':'decimal','min':0,'max':100000},
        {'key':'rated_current','label':'额定电流（A）','type':'decimal','min':0,'max':100000},
        {'key':'interface','label':'接口 / 通信方式','type':'text','max_length':120}]},
    {'id':'quality-v1','version':1,'category':'工艺与质量','fields':[
        {'key':'process','label':'工艺说明','type':'text','max_length':200},
        {'key':'inspection_standard','label':'检验依据','type':'text','max_length':120}]},
    {'id':'product-v1','version':1,'category':'产品资料','fields':[
        {'key':'product_model','label':'产品型号','type':'text','max_length':100},
        {'key':'rated_power','label':'额定功率（W）','type':'decimal','min':0,'max':1000000000},
        {'key':'notes','label':'说明','type':'text','max_length':200}]},
    {'id':'assembly-archive-v1','version':1,'category':'装配资料（仅归档）','fields':[
        {'key':'configuration','label':'配置名称','type':'text','max_length':100},
        {'key':'source_cad','label':'来源 CAD 软件及版本','type':'text','max_length':100},
        {'key':'notes','label':'说明','type':'text','max_length':200}]},
]
GENERAL = {'id':'general-v1','version':1,'category':'其他分类','fields':[
    {'key':'notes','label':'说明','type':'text','max_length':200}]}

def template_for(category):
    from .configuration import attribute_definition
    custom=attribute_definition(category)
    if custom:return custom
    return deepcopy(next((item for item in TEMPLATES if item['category']==category),GENERAL))

def iteration_metadata(doc,attributes=None):
    if attributes is None:attributes={}
    if not isinstance(attributes,dict):raise ValueError('技术属性须为字段对象')
    template=template_for(doc.category);fields={field['key']:field for field in template['fields']}
    if set(attributes)-set(fields):raise ValueError('技术属性含当前分类模板以外的字段')
    clean={}
    for key,field in fields.items():
        if field.get('required') and (key not in attributes or attributes[key] in [None,'']):raise ValueError(field['label']+'为必填项')
    for key,value in attributes.items():
        field=fields[key]
        if value is None or value=='':continue
        if field['type']=='text':
            if not isinstance(value,str) or len(value.strip())>field['max_length']:raise ValueError(field['label']+'内容无效或过长')
            if value.strip():clean[key]=value.strip()
        elif field['type']=='choice':
            if value not in field['choices']:raise ValueError(field['label']+'不在允许选项中')
            clean[key]=value
        elif field['type']=='boolean':
            if type(value)!=bool:raise ValueError(field['label']+'须为是或否')
            clean[key]=value
        elif field['type']=='date':
            from datetime import date
            if not isinstance(value,str):raise ValueError(field['label']+'须为日期')
            try:clean[key]=date.fromisoformat(value).isoformat()
            except ValueError:raise ValueError(field['label']+'须使用 YYYY-MM-DD 日期')
        else:
            if isinstance(value,bool) or not isinstance(value,(str,int,float,Decimal)):raise ValueError(field['label']+'须为数值')
            if len(str(value))>40:raise ValueError(field['label']+'数值过长')
            try:number=Decimal(str(value))
            except InvalidOperation:raise ValueError(field['label']+'须为数值')
            if not number.is_finite() or not Decimal(str(field['min']))<=number<=Decimal(str(field['max'])):
                raise ValueError(field['label']+'超出允许范围')
            if number.as_tuple().exponent < -6:raise ValueError(field['label']+'最多保留 6 位小数')
            clean[key]='0' if not number else format(number,'f')
    return {'title':doc.title,'category':doc.category,'attribute_template':template,'attributes':clean}
