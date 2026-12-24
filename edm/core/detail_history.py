"""Load the selected iteration or a bounded history page, with the same visibility rules as files."""
from uuid import UUID
from django.db.models import Prefetch, Q
from .models import Iteration, Attachment, Approval
from .services import Forbidden


def visible(doc, actions, production, active):
    qs=Iteration.objects.filter(revision__document=doc).order_by('-revision__number','-number')
    formal=doc.current_release.snapshot.iteration_id if doc.current_release_id and doc.current_release.revision.status=='RELEASED' else None
    if production or 'history' not in actions:
        allowed=Q(pk=formal)
        if not production and active.status!='VOID':allowed |= Q(pk=active.head_id)
        qs=qs.filter(allowed)
    return qs,formal


def serialize(doc, actions, production, params, attachment_data):
    mode=params.get('window','all')
    if mode not in ('all','focus','history','approval'): raise ValueError('版本窗口无效')
    page=int(params.get('history_page','1'))
    if not 1<=page<=100000: raise ValueError('历史页码无效')
    revisions=doc.revisions.order_by('-number')
    active=revisions.first()
    if not active:raise ValueError('缺少活动修订')
    qs,formal=visible(doc,actions,production,active)
    total=qs.count() if mode in ('history','focus','approval') else None
    if mode=='history':
        page_ids=list(qs.values_list('pk',flat=True)[(page-1)*10:page*10])
        selected=set(page_ids)
    elif mode in ('focus','approval'):
        initial=qs.values_list('pk',flat=True).first()
        selected={initial,active.head_id,formal}
        if params.get('iteration'):
            pinned=UUID(str(params['iteration']))
            if not qs.filter(pk=pinned).exists():raise Forbidden()
            selected.add(pinned)
    if mode!='all':
        qs=qs.filter(pk__in=selected)
    rows=list(qs.select_related('author','revision').prefetch_related(
        Prefetch('attachments',queryset=Attachment.objects.select_related('blob','preview').order_by('path','pk'),to_attr='file_rows')))
    reviewing=[it.pk for it in rows if it.revision.status=='REVIEW' and it.pk==it.revision.head_id]
    stages=dict(Approval.objects.filter(snapshot__iteration_id__in=reviewing,status__in=['REVIEW','APPROVAL'])
        .values_list('snapshot__iteration_id','status'))
    by_revision={}
    for it in rows:
        rev=it.revision
        by_revision.setdefault(rev.pk,{'id':rev.pk,'label':rev.label,'status':rev.status,'iterations':[]})['iterations'].append({
            'is_revision_head':it.pk==rev.head_id,'is_current_release':it.pk==formal,
            'is_work_head':not production and it.pk==active.head_id,
            'approval_stage':stages.get(it.pk),
            'id':str(it.pk),'number':it.number,'reason':it.reason,'author':it.author.first_name or it.author.username,
            'created_at':it.created_at.isoformat(),'metadata':it.metadata,'files':[attachment_data(a) for a in it.file_rows]})
    result=list(by_revision.values())
    if not production and active.pk not in by_revision:
        result.insert(0,{'id':active.pk,'label':active.label,'status':active.status,'iterations':[]})
    return result,{'mode':mode,'page':page,'page_size':10,'total':total}
