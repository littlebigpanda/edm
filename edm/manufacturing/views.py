"""Same-session, server-authorized manufacturing sample workflow."""
import json
from uuid import UUID
from django.db.models import Q
from django.http import HttpResponse
from edm.core.views import api, body
from edm.core.access import actions_for, role, ROLES
from edm.core.services import audit, Forbidden, Conflict, canonical
from edm.engineering.access import visible, require, can, visible_iteration,read_permissions
from edm.engineering.models import Item, ItemIteration, BOM, BOMIteration
from .models import Plan, PlanIteration, PlanReview, PlanRelease, BuildBaseline, StopRequest
from . import services as s
from . import context, rework
from .models import ReworkRequest, ReworkRelease
from . import handover

def review_data(review,user=None):
    reviewer_id,approver_id=handover.actor_ids(review)
    return {'id': str(review.pk), 'status': review.status, 'sha256': review.sha256,
        'reviewer_id': reviewer_id, 'approver_id': approver_id,
        'original_reviewer_id':review.reviewer_id,'original_approver_id':review.approver_id,
        'independent_publisher':bool(user and handover.independent(user,'manufacturing',review)),
        'flow':handover.entry(user,'manufacturing',review),
        'decisions': list(review.decisions.values('stage', 'approve', 'actor__username', 'comment', 'created_at')),
        'release_id': str(review.release.pk) if hasattr(review, 'release') else None}

def iteration_data(user, iteration):
    s.references(user, iteration, strict=False)
    return {'id': str(iteration.pk), 'number': iteration.number, 'content': iteration.content,
        'sha256': iteration.sha256, 'author_id': iteration.author_id, 'reason': iteration.reason,
        'created_at': iteration.created_at, 'editable': s.editable_content(iteration.content),
        'review': review_data(iteration.review,user) if hasattr(iteration, 'review') else None}

@read_permissions()
def plan_data(user, plan, detail=False, iteration_id=None):
    require(user, 'view', plan.item)
    production = role(user) == 'production'
    if production:
        release = plan.iterations.filter(review__release__isnull=False).exclude(review__release__withdrawals__decision__approve=True).order_by('-number').first()
        if release is None:
            raise Forbidden()
        shown = release
    else:
        shown = plan.head
    if iteration_id is not None:
        iteration_id=UUID(str(iteration_id))
        if production:raise Forbidden()
        shown=plan.iterations.get(pk=iteration_id)
        if shown.pk!=plan.head_id and not can(user,'history',plan.item):raise Forbidden()
    s.references(user, shown, strict=False)
    result = {'id': str(plan.pk), 'code': plan.code, 'product_code': plan.item.code, 'item_id': str(plan.item_id),
        'axis': plan.axis, 'sample_rules': True, 'title': shown.content['title'],
        'version': plan.version if not production else None, 'head_id': str(shown.pk) if production else str(plan.head_id),
        'actions': [action for action in actions_for(user) if can(user, action, plan.item)]}
    if detail:
        candidates = plan.iterations.order_by('-number')
        if iteration_id:candidates=candidates.filter(pk=shown.pk)
        elif production:
            candidates = candidates.filter(review__release__isnull=False).exclude(review__release__withdrawals__decision__approve=True)
        elif not can(user, 'history', plan.item):
            candidates = candidates.filter(pk=shown.pk)
        result['iterations'] = [iteration_data(user, entry) for entry in candidates]
        result['windows'] = [{'id': window.pk, 'release_id': str(window.release_id), 'iteration_number': window.release.review.iteration.number,
            'selection': window.selection, 'first': window.first, 'last': window.last, 'blocked': s.blocked(window.release)}
            for window in plan.windows.select_related('release__review__iteration').filter(**({'release__review__iteration':shown} if iteration_id else {})).order_by('first')
            if not production or not s.blocked(window.release)]
        result['stops'] = [{'id': str(request.pk), 'release_id': str(request.release_id), 'reason': request.reason,
            'approver_id': handover.actor_ids(request)[1], 'original_approver_id':request.approver_id,'sha256':request.sha256,'flow':handover.entry(user,'manufacturing_stop',request),'decision': {'approve': request.decision.approve, 'actor_id': request.decision.actor_id,
            'comment': request.decision.comment} if hasattr(request, 'decision') else None} for request in StopRequest.objects.filter(release__review__iteration__plan=plan).filter(**({'release__review__iteration':shown} if iteration_id else {}))] if not production else []
    return result

