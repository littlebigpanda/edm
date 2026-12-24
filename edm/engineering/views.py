import csv,io,json,tempfile,zipfile
from urllib.parse import quote
from django.db import transaction
from django.db.models import Q,OuterRef,Subquery
from django.http import FileResponse,HttpResponse
from edm.core.views import api,body
from edm.core.access import actions_for,ROLES,role,can as doc_can,visible_iteration as doc_visible
from edm.core.services import audit,Forbidden,Conflict,canonical
from edm.core.models import Attachment,Iteration as DocumentIteration
from edm.core.storage import verify,path_for
from .models import *
from .access import visible,require,visible_iteration,can
from .catalog import create_item,save_item,new_item_revision,UNITS,KINDS
from .bom import create_bom,save_bom,new_bom_revision,walk,summary,flatten
from .workflow import (create_change,edit_change,submit_change,decide_change,withdraw_change,publish_change,permitted,read_snapshot)
from .dependencies import create_manifest,record_validation,check_manifest,attachment_for
from .exchange import read_table,import_bom,export_rows,csv_bytes


def page(request,qs,serialize):
    number=max(1,min(int(request.GET.get('page','1')),100000));total=qs.count()
    return {'items':[serialize(obj) for obj in qs[(number-1)*50:number*50]],'total':total,'page':number,'page_size':50}

def revision_data(user,revision):
    result={'id':str(revision.pk),'label':revision.label,'status':revision.status,'head_id':str(revision.head_id) if revision.head_id else None,'iterations':[]}
    for iteration in revision.iterations.order_by('-number'):
        if not visible_iteration(user,iteration):continue
        entry={'id':str(iteration.pk),'number':iteration.number,'reason':iteration.reason,'author':iteration.author.username,'created_at':iteration.created_at}
        if isinstance(iteration,ItemIteration):
            entry['content']=iteration.content;entry['documents']=[]
            for link in iteration.documents.select_related('document_iteration__revision__document'):
                if doc_visible(user,link.document_iteration):entry['documents'].append({'iteration_id':str(link.document_iteration_id),'role':link.role,
                    'configuration':link.configuration,'code':link.document_iteration.revision.document.code})
            entry['dependency']=None
            if hasattr(iteration,'dependency'):
                try:entry['dependency']=dependency_data(user,iteration.dependency)
                except Forbidden:entry['dependency']={'restricted':True}
        else:entry.update(parent_iteration_id=str(iteration.parent_iteration_id),base_quantity=str(iteration.base_quantity))
        result['iterations'].append(entry)
    return result

def item_data(user,item,detail=False):
    revision=item.current_revision if role(user)=='production' else item.revisions.order_by('-number').first()
    result={'id':str(item.pk),'namespace':item.namespace,'code':item.code,'legacy_code':item.legacy_code,'unit':item.unit,'kind':item.kind,
        'owner':item.owner.name,'scope':item.scope.name,'scope_id':item.scope_id,'version':item.version,'current_revision':item.current_revision.label if item.current_revision_id else None,
        'revision':revision.label if revision else None,'revision_id':str(revision.pk) if revision else None,'status':revision.status if revision else None,
        'head_id':str(revision.head_id) if revision and revision.head_id else None,'name':revision.head.content['name'] if revision and revision.head_id else '',
        'actions':[action for action in actions_for(user) if can(user,action,item)]}
    if detail:result['revisions']=[revision_data(user,rev) for rev in item.revisions.order_by('-number') if any(visible_iteration(user,it) for it in rev.iterations.all())]
    return result

def bom_data(user,bom,detail=False):
    revision=bom.current_revision if role(user)=='production' else bom.revisions.order_by('-number').first()
    result={'id':str(bom.pk),'item_id':str(bom.item_id),'code':bom.item.code,'usage':bom.usage,'configuration':bom.configuration,'version':bom.version,
        'revision':revision.label if revision else None,'revision_id':str(revision.pk) if revision else None,'head_id':str(revision.head_id) if revision and revision.head_id else None,
        'item_revision_id':str(revision.item_revision_id) if revision else None,'status':revision.status if revision else None,
        'current_revision':bom.current_revision.label if bom.current_revision_id else None,'actions':[action for action in actions_for(user) if can(user,action,bom)]}
    if detail:result['revisions']=[revision_data(user,rev) for rev in bom.revisions.order_by('-number') if any(visible_iteration(user,it) for it in rev.iterations.all())]
    return result

