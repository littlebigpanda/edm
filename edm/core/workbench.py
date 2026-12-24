"""Permission-filtered, paginated work queues derived from authoritative business rows."""
from django.db.models import F,Q,OuterRef,Subquery,Prefetch
from django.utils import timezone
from .access import visible_documents,actions_for
from .models import (Approval,Document,PreviewJob,VoidRequest,Decision,DrawingApprovalDeadline,
                     ApprovalSignRequirement)
from .flow_assignments import annotated
from .void_flows import annotated as annotated_void
from .document_bundles import actor
from .services import Conflict
from .query_tools import text, number

KINDS = {'review':'待审核','approve':'待批准','publish':'待发布','void':'待处理作废',
         'returned':'退回待修改','checkout':'我的检出','preview_failed':'待处理转换失败','unverified':'待核验来源'}
QUEUE_ACTIONS={'review':'review','approve':'approve','publish':'publish','void':'approve',
               'returned':'edit','checkout':'edit','preview_failed':'edit','unverified':'review'}
APPROVALS={'review','approve','publish','returned'}

def queues(user):
    readable=visible_documents(user).values('pk');cache={}
    def allowed(action,preview=False):
        key=(action,preview)
        if key not in cache:
            result=visible_documents(user,action).filter(pk__in=readable)
            if preview:result=result.filter(pk__in=visible_documents(user,'preview').values('pk'))
            cache[key]=result.values('pk')
        return cache[key]
    return {
        'review':annotated(Approval.objects.all(),'document').filter(status='REVIEW',effective_reviewer_id=user.pk,
            snapshot__iteration__revision__document_id__in=allowed('review',True)),
        'approve':annotated(Approval.objects.all(),'document').filter(status='APPROVAL',effective_approver_id=user.pk,
            snapshot__iteration__revision__document_id__in=allowed('approve',True)),
        'publish':Approval.objects.filter(status='APPROVED',snapshot__iteration__revision__status='APPROVED',
            snapshot__iteration__revision__document_id__in=allowed('publish')).exclude(Q(reviewer=user)|Q(approver=user)|
                Q(handovers__to_user=user)|Q(change_binding__change__handovers__to_user=user)|
                Q(sign_requirements__signer=user)|Q(delegations__delegate=user)|
                Q(snapshot__iteration__author=user)|Q(snapshot__iteration__revision__document__created_by=user)|Q(snapshot__manifest__workflow__submitted_by=user.pk)).distinct(),
        # Only the submitter's outstanding single-document rejection. A later check-in
        # changes the head and removes the queue item without deleting any decision.
        'returned':Approval.objects.filter(status='REJECTED',change_binding__isnull=True,
            snapshot__manifest__workflow__submitted_by=user.pk,snapshot__release__isnull=True,
            snapshot__iteration__revision__head_id=F('snapshot__iteration_id'),
            snapshot__iteration__revision__status='DRAFT',snapshot__iteration__revision__document_id__in=allowed('edit',True)),
        'void':annotated_void(VoidRequest.objects.all(),'document_void').filter(status='PENDING',effective_approver_id=user.pk,
            release__revision__document_id__in=allowed('approve',True),
            release_id=F('release__revision__document__current_release_id'),release__revision__status='RELEASED'),
        'checkout':Document.objects.filter(lock_owner=user,pk__in=allowed('edit')),
        'preview_failed':PreviewJob.objects.filter(status='FAILED',attachment__iteration__revision__status='DRAFT',
            attachment__iteration_id=F('attachment__iteration__revision__head_id'),
            attachment__iteration__revision__document_id__in=allowed('edit',True)),
        'unverified':Document.objects.filter(verification='UNVERIFIED',pk__in=allowed('review')),
    }

def filtered(user,keyword):
    collections=queues(user)
    if keyword:
        for key,qs in collections.items():
            prefix=('snapshot__iteration__' if key in APPROVALS else 'release__snapshot__iteration__' if key=='void'
                    else 'attachment__iteration__' if key=='preview_failed' else '')
            doc=prefix+'revision__document__' if prefix else ''
            title=prefix+'metadata__title' if prefix else 'title'
            collections[key]=qs.filter(Q(**{doc+'code__icontains':keyword})|Q(**{doc+'legacy_code__icontains':keyword})
                                       |Q(**{title+'__icontains':keyword}))
    return collections


def return_note(approval):
    if not (approval.rejections or approval.refusals):return {}
    decision=approval.rejections[0] if approval.rejections else approval.refusals[0].vote
    return {'reason':decision.comment,'returned_at':decision.created_at,'returned_stage':getattr(decision,'stage','sign'),
            'returned_by':decision.actor.first_name or decision.actor.username}