@api(('GET', 'POST'))
def plans(request):
    if request.method == 'POST':
        return {'id': str(s.create_plan(request.user, body(request)).pk)}
    candidates = Plan.objects.filter(item__in=visible(request.user)).select_related('item', 'head', 'latest_release').order_by('created_at')
    query = request.GET.get('q', '')[:100]
    if query:
        candidates = candidates.filter(Q(code__icontains=query) | Q(item__code__icontains=query))
    result = []
    for plan in candidates[:500]:
        try:
            result.append(plan_data(request.user, plan))
        except Forbidden:
            continue
    page = max(1, min(int(request.GET.get('page', 1)), 10))
    return {'items': result[(page - 1) * 50:page * 50], 'total': len(result), 'page': page, 'page_size': 50, 'bounded_to': 500}

@api()
def detail(request, plan_id):
    return plan_data(request.user, Plan.objects.get(pk=plan_id), True,request.GET.get('iteration_id'))

@api()
def source_options(request):
    # Derive a complete editable seed from an authorized fixed, published EBOM.
    if 'edit' not in actions_for(request.user):
        raise Forbidden()
    options = []
    for source in BOMIteration.objects.filter(revision__bom__in=visible(request.user, BOM),
            revision__status__in=['RELEASED', 'SUPERSEDED']).select_related('revision__bom__item')[:500]:
        if source.revision.head_id != source.pk:
            continue
        try:
            leaves = s.source_rows(request.user, source)
        except (Forbidden, ValueError):
            continue
        options.append({'id': str(source.pk), 'code': source.revision.bom.item.code, 'revision': source.revision.label,
            'configuration': source.revision.bom.configuration, 'name': source.parent_iteration.content['name'], 'rows': leaves})
    candidates = []
    for fixed in ItemIteration.objects.filter(revision__item__in=visible(request.user, Item),
            revision__status__in=['RELEASED', 'SUPERSEDED']).exclude(revision__item__kind='assembly').select_related('revision__item').order_by('-created_at')[:500]:
        if fixed.revision.head_id == fixed.pk and visible_iteration(request.user, fixed, bound=True):
            candidates.append({'id': str(fixed.pk), 'label': fixed.revision.item.code + ' · ' + fixed.content['name'] + ' · ' + fixed.revision.label,
                'unit': fixed.revision.item.unit, 'kind': fixed.revision.item.kind})
    structure_items=[]
    for fixed in ItemIteration.objects.filter(revision__item__in=visible(request.user,Item),revision__status__in=['RELEASED','SUPERSEDED']).select_related('revision__item')[:500]:
        if fixed.revision.head_id==fixed.pk and visible_iteration(request.user,fixed,bound=True):structure_items.append({'id':str(fixed.pk),'label':fixed.revision.item.code+' · '+fixed.content['name']+' · '+fixed.revision.label})
    return {'items': options, 'candidates': candidates, 'structure_items':structure_items}

@api(('POST',))
def command(request, plan_id, action):
    data = body(request)
    if action == 'save':
        result = s.save_plan(request.user, plan_id, data.get('version'), data)
    elif action == 'submit':
        result = s.submit_plan(request.user, plan_id, data.get('version'), data.get('reviewer_id'), data.get('approver_id'))
    elif action == 'preview':
        plan = Plan.objects.get(pk=plan_id)
        window, manifest = s.resolve(request.user, plan, data)
        audit(request.user, 'manufacturing.preview', plan.pk, release=str(window.release_id))
        return {'manifest': manifest, 'sha256': s.digest(manifest)}
    elif action == 'issue':
        result = s.issue(request.user, plan_id, data)
        return {'id': str(result.pk), 'manifest': result.manifest, 'sha256': result.sha256}
    else:
        raise ValueError('未知制造方案操作')
    return {'id': str(result.pk)}