@api(('GET','POST'))
def items(request):
    if request.method=='POST':return {'id':str(create_item(request.user,body(request)).pk)}
    qs=visible(request.user).select_related('owner','scope','current_revision').order_by('namespace','code')
    query=request.GET.get('q','')[:200]
    if query:
        if role(request.user)=='production':qs=qs.filter(Q(code__icontains=query)|Q(legacy_code__icontains=query)|Q(namespace__icontains=query)|Q(current_revision__head__content__name__icontains=query))
        else:
            qs=qs.annotate(active_name=Subquery(ItemRevision.objects.filter(item_id=OuterRef('pk')).order_by('-number').values('head__content__name')[:1]))
            qs=qs.filter(Q(code__icontains=query)|Q(legacy_code__icontains=query)|Q(namespace__icontains=query)|Q(active_name__icontains=query))
    return page(request,qs,lambda obj:item_data(request.user,obj))

@api()
def item_detail(request,item_id):
    item=Item.objects.get(pk=item_id);require(request.user,'view',item)
    return item_data(request.user,item,True)

@api(('POST',))
def item_command(request,item_id,action):
    data=body(request)
    if action=='save':result=save_item(request.user,item_id,data.get('version'),data)
    elif action=='revision':result=new_item_revision(request.user,item_id,data.get('version'),data.get('reason',''))
    elif action=='dependencies':result=create_manifest(request.user,item_id,data.get('version'),data)
    else:raise ValueError('未知物料操作')
    return {'id':str(result.pk)}

@api(('GET','POST'))
def boms(request):
    if request.method=='POST':return {'id':str(create_bom(request.user,body(request)).pk)}
    qs=visible(request.user,BOM).select_related('item','current_revision').order_by('item__code','usage','configuration')
    if request.GET.get('item_id'):qs=qs.filter(item_id=request.GET['item_id'])
    return page(request,qs,lambda obj:bom_data(request.user,obj))

@api()
def bom_detail(request,bom_id):
    bom=BOM.objects.get(pk=bom_id);require(request.user,'view',bom)
    return bom_data(request.user,bom,True)

@api(('POST',))
def bom_command(request,bom_id,action):
    data=body(request)
    if action=='save':result=save_bom(request.user,bom_id,data.get('version'),data)
    elif action=='revision':result=new_bom_revision(request.user,bom_id,data.get('version'),data['item_revision_id'],data.get('reason',''))
    elif action=='import':return import_bom(request.user,bom_id,data.get('version'),data.get('key',''),data.get('rows'),data.get('mapping'),
        data.get('operation')=='commit',data.get('base_quantity','1'))
    else:raise ValueError('未知 BOM 操作')
    return {'id':str(result.pk)}

@api()
def bom_tree(request,iteration_id):
    iteration=BOMIteration.objects.get(pk=iteration_id);tree=walk(request.user,iteration)
    return {'iteration_id':str(iteration.pk),'base_quantity':str(iteration.base_quantity),'tree':tree,'summary':summary(tree),
        'lines':[{'position':line.position,'child_iteration_id':str(line.child_iteration_id),'child_bom_iteration_id':str(line.child_bom_iteration_id) if line.child_bom_iteration_id else None,
            'quantity':str(line.quantity),'unit':line.unit,'refdes':line.refdes,'notes':line.notes} for line in iteration.lines.order_by('position')]}

@api()
def bom_diff(request,iteration_id):
    current=BOMIteration.objects.get(pk=iteration_id);previous=BOMIteration.objects.get(pk=request.GET['base'])
    if current.revision.bom_id!=previous.revision.bom_id:raise ValueError('只能比较同一 BOM 的固定版本')
    walk(request.user,current);walk(request.user,previous)
    def rows(iteration):return {line.position:{'child_iteration_id':str(line.child_iteration_id),'child_bom_iteration_id':str(line.child_bom_iteration_id or ''),
        'quantity':str(line.quantity),'unit':line.unit,'refdes':line.refdes,'notes':line.notes} for line in iteration.lines.all()}
    before,after=rows(previous),rows(current)
    return {'base':str(previous.pk),'current':str(current.pk),'base_quantity':{'before':str(previous.base_quantity),'after':str(current.base_quantity)},
        'changes':[{'position':position,'kind':'added' if position not in before else 'removed' if position not in after else 'changed',
        'before':before.get(position),'after':after.get(position)} for position in sorted(before.keys()|after.keys()) if before.get(position)!=after.get(position)]}

