"""Finite sample rework: frozen target, two decisions, separate controlled release."""
import io
from django.contrib.auth.models import User
from django.db import transaction
from edm.core.services import Forbidden, Conflict, audit, canonical
from edm.core.storage import store
from edm.engineering.access import require
from edm.engineering.catalog import text
from .models import Plan, BuildBaseline, ReworkRequest, ReworkDecision, ReworkCancellation, ReworkRelease
from . import services as s
from .context import baseline_integrity, drawings

def state(request):
    if hasattr(request,'release'):return 'RELEASED'
    if hasattr(request,'cancellation'):return 'CANCELLED'
    decisions={row.stage:row.approve for row in request.decisions.all()}
    if False in decisions.values():return 'REJECTED'
    return 'APPROVED' if decisions.get('approve') else 'APPROVAL' if decisions.get('review') else 'REVIEWING'

def check(user,request,strict=True):
    baseline_integrity(user,request.baseline)
    manifest=request.manifest
    expected={'schema':'rt.manufacturing-rework/1','sample_rules':True,'baseline_id':str(request.baseline_id),
        'baseline_sha256':request.baseline.sha256,'previous_release_id':str(request.previous_id) if request.previous_id else None,
        'previous_sha256':request.previous.request.sha256 if request.previous_id else None,
        'target':s.manifest_for(request.target,manifest['target']['selection'],request.baseline.unit_number,request.baseline.quantity),
        'reviewer_id':request.reviewer_id,'approver_id':request.approver_id,'submitted_by':request.actor_id,'reason':request.reason,
        'drawings':manifest['drawings']}
    if request.target.plan_id!=request.baseline.plan_id or s.digest(manifest)!=request.sha256 or s.digest(expected)!=request.sha256:
        raise Conflict('返工快照摘要或固定归属不一致')
    if request.previous_id and request.previous.baseline_id!=request.baseline_id:raise Conflict('返工前序归属不一致')
    current=drawings(user,request.target,manifest['target'],strict)
    # Current permissions can be reduced; they do not change the frozen technical content.
    keys=['item_code','item_iteration_id','document_id','document_code','revision','iteration_id','id','path','name','role','sha256','size']
    if s.digest([{key:row[key] for key in keys} for row in current])!=s.digest(manifest['drawings']):
        raise Conflict('返工目标配套图纸与审批快照不一致')

def lock(baseline_id):
    identity=BuildBaseline.objects.values_list('plan_id',flat=True).get(pk=baseline_id)
    plan=Plan.objects.select_for_update().get(pk=identity)
    fixed=BuildBaseline.objects.select_for_update().get(pk=baseline_id)
    return plan,fixed

@transaction.atomic
def submit(user,baseline_id,data):
    plan,fixed=lock(baseline_id)
    require(user,'submit',plan.item);baseline_integrity(user,fixed)
    key=text(data.get('key'),'幂等标识',100);reason=text(data.get('reason'),'返工依据',1000)
    # A retry is bound to the original intent, even if the active window has changed meanwhile.
    old=ReworkRequest.objects.filter(actor=user,key=key).first()
    if old:
        if old.baseline_id!=fixed.pk or old.reason!=reason or old.reviewer_id!=int(data['reviewer_id']) or old.approver_id!=int(data['approver_id']) or old.manifest['target']['selection']!=data.get('selection'):
            raise Conflict('相同幂等标识不能改变返工意图')
        check(user,old,False);return old
    reviewer=User.objects.get(pk=data['reviewer_id']);approver=User.objects.get(pk=data['approver_id'])
    if len({user.pk,reviewer.pk,approver.pk})!=3:raise ValueError('返工编制、审核、批准须为不同人员')
    window,target=s.resolve(user,plan,{'unit_number':fixed.unit_number,'quantity':fixed.quantity,'selection':data.get('selection')})
    s.lock_references(window.release.review.iteration)
    window,target=s.resolve(user,plan,{'unit_number':fixed.unit_number,'quantity':fixed.quantity,'selection':data.get('selection')})
    previous=fixed.rework_releases.order_by('-number').first()
    previous_target=previous.request.manifest['target'] if previous else fixed.manifest
    if s.digest(previous_target)==s.digest(target):raise Conflict('目标与当前受控内容相同，无需建立换版返工')
    files=drawings(user,window,target,True)
    keys=['item_code','item_iteration_id','document_id','document_code','revision','iteration_id','id','path','name','role','sha256','size']
    manifest={'schema':'rt.manufacturing-rework/1','sample_rules':True,'baseline_id':str(fixed.pk),'baseline_sha256':fixed.sha256,
        'previous_release_id':str(previous.pk) if previous else None,'previous_sha256':previous.request.sha256 if previous else None,
        'target':target,'drawings':[{key:row[key] for key in keys} for row in files],
        'reviewer_id':reviewer.pk,'approver_id':approver.pk,'submitted_by':user.pk,'reason':reason}
    for actor,action in [(reviewer,'review'),(approver,'approve')]:
        require(actor,action,plan.item);drawings(actor,window,target,True)
    request=ReworkRequest.objects.create(baseline=fixed,previous=previous,target=window,actor=user,key=key,
        reviewer=reviewer,approver=approver,reason=reason,manifest=manifest,sha256=s.digest(manifest))
    audit(user,'manufacturing.rework.submit',plan.pk,request=str(request.pk),baseline=str(fixed.pk),sha256=request.sha256)
    return request

