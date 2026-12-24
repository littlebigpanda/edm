"""Explicit CAD property mapping into a new document iteration; never renumbers masters."""
from copy import deepcopy
from django.db import transaction
from edm.core.models import Document
from edm.core.services import require,expected,active_revision,checkin,Conflict,audit,canonical
from edm.core.attributes import template_for,iteration_metadata
from .catalog import text
from .models import CADTask,CADPropertyAdoption
from .cad_packages import authorize,digest
from .cad_renditions import live
from .drawing import require_source

def clean_properties(rows):
    if not isinstance(rows,list) or len(rows)>256:raise ValueError('CAD 属性候选最多 256 项')
    clean=[];seen=set()
    for index,row in enumerate(rows):
        if not isinstance(row,dict):raise ValueError('CAD 属性须为记录列表')
        scope=text(row.get('scope','document'),'属性来源',30)
        if scope not in {'document','configuration','summary','custom'}:raise ValueError('CAD 属性来源类型无效')
        name=text(row.get('name'),'CAD 属性名',160);value=row.get('value','');raw=row.get('raw_value',value)
        if not isinstance(value,str) or not isinstance(raw,str) or max(len(value),len(raw))>2000:raise ValueError('CAD 属性值须为不超过 2000 字的文本')
        if any(ord(char)<32 and char not in '\r\n\t' for char in name+value+raw):raise ValueError('CAD 属性含无效控制字符')
        key=(scope,name)
        if key in seen:raise ValueError('CAD 同一来源的属性名重复')
        seen.add(key);clean.append({'id':'p'+str(index),'scope':scope,'name':name,'value':value,
            'raw_value':raw,'resolved':row.get('resolved') is True})
    if len(canonical(clean))>512*1024:raise ValueError('CAD 属性候选总量超过 512 KB')
    return clean

def task_for(user,task_id):
    task=CADTask.objects.select_related('attachment__iteration__revision__document','output','verification').get(pk=task_id)
    if task.operation!='EXTRACT_PROPERTIES' or not hasattr(task,'verification'):raise Conflict('请先完成原生属性提取与独立核验')
    doc=task.attachment.iteration.revision.document
    require(user,'edit',doc);require(user,'download',doc);require_source(user,task.attachment,True)
    authorize(user,task,True);live(task.verification)
    return task,doc

def current_head(doc,task):
    revision=active_revision(doc)
    if revision.status!='DRAFT' or revision.head_id!=task.attachment.iteration_id:
        raise Conflict('属性源工作头已变化；请基于当前草稿重新提取，不能把旧候选混入新版本')
    return revision

def context(user,task_id):
    task,doc=task_for(user,task_id);revision=current_head(doc,task);template=template_for(doc.category)
    return {'document_id':str(doc.pk),'document_code':doc.code,'version':doc.version,'source_iteration_id':str(revision.head_id),
        'template':template,'template_hash':digest(template),'attributes':revision.head.metadata.get('attributes',{}),
        'properties':task.result['properties']}

def selection(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=100:raise ValueError('请选择 1—100 个属性映射')
    clean=[];fields=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'property_id','field'}:raise ValueError('映射只能包含候选属性与目标字段')
        field=text(row['field'],'目标字段',100);property_id=text(row['property_id'],'候选属性标识',20)
        if field in fields:raise ValueError('每个目标字段只能选择一个候选来源')
        fields.add(field);clean.append({'field':field,'property_id':property_id})
    return sorted(clean,key=lambda row:row['field'])

def typed_value(field,value):
    if field['type']=='boolean':
        normalized=value.strip().casefold()
        if normalized not in {'true','false','yes','no','是','否','1','0'}:raise ValueError(field['label']+'的候选值不能明确解释为是/否，请改用人工编辑')
        return normalized in {'true','yes','是','1'}
    # Decimal/date/choice validation remains in the versioned attribute template.
    return value.strip()