@api()
def where_used(request,item_id):
    item=Item.objects.get(pk=item_id);require(request.user,'view',item);result=[]
    for line in BOMLine.objects.filter(child_iteration__revision__item=item).select_related('iteration__revision__bom__item','child_iteration__revision'):
        if visible_iteration(request.user,line.iteration):result.append({'bom_id':str(line.iteration.revision.bom_id),'code':line.iteration.revision.bom.item.code,
            'bom_iteration_id':str(line.iteration_id),'bom_revision':line.iteration.revision.label,'child_iteration_id':str(line.child_iteration_id),
            'position':line.position,'quantity':str(line.quantity),'unit':line.unit})
    return {'items':result}

def dependency_data(user,manifest):
    check_manifest(user,manifest)
    return {'id':str(manifest.pk),'sha256':manifest.sha256,'content':manifest.content,
        'validations':list(manifest.validations.order_by('-pk').values('id','result','actor__username','software','evidence','test_only','created_at'))}

@api(('GET','POST'))
def dependency(request,manifest_id):
    manifest=DependencyManifest.objects.get(pk=manifest_id)
    if request.method=='POST':return {'id':record_validation(request.user,manifest.pk,body(request)).pk}
    return dependency_data(request.user,manifest)

@api()
def dependency_package(request,manifest_id):
    from edm.core.package_access import dependency as authorize_package
    fresh,manifest=authorize_package(request.user,manifest_id);check_manifest(fresh,manifest)
    target=tempfile.SpooledTemporaryFile(max_size=8*1024*1024,mode='w+b')
    try:
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
            for entry in manifest.content['entries']:
                if entry.get('attachment_id'):
                    attachment=attachment_for(fresh,entry['attachment_id']);archive.write(path_for(attachment.blob),entry['path'])
            archive.writestr('_edm/dependencies.json',canonical(manifest.content))
        target.seek(0);fresh,_=authorize_package(request.user,manifest_id)
        response=FileResponse(target,as_attachment=True,filename='cad-'+str(manifest.pk)+'.zip')
        audit(fresh,'cad.package',manifest.pk)
        return response
    except Exception:target.close();raise

def change_data(change):
    from edm.core.flow_assignments import actor_ids
    reviewer_id,approver_id=actor_ids('change',change)
    return {'id':str(change.pk),'title':change.title,'reason':change.reason,'status':change.status,'version':change.version,'test_only':change.test_only,
        'created_by':change.created_by.username,'reviewer_id':reviewer_id,'approver_id':approver_id,'original_reviewer_id':change.reviewer_id,'original_approver_id':change.approver_id,
        'items':[str(member.item_revision_id) for member in change.members.all() if member.item_revision_id],
        'boms':[str(member.bom_revision_id) for member in change.members.all() if member.bom_revision_id],
        'documents':[str(member.document_revision_id) for member in change.members.all() if member.document_revision_id]}

@api(('GET','POST'))
def changes(request):
    if request.method=='POST':return {'id':str(create_change(request.user,body(request)).pk)}
    # Fail closed for a set containing even one unauthorized member; counts are
    # calculated after permission filtering, not before it.
    result=[]
    for change in ChangeSet.objects.select_related('created_by').order_by('-created_at'):
        try:permitted(request.user,change)
        except Forbidden:continue
        result.append(change_data(change))
    number=max(1,int(request.GET.get('page','1')))
    return {'items':result[(number-1)*50:number*50],'total':len(result),'page':number}

