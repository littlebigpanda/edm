"""CAD input/verification/adoption consistency, independent of historical actors' live grants."""
from django.db import connection
from edm.core.models import Attachment,Iteration
from .models import CADTask,CADVerification,CADAdoption,CADPropertyAdoption,DependencyManifest
from .cad_packages import manifest,digest

def inspect_cad():
    result={'tasks':0,'verifications':0,'adoptions':0,'property_adoptions':0,'reference_sources':0,'errors':[]}
    if CADVerification._meta.db_table not in connection.introspection.table_names():return result
    def demand(condition,message):
        if not condition:raise ValueError(message)
    def record(kind,identity,check):
        try:check()
        except Exception as error:result['errors'].append({kind:str(identity),'error':str(error)})
    for task in CADTask.objects.select_related('attachment__blob','output','input_dependency'):
        result['tasks']+=1
        def check_task():
            value=manifest(task)
            demand(not task.input_manifest or digest(value)==task.input_sha256,'CAD input digest mismatch')
            roots=[row for row in value['entries'] if row.get('attachment_id')==str(task.attachment_id)]
            demand(len(roots)==1 and roots[0]['path']==value['root_path'] and roots[0]['sha256']==task.source_hash,'CAD package root mismatch')
            for row in value['entries']:
                if not row.get('attachment_id'):continue
                file=Attachment.objects.select_related('blob').get(pk=row['attachment_id'])
                demand(file.blob.sha256==row['sha256'] and file.blob.size==row['size'] and str(file.iteration_id)==row['iteration_id'],'CAD package fixed file mismatch')
            if task.input_dependency_id:demand(value['dependency_id']==str(task.input_dependency_id) and value['dependency_sha256']==task.input_dependency.sha256,'CAD package dependency mismatch')
            if task.status=='SUCCESS' and task.input_manifest:demand(task.result.get('input_sha256')==task.input_sha256,'CAD output input-binding mismatch')
            if task.status=='SUCCESS' and task.operation in {'EXTRACT_REFERENCES','EXTRACT_PROPERTIES'}:
                demand(task.output_id and digest(task.result)==task.output.sha256,'CAD structured result blob mismatch')
        record('cad_task',task.pk,check_task)
    for verification in CADVerification.objects.select_related('task__output'):
        result['verifications']+=1
        def check_verification():
            task=verification.task
            demand(task.status=='SUCCESS' and task.output_id and verification.output_hash==task.output.sha256 and verification.source_hash==task.source_hash and verification.configuration==task.configuration,'CAD verified content mismatch')
            demand(verification.actor_id!=task.requested_by_id and task.result.get('test_only') is False,'CAD independent real-result verification mismatch')
            demand(all(verification.checks.get(key) is True for key in ['opened_in_native_cad','configuration_checked','geometry_units_layout_checked']),'CAD verification evidence incomplete')
        record('cad_verification',verification.pk,check_verification)
    for adoption in CADAdoption.objects.select_related('task__attachment__iteration','iteration'):
        result['adoptions']+=1
        def check_adoption():
            task=adoption.task;source=task.attachment.iteration;target=adoption.iteration
            demand(target.revision_id==source.revision_id and target.number==source.number+1 and target.author_id==adoption.actor_id,'CAD adoption iteration identity mismatch')
            before={(row.path,str(row.blob_id),row.role,row.pairing_note) for row in source.attachments.all()}
            after={(row.path,str(row.blob_id),row.role,row.pairing_note) for row in target.attachments.all()}
            demand(before<after and len(after)==len(before)+1 and target.attachments.filter(path=adoption.path,blob_id=task.output_id).exists(),'CAD adoption lost/replaced an original')
            demand(any(row['task_id']==str(task.pk) and row['path']==adoption.path for row in target.metadata.get('cad_sources',[])),'CAD adoption provenance missing')
        record('cad_adoption',adoption.pk,check_adoption)
    for adoption in CADPropertyAdoption.objects.select_related('task__attachment__iteration','iteration'):
        result['property_adoptions']+=1
        def check_properties():
            task=adoption.task;source=task.attachment.iteration;target=adoption.iteration
            demand(task.operation=='EXTRACT_PROPERTIES' and target.revision_id==source.revision_id and target.number==source.number+1 and target.author_id==adoption.actor_id,'CAD property adoption identity mismatch')
            before={(row.path,str(row.blob_id),row.role,row.pairing_note) for row in source.attachments.all()}
            after={(row.path,str(row.blob_id),row.role,row.pairing_note) for row in target.attachments.all()}
            demand(before==after,'CAD property adoption changed original attachments')
            demand(all(target.metadata['attributes'].get(row['field'])==row['value'] for row in adoption.mappings),'CAD property adopted values mismatch')
            demand(all(any(origin['task_id']==str(task.pk) and origin['field']==row['field'] and origin['property_id']==row['property_id'] and origin['value']==row['value'] for origin in target.metadata.get('cad_property_sources',[])) for row in adoption.mappings),'CAD property adoption provenance missing')
        record('cad_property_adoption',adoption.pk,check_properties)
    for dependency in DependencyManifest.objects.filter(content__has_key='candidate_source'):
        from .cad_reference_drafts import check_origin
        result['reference_sources']+=1
        record('cad_reference_source',dependency.pk,lambda:check_origin(dependency))
    for iteration in Iteration.objects.filter(metadata__has_any_keys=['cad_sources','cad_property_sources']).iterator():
        def check_provenance():
            for row in iteration.metadata.get('cad_sources',[]):
                verification=CADVerification.objects.select_related('task__output').get(pk=row['verification_id'],task_id=row['task_id'])
                demand(verification.source_hash==row['source_hash'] and verification.output_hash==row['output_hash'],'CAD iteration provenance mismatch')
            for row in iteration.metadata.get('cad_property_sources',[]):
                verification=CADVerification.objects.select_related('task__output').get(pk=row['verification_id'],task_id=row['task_id'])
                demand(verification.source_hash==row['source_hash'] and verification.output_hash==row['output_hash'] and iteration.metadata['attributes'].get(row['field'])==row['value'],'CAD property iteration provenance mismatch')
        record('cad_iteration',iteration.pk,check_provenance)
    return result