def retained_property_sources(iteration,attributes):
    return [deepcopy(row) for row in iteration.metadata.get('cad_property_sources',[])
        if row['field'] in attributes and attributes[row['field']]==row['value']]

def check_property_provenance(iteration):
    for row in iteration.metadata.get('cad_property_sources',[]):
        task=CADTask.objects.select_related('verification','output').get(pk=row['task_id'])
        live(task.verification)
        if (str(task.verification.pk)!=row['verification_id'] or task.operation!='EXTRACT_PROPERTIES'
            or task.source_hash!=row['source_hash'] or task.output.sha256!=row['output_hash']
            or task.configuration!=row['configuration'] or iteration.metadata['attributes'].get(row['field'])!=row['value']):
            raise Conflict('CAD 属性来源、配置或采纳值不一致')
        if not iteration.attachments.filter(blob__sha256=task.source_hash).exists():raise Conflict('原生源已变化，不能沿用旧 CAD 属性候选，请重新提取核验或明确人工修订属性')

@transaction.atomic
def adopt(user,task_id,data):
    identity=CADTask.objects.values_list('attachment__iteration__revision__document_id',flat=True).get(pk=task_id)
    doc=Document.objects.select_for_update().get(pk=identity)
    require(user,'edit',doc);require(user,'download',doc)
    key=text(data.get('key'),'属性采纳操作标识',100);chosen=selection(data.get('mappings'))
    if data.get('confirmed') is not True:raise ValueError('请明确确认候选值、字段原值、配置及单位')
    old=CADPropertyAdoption.objects.filter(actor=user,key=key).first()
    if old:
        if str(old.task_id)!=str(task_id) or [{'field':row['field'],'property_id':row['property_id']} for row in old.mappings]!=chosen:
            raise Conflict('同一属性采纳标识不能用于其他候选或映射')
        return old
    task,_=task_for(user,task_id);revision=current_head(doc,task);expected(doc,data.get('version'))
    reason=text(data.get('reason'),'属性采纳及检入依据',500);template=template_for(doc.category)
    if data.get('template_hash')!=digest(template):raise Conflict('技术属性模板已变化，请重新打开映射页面')
    fields={row['key']:row for row in template['fields']};properties={row['id']:row for row in task.result['properties']}
    attributes=deepcopy(revision.head.metadata.get('attributes',{}));mappings=[]
    for mapping in chosen:
        if mapping['field'] not in fields or mapping['property_id'] not in properties:raise ValueError('目标字段或属性候选不存在')
        source=properties[mapping['property_id']]
        if not source['value'].strip():raise ValueError('空候选不能清除现有属性，请改用人工编辑')
        attributes[mapping['field']]=typed_value(fields[mapping['field']],source['value'])
    attributes=iteration_metadata(doc,attributes)['attributes']
    provenance=[]
    for mapping in chosen:
        value=attributes[mapping['field']];mappings.append({**mapping,'value':value})
        provenance.append({**mapping,'value':value,'task_id':str(task.pk),'verification_id':str(task.verification.pk),
            'source_hash':task.source_hash,'output_hash':task.output.sha256,'configuration':task.configuration})
    prepared=[(file.blob,file.path,file.role,file.pairing_note) for file in revision.head.attachments.select_related('blob').order_by('path')]
    checkin(user,doc.pk,doc.version,data.get('token'),prepared,reason,metadata={'attributes':attributes},cad_property_sources=provenance)
    doc.refresh_from_db();iteration=active_revision(doc).head
    if digest(iteration.metadata['attribute_template'])!=digest(template):raise Conflict('检入期间技术属性模板变化，请刷新重试')
    adoption=CADPropertyAdoption.objects.create(task=task,iteration=iteration,actor=user,key=key,mappings=mappings)
    audit(user,'cad.properties.adopted',doc.pk,task=str(task.pk),iteration=str(iteration.pk),fields=[row['field'] for row in mappings])
    return adoption