@api(('GET','POST'))
def change_detail(request,change_id):
    from edm.core.document_bundles import actor
    from .workflow import selected as selected_members
    user=actor(request.user)
    change=ChangeSet.objects.get(pk=change_id);permitted(user,change)
    if request.method=='POST':return change_data(edit_change(user,change.pk,body(request).get('version'),body(request)))
    result=change_data(change);result['snapshot']=None
    from edm.core.issue_change_drafts import reverse as draft_origin
    result['issue_origin']=draft_origin(user,change)
    result['can_edit']=False;result['member_details']={'items':[],'boms':[],'documents':[]}
    if change.status=='DRAFT':
        members=selected_members(change)
        source_document_id=change.issue_origin.revision.document_id if result['issue_origin'] else None
        for revision in members['items']:
            head=revision.head
            if not head or not visible_iteration(user,head):raise Forbidden()
            result['member_details']['items'].append({'revision_id':str(revision.pk),'id':str(head.pk),
                'label':f'{revision.item.code} · {head.content["name"]} · {revision.label}.{head.number}', 'required':False})
        for revision in members['boms']:
            head=revision.head
            if not head or not visible_iteration(user,head):raise Forbidden()
            result['member_details']['boms'].append({'revision_id':str(revision.pk),'id':str(head.pk),
                'label':f'{revision.bom.item.code} · BOM {revision.label}.{head.number} · {revision.bom.configuration}', 'required':False})
        for revision in members['documents']:
            head=revision.head
            if not head or not doc_visible(user,head):raise Forbidden()
            result['member_details']['documents'].append({'revision_id':str(revision.pk),'id':str(head.pk),
                'label':f'{revision.document.code} · {head.metadata.get("title",revision.document.title)} · {revision.label}.{head.number}',
                'required':revision.document_id==source_document_id})
        if change.created_by_id==user.pk:
            try:permitted(user,change,'submit');result['can_edit']=True
            except Forbidden:pass
    if hasattr(change,'snapshot'):
        snap=change.snapshot;read_snapshot(request.user,snap)
        from .workflow import independent_publisher
        result['independent_publisher']=independent_publisher(request.user,change)
        result['snapshot']={'id':str(snap.pk),'sha256':snap.sha256,'manifest':snap.manifest,'decisions':list(snap.decisions.values('stage','result','actor__username','comment','created_at'))}
        release=EngineeringRelease.objects.filter(snapshot=snap).first();result['release_id']=str(release.pk) if release else None
        from edm.core.issue_changes import reverse as issue_links
        result['linked_issues']=issue_links(request.user,snap)
    fresh=actor(user);current=ChangeSet.objects.get(pk=change.pk);permitted(fresh,current)
    if current.version!=change.version or current.status!=change.status:raise Conflict('变更已更新，请刷新后核对成员')
    if hasattr(current,'snapshot'):read_snapshot(fresh,current.snapshot)
    if result['can_edit']:
        try:permitted(fresh,current,'submit')
        except Forbidden:result['can_edit']=False
    return result

@api(('POST',))
def change_command(request,change_id,action):
    data=body(request)
    if action=='submit':result=submit_change(request.user,change_id,data.get('version'),data['reviewer_id'],data['approver_id'])
    elif action=='decide':result=decide_change(request.user,change_id,data.get('result'),data.get('comment',''))
    elif action=='withdraw':result=withdraw_change(request.user,change_id,data.get('reason',''))
    elif action=='publish':result=publish_change(request.user,change_id)
    else:raise ValueError('未知变更操作')
    return {'id':str(result.pk)}

@api(('POST',))
def parse_table(request):
    if 'create' not in actions_for(request.user):raise Forbidden()
    headers,rows=read_table(request.FILES['file']);return {'headers':headers,'rows':rows,'suggested_mapping':{key:key for key in headers if key in __import__('edm.engineering.exchange',fromlist=['FIELDS']).FIELDS}}

