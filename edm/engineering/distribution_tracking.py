"""Permission-filtered transmittal progress; delivery is independently authorized."""
from uuid import UUID
from collections import defaultdict
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q, Window, prefetch_related_objects
from django.db.models.functions import RowNumber
from django.utils import timezone
from edm.core.models import Attachment, AuditEvent
from edm.core.services import Forbidden,Conflict
from .models import (ControlledCopy, Distribution, DistributionDeadline,
                     DistributionRecipient, DistributionReminderDelivery)
from .distribution import metadata_access,issuer,files_for,check_drawing
from .access import read_permissions
from . import distribution_state as lifecycle, distribution_tasks
from edm.core.document_bundles import actor
from edm.core.access import actions_for,visible_iteration,role

PAGE_SIZE=25


def filters(params):
    allowed={'q','relation','state','pending','due','page','task','document_id'}
    if set(params)-allowed:raise ValueError('分发筛选条件无效')
    if hasattr(params,'getlist') and any(len(params.getlist(key))!=1 for key in params):raise ValueError('分发筛选条件不能重复')
    q=str(params.get('q','')).strip()
    relation=params.get('relation','all');state=params.get('state','');pending=params.get('pending','')
    due=params.get('due','')
    document_id=str(UUID(str(params['document_id']))) if 'document_id' in params else ''
    task=params.get('task','')
    if task not in ('','stop','return','receive','paper'):raise ValueError('分发待办无效')
    if due not in {'','overdue','today','unset'} or len(q)>120 or relation not in {'all','issued','received'} or state not in {'','ACTIVE','EXPIRED','RECALLED','STOPPED'} or pending not in {'','receive','return'}:
        raise ValueError('分发筛选条件无效')
    try:page=int(params.get('page',1))
    except (TypeError,ValueError):raise ValueError('页码无效') from None
    if not 1<=page<=100000:raise ValueError('页码无效')
    return {'q':q,'relation':relation,'state':state,'pending':pending,'due':due,'page':page,**({'task':task} if task else {}),
            **({'document_id':document_id} if document_id else {})}


def drawing_description(release, *, allow_void=False):
    """Only describe a visible fixed release, never a newer iteration in its place."""
    if not release:return None
    iteration=release.snapshot.iteration
    revision=iteration.revision
    doc=revision.document
    current=(doc.current_release_id==release.pk and revision.status=='RELEASED' and
             revision.head_id==iteration.pk)
    if release.revision_id!=revision.pk or (revision.status not in {'RELEASED','SUPERSEDED'}
                                              and not (allow_void and revision.status=='VOID')):
        return None
    fixed=release.snapshot.manifest.get('document',{})
    item=next((entry for entry in release.snapshot.manifest.get('items',[])
               if entry.get('id')==str(iteration.pk)),None)
    if not item or fixed.get('id')!=str(doc.pk):return None
    return {'code':fixed.get('code',doc.code),'namespace':fixed.get('namespace',doc.namespace),
            'title':fixed.get('title') or iteration.metadata.get('title') or doc.code,
            'version':f'{revision.label}.{iteration.number}','current':current,
            'pdf_names':[f['path'] for f in item.get('files',[]) if f.get('role')=='pdf']}


def drawing_summary(user,release):
    info=drawing_description(release,allow_void=True)
    if not info:return None
    iteration=release.snapshot.iteration
    doc=iteration.revision.document
    if ((iteration.revision.status=='VOID' and not check_drawing(user,'history',doc)) or
            role(user)=='production' and not info['current'] or
            not visible_iteration(user,iteration,permission_check=check_drawing) or
            not check_drawing(user,'preview',doc) or
            not (check_drawing(user,'download_pdf',doc) or check_drawing(user,'download',doc))):
        return None
    return info


def drawing_terms(drawing):
    if not drawing:return ''
    return ' '.join([drawing['namespace'],drawing['code'],drawing['title'],drawing['version'],
                     *drawing['pdf_names']])


