"""Explicitly designated, released original-file templates; adoption always makes a draft."""
from django.core import signing
from django.db import transaction
from django.db.models import OuterRef,Subquery
from edm.core import access, document_copy
from edm.core.document_bundles import actor
from edm.core.models import AuditEvent,Document,Iteration
from edm.core.services import Conflict,Forbidden,audit,require
from .catalog import text
from .design_reuse import post_context

ACTION='drawing.template.version'
SALT='edm.drawing-template.v1'


def newest(doc_id):
    return AuditEvent.objects.filter(action=ACTION,object_id=str(doc_id)).order_by('-pk').first()


def administration_state(user, iteration_id):
    user=actor(user)
    it,doc=formal(user,iteration_id,publishing=True)
    prior=newest(doc.pk)
    history=[]
    if access.can(user,'history',doc):
        history=[{'version':event.detail['version'],'active':event.detail['active'],'reason':event.detail['reason'],
                  'time':event.created_at,'actor':event.actor.username}
                 for event in AuditEvent.objects.filter(action=ACTION,object_id=str(doc.pk)).select_related('actor').order_by('-pk')[:20]]
    formal(actor(user),iteration_id,publishing=True)
    return {'version':prior.detail['version'] if prior else 0,
            'history':history if access.can(actor(user),'history',doc) else [],
            'active':bool(prior and prior.detail['active'] and prior.detail['iteration_id']==str(it.pk))}


def formal(user, iteration_id, *, publishing=False):
    it=Iteration.objects.select_related('revision__document__current_release__snapshot').get(pk=iteration_id)
    doc=it.revision.document
    if not access.visible_iteration(user,it):
        raise Forbidden()
    require(user,'publish' if publishing else 'download',doc)
    if it.revision.status!='RELEASED' or not doc.current_release_id or doc.current_release.snapshot.iteration_id!=it.pk:
        raise Conflict('模板须来自当前正式发布的固定图纸版本')
    return it,doc


@transaction.atomic
def designate(user,data):
    user=actor(user)
    doc_id=Iteration.objects.values_list('revision__document_id',flat=True).get(pk=data['iteration_id'])
    doc=Document.objects.select_for_update().get(pk=doc_id)
    it,doc=formal(user,data['iteration_id'],publishing=True)
    active=data.get('active')
    if type(active)!=bool:
        raise ValueError('请选择启用或停用模板')
    reason=text(data.get('reason',''),'登记原因',500)
    prior=newest(doc.pk)
    version=prior.detail['version'] if prior else 0
    if type(data.get('version'))!=int or data['version']!=version:
        raise Conflict('模板登记已变化，请重新核对当前版本')
    if active and (it.attachments.filter(name__iendswith='.sldasm').exists() or it.attachments.filter(name__iendswith='.zip').exists()
            or it.metadata.get('cad_sources')):
        raise ValueError('装配或已核验 CAD 来源请使用设计复用')
    from .models import DependencyManifest
    if active and DependencyManifest.objects.filter(root_attachment__iteration=it).exists():
        raise ValueError('装配资料请使用设计复用')
    if prior and prior.detail['iteration_id']==str(it.pk) and prior.detail['active']==active:
        return {'version':prior.detail['version'],'id':prior.pk}
    if not active and not prior:
        raise Conflict('该图纸尚未登记为模板')
    version+=1
    formal(actor(user),it.pk,publishing=True)
    event=audit(user,ACTION,doc.pk,iteration_id=str(it.pk),release_id=str(doc.current_release_id),
                version=version,active=active,reason=reason)
    return {'version':version,'id':event.pk}


def source(user,event_id):
    event=AuditEvent.objects.get(pk=event_id,action=ACTION)
    it,doc=formal(actor(user),event.detail['iteration_id'])
    if not event.detail['active'] or newest(doc.pk).pk!=event.pk or event.detail['release_id']!=str(doc.current_release_id):
        raise Conflict('模板版本已变化或停用，请重新选择')
    return event,it,doc


def _options(user, query):
    q=text(query,'模板检索词',100,False)
    from django.db.models import Q
    from django.db.models.functions import Cast
    from django.db.models import TextField
    latest=AuditEvent.objects.filter(action=ACTION,object_id=OuterRef('object_id')).order_by('-pk')
    docs=access.visible_documents(user,'download').filter(current_release__isnull=False)
    if q:docs=docs.filter(Q(code__icontains=q)|Q(current_release__snapshot__iteration__metadata__title__icontains=q))
    ids=docs.annotate(ident=Cast('pk',output_field=TextField())).values('ident')
    events=AuditEvent.objects.filter(action=ACTION,object_id__in=ids,pk=Subquery(latest.values('pk')[:1]),detail__active=True).order_by('-pk')
    rows=[]
    for event in events.iterator():
        try:_,it,doc=source(user,event.pk)
        except (Conflict,Forbidden):continue
        rows.append({'id':event.pk,'version':event.detail['version'],'iteration_id':str(it.pk),
                     'code':doc.code,'title':it.metadata.get('title') or doc.code,'revision':it.revision.label})
        if len(rows)>=101:break
    return {'items':rows[:100],'more':len(rows)>100}


def options(user,query):
    result=_options(actor(user),query)
    if _options(actor(user),query)!=result:raise Conflict('模板目录或权限已变化，请刷新')
    return result


def preview(user,event_id,data):
    event,it,_=source(user,event_id)
    result=document_copy.preview(user,{**data,'source_id':str(it.pk)})
    source(actor(user),event_id)
    result['token']=signing.dumps({'u':user.pk,'post':post_context(actor(user)),'event':event.pk,'t':result['token']},salt=SALT,compress=True)
    return result


@transaction.atomic
def create(user,event_id,data):
    token=data.get('token')
    if not isinstance(token,str) or len(token)>20000:raise ValueError('请先预览模板及目标')
    try:binding=signing.loads(token,salt=SALT)
    except signing.BadSignature:raise Conflict('无效的模板预览') from None
    if binding['u']!=user.pk or binding['event']!=event_id:raise Forbidden()
    if binding.get('post')!=post_context(actor(user)):raise Conflict('活动岗位或岗位配置已变化，须重新预览模板')
    _,it,doc=source(user,event_id)
    Document.objects.select_for_update().get(pk=doc.pk)
    source(actor(user),event_id)
    result=document_copy.commit(user,{'token':binding['t'],'key':data['key']})
    source(actor(user),event_id)
    if not AuditEvent.objects.filter(action='drawing.template.create',object_id=result['document_id']).exists():
        audit(actor(user),'drawing.template.create',result['document_id'],event=event_id,source_iteration=str(it.pk))
    return result