@api()
def export_bom(request,iteration_id):
    iteration=BOMIteration.objects.get(pk=iteration_id);require(request.user,'download',iteration.revision.bom)
    for row in flatten(walk(request.user,iteration)):
        require(request.user,'download',Item.objects.get(pk=row['item_id']))
        if row.get('bom_iteration_id'):require(request.user,'download',BOMIteration.objects.get(pk=row['bom_iteration_id']).revision.bom)
    fields,rows=export_rows(request.user,iteration,request.GET.get('mode','structure'));fmt=request.GET.get('format','csv')
    if fmt=='csv':response=HttpResponse(csv_bytes(fields,rows),content_type='text/csv; charset=utf-8')
    elif fmt=='xlsx':
        from openpyxl import Workbook
        book=Workbook(write_only=True);sheet=book.create_sheet('EBOM');sheet.append(fields)
        for row in rows:sheet.append(row)
        target=io.BytesIO();book.save(target);response=HttpResponse(target.getvalue(),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    else:raise ValueError('导出格式无效')
    response['Content-Disposition']=f'attachment; filename="EBOM-{iteration.pk}.{fmt}"';audit(request.user,'bom.export',iteration.pk,format=fmt,rows=len(rows));return response

@api()
def release_package(request,release_id):
    from edm.core.package_access import engineering as authorize_package
    fresh,release=authorize_package(request.user,release_id);change=release.snapshot.change;manifest=release.snapshot.manifest
    target=tempfile.SpooledTemporaryFile(max_size=8*1024*1024,mode='w+b')
    try:
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
            for entry in manifest['referenced_documents']:
                iteration=DocumentIteration.objects.select_related('revision__document').get(pk=entry['iteration_id'])
                if not doc_can(fresh,'download',iteration.revision.document):raise Forbidden()
                for attachment in iteration.attachments.select_related('blob'):
                    verify(attachment.blob);archive.write(path_for(attachment.blob),'documents/'+str(iteration.pk)+'/'+attachment.path)
            for dependency in manifest['dependencies']:
                for entry in dependency['content']['entries']:
                    if entry.get('attachment_id'):
                        file=attachment_for(fresh,entry['attachment_id']);archive.write(path_for(file.blob),'assemblies/'+dependency['id']+'/'+entry['path'])
            verify(release.manifest_blob);archive.write(path_for(release.manifest_blob),'_edm/baseline.json')
        target.seek(0);fresh,_=authorize_package(request.user,release_id)
        response=FileResponse(target,as_attachment=True,filename='engineering-'+str(release.pk)+'.zip')
        audit(fresh,'change.export',change.pk,release=str(release.pk))
        return response
    except Exception:target.close();raise

@api()
def options(request):
    from django.contrib.auth.models import User
    from edm.core.role_pilot import effective_key
    return {'units':UNITS,'kinds':KINDS,'users':[{'id':u.pk,'username':u.username,
        'profile__role':effective_key(u) if hasattr(u,'profile') else None,'actions':sorted(actions_for(u))}
        for u in User.objects.filter(is_active=True).select_related('profile')]}

@api(('GET','POST'))
def engineering_grants(request):
    from edm.core.grant_guard import grant_actor
    from django.contrib.auth.models import Group
    from django.utils import timezone
    from django.utils.dateparse import parse_datetime
    from .catalog import text
    with grant_actor(request.user) as actor:
        if request.method=='POST':
            data=body(request)
            if data.get('operation')=='revoke':
                grant=EngineeringGrant.objects.select_for_update().get(pk=data['id'])
                if grant.active:
                    grant.active=False;grant.save(update_fields=['active']);audit(actor,'engineering.grant.revoke',grant.pk)
                return {'ok':True}
            item=Item.objects.get(pk=data['item_id']) if data.get('item_id') else None;bom=BOM.objects.get(pk=data['bom_id']) if data.get('bom_id') else None
            if bool(item)==bool(bom):raise ValueError('请选择一个物料或 BOM 目标')
            actions=data.get('actions');allowed={'view','preview','download','history','edit','submit','review','approve','publish','void','*'}
            if not isinstance(actions,list) or not actions or any(not isinstance(action,str) or action not in allowed for action in actions):raise ValueError('授权动作无效')
            expires=parse_datetime(data['expires']) if data.get('expires') else None
            if data.get('expires') and (not expires or timezone.is_naive(expires) or expires<=timezone.now()):raise ValueError('到期时间须为未来带时区时间')
            grant=EngineeringGrant.objects.create(group=Group.objects.get(pk=data['group_id']),item=item,bom=bom,actions=actions,deny=data.get('deny') is True,
                expires=expires,approved_by=actor,reason=text(data.get('reason'),'授权原因',300))
            audit(actor,'engineering.grant.create',grant.pk,item=str(item.pk) if item else None,bom=str(bom.pk) if bom else None,actions=actions,deny=grant.deny)
            return {'id':grant.pk}
        return {'items':list(EngineeringGrant.objects.values('id','item_id','bom_id','group__name','actions','deny','active','expires','reason')),
            'groups':list(Group.objects.values('id','name'))}

@api(('GET','POST'))
def voids(request):
    from .lifecycle import request_void,impact
    if request.method=='POST':
        data=body(request);value=request_void(request.user,data['kind'],data['object_id'],data.get('version'),data['approver_id'],data.get('reason',''));return {'id':str(value.pk)}
    from edm.core.void_flows import summary
    result=[]
    for value in EngineeringVoid.objects.all().order_by('-created_at'):
        revision=value.item_revision if value.item_revision_id else value.bom_revision;obj=revision.item if value.item_revision_id else revision.bom
        if not can(request.user,'view',obj):continue
        try:row=summary(request.user,'engineering_void',value)
        except (Forbidden,Conflict):continue
        result.append({**row,'status':value.status,'sha256':value.sha256})
    return {'items':result}

@api(('POST',))
def void_decision(request,request_id):
    from .lifecycle import decide_void
    data=body(request)
    if not isinstance(data.get('approve'),bool):raise ValueError('请明确通过或拒绝作废')
    return {'status':decide_void(request.user,request_id,data['approve'],data.get('comment','')).status}

@api(('GET','POST'))
def drawings(request):
    from .drawing import request_drawing,require_source
    if request.method=='POST':
        data=body(request);return {'id':str(request_drawing(request.user,data['attachment_id'],data.get('layout','Model')).pk)}
    file=Attachment.objects.get(pk=request.GET['attachment_id']);require_source(request.user,file)
    return {'items':[{'id':str(job.pk),'status':job.status,'layout':job.layout,'source_hash':job.source_hash,'converter':job.converter,'metadata':job.metadata,'error':job.error}
        for job in DrawingJob.objects.filter(attachment=file).order_by('-created_at')]}

@api()
def drawing_file(request,job_id):
    from .drawing import require_source
    job=DrawingJob.objects.get(pk=job_id);require_source(request.user,job.attachment)
    if job.status!='SUCCESS' or not job.output_id:raise Conflict('该二维预览尚未成功')
    if job.source_hash!=job.attachment.blob.sha256:raise Conflict('二维预览源版本错误')
    verify(job.output);audit(request.user,'drawing.read',job.pk,source_hash=job.source_hash,output_hash=job.output.sha256)
    response=FileResponse(path_for(job.output).open('rb'),content_type='image/svg+xml');response['Content-Security-Policy']="sandbox; default-src 'none'; style-src 'unsafe-inline'";return response

@api(('POST',))
def drawing_retry(request,job_id):
    from .drawing import retry_drawing
    return {'id':str(retry_drawing(request.user,job_id).pk)}

@api(('GET','POST'))
def distributions(request):
    from .distribution import create_distribution
    if request.method=='POST':return {'id':str(create_distribution(request.user,body(request)).pk)}
    from .distribution_tracking import results
    return results(request.user,request.GET)

@api(('POST',))
def distribution_command(request,distribution_id,action):
    from .distribution import revoke_distribution,receipt,create_copy,remind
    data=body(request)
    if action=='recall':result=revoke_distribution(request.user,distribution_id,data.get('reason',''))
    elif action=='receipt':result=receipt(request.user,distribution_id,data.get('stage'),data.get('comment',''))
    elif action=='copy':
        result=create_copy(request.user,distribution_id,data.get('purpose','READ'),origin=request.build_absolute_uri('/'))
        return {'id':str(result.pk),'verification':result.manifest.get('verification')}
    elif action=='remind':
        from .distribution_reminders import send
        result=send(request.user,distribution_id,data)
    elif action=='deadline':
        from .distribution_deadlines import change
        result=change(request.user,distribution_id,data)
    else:raise ValueError('未知分发操作')
    return {'id':str(result.pk)}

@api()
def distribution_export(request):
    from .distribution_exports import export
    return export(request.user,request.GET)

@api()
def controlled_file(request,copy_id):
    from .distribution import copy_file
    copy=ControlledCopy.objects.get(pk=copy_id);path=copy_file(request.user,copy)
    audit(request.user,'distribution.download',copy.distribution_id,copy=str(copy.pk),sha256=copy.output.sha256)
    return FileResponse(path.open('rb'),as_attachment=True,filename='controlled-'+str(copy.pk)+'.pdf')

def _release_options(user,term,current,drawing_only):
    from django.db.models import Exists,F,OuterRef,Q
    from edm.core.models import Release as DocumentRelease,Attachment
    from edm.core.access import visible_documents,grant_condition
    from .distribution_tracking import drawing_description,drawing_terms
    from .access import read_permissions
    documents=[];engineering=[]
    with read_permissions():
        # The same grant predicates used by the library. Filter before the
        # result limit, and rebuild this set for the final authorization read.
        eligible=visible_documents(user).filter(grant_condition(user,'preview'),
            grant_condition(user,'publish'),grant_condition(user,'download')|grant_condition(user,'download_pdf'))
        current_only=Q(revision__document__current_release_id=F('pk'),revision__status='RELEASED')
        visible=current_only
        if not current and role(user)!='production':
            historical=eligible.filter(grant_condition(user,'history'))
            visible=visible|Q(revision__document_id__in=historical.values('pk'))
        has_pdf=Attachment.objects.filter(iteration_id=OuterRef('snapshot__iteration_id'),role='pdf')
        releases=(DocumentRelease.objects.filter(visible,Exists(has_pdf),revision__status__in=['RELEASED','SUPERSEDED'],
            revision__document_id__in=eligible.values('pk'),snapshot__iteration__revision_id=F('revision_id'),
            snapshot__iteration_id=F('revision__head_id')).select_related('snapshot__iteration__revision__document')
            .order_by('-created_at','-pk'))
        for release in releases.iterator(chunk_size=50):
            info=drawing_description(release)
            if not info or not info['pdf_names'] or term not in drawing_terms(info).casefold():continue
            documents.append({'id':str(release.pk),'drawing':info,
                'label':f"{info['code']} · {info['version']} · {info['title']}"})
            if len(documents)>200:break
        if not drawing_only:
            for release in EngineeringRelease.objects.order_by('-created_at','-pk'):
                try:permitted(user,release.snapshot.change,'publish');read_snapshot(user,release.snapshot)
                except Forbidden:continue
                engineering.append({'id':str(release.pk),'label':release.snapshot.change.title,'test_only':release.snapshot.manifest['test_only']})
                if len(engineering)>=200:break
    return {'documents':documents[:200],'engineering':engineering,'more_documents':len(documents)>200}


@api()
def release_options(request):
    from edm.core.document_bundles import actor
    if (set(request.GET)-{'drawing_q','current'} or any(len(request.GET.getlist(k))!=1 for k in request.GET)
            or request.GET.get('current','') not in ('','0','1')):
        raise ValueError('请核对图纸基线查询条件')
    term=request.GET.get('drawing_q','').strip()
    if len(term)>120 or '\x00' in term:raise ValueError('查询文字过长或格式无效')
    args=(term.casefold(),request.GET.get('current')=='1','drawing_q' in request.GET)
    who=actor(request.user)
    result=_release_options(who,*args)
    if _release_options(actor(who),*args)!=result:
        raise Conflict('可用发布基线已变化，请刷新后重选')
    return result

@api()
def references(request):
    from edm.core.access import visible_documents
    query=request.GET.get('q','')[:100];result={'items':[],'boms':[],'documents':[],'attachments':[]}
    if 'for_change' in request.GET:
        if request.GET.get('for_change')!='1':raise ValueError('变更候选条件无效')
        from edm.core.document_bundles import actor
        from edm.core.models import Revision
        user=actor(request.user);selected_objects=[]
        for key,model,field,allowed in [
            ('items',ItemRevision,'item',visible(user,Item,'submit')),
            ('boms',BOMRevision,'bom',visible(user,BOM,'submit')),
        ]:
            latest=model.objects.filter(**{field+'_id':OuterRef(field+'_id')}).order_by('-number')
            candidates=model.objects.filter(**{field+'_id__in':allowed.values('pk')},status='DRAFT',head__isnull=False).filter(pk=Subquery(latest.values('pk')[:1]))
            for revision in candidates.select_related(field+'__item' if key=='boms' else field, 'head').order_by('-head__created_at','pk'):
                obj=getattr(revision,field);head=revision.head
                if not can(user,'view',obj) or not visible_iteration(user,head):continue
                label=(f'{obj.code} · {head.content["name"]} · {revision.label}.{head.number}' if key=='items' else
                    f'{obj.item.code} · BOM {revision.label}.{head.number} · {obj.configuration}')
                if query and query.casefold() not in label.casefold():continue
                result[key].append({'revision_id':str(revision.pk),'id':str(head.pk),'label':label,'status':'DRAFT'})
                selected_objects.append((obj,head,False))
                if len(result[key])>=200:break
        latest=Revision.objects.filter(document_id=OuterRef('document_id')).order_by('-number')
        candidates=Revision.objects.filter(document_id__in=visible_documents(user,'submit').values('pk'),status='DRAFT',head__isnull=False).filter(pk=Subquery(latest.values('pk')[:1]))
        for revision in candidates.select_related('document','head').order_by('-head__created_at','pk'):
            doc=revision.document;head=revision.head
            if not doc_can(user,'view',doc) or not doc_visible(user,head):continue
            label=f'{doc.code} · {head.metadata.get("title",doc.title)} · {revision.label}.{head.number}'
            if query and query.casefold() not in label.casefold():continue
            result['documents'].append({'revision_id':str(revision.pk),'id':str(head.pk),'label':label,'status':'DRAFT'})
            selected_objects.append((doc,head,True))
            if len(result['documents'])>=100:break
        fresh=actor(user)
        for obj,head,document in selected_objects:
            check=doc_can if document else can
            if not all(check(fresh,action,obj) for action in ('view','submit')) or not (doc_visible(fresh,head) if document else visible_iteration(fresh,head)):raise Forbidden()
        return result
    item_ids=visible(request.user).values('pk')
    candidates=ItemIteration.objects.filter(revision__item_id__in=item_ids).filter(Q(revision__item__code__icontains=query)|Q(content__name__icontains=query))
    for iteration in candidates.select_related('revision__item').order_by('-created_at'):
        if not visible_iteration(request.user,iteration):continue
        result['items'].append({'id':str(iteration.pk),'revision_id':str(iteration.revision_id),'item_id':str(iteration.revision.item_id),
            'label':f'{iteration.revision.item.code} · {iteration.content["name"]} · {iteration.revision.label}.{iteration.number} · {iteration.revision.configuration}',
            'unit':iteration.revision.item.unit,'kind':iteration.revision.item.kind})
        if len(result['items'])>=200:break
    for iteration in BOMIteration.objects.filter(revision__bom_id__in=visible(request.user,BOM).values('pk')).select_related('revision__bom__item').order_by('-created_at'):
        if not visible_iteration(request.user,iteration):continue
        result['boms'].append({'id':str(iteration.pk),'revision_id':str(iteration.revision_id),'bom_id':str(iteration.revision.bom_id),
            'parent_iteration_id':str(iteration.parent_iteration_id),'label':f'{iteration.revision.bom.item.code} · BOM {iteration.revision.label}.{iteration.number}'})
        if len(result['boms'])>=200:break
    document_candidates=DocumentIteration.objects.filter(revision__document_id__in=visible_documents(request.user).values('pk')).filter(Q(revision__document__code__icontains=query)|Q(metadata__title__icontains=query)|Q(metadata__title__isnull=True,revision__document__title__icontains=query))
    for iteration in document_candidates.select_related('revision__document__current_release__snapshot').order_by('-created_at'):
        if not doc_visible(request.user,iteration):continue
        title=iteration.metadata.get('title',iteration.revision.document.title)
        doc=iteration.revision.document
        result['documents'].append({'id':str(iteration.pk),'revision_id':str(iteration.revision_id),'label':f'{doc.code} · {title} · {iteration.revision.label}.{iteration.number}',
                                    'current_formal':bool(doc.current_release_id and doc.current_release.snapshot.iteration_id==iteration.pk and iteration.revision.status=='RELEASED')})
        if doc_can(request.user,'download',iteration.revision.document):
            for file in iteration.attachments.select_related('blob'):result['attachments'].append({'id':str(file.pk),'iteration_id':str(iteration.pk),
                'name':file.name,'path':file.path,'sha256':file.blob.sha256,'size':file.blob.size,'label':iteration.revision.document.code+' / '+file.path})
        if len(result['documents'])>=100:break
    return result
