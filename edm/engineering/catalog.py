"""Permanent item identities and append-only technical content."""
import json
import hashlib
from copy import deepcopy
from django.db import transaction
from edm.core.models import Scope,NumberSequence,Document,Iteration as DocumentIteration
from edm.core.access import can as core_can,visible_iteration as document_visible
from edm.core.services import audit,Conflict,Forbidden
from .models import Item,ItemRevision,ItemIteration,ItemDocumentLink
from .access import require

UNITS={'pcs':'件','kg':'千克','g':'克','m':'米','mm':'毫米','set':'套','L':'升'}
KINDS={'part':'零部件','assembly':'装配','electronic':'电子件','standard':'标准件','software':'软件资料','packaging':'包装'}

def text(value,label,limit=200,required=True):
    if not isinstance(value,str) or len(value.strip())>limit or (required and not value.strip()):raise ValueError(label+'无效')
    return value.strip()
def expected(obj,version):
    if version is None or int(version)!=obj.version:raise Conflict('工程资料已变化，请刷新；未覆盖任何内容')
def label(number):
    result=''
    while number:number,remainder=divmod(number-1,26);result=chr(65+remainder)+result
    return result
def content(data):
    attrs=data.get('attributes',{})
    if not isinstance(attrs,dict) or len(attrs)>100 or len(json.dumps(attrs,ensure_ascii=False,allow_nan=False))>65536:raise ValueError('物料属性对象无效或过大')
    if any(not isinstance(key,str) or not key.strip() or len(key)>100 for key in attrs):raise ValueError('物料属性名称无效')
    return {'name':text(data.get('name',''),'物料名称'),'specification':text(data.get('specification',''),'型号规格',500,False),
            'category':text(data.get('category','通用'),'分类',80),'attributes':deepcopy(attrs)}

def links(user,iteration,rows):
    if not isinstance(rows,list) or len(rows)>100:raise ValueError('每个物料工作版本最多关联 100 份文档')
    if any(not isinstance(row,dict) for row in rows):raise ValueError('文档关联须为记录列表')
    documents=DocumentIteration.objects.filter(pk__in=[row['iteration_id'] for row in rows]).values_list('revision__document_id',flat=True)
    list(Document.objects.select_for_update().filter(pk__in=documents).order_by('pk'))
    seen=set()
    for row in rows:
        doc=DocumentIteration.objects.select_related('revision__document').get(pk=row['iteration_id'])
        if doc.revision.document.verification=='IMPORT_RETRACTED':raise Conflict('已撤销导入不能新增工程关联')
        if not document_visible(user,doc):raise Forbidden('无权关联指定文档版本')
        doc_role=text(row.get('role','primary'),'文档用途',30)
        if doc_role not in {'primary','specification','assembly','quality','reference'}:raise ValueError('文档关联用途无效')
        config=text(row.get('configuration','Default'),'配置',100);key=(doc.pk,doc_role,config)
        if key in seen:raise ValueError('文档版本、用途和配置重复')
        seen.add(key);ItemDocumentLink.objects.create(iteration=iteration,document_iteration=doc,role=doc_role,configuration=config)

@transaction.atomic
def create_item(user,data):
    scope=Scope.objects.get(pk=data['scope_id'])
    if not core_can(user,'create',scope=scope):raise Forbidden()
    unit=text(data.get('unit','pcs'),'基本单位',20);kind=text(data.get('kind','part'),'物料类型',30)
    if unit not in UNITS or kind not in KINDS:raise ValueError('单位或物料类型未纳入本轮范围')
    owner=user.profile.company_id
    if scope.company_id and scope.company_id!=owner:raise Forbidden('专用区与物料归属公司不一致')
    namespace=text(data.get('namespace','RT'),'编码命名空间',40);code=text(data.get('code',''),'物料号',100,False)
    if not code:
        from edm.core.configuration import allocate
        code=allocate(namespace,'item')
    item=Item.objects.create(namespace=namespace,code=code,legacy_code=text(data.get('legacy_code',''),'旧物料号',100,False),
        owner_id=owner,scope=scope,unit=unit,kind=kind,created_by=user)
    revision=ItemRevision.objects.create(item=item,number=1,label='A',configuration=text(data.get('configuration','Default'),'配置',100))
    iteration=ItemIteration.objects.create(revision=revision,number=1,content=content(data),author=user,reason='初次建档')
    links(user,iteration,data.get('documents',[]));revision.head=iteration;revision.save(update_fields=['head'])
    audit(user,'item.create',item.pk,code=item.code,iteration=str(iteration.pk));return item

@transaction.atomic
def save_item(user,item_id,version,data):
    item=Item.objects.select_for_update().get(pk=item_id);require(user,'edit',item);expected(item,version)
    revision=item.revisions.order_by('-number').first()
    if revision.status!='DRAFT':raise Conflict('当前物料修订已冻结，请建立新修订')
    reason=text(data.get('reason',''),'变更原因',500)
    iteration=ItemIteration.objects.create(revision=revision,number=revision.head.number+1,content=content(data),author=user,reason=reason)
    links(user,iteration,data.get('documents',[]));revision.head=iteration;revision.save(update_fields=['head'])
    item.version+=1;item.save(update_fields=['version']);audit(user,'item.checkin',item.pk,iteration=str(iteration.pk),reason=reason)
    return iteration

@transaction.atomic
def new_item_revision(user,item_id,version,reason):
    item=Item.objects.select_for_update().get(pk=item_id);require(user,'edit',item);expected(item,version)
    old=item.revisions.order_by('-number').first()
    if old.status not in {'RELEASED','VOID'}:raise Conflict('物料已有活动工作修订')
    reason=text(reason,'新修订原因',500);number=old.number+1
    revision=ItemRevision.objects.create(item=item,number=number,label=label(number),configuration=old.configuration)
    iteration=ItemIteration.objects.create(revision=revision,number=1,content=deepcopy(old.head.content),author=user,reason=reason)
    for link in old.head.documents.all():ItemDocumentLink.objects.create(iteration=iteration,document_iteration_id=link.document_iteration_id,role=link.role,configuration=link.configuration)
    revision.head=iteration;revision.save(update_fields=['head']);item.version+=1;item.save(update_fields=['version'])
    audit(user,'item.revision',item.pk,revision=revision.label,reason=reason);return revision
