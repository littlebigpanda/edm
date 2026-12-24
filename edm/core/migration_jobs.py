"""Explicit manifest imports create unverified drafts, never publish or rewrite originals."""
from copy import deepcopy
import hashlib
import uuid
from django.db import transaction
from django.utils import timezone
from .models import MigrationJob,MigrationRow,Document,Scope,Snapshot,UploadSession
from .services import require,can,canonical,audit,create_document,active_revision,Conflict,Forbidden
from .transfers import clean_manifest,lock_creation
from .configuration import text
from .attributes import iteration_metadata
from types import SimpleNamespace

def inspect(user,rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=500:raise ValueError('迁移批次限 1—500 行')
    result=[];seen=set()
    for position,value in enumerate(rows,1):
        try:
            if not isinstance(value,dict):raise ValueError('行内容须为对象')
            scope=Scope.objects.get(pk=value['scope_id']);require(user,'create',scope=scope)
            namespace=text(value.get('namespace','LEGACY'),'命名空间',40);code=text(value.get('code',''),'原图号',100,True)
            title=text(value.get('title',''),'名称',200);files=clean_manifest(value.get('files'))
            identity=(namespace,code)
            if code and (identity in seen or Document.objects.filter(namespace=namespace,code=code).exists()):
                result.append({'position':position,'valid':False,'code_conflict':True,'error':'图号已存在或在批次中重复，可移出本行，或保留旧图号后另行分配新号'})
                continue
            if code:seen.add(identity)
            source_path=text(value.get('source_path',''),'原来源路径',1000)
            metadata={'scope_id':scope.pk,'namespace':namespace,'code':code,'title':title,
                'legacy_code':text(value.get('legacy_code',code),'旧编号',100,True),'category':text(value.get('category','机械零件'),'分类',80),
                'source_path':source_path,'source_modified':text(value.get('source_modified',''),'来源时间',80,True),
                'source_revision':text(value.get('source_revision',''),'来源版本声明',80,True),'files':files,
                'attributes':value.get('attributes',{})}
            if 'workbook_origin' in value or 'workbook_proof' in value:
                from .migration_workbook import origin_for
                metadata['workbook_origin']=origin_for(user,scope,value,files)
            if value.get('renumber_from'):
                metadata['renumber_from']=text(value['renumber_from'],'原拟用图号',100)
            if not isinstance(metadata['attributes'],dict) or len(canonical(metadata['attributes']))>65536:raise ValueError('技术属性无效或过大')
            iteration_metadata(SimpleNamespace(title=title,category=metadata['category']),metadata['attributes'])
            result.append({'position':position,'valid':True,'source':metadata,'error':''})
        except (ValueError,TypeError,KeyError,Scope.DoesNotExist) as error:
            result.append({'position':position,'valid':False,'error':str(error)[:500]})
    hashes={};names={};issues=[]
    for row in result:
        if not row['valid']:continue
        for file in row['source']['files']:
            if file['sha256']:
                hashes.setdefault(file['sha256'],[]).append({'row':row['position'],'path':file['path']})
            ident=file.get('chunk_sha256')
            name=file['path'].split('/')[-1].casefold()
            names.setdefault(name,[]).append({'row':row['position'],'path':file['path'],'size':file['size'],
                'chunks':hashlib.sha256(canonical(ident)).hexdigest() if ident else '', 'sha256':file['sha256']})
    different=[]
    for name,entries in names.items():
        if len(entries)<2:continue
        method=next((k for k in ('chunks','sha256') if all(e[k] for e in entries)),None)
        same_size=len({e['size'] for e in entries})==1
        if method and same_size and len({e[method] for e in entries})==1:continue
        if method:different.append(name)
        # Exact row order/path/size/hash set binds the user's choice to this conflict.
        token=hashlib.sha256(canonical([name,entries])).hexdigest()
        positions={e['row'] for e in entries}
        approved=bool(method) and all(isinstance(rows[i-1].get('accepted_name_conflicts'),list)
            and token in rows[i-1]['accepted_name_conflicts'] for i in positions)
        issues.append({'name':name,'entries':entries,'token':token,'needs_hash':not method,'accepted':approved})
        for i in positions:
            target=result[i-1]
            if approved:
                target['source'].setdefault('accepted_name_conflicts',[]).append(token)
            else:
                target['valid']=False
                target['error']='请核验同名原件，并确认按原路径分别保留或移出错误行'
    return {'items':result,'valid':all(row['valid'] for row in result),'total':len(result),
        'same_content':[{'sha256':sha,'occurrences':entries} for sha,entries in hashes.items() if len(entries)>1],
        'same_name_different_content':different,'name_conflicts':issues}

@transaction.atomic
def plan(user,data):
    key=text(data.get('key',''),'批次标识',100);rows=data.get('rows')
    lock_creation(user,'migration',key)
    digest=hashlib.sha256(canonical(rows)).hexdigest()
    existing=MigrationJob.objects.filter(actor=user,key=key).first()
    if existing:
        if existing.sha256!=digest:raise Conflict('批次标识已绑定不同清单')
        return existing
    result=inspect(user,rows)
    if not result['valid']:raise ValueError('清单存在错误，请先修正预演结果')
    job=MigrationJob.objects.create(actor=user,key=key,manifest=deepcopy(rows),sha256=digest)
    for row in result['items']:MigrationRow.objects.create(job=job,position=row['position'],source=row['source'])
    audit(user,'migration.plan',job.pk,key=key,rows=len(rows),sha256=digest)
    return job

def authorized(user,job):
    if job.actor_id!=user.pk:raise Forbidden()
    # A batch often has hundreds of rows in one scope. Recheck each distinct scope once per request.
    identities={int(source['scope_id']) for source in job.rows.values_list('source',flat=True)}
    scopes=Scope.objects.in_bulk(identities)
    if set(scopes)!=identities:raise Forbidden()
    for scope in scopes.values():require(user,'create',scope=scope)

def data(user,job):
    authorized(user,job)
    uploads={}
    for upload in UploadSession.objects.filter(migration_row__job=job,actor=user,status='OPEN').order_by('created_at'):
        uploads[upload.migration_row_id]=upload
    return {'id':str(job.pk),'key':job.key,'sha256':job.sha256,'created_at':job.created_at,
        'rows':[{'id':row.pk,'position':row.position,'source':row.source,'status':row.status,'error':row.error,
            'document_id':str(row.document_id) if row.document_id else None,'iteration_id':str(row.iteration_id) if row.iteration_id else None,
            'open_upload_id':str(uploads[row.pk].pk) if row.pk in uploads and uploads[row.pk].expires>timezone.now() else None,
            'pending_upload_id':str(uploads[row.pk].pk) if row.pk in uploads else None}
            for row in job.rows.order_by('position')]}

@transaction.atomic
def create_row(user,row_id):
    row=MigrationRow.objects.select_for_update().select_related('job').get(pk=row_id)
    if row.job.actor_id!=user.pk:raise Forbidden()
    scope=Scope.objects.get(pk=row.source['scope_id']);require(user,'create',scope=scope)
    if row.status=='RETRACTED':raise Conflict('该迁移行已撤销，不能重新建档')
    if row.document_id:return row
    source=row.source
    doc=create_document(user,scope,source)
    doc.origin={'migration_job_id':str(row.job_id),'migration_row':row.position,'source_path':source['source_path'],
        'source_modified':source['source_modified'],'source_revision':source['source_revision'],'manifest_sha256':row.job.sha256}
    if 'workbook_origin' in source:doc.origin['workbook_origin']=source['workbook_origin']
    if 'renumber_from' in source:doc.origin['renumber_from']=source['renumber_from']
    doc.verification='UNVERIFIED';doc.save(update_fields=['origin','verification'])
    row.document=doc;row.status='CREATED';row.error='';row.save()
    audit(user,'migration.row.create',doc.pk,job=str(row.job_id),position=row.position)
    return row

@transaction.atomic
def prepare_upload(user,row_id,files):
    """Resume one exact import row, serialized with uploads/retraction, without taking over edits."""
    from django.contrib.auth.models import User
    from . import transfers
    from .attributes import template_for
    identity=MigrationRow.objects.select_related('job').get(pk=row_id)
    if identity.job.actor_id!=user.pk:raise Forbidden()
    if not identity.document_id:raise Conflict('请先建立本行待核验草稿')
    doc=Document.objects.select_for_update().get(pk=identity.document_id)
    row=MigrationRow.objects.select_for_update().select_related('job').get(pk=row_id)
    user=User.objects.select_related('profile').get(pk=user.pk)
    require(user,'create',scope=Scope.objects.get(pk=row.source['scope_id']));require(user,'edit',doc)
    def deliver(session):
        current=User.objects.select_related('profile').get(pk=user.pk)
        require(current,'create',scope=Scope.objects.get(pk=row.source['scope_id']));require(current,'edit',doc)
        return session
    if row.document_id!=doc.pk or row.status not in {'CREATED','UPLOADED'}:raise Conflict('迁移行已变化或撤销，请刷新批次')
    expected_files=clean_manifest(row.source['files']);candidate=clean_manifest(files)
    comparison=[{key:value for key,value in entry.items() if key!='chunk_sha256' or 'chunk_sha256' in expected_entry}
                for entry,expected_entry in zip(candidate,expected_files)]
    if len(candidate)!=len(expected_files) or comparison!=expected_files:
        raise Conflict('原件与已固定的迁移清单不一致，请重新核对文件')
    if any(not entry.get('chunk_sha256') for entry in candidate):raise ValueError('请先核验全部原文件分块')
    if row.status=='UPLOADED':
        completed=UploadSession.objects.filter(migration_row=row,actor=user,status='COMMITTED',receipt_id=row.iteration_id).first()
        if not completed or completed.manifest!=candidate:raise Conflict('本行已检入的原文件不同，请刷新核对回执')
        return deliver(completed)
    if active_revision(doc).head_id or active_revision(doc).status!='DRAFT' or doc.verification!='UNVERIFIED':
        raise Conflict('导入草稿已被编辑或核验，请单独处理；批量上传不会替换已有内容')
    pending=list(UploadSession.objects.filter(document=doc,status='OPEN').select_related('document'))
    if pending:
        if len(pending)!=1 or pending[0].actor_id!=user.pk or pending[0].migration_row_id!=row.pk:
            raise Conflict('该资料有其他上传任务，请单独核对后继续')
        session=pending[0]
        if session.manifest!=candidate or session.attributes!=row.source['attributes']:
            raise Conflict('已有任务绑定了不同原件或属性，请单独核对，不能自动替换')
        transfers.authorize(user,session);transfers.check_lock(user,session)
        if session.template!=template_for(doc.category):raise Conflict('属性模板已变化，请单独核对上传任务')
        return deliver(session)
    if doc.lock_owner_id and doc.lock_owner_id!=user.pk:raise Conflict('资料已由其他人检出，批量上传不会接管')
    return deliver(transfers.begin(user,{'key':'migration-'+uuid.uuid4().hex,'document_id':str(doc.pk),'version':doc.version,
        'migration_row_id':row.pk,'files':candidate,'attributes':row.source['attributes'],
        'reason':f'迁移批次 {row.job.key} 第 {row.position} 行原件检入'}))

@transaction.atomic
def retract(user,row_id,reason):
    identity=MigrationRow.objects.values_list('document_id',flat=True).get(pk=row_id)
    if identity:doc=Document.objects.select_for_update().get(pk=identity)
    row=MigrationRow.objects.select_for_update().select_related('job').get(pk=row_id)
    if row.job.actor_id!=user.pk:raise Forbidden()
    reason=text(reason,'撤销依据',500)
    require(user,'create',scope=Scope.objects.get(pk=row.source['scope_id']))
    if row.status=='RETRACTED':return row
    if row.document_id!=identity:raise Conflict('该行刚完成建档，请刷新后重新撤销')
    if row.document_id:
        require(user,'edit',doc)
        from edm.engineering.models import ItemDocumentLink,ChangeMember,DependencyManifest,CADTask,DrawingJob
        if doc.current_release_id or doc.revisions.exclude(status='DRAFT').exists() or Snapshot.objects.filter(iteration__revision__document=doc).exists():
            raise Conflict('文档已送审或发布，须走正常生命周期处理')
        if ItemDocumentLink.objects.filter(document_iteration__revision__document=doc).exists() or ChangeMember.objects.filter(document_revision__document=doc).exists():
            raise Conflict('文档已有工程业务引用，不能撤销导入')
        attachment_ids={str(value) for value in doc.revisions.values_list('iterations__attachments__id',flat=True) if value}
        if CADTask.objects.filter(attachment_id__in=attachment_ids).exists() or DrawingJob.objects.filter(attachment_id__in=attachment_ids).exists():
            raise Conflict('文档已有 CAD 或制图处理引用，不能撤销导入')
        for dependency in DependencyManifest.objects.all().only('content'):
            if any(str(entry.get('attachment_id','')) in attachment_ids for entry in dependency.content.get('entries',[])):
                raise Conflict('文档已进入装配依赖，不能撤销导入')
        if UploadSession.objects.filter(document=doc,status='OPEN').exists():raise Conflict('请先取消活动上传任务')
        doc.verification='IMPORT_RETRACTED';doc.lock_owner=None;doc.lock_token=None;doc.lock_until=None;doc.version+=1;doc.save()
    row.status='RETRACTED';row.save(update_fields=['status']);audit(user,'migration.retract',row.pk,reason=reason,document=str(row.document_id))
    return row