def with_rejections(source):
    return source.prefetch_related(
        Prefetch('decisions',queryset=Decision.objects.filter(result='REJECT').select_related('actor'),to_attr='rejections'),
        Prefetch('sign_requirements',queryset=ApprovalSignRequirement.objects.filter(vote__result='REJECT')
                 .select_related('vote__actor'),to_attr='refusals'))


def current_return(user,head_id):
    if not head_id:return None
    source=Approval.objects.filter(snapshot__iteration_id=head_id,status='REJECTED',
        change_binding__isnull=True,snapshot__manifest__workflow__submitted_by=user.pk)
    approval=with_rejections(source).order_by('-pk').first()
    if approval:
        return {'id':approval.pk,'iteration_id':str(head_id),**return_note(approval)}


def _page(user,kind,page,keyword,now):
    collections=filtered(user,keyword)
    counts={key:qs.count() for key,qs in collections.items()}
    actions=actions_for(user)
    available=[key for key,action in QUEUE_ACTIONS.items() if action in actions]
    kind=kind or next((key for key,count in counts.items() if count),next(iter(available),'review'))
    limit=50;page=min(page,max(1,(counts[kind]+limit-1)//limit))
    rows=collections[kind].order_by('-pk')
    if kind in APPROVALS:
        rows=rows.select_related('snapshot__iteration__revision__document__scope')
        if kind in {'review','approve'}:
            latest=DrawingApprovalDeadline.objects.filter(approval_id=OuterRef('pk'),stage=OuterRef('status')).order_by('-pk')
            rows=rows.annotate(due=Subquery(latest.values('due_on')[:1])).order_by(F('due').asc(nulls_last=True),'pk')
        if kind=='returned':
            rows=with_rejections(rows)
    elif kind=='void':rows=rows.select_related('release__snapshot__iteration','release__revision__document__scope')
    elif kind=='preview_failed':rows=rows.select_related('attachment__iteration__revision__document__scope')
    else:
        rows=rows.select_related('scope')
        if kind=='checkout':rows=rows.order_by(F('lock_until').asc(nulls_first=True),'pk')
    items=[]
    for row in rows[(page-1)*limit:page*limit]:
        extra={}
        if kind in APPROVALS:
            iteration=row.snapshot.iteration;doc=iteration.revision.document
            extra={'approval_id':row.pk,'snapshot_id':str(row.snapshot_id),'snapshot_hash':row.snapshot.sha256,
                   'iteration_id':str(iteration.pk),'revision':iteration.revision.label,'iteration':iteration.number}
            if kind=='returned':extra.update(return_note(row))
            if kind in {'review','approve'} and row.due:
                extra.update(due_on=row.due,remaining_days=(row.due-timezone.localdate(now)).days)
        elif kind=='void':
            doc=row.release.revision.document
            extra={'void_request_id':row.pk,'snapshot_id':str(row.release.snapshot_id),
                   'snapshot_hash':row.release.snapshot.sha256,'reason':row.reason}
        elif kind=='preview_failed':
            doc=row.attachment.iteration.revision.document
            extra={'preview_job_id':row.pk,'attachment_id':str(row.attachment_id),
                   'iteration_id':str(row.attachment.iteration_id),'error':row.error}
        else:
            doc=row
            if kind=='checkout':extra={'expires':doc.lock_until,'expired':not doc.lock_until or doc.lock_until<=now}
        fixed_metadata=(row.snapshot.iteration.metadata if kind in APPROVALS else
            row.release.snapshot.iteration.metadata if kind=='void' else
            row.attachment.iteration.metadata if kind=='preview_failed' else {})
        items.append({'kind':kind,'id':str(row.pk),'document_id':str(doc.pk),'code':doc.code,'namespace':doc.namespace,
                      'title':fixed_metadata.get('title',doc.title),'scope':doc.scope.name,**extra})
    return {'kind':kind,'labels':KINDS,'counts':counts,'available':available,'items':items,
            'total':counts[kind],'page':page,'page_size':limit,'q':keyword}


def data(user,kind='',page=1,q=''):
    if kind and kind not in KINDS:raise ValueError('待办类别无效')
    page=number(page,'页码')
    keyword=text(q,'待办关键词',100)
    now=timezone.now()
    result=_page(user,kind,page,keyword,now)
    if result!=_page(actor(user),kind,page,keyword,now):
        raise Conflict('待办内容或权限发生变化，请刷新后重试')
    return result
