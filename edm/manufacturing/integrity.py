"""Verify fixed manufacturing data without requiring former actors to retain access."""
import json
from decimal import Decimal, localcontext
from django.db import connection
from edm.core.storage import path_for, verify
from .models import Plan, PlanIteration, PlanReference, PlanReview, PlanRelease, Effectivity, BuildBaseline, StopRequest, StopDecision, ReworkRequest, ReworkRelease
from .services import digest, fixed_reference_ids, materialize, blocked, manifest_for

def inspect_manufacturing():
    result = {'plans': 0, 'iterations': 0, 'reviews': 0, 'releases': 0, 'windows': 0, 'baselines': 0, 'stops': 0, 'errors': []}
    if Plan._meta.db_table not in connection.introspection.table_names():
        result['schema_present'] = False
        return result
    result['schema_present'] = True
    def record(kind, identity, work):
        try:
            work()
        except Exception as error:
            result['errors'].append({kind: str(identity), 'error': str(error)})
    def demand(condition, message):
        if not condition:
            raise ValueError(message)
    for plan in Plan.objects.all():
        result['plans'] += 1
        def check_plan():
            demand(plan.sample_rules and plan.axis in {'LOT', 'SERIAL'}, 'sample policy/axis mismatch')
            demand(plan.head and plan.head.plan_id == plan.pk and plan.head.number == plan.iterations.order_by('-number').first().number, 'manufacturing head mismatch')
            if plan.latest_release_id:
                demand(plan.latest_release.review.iteration.plan_id == plan.pk, 'foreign latest release')
        record('plan', plan.pk, check_plan)
    for iteration in PlanIteration.objects.select_related('source_bom__revision__bom', 'plan'):
        result['iterations'] += 1
        def check_iteration():
            demand(digest(iteration.content) == iteration.sha256, 'manufacturing content hash mismatch')
            demand(iteration.content['sample_rules'] is True and iteration.content['source_bom_id'] == str(iteration.source_bom_id), 'manufacturing source/policy mismatch')
            demand(iteration.source_bom.revision.bom.item_id == iteration.plan.item_id, 'foreign product source')
            source_items, source_boms, candidates = fixed_reference_ids(iteration.source_bom_id, iteration.content)
            actual = list(iteration.references.values('kind', 'item_iteration_id', 'bom_iteration_id'))
            for kind, field, expected in [('SOURCE', 'item_iteration_id', source_items), ('SOURCE', 'bom_iteration_id', source_boms), ('CANDIDATE', 'item_iteration_id', candidates)]:
                demand({str(row[field]) for row in actual if row['kind'] == kind and row[field]} == {str(value) for value in expected}, 'fixed manufacturing reference mismatch')
            # Rebuild source quantities and occurrence paths independently of runtime permissions.
            rebuilt = []
            def visit(bom, amount, path, parents=()):
                identity = bom.revision.bom.item_id
                demand(identity not in parents and len(parents) <= 32 and len(rebuilt) <= 500, 'manufacturing source cycle/limit')
                for line in bom.lines.select_related('child_iteration__revision__item', 'child_bom_iteration'):
                    child = line.child_iteration
                    here = path + [line.position]
                    with localcontext() as context:
                        context.prec = 50
                        used = amount * line.quantity / bom.base_quantity
                    if line.child_bom_iteration_id:
                        visit(line.child_bom_iteration, used, here, (*parents, identity))
                    else:
                        rebuilt.append({'path': here, 'item_id': str(child.revision.item_id), 'iteration_id': str(child.pk),
                            'namespace': child.revision.item.namespace, 'code': child.revision.item.code, 'name': child.content['name'],
                            'revision': child.revision.label, 'configuration': child.revision.configuration,
                            'quantity': format(used, 'f'), 'unit': child.revision.item.unit})
            visit(iteration.source_bom, Decimal(1), [])
            rebuilt.sort(key=lambda row: json.dumps(row['path'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8'))
            demand(rebuilt == iteration.content['source_rows'], 'manufacturing EBOM occurrence/quantity mismatch')
            from edm.engineering.models import ItemIteration, EngineeringRelease
            source_release = EngineeringRelease.objects.get(pk=iteration.content['source_release_id'])
            demand(source_release.snapshot.members.filter(bom_iteration_id=iteration.source_bom_id).exists(), 'source release does not contain EBOM')
            for group in iteration.content['groups']:
                for option in group['options']:
                    for effect in option['effects']:
                        fixed = effect['item']
                        item = ItemIteration.objects.select_related('revision__item').get(pk=fixed['iteration_id'])
                        expected = {'item_id': str(item.revision.item_id), 'iteration_id': str(item.pk), 'namespace': item.revision.item.namespace,
                            'code': item.revision.item.code, 'name': item.content['name'], 'revision': item.revision.label,
                            'configuration': item.revision.configuration, 'unit': item.revision.item.unit, 'attributes': item.content.get('attributes', {})}
                        demand(fixed == expected, 'manufacturing candidate content mismatch')
            nodes={node['key']:node for node in iteration.content.get('nodes',[])}
            if nodes:
                demand(nodes['ROOT']['parent'] is None and nodes['ROOT']['quantity']=='1' and nodes['ROOT']['path']==['ROOT'] and not nodes['ROOT']['item'],'manufacturing root invalid')
                for node in nodes.values():
                    parent=nodes[node['parent']] if node['parent'] else None
                    with localcontext() as context:
                        context.prec=200
                        amount=Decimal(parent['quantity_per_product'])*Decimal(node['quantity']) if parent else Decimal(1)
                    demand(Decimal(node['quantity_per_product'])==amount and node['path']==(parent['path']+[node['key']] if parent else ['ROOT']) and len(set(node['path']))==len(node['path']),'manufacturing hierarchy quantity/path mismatch')
                    if node.get('item'):
                        item=ItemIteration.objects.select_related('revision__item').get(pk=node['item']['iteration_id'])
                        fixed={'item_id':str(item.revision.item_id),'iteration_id':str(item.pk),'namespace':item.revision.item.namespace,'code':item.revision.item.code,
                            'name':item.content['name'],'revision':item.revision.label,'configuration':item.revision.configuration,'unit':item.revision.item.unit,'attributes':item.content.get('attributes',{})}
                        demand(node['item']==fixed,'manufacturing fixed WIP item mismatch')
                demand(all(operation['node'] in nodes for operation in iteration.content['operations']),'manufacturing operation node mismatch')
        record('iteration', iteration.pk, check_iteration)
    for review in PlanReview.objects.select_related('iteration'):
        result['reviews'] += 1
        def check_review():
            demand(digest(review.manifest) == review.sha256 and review.manifest['content'] == review.iteration.content and review.manifest['iteration_sha256'] == review.iteration.sha256, 'manufacturing review mismatch')
            demand(review.manifest['reviewer_id'] == review.reviewer_id and review.manifest['approver_id'] == review.approver_id, 'manufacturing actors mismatch')
            for decision in review.decisions.all():
                from .handover import actor_ids
                demand(decision.actor_id == actor_ids(review)[0 if decision.stage=='review' else 1], 'decision actor mismatch')
        record('review', review.pk, check_review)
    for release in PlanRelease.objects.select_related('review__iteration'):
        result['releases'] += 1
        def check_release():
            demand(release.review.status == 'RELEASED' and release.review.decisions.filter(approve=True).count() == 2, 'manufacturing release approval mismatch')
            from .handover import independent
            demand(independent(release.actor,'manufacturing',release.review),'manufacturing publisher participated in approval')
            verify(release.manifest_blob)
            demand(json.loads(path_for(release.manifest_blob).read_bytes()) == {'review_id': str(release.review_id), 'sha256': release.review.sha256, 'manifest': release.review.manifest}, 'manufacturing release blob mismatch')
            demand(release.windows.count() == len(release.review.iteration.content['windows']), 'manufacturing published window collection incomplete')
        record('release', release.pk, check_release)
    active = {}
    for window in Effectivity.objects.select_related('release__review__iteration'):
        result['windows'] += 1
        def check_window():
            expected = window.release.review.iteration.content['windows'][window.position]
            demand(window.release.review.iteration.plan_id == window.plan_id and expected == {'selection': window.selection,
                'configuration_key': window.configuration_key, 'first': window.first, 'last': window.last}, 'manufacturing window mismatch')
            demand(digest(window.selection) == window.configuration_key and 1 <= window.first <= window.last <= 999999999999, 'manufacturing range/key invalid')
            if not blocked(window.release):
                key = (window.plan_id, window.configuration_key)
                for first, last in active.setdefault(key, []):
                    demand(window.first > last or window.last < first, 'active manufacturing window overlap')
                active[key].append((window.first, window.last))
        record('window', window.pk, check_window)
    for baseline in BuildBaseline.objects.select_related('window__release__review__iteration', 'plan__item'):
        result['baselines'] += 1
        def check_baseline():
            content = baseline.window.release.review.iteration.content
            fixed = baseline.manifest
            demand(digest(fixed) == baseline.sha256, 'manufacturing baseline hash mismatch')
            demand(fixed['plan_id'] == str(baseline.plan_id) and baseline.window.plan_id == baseline.plan_id
                and fixed['release_id'] == str(baseline.window.release_id) and fixed['window_id'] == baseline.window_id
                and fixed['unit_number'] == baseline.unit_number and fixed['quantity'] == baseline.quantity
                and fixed['axis'] == baseline.plan.axis and fixed['sample_rules'] is True, 'manufacturing baseline identity mismatch')
            demand(baseline.window.first <= baseline.unit_number <= baseline.window.last and (baseline.plan.axis == 'LOT' or baseline.quantity == 1), 'baseline outside frozen range')
            demand(fixed['selection'] == baseline.window.selection and fixed['configuration_key'] == baseline.configuration_key == digest(fixed['selection']), 'baseline configuration mismatch')
            demand(fixed['review_sha256'] == baseline.window.release.review.sha256 and fixed['source_bom_id'] == content['source_bom_id']
                and fixed['source_release_id'] == content['source_release_id'], 'baseline source mismatch')
            demand(fixed['materials'] == materialize(content, fixed['selection'], baseline.quantity) and fixed['operations'] == content['operations'], 'baseline manufacturing rows mismatch')
        record('baseline', baseline.pk, check_baseline)
    for request in StopRequest.objects.select_related('release__review'):
        result['stops'] += 1
        record('stop', request.pk, lambda: demand(digest(request.manifest) == request.sha256 and request.manifest == {
            'release_id': str(request.release_id), 'review_sha256': request.release.review.sha256,
            'reason': request.reason, 'approver_id': request.approver_id}, 'manufacturing stop snapshot mismatch'))
        if hasattr(request, 'decision'):
            from .handover import actor_ids
            record('stop', request.pk, lambda: demand(request.decision.actor_id == actor_ids(request)[1], 'manufacturing stop decision actor mismatch'))
    result['reworks']=0;result['rework_releases']=0
    if ReworkRequest._meta.db_table not in connection.introspection.table_names():return result
    for request in ReworkRequest.objects.select_related('baseline','target__release__review__iteration','previous__request'):
        result['reworks']+=1
        def check_rework():
            fixed=request.baseline;manifest=request.manifest
            demand(digest(manifest)==request.sha256 and manifest['baseline_sha256']==fixed.sha256 and manifest['baseline_id']==str(fixed.pk),'rework snapshot/baseline mismatch')
            demand(request.target.plan_id==fixed.plan_id and manifest['target']==manifest_for(request.target,manifest['target']['selection'],fixed.unit_number,fixed.quantity),'rework target mismatch')
            demand(manifest['previous_release_id']==(str(request.previous_id) if request.previous_id else None) and manifest['previous_sha256']==(request.previous.request.sha256 if request.previous_id else None),'rework previous snapshot mismatch')
            demand(len({request.actor_id,request.reviewer_id,request.approver_id})==3 and manifest['submitted_by']==request.actor_id and manifest['reviewer_id']==request.reviewer_id and manifest['approver_id']==request.approver_id and manifest['reason']==request.reason,'rework actor/reason mismatch')
            if request.previous_id:demand(request.previous.baseline_id==request.baseline_id,'rework previous belongs to another baseline')
            from edm.core.models import Attachment
            for file in manifest['drawings']:
                a=Attachment.objects.select_related('blob','iteration__revision__document').get(pk=file['id'])
                demand(file['iteration_id']==str(a.iteration_id) and file['document_id']==str(a.iteration.revision.document_id) and file['sha256']==a.blob.sha256 and file['size']==a.blob.size and file['path']==a.path,'rework fixed drawing mismatch')
            decisions={row.stage:row for row in request.decisions.all()}
            for stage,decision in decisions.items():
                from .handover import actor_ids
                demand(stage in {'review','approve'} and decision.actor_id==actor_ids(request)[0 if stage=='review' else 1],'rework decision actor mismatch')
            if 'approve' in decisions:demand('review' in decisions and decisions['review'].approve,'rework approval without positive review')
            if hasattr(request,'cancellation'):demand(request.cancellation.actor_id==request.actor_id and not hasattr(request,'release'),'rework cancellation invalid')
        record('rework',request.pk,check_rework)
    for release in ReworkRelease.objects.select_related('request__previous'):
        result['rework_releases']+=1
        def check_rework_release():
            request=release.request
            from .handover import independent
            demand(independent(release.actor,'rework',request),'rework publisher participated in approval')
            demand(request.baseline_id==release.baseline_id and release.number==(request.previous.number+1 if request.previous_id else 1),'rework release chain mismatch')
            demand(request.decisions.filter(approve=True).count()==2 and not hasattr(request,'cancellation') and release.actor_id not in {request.actor_id,request.reviewer_id,request.approver_id},'rework release approval mismatch')
            verify(release.manifest_blob)
            demand(json.loads(path_for(release.manifest_blob).read_bytes())=={'request_id':str(request.pk),'sha256':request.sha256,'manifest':request.manifest},'rework release blob mismatch')
        record('rework_release',release.pk,check_rework_release)
    from .models import WorkflowHandover
    if WorkflowHandover._meta.db_table in connection.introspection.table_names():
        result['handovers']=WorkflowHandover.objects.count();chains={}
        for row in WorkflowHandover.objects.select_related('review','rework','stop').order_by('sequence'):
            def check_handover():
                obj=row.review if row.review_id else row.rework if row.rework_id else row.stop
                kind='manufacturing' if row.review_id else 'rework' if row.rework_id else 'manufacturing_stop'
                from .handover import initiator
                chain=chains.setdefault((kind,obj.pk),{'sequence':0,'REVIEW':getattr(obj,'reviewer_id',None),'APPROVAL':obj.approver_id})
                demand(row.source_hash==obj.sha256 and row.sequence==chain['sequence']+1 and row.from_user_id==chain[row.stage],'manufacturing handover source/chain mismatch')
                demand(row.actor_id in {initiator(kind,obj),row.from_user_id} and row.from_user_id!=row.to_user_id and bool(row.reason.strip()),'manufacturing handover participants/reason mismatch')
                chain['sequence']=row.sequence;chain[row.stage]=row.to_user_id
            record('handover',row.pk,check_handover)
    return result
