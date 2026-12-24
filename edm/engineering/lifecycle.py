import hashlib
from django.db import transaction
from django.contrib.auth.models import User
from edm.core.services import audit,canonical,Conflict,Forbidden
from .models import Item,ItemIteration,BOM,BOMLine,EngineeringVoid,VoidDecision
from .access import require,visible_iteration
from .catalog import text,expected

def impact(user,obj):
    result=[]
    if isinstance(obj,Item):query=BOMLine.objects.filter(child_iteration__revision__item=obj)
    else:query=BOMLine.objects.filter(child_bom_iteration__revision__bom=obj)
    for line in query.select_related('iteration__revision__bom__item'):
        if not visible_iteration(user,line.iteration):raise Forbidden('影响范围含未授权工程资料，须由具有相应范围权限的人员处理')
        result.append({'bom_id':str(line.iteration.revision.bom_id),'bom_iteration_id':str(line.iteration_id),
            'code':line.iteration.revision.bom.item.code,'revision':line.iteration.revision.label,'status':line.iteration.revision.status,'position':line.position})
    if isinstance(obj,Item):
        for bom in obj.boms.all():
            require(user,'view',bom)
            result.append({'bom_id':str(bom.pk),'relationship':'parent_item','code':obj.code})
    from edm.manufacturing.models import PlanReference
    from edm.manufacturing.services import references
    refs = PlanReference.objects.filter(item_iteration__revision__item=obj) if isinstance(obj,Item) else PlanReference.objects.filter(bom_iteration__revision__bom=obj)
    for reference in refs.select_related('iteration__plan__item').order_by('iteration_id').distinct('iteration_id'):
        references(user,reference.iteration,strict=False)
        plan=reference.iteration.plan
        result.append({'bom_id':'manufacturing:'+str(plan.pk),'relationship':'manufacturing',
            'plan_id':str(plan.pk),'manufacturing_iteration_id':str(reference.iteration_id),'code':plan.code,
            'released':hasattr(reference.iteration,'review') and hasattr(reference.iteration.review,'release')})
    return sorted(result,key=lambda entry:(entry['bom_id'],entry.get('bom_iteration_id',''),entry.get('position','')))

@transaction.atomic
def request_void(user,kind,object_id,version,approver_id,reason):
    model=Item if kind=='item' else BOM if kind=='bom' else None
    if model is None:raise ValueError('作废目标类型无效')
    obj=model.objects.select_for_update().get(pk=object_id);require(user,'void',obj);expected(obj,version)
    revision=obj.current_revision
    if not revision or revision.status!='RELEASED':raise Conflict('只能申请作废当前正式版')
    if EngineeringVoid.objects.filter(**{'item_revision' if kind=='item' else 'bom_revision':revision},status='REQUESTED').exists():raise Conflict('当前正式版已有作废申请')
    approver=User.objects.get(pk=approver_id);require(approver,'approve',obj);require(approver,'view',obj)
    if approver.pk==user.pk:raise ValueError('作废申请人与批准人须分离')
    affected=impact(user,obj);impact(approver,obj)
    manifest={'kind':kind,'object_id':str(obj.pk),'revision_id':str(revision.pk),'reason':text(reason,'作废原因',1000),'affected':affected}
    request=EngineeringVoid.objects.create(**{'item_revision' if kind=='item' else 'bom_revision':revision},requested_by=user,
        approver=approver,reason=manifest['reason'],impact=manifest,sha256=hashlib.sha256(canonical(manifest)).hexdigest())
    from edm.core.void_flows import readable
    readable(user,'engineering_void',request);readable(approver,'engineering_void',request)
    audit(user,'engineering.void.request',obj.pk,request=str(request.pk),sha256=request.sha256);return request

@transaction.atomic
def decide_void(user,request_id,approve,comment):
    from edm.core import void_flows
    if not isinstance(approve,bool):raise ValueError('请明确通过或驳回作废')
    comment=text(comment,'作废决定意见',500)
    request=void_flows.load('engineering_void',request_id,True)
    revision=request.item_revision if request.item_revision_id else request.bom_revision
    obj=void_flows.target('engineering_void',request)
    require(user,'approve',obj);require(user,'view',obj)
    void_flows.readable(user,'engineering_void',request)
    if user.pk!=void_flows.assignee(request).pk:raise Forbidden()
    old=VoidDecision.objects.filter(request=request).first()
    if old:
        if old.actor_id==user.pk and old.approve==approve and old.comment==comment:return request
        raise Conflict('作废决定不能改写')
    if request.status!='REQUESTED':raise Conflict('作废申请已处理')
    if approve and not void_flows.current('engineering_void',request):raise Conflict('作废申请对应的生效版本已改变，请驳回后重新申请')
    if hashlib.sha256(canonical(request.impact)).hexdigest()!=request.sha256:raise Conflict('作废快照校验失败')
    # New impact is checked again; the original request remains intact as evidence.
    affected=impact(user,obj)
    if approve and not void_flows.eligible(request.requested_by,'engineering_void',request,'void'):raise Conflict('发起人作废权限已失效')
    VoidDecision.objects.create(request=request,actor=user,approve=approve,comment=comment)
    if approve:
        revision.status='VOID';revision.save(update_fields=['status']);obj.current_revision=None;obj.version+=1;obj.save(update_fields=['current_revision','version'])
    request.status='VOID' if approve else 'REJECTED';request.save(update_fields=['status'])
    audit(user,'engineering.void.decide',obj.pk,request=str(request.pk),approve=approve,comment=comment,affected=affected);return request