@transaction.atomic
def decide(user,request_id,data):
    identity=ReworkRequest.objects.values_list('baseline_id',flat=True).get(pk=request_id)
    plan,_=lock(identity);request=ReworkRequest.objects.get(pk=request_id)
    from .handover import actor_ids
    reviewer_id,approver_id=actor_ids(request)
    stage='review' if user.pk==reviewer_id else 'approve' if user.pk==approver_id else None
    if not stage:raise Forbidden()
    require(user,stage,plan.item);check(user,request)
    approve=data.get('approve')
    if type(approve)!=bool:raise ValueError('请明确通过或驳回')
    old=request.decisions.filter(stage=stage).first()
    if old:
        if old.approve==approve:return request
        raise Conflict('返工决定不可改写')
    if state(request)!=('REVIEWING' if stage=='review' else 'APPROVAL'):raise Conflict('未轮到当前节点或流程已经结束')
    ReworkDecision.objects.create(request=request,stage=stage,actor=user,approve=approve,comment=text(data.get('comment',''),'返工意见',500,not approve))
    audit(user,'manufacturing.rework.decide',plan.pk,request=str(request.pk),stage=stage,approve=approve)
    return request

@transaction.atomic
def cancel(user,request_id,data):
    identity=ReworkRequest.objects.values_list('baseline_id',flat=True).get(pk=request_id)
    plan,_=lock(identity);request=ReworkRequest.objects.get(pk=request_id)
    require(user,'submit',plan.item)
    if user.pk!=request.actor_id:raise Forbidden()
    if state(request) not in {'REVIEWING','APPROVAL','APPROVED','CANCELLED'}:raise Conflict('当前返工流程不能撤回')
    check(user,request,False)
    if not hasattr(request,'cancellation'):
        ReworkCancellation.objects.create(request=request,actor=user,reason=text(data.get('reason'),'撤回依据',500))
        audit(user,'manufacturing.rework.cancel',plan.pk,request=str(request.pk))
    return request

@transaction.atomic
def publish(user,request_id):
    identity=ReworkRequest.objects.values_list('baseline_id',flat=True).get(pk=request_id)
    plan,fixed=lock(identity);request=ReworkRequest.objects.get(pk=request_id)
    require(user,'publish',plan.item)
    from .handover import independent,actors
    if not independent(user,'rework',request):raise Forbidden('返工须由未参与编制、审批或转办的独立文控发布')
    s.lock_references(request.target.release.review.iteration)
    check(user,request)
    if hasattr(request,'release'):return request
    if state(request)!='APPROVED':raise Conflict('返工尚未完成两级批准')
    reviewer,approver=actors(request)
    for actor,action in [(request.actor,'submit'),(reviewer,'review'),(approver,'approve')]:
        require(actor,action,plan.item);check(actor,request)
    latest=fixed.rework_releases.order_by('-number').first()
    if (latest.pk if latest else None)!=request.previous_id:raise Conflict('已经发布其他返工；请基于当前受控内容重新编制审批')
    blob=store(io.BytesIO(canonical({'request_id':str(request.pk),'sha256':request.sha256,'manifest':request.manifest})))
    release=ReworkRelease.objects.create(request=request,baseline=fixed,number=latest.number+1 if latest else 1,manifest_blob=blob,actor=user)
    audit(user,'manufacturing.rework.publish',plan.pk,request=str(request.pk),release=str(release.pk),sha256=request.sha256)
    return request

def data(user,request):
    check(user,request,False)
    from .handover import actor_ids,independent,entry
    reviewer_id,approver_id=actor_ids(request)
    return {'id':str(request.pk),'baseline_id':str(request.baseline_id),'status':state(request),
        'previous_id':str(request.previous_id) if request.previous_id else None,'reason':request.reason,'sha256':request.sha256,
        'manifest':request.manifest,'actor_id':request.actor_id,'reviewer_id':reviewer_id,'approver_id':approver_id,
        'original_reviewer_id':request.reviewer_id,'original_approver_id':request.approver_id,'independent_publisher':independent(user,'rework',request),
        'flow':entry(user,'rework',request),
        'created_at':request.created_at,'decisions':list(request.decisions.values('stage','actor_id','approve','comment','created_at')),
        'release_id':str(request.release.pk) if hasattr(request,'release') else None}
