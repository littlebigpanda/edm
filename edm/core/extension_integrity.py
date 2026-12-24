"""Offline consistency checks; former users need not retain their permissions."""
import hashlib
from django.db import connection
from .models import Configuration,ConfigurationRevision,NumberAllocation,MigrationJob,UploadSession
from .services import canonical

def inspect_extensions():
    result={'configurations':0,'allocations':0,'migrations':0,'uploads':0,'errors':[]}
    if Configuration._meta.db_table not in connection.introspection.table_names():return result
    def demand(condition,message):
        if not condition:raise ValueError(message)
    def record(kind,identity,fn):
        try:fn()
        except Exception as error:result['errors'].append({kind:str(identity),'error':str(error)})
    for revision in ConfigurationRevision.objects.all():
        record('configuration_revision',revision.pk,lambda:demand(hashlib.sha256(canonical(revision.content)).hexdigest()==revision.sha256,'configuration hash mismatch'))
        if revision.kind=='issue_template':
            from .issue_templates import validate
            from .models import Scope
            def check_template():
                demand(validate(revision.content)==revision.content,'issue template fields mismatch')
                demand(Scope.objects.filter(pk=revision.content['scope_id']).exists(),'issue template scope missing')
            record('issue_template',revision.pk,check_template)
    for entry in Configuration.objects.select_related('head'):
        result['configurations']+=1
        record('configuration',entry.pk,lambda:demand(entry.head is not None and (entry.kind,entry.key,entry.version)==(entry.head.kind,entry.head.key,entry.head.number),'configuration head mismatch'))
    for number in NumberAllocation.objects.select_related('rule'):
        result['allocations']+=1
        record('allocation',number.pk,lambda:demand(number.rule is None or (number.rule.kind=='number' and number.rule.key==number.kind+':'+number.namespace),'number rule mismatch'))
    for job in MigrationJob.objects.all():
        result['migrations']+=1
        def check_job():
            demand(hashlib.sha256(canonical(job.manifest)).hexdigest()==job.sha256,'migration manifest hash mismatch')
            demand(job.rows.count()==len(job.manifest),'migration row collection incomplete')
            for row in job.rows.all():
                source=job.manifest[row.position-1]
                demand(str(row.source['scope_id'])==str(source['scope_id']) and all(row.source[key]==str(source.get(key,default)).strip() for key,default in [('title',''),('namespace','LEGACY'),('source_path','')]),'migration source identity mismatch')
                if row.document_id:
                    demand(row.document.origin.get('migration_job_id')==str(job.pk),'migration document origin mismatch')
                    demand(row.document.origin.get('migration_row')==row.position,'migration document row mismatch')
                if row.iteration_id:demand(row.iteration.revision.document_id==row.document_id,'migration iteration mismatch')
        record('migration',job.pk,check_job)
    for upload in UploadSession.objects.select_related('receipt__revision'):
        result['uploads']+=1
        def check_upload():
            demand((upload.status=='COMMITTED')==bool(upload.receipt_id),'upload receipt/status mismatch')
            if upload.receipt_id:
                demand(upload.receipt.revision.document_id==upload.document_id and upload.receipt.author_id==upload.actor_id,'upload receipt identity mismatch')
                attachments={row.path:row for row in upload.receipt.attachments.select_related('blob')}
                demand(len(attachments)==len(upload.manifest),'upload receipt file collection mismatch')
                for file in upload.manifest:
                    received=attachments[file['path']]
                    demand(received.blob.size==file['size'] and (not file['sha256'] or received.blob.sha256==file['sha256']),'upload receipt bytes mismatch')
                    if file.get('chunk_sha256'):
                        from .storage import path_for
                        with path_for(received.blob).open('rb') as source:
                            hashes=[hashlib.sha256(block).hexdigest() for block in iter(lambda:source.read(8388608),b'')]
                        demand(hashes==file['chunk_sha256'],'upload source fingerprint mismatch')
            for chunk in upload.chunks.all():
                demand(0<=chunk.file_index<len(upload.manifest) and chunk.offset%8388608==0 and chunk.size==min(8388608,upload.manifest[chunk.file_index]['size']-chunk.offset),'upload chunk metadata mismatch')
                hashes=upload.manifest[chunk.file_index].get('chunk_sha256')
                if hashes:demand(hashes[chunk.offset//8388608]==chunk.sha256,'upload chunk source fingerprint mismatch')
            # Staging bytes may expire or be absent after a restore. Formal receipt bytes are vault blobs.
        record('upload',upload.pk,check_upload)
    from .models import DrawingComment,DrawingCommentEvent
    result['drawing_comments']=DrawingComment.objects.count()
    result['drawing_comment_events']=DrawingCommentEvent.objects.count()
    for comment in DrawingComment.objects.select_related('attachment__blob'):
        record('drawing_comment',comment.pk,lambda:demand(comment.source_hash==comment.attachment.blob.sha256 and 1<=comment.page<=2000 and 0<=comment.x<=1 and 0<=comment.y<=1,'drawing comment source/position mismatch'))
    from .models import FlowReminder
    if FlowReminder._meta.db_table in connection.introspection.table_names():
        result['flow_reminders']=FlowReminder.objects.count()
        from .reminder_targets import inspect
        for reminder in FlowReminder.objects.all():
            record('flow_reminder',reminder.pk,lambda:inspect(reminder))
    from .models import FlowHandover
    if FlowHandover._meta.db_table in connection.introspection.table_names():
        result['flow_handovers']=FlowHandover.objects.count()
        chains={}
        for handover in FlowHandover.objects.select_related('approval__snapshot','change__snapshot').order_by('sequence'):
            def check_handover():
                obj=handover.approval if handover.approval_id else handover.change
                key=('document' if handover.approval_id else 'change',obj.pk)
                chain=chains.setdefault(key,{'sequence':0,'REVIEW':obj.reviewer_id,'APPROVAL':obj.approver_id})
                demand(handover.source_hash==obj.snapshot.sha256,'handover source mismatch')
                demand(handover.sequence==chain['sequence']+1 and handover.from_user_id==chain[handover.stage],'handover chain mismatch')
                demand(handover.from_user_id!=handover.to_user_id and bool(handover.reason.strip()),'handover target/reason mismatch')
                creator=obj.snapshot.manifest['workflow']['submitted_by'] if handover.approval_id else obj.created_by_id
                demand(handover.actor_id in {creator,handover.from_user_id},'handover initiator mismatch')
                chain['sequence']=handover.sequence;chain[handover.stage]=handover.to_user_id
            record('flow_handover',handover.pk,check_handover)
    from .models import VoidHandover,DocumentVoidDecision,VoidRequest
    if VoidHandover._meta.db_table in connection.introspection.table_names():
        from .void_flows import source,initiator
        result['void_handovers']=VoidHandover.objects.count();result['document_void_decisions']=DocumentVoidDecision.objects.count()
        result['legacy_document_void_decisions']=VoidRequest.objects.exclude(status='PENDING').filter(decision__isnull=True).count()
        chains={}
        for row in VoidHandover.objects.select_related('document_request__release__snapshot','engineering_request').order_by('sequence'):
            def check_void_handover():
                kind='document_void' if row.document_request_id else 'engineering_void';obj=row.document_request if row.document_request_id else row.engineering_request
                chain=chains.setdefault((kind,obj.pk),{'sequence':0,'actor':obj.approver_id})
                demand(row.source_hash==source(kind,obj),'void handover source mismatch')
                demand(row.sequence==chain['sequence']+1 and row.from_user_id==chain['actor'],'void handover chain mismatch')
                demand(row.actor_id in {initiator(kind,obj),row.from_user_id} and row.to_user_id not in {initiator(kind,obj),row.from_user_id},'void handover participants mismatch')
                demand(bool(row.reason.strip()),'void handover missing reason');chain.update(sequence=row.sequence,actor=row.to_user_id)
            record('void_handover',row.pk,check_void_handover)
        from edm.engineering.models import VoidDecision
        for kind,rows in [('document_void',DocumentVoidDecision.objects.select_related('request__release__snapshot')),('engineering_void',VoidDecision.objects.select_related('request'))]:
            for row in rows:
                def check_void_decision():
                    obj=row.request;chain=chains.get((kind,obj.pk),{'actor':obj.approver_id})
                    demand(row.actor_id==chain['actor'] and row.actor_id!=initiator(kind,obj),'void decision actor mismatch')
                    demand(obj.status==('APPROVED' if kind=='document_void' else 'VOID') if row.approve else obj.status=='REJECTED','void decision status mismatch')
                    demand(bool(row.comment.strip()),'void decision missing comment')
                    if kind=='document_void':demand(row.source_hash==source(kind,obj),'void decision source mismatch')
                record(kind+'_decision',row.pk,check_void_decision)
    from .document_copy import inspect_copies
    copies=inspect_copies();result['document_copies']=copies['copies'];result['errors'].extend(copies['errors'])
    from .approval_deadlines import inspect
    approval_due = inspect()
    result.update(approval_deadlines=approval_due['deadlines'], approval_due_notices=approval_due['notices'])
    result['errors'].extend(approval_due['errors'])
    return result