def progress(user,value,now):
    recipients=list(value.recipients.all());receipts=list(value.receipts.all())
    is_recipient=any(row.user_id==user.pk for row in recipients)
    is_issuer=False
    try:issuer(user,value);is_issuer=True
    except Forbidden:pass
    if not is_recipient and not is_issuer:raise Forbidden()
    metadata_access(user,value)
    basis=lifecycle.basis(value)
    state=lifecycle.state(value,now)
    visible=recipients if is_issuer else [row for row in recipients if row.user_id==user.pk]
    by_actor={(row.actor_id,row.stage):row for row in receipts}
    rows=[]
    for row in visible:
        received=by_actor.get((row.user_id,'RECEIVED'));returned=by_actor.get((row.user_id,'RETURNED'))
        rows.append({'user_id':row.user_id,'user__username':row.user.username,'active':row.user.is_active,
                     'received_at':received.created_at if received else None,'returned_at':returned.created_at if returned else None})
    own_received=(user.pk,'RECEIVED') in by_actor;own_returned=(user.pk,'RETURNED') in by_actor
    from .distribution_deadlines import current
    version,deadlines=current(value.deadline_events.all());today=timezone.localdate(now)
    stage='RETURNED' if state=='RECALLED' else 'RECEIVED'
    due_on=deadlines[stage];pending_count=sum(not (row['returned_at'] if stage=='RETURNED' else row['received_at']) for row in rows) if state in {'ACTIVE','RECALLED'} else 0
    due_state=('unset' if due_on is None else 'overdue' if due_on<today else 'today' if due_on==today else 'upcoming') if pending_count else ''
    # Linked records refer to the same document. An excluded recipient must not
    # learn the replacement ID, and neither side transfers any access rights.
    outgoing=getattr(value,'exchange',None)
    incoming=getattr(value,'incoming_exchange',None)
    next_id=outgoing.replacement_id if outgoing else None
    if next_id and not is_issuer:
        included=getattr(value,'replacement_member',None)
        if included is None:included=outgoing.replacement.recipients.filter(user=user).exists()
        if not included:next_id=None
    return {'drawing':drawing_summary(user,value.document_release) if value.document_release_id else None,
            'replaces_id':str(incoming.source_id) if incoming else None,
            'replacement_id':str(next_id) if next_id else None,
            'can_exchange':bool(is_issuer and value.document_release_id and state in ('STOPPED','EXPIRED')),
            'basis_status':basis,'basis_label':lifecycle.BASIS_LABELS[basis],
            'id':str(value.pk),'title':value.title,'reason':value.reason,'status':value.status,'effective_status':state,
            'deadline_version':version,'receive_due_on':deadlines['RECEIVED'],'return_due_on':deadlines['RETURNED'],
            'due_state':due_state,'current_due_on':due_on,'deadline_stage':stage,'can_set_deadline':is_issuer and bool(pending_count),
            'created_at':value.created_at,'expires':value.expires,'created_by':value.created_by_id,'sender':value.created_by.username,
            'issuer':is_issuer,'recipient':is_recipient,'recipients':rows if is_issuer else [],
            'progress_scope':'all_recipients' if is_issuer else 'self',
            'recipient_count':len(rows),'received_count':sum(bool(row['received_at']) for row in rows),
            'returned_count':sum(bool(row['returned_at']) for row in rows),
            'pending_receive':sum(not row['received_at'] for row in rows) if state=='ACTIVE' else 0,
            'pending_return':sum(not row['returned_at'] for row in rows) if state=='RECALLED' else 0,
            'own_received':own_received,'own_returned':own_returned,
            'document_release_id':str(value.document_release_id) if value.document_release_id else None,
            'engineering_release_id':str(value.engineering_release_id) if value.engineering_release_id else None,
            'receipts':[{'stage':row.stage,'actor__username':row.actor.username,'comment':row.comment,'created_at':row.created_at}
                        for row in receipts if is_issuer or row.actor_id==user.pk]}


def selected(user,query,now,*,limit=None):
    """Shared filtering and ordering for pages and complete register exports."""
    rows=[];counts={'total':0,'ACTIVE':0,'EXPIRED':0,'RECALLED':0,'STOPPED':0,'pending_receive':0,'pending_return':0,'overdue':0,'today':0,'unset':0}
    distributions=Distribution.objects.all()
    if 'publish' not in actions_for(user) or query['relation']=='received':
        distributions=distributions.filter(recipients__user_id=user.pk)
    if query['relation']=='issued':distributions=distributions.filter(created_by_id=user.pk)
    if query.get('document_id'):
        distributions=distributions.filter(document_release__revision__document_id=query['document_id'])
    if query.get('task'):
        targets=distribution_tasks.allowed(user).filter(distribution_tasks.predicates(now)[query['task']])
        distributions=distributions.filter(pk__in=targets.values('pk'))
    replacement=DistributionRecipient.objects.filter(distribution_id=OuterRef('exchange__replacement_id'),user_id=user.pk)
    values=lifecycle.annotated(distributions).annotate(replacement_member=Exists(replacement)).select_related(
            'created_by','incoming_exchange','exchange','document_release__revision__document__scope',
            'document_release__snapshot__iteration__revision__document__current_release__snapshot',
            'document_release__snapshot__iteration__revision__document__scope',
            'engineering_release__snapshot__change').prefetch_related('recipients__user','receipts__actor',
                Prefetch('deadline_events',queryset=DistributionDeadline.objects.select_related('actor').order_by('-number'))
            ).order_by('-created_at','-pk')
    with read_permissions():
        for value in values:
            try:row=progress(user,value,now)
            except Forbidden:continue
            if query['q'].casefold() not in (row['title']+' '+row['reason']+' '+row['sender']+' '+row['id']+' '+drawing_terms(row['drawing'])).casefold():continue
            counts['total']+=1
            counts[row['effective_status']]+=1
            counts['pending_receive']+=bool(row['pending_receive']);counts['pending_return']+=bool(row['pending_return'])
            if row['due_state'] in counts:counts[row['due_state']]+=1
            if (not query['state'] or row['effective_status']==query['state']) and (not query['pending'] or row['pending_'+query['pending']]) and (not query.get('due') or row['due_state']==query['due']):
                rows.append((value,row))
                if limit is not None and len(rows)>limit:raise ValueError(f'一次最多导出 {limit} 份分发记录，请缩小筛选范围')
    return rows,counts