@api(('POST',))
def review_command(request, review_id, action):
    data = body(request)
    if action == 'decide':
        result = s.decide_plan(request.user, review_id, data.get('approve'), data.get('comment', ''))
    elif action == 'withdraw':
        result = s.withdraw_review(request.user, review_id, data.get('reason', ''))
    elif action == 'publish':
        result = s.publish_plan(request.user, review_id)
    else:
        raise ValueError('未知制造审批操作')
    return {'id': str(result.pk)}

@api(('POST',))
def stop(request, release_id):
    data = body(request)
    return {'id': str(s.request_stop(request.user, release_id, data.get('approver_id'), data.get('reason', '')).pk)}

@api(('POST',))
def stop_decision(request, request_id):
    data = body(request)
    return {'id': str(s.decide_stop(request.user, request_id, data.get('approve'), data.get('comment', '')).pk)}

@api()
def baseline(request, baseline_id):
    fixed = BuildBaseline.objects.select_related('window__release__review__iteration__plan').get(pk=baseline_id)
    s.release_access(request.user, fixed.window.release, strict=False)
    if s.digest(fixed.manifest) != fixed.sha256:
        raise ValueError('领用基线摘要不一致')
    audit(request.user, 'manufacturing.baseline.read', fixed.plan_id, baseline=str(fixed.pk))
    if request.GET.get('download') == '1':
        require(request.user, 'manufacturing_export', fixed.plan.item)
        # This structured manufacturing list never includes CAD source bytes or download URLs.
        response = HttpResponse(canonical({'id': str(fixed.pk), 'sha256': fixed.sha256, 'manifest': fixed.manifest}), content_type='application/json; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="manufacturing-baseline-' + str(fixed.pk) + '.json"'
        return response
    return {'id': str(fixed.pk), 'manifest': fixed.manifest, 'sha256': fixed.sha256}

@api()
def baselines(request):
    plan=Plan.objects.get(pk=UUID(request.GET['plan_id']));require(request.user,'view',plan.item)
    result=[]
    for fixed in BuildBaseline.objects.filter(plan=plan).order_by('-created_at')[:200]:
        latest=fixed.rework_releases.order_by('-number').first()
        try:
            _,window,manifest,_=context.selection(request.user,fixed.pk,latest.pk if latest else None)
            context.drawings(request.user,window,manifest)
        except (Forbidden,Conflict):continue
        result.append({'id':str(fixed.pk),'unit_number':fixed.unit_number,'quantity':fixed.quantity,
            'selection':fixed.manifest['selection'],'sha256':fixed.sha256,'created_at':fixed.created_at,
            'original_blocked':s.blocked(fixed.window.release),'current_rework_id':str(latest.pk) if latest else None,
            'rework_number':latest.number if latest else 0})
    return {'items':result,'bounded_to':200}

@api()
def baseline_drawings(request,baseline_id):
    return context.data(request.user,baseline_id,request.GET.get('rework'))

@api(('GET','POST'))
def reworks(request):
    if request.method=='POST':
        data=body(request);entry=rework.submit(request.user,data['baseline_id'],data)
        return rework.data(request.user,entry)
    plan=Plan.objects.get(pk=UUID(request.GET['plan_id']));require(request.user,'view',plan.item)
    result=[]
    candidates=ReworkRequest.objects.filter(baseline__plan=plan).order_by('-created_at')
    if 'id' in request.GET:candidates=candidates.filter(pk=UUID(request.GET['id']))
    if role(request.user)=='production':candidates=candidates.filter(release__isnull=False)
    for entry in candidates[:200]:
        if role(request.user)=='production' and entry.baseline.rework_releases.order_by('-number').first().request_id!=entry.pk:continue
        try:result.append(rework.data(request.user,entry))
        except (Forbidden,Conflict):continue
    return {'items':result,'bounded_to':200}


@api(('GET','POST'))
def handovers(request):
    if request.method=='GET':return handover.detail(request.user,request.GET.get('kind'),request.GET.get('id'))
    row=handover.transfer(request.user,body(request));return {'id':row.pk,'sequence':row.sequence}

@api(('POST',))
def rework_command(request,request_id,action):
    data=body(request)
    if action=='decide':entry=rework.decide(request.user,request_id,data)
    elif action=='cancel':entry=rework.cancel(request.user,request_id,data)
    elif action=='publish':entry=rework.publish(request.user,request_id)
    else:raise ValueError('返工操作无效')
    return rework.data(request.user,entry)
