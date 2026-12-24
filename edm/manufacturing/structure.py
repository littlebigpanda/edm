"""Optional finite MBOM grouping. Quantities describe structure, not stock or WIP execution."""
from decimal import Decimal,localcontext
from edm.engineering.models import ItemIteration
from edm.engineering.catalog import text
from edm.engineering.bom import quantity

def fixed_item(user,identity,strict=True):
    from .services import published
    item=ItemIteration.objects.select_related('revision__item').get(pk=identity)
    published(user,item,strict)
    return {'item_id':str(item.revision.item_id),'iteration_id':str(item.pk),'namespace':item.revision.item.namespace,
        'code':item.revision.item.code,'name':item.content['name'],'revision':item.revision.label,
        'configuration':item.revision.configuration,'unit':item.revision.item.unit,'attributes':item.content.get('attributes',{})}

def normalize(user,value):
    from .services import rows,key
    if value in [None,[]]:return []
    nodes={'ROOT':{'key':'ROOT','parent':None,'name':'产品','quantity':'1','item':None}}
    for row in rows(value,'制造层级',99,1):
        identity=key(row.get('key'),'制造节点标识')
        if identity in nodes:raise ValueError('制造节点标识重复或使用保留标识 ROOT')
        amount=quantity(row.get('quantity','1'))
        if amount>1000000:raise ValueError('每层制造数量限 1000000')
        nodes[identity]={'key':identity,'parent':key(row.get('parent','ROOT'),'上级制造节点'),
            'name':text(row.get('name'),'制造节点名称',100),'quantity':format(amount,'f'),
            'item':fixed_item(user,row['item_iteration_id']) if row.get('item_iteration_id') else None}
    def visit(node,parents):
        if node['key'] in parents or len(parents)>16:raise ValueError('制造层级存在循环或超过 16 层')
        if 'path' in node:return
        if node['parent'] is None:
            node.update(path=['ROOT'],quantity_per_product='1');return
        if node['parent'] not in nodes:raise ValueError('制造层级缺少上级节点')
        parent=nodes[node['parent']];visit(parent,(*parents,node['key']))
        with localcontext() as context:
            context.prec=150
            amount=Decimal(parent['quantity_per_product'])*Decimal(node['quantity'])
        if amount>Decimal('1e15') or amount<Decimal('1e-12'):raise ValueError('累计制造层级数量超出样例范围')
        node.update(path=parent['path']+[node['key']],quantity_per_product=format(amount,'f'))
    for node in nodes.values():visit(node,())
    return list(nodes.values())

def editable(nodes):
    return [{**{key:node[key] for key in ['key','parent','name','quantity']},
        'item_iteration_id':node['item']['iteration_id'] if node.get('item') else ''} for node in nodes if node['key']!='ROOT']
