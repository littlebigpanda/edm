"""BOM lines bind immutable item and child-BOM iterations; no floating latest links."""
from decimal import Decimal,InvalidOperation,localcontext
from django.db import transaction
from edm.core.services import audit,Conflict,Forbidden
from .models import Item,ItemRevision,ItemIteration,BOM,BOMRevision,BOMIteration,BOMLine
from .access import require,visible_iteration
from .catalog import text,expected,label

def quantity(value):
    if isinstance(value,bool) or not isinstance(value,(str,int,float,Decimal)) or len(str(value))>40:raise ValueError('数量须为有限十进制数')
    try:number=Decimal(str(value))
    except InvalidOperation:raise ValueError('数量无效')
    if not number.is_finite() or not 0<number<Decimal('1000000000000000') or number.as_tuple().exponent < -8:raise ValueError('数量须大于 0、小于 10^15，最多 8 位小数')
    return number

def lines(user,iteration,rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=2000:raise ValueError('每次 BOM 需 1—2000 行')
    positions=set();refdes=set()
    for row in rows:
        position=text(str(row.get('position','')),'行号',40)
        if position in positions:raise ValueError('BOM 行号重复：'+position)
        positions.add(position)
        child=ItemIteration.objects.select_related('revision__item').get(pk=row['child_iteration_id'])
        if not visible_iteration(user,child):raise Forbidden('无权引用子项版本')
        child_bom=None
        if row.get('child_bom_iteration_id'):
            child_bom=BOMIteration.objects.select_related('revision__bom').get(pk=row['child_bom_iteration_id'])
            if child_bom.parent_iteration_id!=child.pk:raise ValueError('子 BOM 与子物料工作版本不匹配')
            if not visible_iteration(user,child_bom):raise Forbidden('无权引用子 BOM')
        if child.revision.item.kind=='assembly' and child_bom is None:raise ValueError('装配子项必须指定具体子 BOM 版本')
        unit=text(row.get('unit',child.revision.item.unit),'单位',20)
        if unit!=child.revision.item.unit:raise ValueError('行单位与子项基本单位不一致；本轮不自动换算')
        refs=row.get('refdes',[])
        if not isinstance(refs,list) or len(refs)>2000:raise ValueError('位号须为有界列表')
        refs=[text(ref,'位号',60) for ref in refs]
        if len(set(refs))!=len(refs) or refdes.intersection(refs):raise ValueError('BOM 位号重复')
        refdes.update(refs)
        BOMLine.objects.create(iteration=iteration,position=position,child_iteration=child,child_bom_iteration=child_bom,
            quantity=quantity(row['quantity']),unit=unit,refdes=refs,notes=text(row.get('notes',''),'备注',500,False))

def walk(user,iteration,amount=Decimal(1),ancestors=(),depth=0,budget=None,bound=False):
    if budget is None:budget=[10000]
    budget[0]-=1
    if depth>32 or budget[0]<0:raise ValueError('BOM 展开超过本轮 32 层或 10000 个结构节点限制')
    if not visible_iteration(user,iteration,bound):raise Forbidden('BOM 含无权访问的结构，无法完整展开')
    bound=bound or (iteration.revision.status in {'RELEASED','SUPERSEDED'} and iteration.revision.head_id==iteration.pk)
    item_id=iteration.revision.bom.item_id
    if item_id in ancestors:raise ValueError('BOM 发现跨修订循环引用')
    if not visible_iteration(user,iteration.parent_iteration,bound):raise Forbidden('无权访问父物料版本')
    nodes=[]
    for line in iteration.lines.select_related('child_iteration__revision__item','child_bom_iteration__revision__bom'):
        child=line.child_iteration
        if child.revision.item_id in (*ancestors,item_id):raise ValueError('BOM 发现跨修订循环引用')
        if not visible_iteration(user,child,bound):raise Forbidden('BOM 含未授权子项，无法完整交付')
        with localcontext() as context:
            context.prec=50;used=amount*line.quantity/iteration.base_quantity
        node={'position':line.position,'item_id':str(child.revision.item_id),'iteration_id':str(child.pk),
            'code':child.revision.item.code,'namespace':child.revision.item.namespace,'name':child.content['name'],
            'revision':child.revision.label,'configuration':child.revision.configuration,'quantity':format(used,'f'),'unit':line.unit,
            'refdes':line.refdes,'notes':line.notes,'children':[]}
        if line.child_bom_iteration_id:
            node['bom_iteration_id']=str(line.child_bom_iteration_id)
            node['children']=walk(user,line.child_bom_iteration,used,(*ancestors,item_id),depth+1,budget,bound)
        elif child.revision.item.kind=='assembly':raise ValueError('装配子项缺少固定子 BOM')
        nodes.append(node)
    return nodes

def flatten(nodes):
    for node in nodes:
        yield node
        yield from flatten(node['children'])

def summary(nodes):
    result={}
    for node in flatten(nodes):
        if node['children']:continue
        key=(node['iteration_id'],node['unit'],node['configuration'])
        if key not in result:result[key]={k:node[k] for k in ['item_id','iteration_id','namespace','code','name','revision','configuration','unit']};result[key]['quantity']='0'
        with localcontext() as context:context.prec=50;result[key]['quantity']=format(Decimal(result[key]['quantity'])+Decimal(node['quantity']),'f')
    return list(result.values())

@transaction.atomic
def create_bom(user,data):
    parent=ItemRevision.objects.select_related('item','head').get(pk=data['item_revision_id']);require(user,'edit',parent.item)
    if not visible_iteration(user,parent.head):raise Forbidden()
    bom=BOM.objects.create(item=parent.item,usage=text(data.get('usage','EBOM'),'用途',20),
                           configuration=text(data.get('configuration',parent.configuration),'配置',100),created_by=user)
    if bom.usage!='EBOM':raise ValueError('当前使用 EBOM；MBOM 须在制造规则明确后启用')
    rev=BOMRevision.objects.create(bom=bom,item_revision=parent,number=1,label='A')
    iteration=BOMIteration.objects.create(revision=rev,number=1,parent_iteration=parent.head,
        base_quantity=quantity(data.get('base_quantity','1')),author=user,reason=text(data.get('reason','初次建档'),'原因',500))
    lines(user,iteration,data['lines']);rev.head=iteration;rev.save(update_fields=['head']);walk(user,iteration)
    audit(user,'bom.create',bom.pk,iteration=str(iteration.pk));return bom

@transaction.atomic
def save_bom(user,bom_id,version,data):
    bom=BOM.objects.select_for_update().get(pk=bom_id);require(user,'edit',bom);expected(bom,version)
    rev=bom.revisions.order_by('-number').first()
    if rev.status!='DRAFT':raise Conflict('BOM 已冻结，请建立新修订')
    parent=rev.item_revision;parent.refresh_from_db()
    iteration=BOMIteration.objects.create(revision=rev,number=rev.head.number+1,parent_iteration=parent.head,
        base_quantity=quantity(data.get('base_quantity','1')),author=user,reason=text(data.get('reason',''),'修改原因',500))
    lines(user,iteration,data['lines']);rev.head=iteration;rev.save(update_fields=['head']);walk(user,iteration)
    bom.version+=1;bom.save(update_fields=['version']);audit(user,'bom.checkin',bom.pk,iteration=str(iteration.pk));return iteration

@transaction.atomic
def new_bom_revision(user,bom_id,version,parent_revision_id,reason):
    bom=BOM.objects.select_for_update().get(pk=bom_id);require(user,'edit',bom);expected(bom,version)
    old=bom.revisions.order_by('-number').first()
    if old.status not in {'RELEASED','VOID'}:raise Conflict('BOM 已有活动工作修订')
    parent=ItemRevision.objects.select_related('head').get(pk=parent_revision_id,item=bom.item)
    if not visible_iteration(user,parent.head):raise Forbidden()
    number=old.number+1;reason=text(reason,'修订原因',500)
    rev=BOMRevision.objects.create(bom=bom,item_revision=parent,number=number,label=label(number))
    iteration=BOMIteration.objects.create(revision=rev,number=1,parent_iteration=parent.head,base_quantity=old.head.base_quantity,author=user,reason=reason)
    for line in old.head.lines.all():BOMLine.objects.create(iteration=iteration,position=line.position,child_iteration_id=line.child_iteration_id,
        child_bom_iteration_id=line.child_bom_iteration_id,quantity=line.quantity,unit=line.unit,refdes=line.refdes,notes=line.notes)
    rev.head=iteration;rev.save(update_fields=['head']);walk(user,iteration);bom.version+=1;bom.save(update_fields=['version'])
    audit(user,'bom.revision',bom.pk,revision=rev.label);return rev