def page_rows(user, pairs):
    """Read page evidence in batches; neither a recipient nor a reminder reaches other accounts."""
    if not pairs:
        return []
    ids = [row['id'] for _, row in pairs]
    managed = [row['id'] for _, row in pairs if row['issuer']]
    copies = ControlledCopy.objects.filter(distribution_id__in=ids).filter(
        Q(distribution_id__in=managed) | Q(actor_id=user.pk))
    counts = dict(copies.values_list('distribution_id').annotate(total=Count('pk')))
    prefetch_related_objects(
        [value.document_release.snapshot.iteration for value, row in pairs
         if value.document_release_id and row['effective_status']=='ACTIVE'],
        Prefetch('attachments',queryset=Attachment.objects.filter(role='pdf').order_by('path','pk'),
                 to_attr='distribution_pdfs'))
    # Apply visibility before limiting a recipient to the last ten reminders.
    events = AuditEvent.objects.filter(object_id__in=ids, action__in=['distribution.remind','distribution.recall']).filter(
        Q(object_id__in=managed) | Q(action='distribution.recall') |
        Q(detail__recipients__contains=[user.pk])
    ).annotate(position=Window(RowNumber(),partition_by=[F('action'),F('object_id')],order_by=F('pk').desc())
    ).filter(position__lte=10).select_related('actor','distribution_reminder').prefetch_related(
        Prefetch('distribution_reminder__deliveries',
                 queryset=DistributionReminderDelivery.objects.select_related('recipient').order_by('recipient_id'),
                 to_attr='delivery_history')).order_by('-pk')
    evidence = defaultdict(list)
    for event in events:
        evidence[(event.object_id,event.action)].append(event)
    return [row_data(user,value,row,counts,evidence) for value,row in pairs]


def row_data(user,value,row,counts,evidence):
    from .distribution_reminders import read_status
    available=False
    try:files_for(user,value,verify_bytes=False);available=True
    except (Forbidden,Conflict,ValueError):pass
    reminders=evidence[(row['id'],'distribution.remind')]
    if value.document_release_id:row['copy_count']=counts.get(value.pk,0)
    recall=None
    recalls=evidence[(row['id'],'distribution.recall')]
    if value.status=='RECALLED' and recalls:
        event=recalls[0]
        shared=row['issuer'] or event.detail.get('visible_to_recipients') or getattr(value,'exchange',None)
        recall={'created_at':event.created_at,'reason':event.detail.get('reason','') if shared else '',
                'actor':event.actor.username if event.actor else ''}
    row.update(available=available,recall=recall,
        deadline_history=[{'number':entry.number,'stage':entry.stage,'due_on':entry.due_on,'reason':entry.reason,
            'actor':entry.actor.username,'created_at':entry.created_at} for entry in sorted(value.deadline_events.all(),key=lambda e:-e.number)[:20]],
        can_receive=row['recipient'] and available and not row['own_received'],
        can_return=row['recipient'] and row['effective_status']=='RECALLED' and not row['own_returned'],
        can_remind=row['issuer'] and bool(row['pending_return'] if row['effective_status']=='RECALLED' else row['pending_receive']) and row['effective_status']!='EXPIRED',
        reminders=[{'created_at':entry.created_at,'detail':{key:entry.detail.get(key,'') for key in ['stage','comment']},
                    'deliveries':read_status(entry,row['issuer'],user)}
                   for entry in reminders])
    return row


def _results(user,query,now):
    with read_permissions():
        selected_rows,counts=selected(user,query,now)
        total=len(selected_rows);pages=max(1,(total+PAGE_SIZE-1)//PAGE_SIZE);page=min(query['page'],pages)
        result=page_rows(user,selected_rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE])
    return {'items':result,'total':total,'page':page,'page_size':PAGE_SIZE,'pages':pages,'counts':counts,'filters':query,'checked_at':now}


def results(user,params):
    query=filters(params);now=timezone.now();who=actor(user)
    result=_results(who,query,now)
    final=_results(actor(who),query,timezone.now())
    if final!={**result,'checked_at':final['checked_at']}:
        raise Conflict('分发进度或图纸权限已变化，请重新查询')
    return result


def _detail(user,distribution_id):
    value=lifecycle.annotated(Distribution.objects.all()).select_related('created_by').get(pk=distribution_id)
    with read_permissions():return page_rows(user,[(value,progress(user,value,timezone.now()))])[0]


def detail(user,distribution_id):
    who=actor(user)
    result=_detail(who,distribution_id)
    if _detail(actor(who),distribution_id)!=result:
        raise Conflict('分发进度或图纸权限已变化，请重新查询')
    return result
