"""Offline invariants used both by backup restore and operational verification."""
import hashlib
from edm.core.services import canonical
from .models import Item,ItemIteration,BOM,EngineeringSnapshot,DependencyManifest,BOMIteration

def inspect_engineering():
    errors=[];snapshots=0;dependencies=0;boms=0
    for snapshot in EngineeringSnapshot.objects.all():
        snapshots+=1
        if hashlib.sha256(canonical(snapshot.manifest)).hexdigest()!=snapshot.sha256:errors.append({'snapshot':str(snapshot.pk),'error':'engineering hash mismatch'})
        items={str(member.item_iteration_id) for member in snapshot.members.all() if member.item_iteration_id}
        structure={str(member.bom_iteration_id) for member in snapshot.members.all() if member.bom_iteration_id}
        if items!={entry['id'] for entry in snapshot.manifest['items']} or structure!={entry['id'] for entry in snapshot.manifest['boms']}:
            errors.append({'snapshot':str(snapshot.pk),'error':'frozen membership mismatch'})
        for entry in snapshot.manifest['items']:
            iteration=ItemIteration.objects.get(pk=entry['id'])
            if iteration.content!=entry['content'] or str(iteration.revision_id)!=entry['revision_id']:
                errors.append({'snapshot':str(snapshot.pk),'error':'fixed item content mismatch'})
            actual={(str(link.document_iteration_id),link.role,link.configuration) for link in iteration.documents.all()}
            if actual!={(link['document_iteration_id'],link['role'],link['configuration']) for link in entry['documents']}:
                errors.append({'snapshot':str(snapshot.pk),'error':'fixed item document links mismatch'})
        for entry in snapshot.manifest['boms']:
            iteration=BOMIteration.objects.get(pk=entry['id'])
            if str(iteration.parent_iteration_id)!=entry['parent_iteration_id'] or str(iteration.base_quantity)!=entry['base_quantity']:
                errors.append({'snapshot':str(snapshot.pk),'error':'fixed BOM parent/base mismatch'})
            actual=[{'position':line.position,'child_iteration_id':str(line.child_iteration_id),
                'child_bom_iteration_id':str(line.child_bom_iteration_id) if line.child_bom_iteration_id else None,
                'quantity':format(line.quantity,'f'),'unit':line.unit,'refdes':line.refdes,'notes':line.notes} for line in iteration.lines.order_by('position')]
            if actual!=entry['lines']:errors.append({'snapshot':str(snapshot.pk),'error':'fixed BOM lines mismatch'})
    for manifest in DependencyManifest.objects.all():
        dependencies+=1
        if hashlib.sha256(canonical(manifest.content)).hexdigest()!=manifest.sha256:errors.append({'dependency':str(manifest.pk),'error':'dependency hash mismatch'})
        from edm.core.models import Attachment
        for entry in manifest.content['entries']:
            if not entry.get('attachment_id'):continue
            file=Attachment.objects.get(pk=entry['attachment_id'])
            if file.blob.sha256!=entry['sha256'] or file.blob.size!=entry['size'] or str(file.iteration_id)!=entry['iteration_id']:
                errors.append({'dependency':str(manifest.pk),'error':'dependency attachment mismatch'})
    def graph(iteration,ancestors=(),depth=0,budget=None):
        if budget is None:budget=[10000]
        budget[0]-=1;item_id=iteration.revision.bom.item_id
        if depth>32 or budget[0]<0 or item_id in ancestors:raise ValueError('invalid engineering graph')
        if iteration.parent_iteration.revision.item_id!=item_id or iteration.base_quantity<=0:raise ValueError('parent/base mismatch')
        for line in iteration.lines.all():
            if line.quantity<=0 or line.unit!=line.child_iteration.revision.item.unit or line.child_iteration.revision.item_id in (*ancestors,item_id):raise ValueError('invalid fixed child')
            if line.child_bom_iteration_id:
                if line.child_bom_iteration.parent_iteration_id!=line.child_iteration_id:raise ValueError('fixed sub-BOM mismatch')
                graph(line.child_bom_iteration,(*ancestors,item_id),depth+1,budget)
            elif line.child_iteration.revision.item.kind=='assembly':raise ValueError('missing fixed sub-BOM')
    for iteration in BOMIteration.objects.all():
        boms+=1
        try:graph(iteration)
        except ValueError as error:errors.append({'bom_iteration':str(iteration.pk),'error':str(error)})
    for model in [Item,BOM]:
        for obj in model.objects.exclude(current_revision=None).select_related('current_revision'):
            revision=obj.current_revision;identity=revision.item_id if model is Item else revision.bom_id
            if identity!=obj.pk or revision.status!='RELEASED':errors.append({'object':str(obj.pk),'error':'invalid engineering baseline'})
    collaboration={}
    from django.db import connection
    if 'engineering_controlledcopy' in connection.introspection.table_names():
        from .models import ControlledCopy,DrawingJob,CADTask,ERPDelivery,EngineeringVoid,Distribution
        from .copy_verification import bound
        for copy in ControlledCopy.objects.select_related('distribution__document_release__snapshot__iteration',
                                                             'distribution__document_release__revision'):
            if copy.distribution.document_release_id and not bound(copy,copy.distribution,copy.actor_id):
                errors.append({'copy':str(copy.pk),'error':'controlled release or verification mismatch'})
            if str(copy.distribution_id)!=copy.manifest['distribution_id'] or copy.actor_id!=copy.manifest['recipient_id']:
                errors.append({'copy':str(copy.pk),'error':'controlled recipient mismatch'})
            from edm.core.models import Attachment
            for entry in copy.manifest['files']:
                file=Attachment.objects.get(pk=entry['attachment_id'])
                if file.blob.sha256!=entry['sha256'] or str(file.iteration_id)!=entry['iteration_id']:errors.append({'copy':str(copy.pk),'error':'controlled source mismatch'})
        for job in DrawingJob.objects.all():
            if job.source_hash!=job.attachment.blob.sha256 or (job.status=='SUCCESS' and not job.output_id):errors.append({'drawing':str(job.pk),'error':'drawing source/output mismatch'})
        for task in CADTask.objects.all():
            if task.source_hash!=task.attachment.blob.sha256 or (task.status=='SUCCESS' and (not task.output_id or task.result.get('source_hash')!=task.source_hash or task.result.get('configuration')!=task.configuration)):
                errors.append({'cad_task':str(task.pk),'error':'CAD source/configuration mismatch'})
        for delivery in ERPDelivery.objects.all():
            if delivery.sha256!=delivery.payload.sha256:errors.append({'erp':str(delivery.pk),'error':'ERP payload hash mismatch'})
        for request in EngineeringVoid.objects.all():
            if hashlib.sha256(canonical(request.impact)).hexdigest()!=request.sha256:errors.append({'void':str(request.pk),'error':'void snapshot mismatch'})
        collaboration={'controlled_copies':ControlledCopy.objects.count(),'distributions':Distribution.objects.count(),'drawing_jobs':DrawingJob.objects.count(),
            'cad_tasks':CADTask.objects.count(),'erp_deliveries':ERPDelivery.objects.count(),'void_requests':EngineeringVoid.objects.count()}
    from .cad_integrity import inspect_cad
    cad=inspect_cad();errors.extend(cad['errors'])
    if 'engineering_distributionexchange' in connection.introspection.table_names():
        from .distribution_exchange import inspect as inspect_exchange
        result = inspect_exchange()
        errors.extend(result['errors'])
        collaboration['distribution_exchanges'] = result['exchanges']
    if 'engineering_papercopy' in connection.introspection.table_names():
        from .paper_copies import inspect as inspect_paper
        paper=inspect_paper();errors.extend(paper['errors']);collaboration['paper_copies']=paper['copies'];collaboration['paper_events']=paper['events']
    if 'engineering_distributiondeadline' in connection.introspection.table_names():
        from .distribution_deadlines import inspect
        deadlines=inspect();errors.extend(deadlines['errors']);collaboration['deadline_events']=deadlines['events']
    if 'engineering_distributionreminder' in connection.introspection.table_names():
        from .distribution_reminders import inspect
        reminders=inspect();errors.extend(reminders['errors']);collaboration['reminder_batches']=reminders['batches'];collaboration['reminder_deliveries']=reminders['deliveries']
    if 'engineering_drawingdistributionduenotice' in connection.introspection.table_names():
        from .distribution_due_notices import inspect as inspect_drawing_due
        drawing_due = inspect_drawing_due()
        errors.extend(drawing_due['errors'])
        collaboration['drawing_distribution_due_notices'] = drawing_due['notices']
    if 'engineering_changeexecutiontask' in connection.introspection.table_names():
        from .change_execution_integrity import inspect as inspect_execution
        execution=inspect_execution();errors.extend(execution['errors']);collaboration['execution_tasks']=execution['tasks'];collaboration['execution_events']=execution['events']
    if 'engineering_executionnotice' in connection.introspection.table_names():
        from .execution_notice_integrity import inspect as inspect_notices
        notices=inspect_notices();errors.extend(notices['errors']);collaboration['execution_notices']=notices['notices']
    return {'snapshots':snapshots,'dependencies':dependencies,'bom_iterations':boms,'collaboration':collaboration,'cad':cad,'errors':errors}
