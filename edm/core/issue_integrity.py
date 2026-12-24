"""Check frozen issue references and append-only state chains independently of live roles."""
from .models import DrawingIssue,DrawingIssueEvidence,DrawingIssueEvidenceWithdrawal
from .drawing_issues import digest

def inspect_issues():
    def demand(condition,message):
        if not condition:raise ValueError(message)
    result={'drawing_issues':0,'drawing_issue_events':0,'issue_resolutions':0,'issue_placements':0,'issue_evidence':0,'issue_evidence_withdrawals':0,'issue_change_links':0,'issue_change_withdrawals':0,'issue_change_drafts':0,'errors':[]}
    for issue in DrawingIssue.objects.select_related('release__snapshot__iteration__revision'):
        result['drawing_issues']+=1
        try:
            demand(issue.release.revision_id==issue.release.snapshot.iteration.revision_id,'release snapshot mismatch')
            demand(issue.title.strip() and issue.description.strip() and issue.priority in {'NORMAL','HIGH'},'invalid original content')
            original={'release_id':str(issue.release_id),'title':issue.title,'description':issue.description,'priority':issue.priority,
                      'assignee_id':issue.assignee_id,'due_date':issue.due_date.isoformat() if issue.due_date else None}
            if issue.placement:
                from .issue_placement import payload as placement_payload,validate
                demand(placement_payload(issue.placement)==issue.placement,'invalid placement payload')
                validate(issue.release,issue.placement)
                original['placement']=issue.placement;result['issue_placements']+=1
            demand(digest(original)==issue.request_hash,'issue original content hash mismatch')
            state='OPEN';sequence=0;assignee=issue.assignee_id;due=issue.due_date
            for event in issue.events.order_by('sequence'):
                result['drawing_issue_events']+=1
                demand(event.sequence==sequence+1 and event.sequence<=200 and event.text.strip(),'invalid issue event sequence')
                demand(event.action in {'COMMENT','ASSIGN','START','RESOLVE','CLOSE','REOPEN'},'invalid event action')
                if event.action!='ASSIGN':demand((event.assignee_id,event.due_date)==(assignee,due),'unrecorded assignment change')
                if event.action in {'START','RESOLVE'}:demand(event.actor_id==assignee,'wrong resolving actor')
                valid={'START':{'OPEN'},'RESOLVE':{'OPEN','IN_PROGRESS'},'CLOSE':{'RESOLVED'},'REOPEN':{'RESOLVED','CLOSED'}}
                demand(state!='CLOSED' or event.action=='REOPEN','closed issue changed')
                if event.action in valid:demand(state in valid[event.action],'invalid state transition')
                expected={'START':'IN_PROGRESS','RESOLVE':'RESOLVED','CLOSE':'CLOSED','REOPEN':'OPEN'}.get(event.action,state)
                demand(event.state==expected,'issue event result mismatch')
                payload={'action':event.action,'sequence':event.sequence-1,'text':event.text}
                if event.action=='ASSIGN':payload.update(assignee_id=event.assignee_id,due_date=event.due_date.isoformat() if event.due_date else None)
                if event.resolution_release_id:
                    result['issue_resolutions']+=1
                    release=event.resolution_release
                    demand(event.action=='RESOLVE' and release.revision.document_id==issue.release.revision.document_id,'resolution source mismatch')
                    demand(event.resolution_sha256==release.snapshot.sha256 and release.created_at<=event.created_at,'resolution snapshot mismatch')
                    payload['resolution']={'release_id':str(release.pk),'snapshot_sha256':event.resolution_sha256}
                else:demand(not event.resolution_sha256,'orphaned resolution digest')
                from .issue_evidence import event_payload
                evidence=event_payload(event)
                if evidence:
                    demand(event.action=='COMMENT','evidence is not an appended comment')
                    payload['evidence']=evidence
                from .issue_changes import event_payload as change_payload,document_snapshots,MAX_LINKS
                change=change_payload(event)
                if change:
                    demand(event.action=='COMMENT' and not evidence,'invalid change link event')
                    payload['change']=change
                    if change['kind']=='LINK':
                        result['issue_change_links']+=1
                        link=event.change_link
                        demand(link.issue_id==issue.pk and link.snapshot_sha256==link.snapshot.sha256,'issue change source mismatch')
                        demand(link.snapshot.created_at<=event.created_at,'change association predates snapshot')
                        document_snapshots(link.snapshot,issue.release.revision.document_id)
                        demand(issue.change_links.count()<=MAX_LINKS,'too many issue change associations')
                    else:
                        result['issue_change_withdrawals']+=1
                        link=event.change_withdrawal.link
                        demand(link.issue_id==issue.pk and link.event.sequence<event.sequence,'change withdrawal source mismatch')
                if hasattr(event,'change_draft'):
                    from .issue_change_drafts import payload as draft_payload,MAX_DRAFTS
                    origin=event.change_draft;result['issue_change_drafts']+=1
                    demand(event.action=='COMMENT' and not evidence and not change and not event.resolution_release_id,'invalid change draft event')
                    demand(origin.issue_id==issue.pk and origin.iteration.revision_id==origin.revision_id,'draft iteration mismatch')
                    demand(origin.revision.document_id==issue.release.revision.document_id,'draft document mismatch')
                    demand(origin.change.created_by_id==event.actor_id and origin.change.created_at>=event.created_at,'draft creator/time mismatch')
                    demand(draft_payload(origin.payload)==origin.payload,'invalid draft creation payload')
                    demand(origin.payload['revision_id']==str(origin.revision_id) and origin.payload['iteration_id']==str(origin.iteration_id)
                        and origin.payload['document_version']==origin.document_version,'draft creation reference mismatch')
                    demand(issue.change_drafts.count()<=MAX_DRAFTS,'too many issue-origin drafts')
                    demand(origin.change.members.filter(document_revision__document_id=origin.revision.document_id).exists(),'source document removed from change')
                    payload['change_draft']=origin.payload
                demand(digest(payload)==event.request_hash,'issue event content hash mismatch')
                state=event.state;sequence=event.sequence;assignee=event.assignee_id;due=event.due_date
        except (AssertionError,ValueError) as error:result['errors'].append({'drawing_issue':str(issue.pk),'error':str(error)})
    from django.core.files import File
    from .storage import path_for
    from .issue_evidence import prepare,MAX_IMAGE_BYTES,MAX_IMAGES,MAX_TOTAL_BYTES
    totals={}
    for row in DrawingIssueEvidence.objects.select_related('blob','event'):
        result['issue_evidence']+=1
        try:
            demand(row.event.action=='COMMENT' and not hasattr(row.event,'evidence_withdrawal'),'invalid evidence event')
            demand(0<row.blob.size<=MAX_IMAGE_BYTES,'invalid evidence size')
            with path_for(row.blob).open('rb') as stream:prepared=prepare(File(stream,name=row.name))
            demand((prepared['mime'],prepared['size'],prepared['sha256'])==(row.mime,row.blob.size,row.blob.sha256),'invalid evidence image or digest')
            count,size=totals.get(row.event.issue_id,(0,0));totals[row.event.issue_id]=(count+1,size+row.blob.size)
            demand(count+1<=MAX_IMAGES and size+row.blob.size<=MAX_TOTAL_BYTES,'evidence limit exceeded')
        except (ValueError,OSError) as error:result['errors'].append({'issue_evidence':str(row.pk),'error':str(error)})
    for row in DrawingIssueEvidenceWithdrawal.objects.select_related('evidence__event','event'):
        result['issue_evidence_withdrawals']+=1
        try:
            demand(row.event.action=='COMMENT' and row.event.issue_id==row.evidence.event.issue_id and row.event.sequence>row.evidence.event.sequence,'withdrawal source mismatch')
        except ValueError as error:result['errors'].append({'issue_evidence_withdrawal':row.pk,'error':str(error)})
    from .models import DrawingIssueNotice,DrawingIssueWatch
    result['issue_watches']=0
    active_watches=set()
    for row in DrawingIssueWatch.objects.select_related('issue'):
        result['issue_watches']+=1
        try:
            source=row.issue.events.filter(created_at__lte=row.created_at).order_by('-sequence').first()
            demand(row.after_sequence==(source.sequence if source else 0),'watch boundary mismatch')
            demand(row.created_at>=row.issue.created_at,'watch predates issue')
            demand(not row.stopped_at or row.stopped_at>=row.created_at,'watch stop time mismatch')
            if not row.stopped_at:
                key=(row.issue_id,row.user_id);demand(key not in active_watches,'duplicate active watch');active_watches.add(key)
        except ValueError as error:result['errors'].append({'issue_watch':row.pk,'error':str(error)})
    result['issue_notices']=0
    for row in DrawingIssueNotice.objects.select_related('issue','event','watch'):
        result['issue_notices']+=1
        try:
            source,event=row.issue,row.event
            actor=event.actor_id if event else source.creator_id
            assigned=event.assignee_id if event else source.assignee_id
            demand(row.sequence==(event.sequence if event else 0),'notice sequence mismatch')
            demand(not event or event.issue_id==source.pk,'notice event source mismatch')
            demand(row.recipient_id!=actor,'self notice')
            if row.recipient_id in {source.creator_id,assigned}:
                demand(row.watch_id is None,'participant notice has unexpected subscription')
            else:
                watch=row.watch
                demand(watch and watch.issue_id==source.pk and watch.user_id==row.recipient_id,'notice watch mismatch')
                demand(event and event.sequence>watch.after_sequence and event.created_at>=watch.created_at,'notice predates subscription')
                demand(not watch.stopped_at or watch.stopped_at>=row.created_at,'notice after cancellation')
            demand(row.created_at>=(event.created_at if event else source.created_at),'notice predates source')
            demand(not row.read_at or row.read_at>=row.created_at,'notice read time mismatch')
        except ValueError as error:result['errors'].append({'issue_notice':row.pk,'error':str(error)})
    from .models import IssueSavedFilter
    from .issue_filters import validate
    from .issue_query_options import DEFAULTS as ORDER_DEFAULTS
    result['issue_saved_filters']=0
    active_names=set()
    for row in IssueSavedFilter.objects.all():
        result['issue_saved_filters']+=1
        try:
            # Existing preferences omit the newly optional order/deadline fields.
            demand(validate(row.parameters)=={**ORDER_DEFAULTS,**row.parameters},'noncanonical issue filter parameters')
            demand(bool(row.name.strip()) and row.name==row.name.strip() and len(row.name)<=80,'invalid issue filter name')
            demand(row.version>=1 and row.updated_at>=row.created_at,'invalid issue filter version or time')
            demand(not row.deleted_at or row.created_at<=row.deleted_at<=row.updated_at,'invalid issue filter deletion time')
            if not row.deleted_at:
                key=(row.user_id,row.name);demand(key not in active_names,'duplicate active issue filter');active_names.add(key)
        except (ValueError,TypeError) as error:result['errors'].append({'issue_filter':str(row.pk),'error':str(error)})
    from .issue_due_notice_integrity import inspect as inspect_due_notices
    due_notices = inspect_due_notices()
    result['issue_due_notices'] = due_notices['notices']
    result['errors'].extend(due_notices['errors'])
    return result
