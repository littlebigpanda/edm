import hashlib
import io
import json
import uuid
from datetime import timedelta
from pathlib import Path
from django.db import transaction
from django.core import signing
from django.utils import timezone
from django.contrib.auth.models import User
from .models import (Document, Revision, Iteration, Attachment, PreviewJob, Snapshot, Approval,
                     Decision, Release, AuditEvent, NumberSequence, ImportBatch, VoidRequest, Scope)
from .access import can
from .storage import store, verify, validate_path, path_for
from .attributes import iteration_metadata

STEP_CONVERTER='OCP-8.0.1.1.0-XDE-GLB-v1'

class Conflict(ValueError): pass
class Forbidden(ValueError): pass

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',',':')).encode('utf-8')

def audit(user, action, obj='', **detail):
    from .role_pilot import enabled,effective_key
    if enabled() and user and user.is_authenticated and hasattr(user,'profile'):
        detail['acting_post']=effective_key(user)
    return AuditEvent.objects.create(actor=user if user and user.is_authenticated else None,
                                    action=action, object_id=str(obj), detail=detail,
                                    result='failed' if action.endswith('.failed') else 'denied' if action.endswith('.denied') else 'ok')

def require(user, action, doc=None, scope=None):
    if not can(user,action,doc,scope): raise Forbidden('无权执行此操作')

def expected(doc, version):
    if version is None or int(version) != doc.version: raise Conflict('资料已发生变化，请刷新后重试；本地文件请保留')

def active_revision(doc): return doc.revisions.order_by('-number').first()

def grouped(approval,change_id=None):
    # Public document endpoints never pass this context. Group decisions and
    # pointer switches must remain inside the engineering transaction.
    from edm.engineering.models import ChangeDocument
    binding=ChangeDocument.objects.filter(approval=approval).first()
    if binding and str(binding.change_id)!=str(change_id):
        raise Conflict('此审批属于配套变更集合，请在变更集合中整体操作')
    if change_id and not binding:raise Conflict('审批与变更集合不匹配')

def legacy_identifier(value):
    if not isinstance(value,str) or len(value)>100:
        raise ValueError('旧图号须为不超过 100 个字符的文本，请核对原值')
    return value

@transaction.atomic
def create_document(user, scope, data):
    require(user,'create',scope=scope)
    title=str(data.get('title','')).strip()
    if not title or len(title)>200: raise ValueError('请输入不超过 200 字的名称')
    code=str(data.get('code','')).strip()
    namespace=str(data.get('namespace','RT')).strip()
    if len(namespace)>40 or not namespace: raise ValueError('编号命名空间无效')
    if not code:
        from .configuration import allocate
        code=allocate(namespace,'document')
    if len(code)>100: raise ValueError('图号过长')
    owner_id=int(data.get('owner_id') or user.profile.company_id)
    if scope.company_id and scope.company_id != owner_id: raise ValueError('专用区与归属公司不一致')
    if user.profile.company_id != owner_id: raise Forbidden('本轮仅允许为本公司建档')
    doc=Document.objects.create(code=code, namespace=namespace, title=title, scope=scope,
        owner_id=owner_id, created_by=user, legacy_code=legacy_identifier(data.get('legacy_code','')),
        category=str(data.get('category','机械零件'))[:80])
    Revision.objects.create(document=doc,number=1,label='A')
    audit(user,'document.create',doc.pk,code=code)
    return doc

@transaction.atomic
def checkout(user, doc_id, version):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    require(user,'edit',doc); expected(doc,version)
    if doc.verification=='IMPORT_RETRACTED':raise Conflict('该导入已撤销，保留记录供追溯')
    rev=active_revision(doc)
    if rev.status!='DRAFT': raise Conflict('请先发起新修订；审核和正式版不能检出')
    if doc.lock_owner_id and doc.lock_until and doc.lock_until>timezone.now(): raise Conflict('文档已被检出，请联系检出人')
    doc.lock_owner=user;doc.lock_token=uuid.uuid4(); doc.lock_until=timezone.now()+timedelta(hours=8)
    doc.version+=1;doc.save()
    audit(user,'checkout',doc.pk,version=doc.version)
    return doc

@transaction.atomic
def unlock(user,doc_id,reason,force=False,*,version=None,token=None):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    if force: require(user,'unlock')
    elif doc.lock_owner_id != user.pk: raise Forbidden('仅检出人可取消检出')
    expected(doc,version)
    if not doc.lock_owner_id or (not force and str(doc.lock_token)!=str(token)):
        raise Conflict('本次检出已经变化，请刷新后核对')
    if not reason.strip(): raise ValueError('请填写解锁原因')
    doc.lock_owner=None;doc.lock_token=None;doc.lock_until=None;doc.version+=1;doc.save()
    audit(user,'checkout.force_unlock' if force else 'checkout.cancel',doc.pk,reason=reason)
    return doc

def prepare_files(files,meta,file_limit=None,packet_limit=None):
    if not files or len(files)>20 or len(files)!=len(meta): raise ValueError('每次检入需 1—20 个文件及对应清单')
    result=[]; paths=set(); total=0
    from .file_formats import ORIGINAL_FORMATS
    allowed=ORIGINAL_FORMATS
    for upload,info in zip(files,meta):
        original_name=upload.name
        path=validate_path(str(info.get('path') or original_name))
        if Path(path).name != original_name: raise ValueError('相对路径必须保留原文件名')
        if path.casefold() in paths: raise ValueError('包内路径存在大小写重复，未自动改名')
        if any(path.casefold().startswith(p+'/') or p.startswith(path.casefold()+'/') for p in paths):
            raise ValueError('包内文件和目录路径冲突，未自动改名')
        paths.add(path.casefold())
        suffix=Path(path).suffix.lower()
        if suffix not in allowed: raise ValueError('此文件类型未纳入本轮归档范围')
        role=str(info.get('role','native'))
        if role not in {'native','pdf','step','reference'}: raise ValueError('附件角色无效')
        if role=='pdf' and suffix!='.pdf' or role=='step' and suffix not in {'.step','.stp'}: raise ValueError('预览角色与后缀不一致')
        total+=upload.size
        from django.conf import settings
        if total>(packet_limit or settings.MAX_PACKET_BYTES): raise ValueError('本次文件总量超过当前上传方式的上限')
        if suffix=='.pdf' and upload.size>settings.MAX_FILE_BYTES:raise ValueError('PDF 超过本机安全解析上限，请提供较小的配套 PDF')
        blob=store(upload,max_bytes=file_limit)
        if info.get('sha256') and info['sha256']!=blob.sha256: raise ValueError('上传 SHA-256 校验失败，未建立新迭代')
        if info.get('size') is not None and int(info['size'])!=blob.size: raise ValueError('上传长度不一致')
        if suffix=='.pdf':
            from pypdf import PdfReader
            try:
                reader=PdfReader(path_for(blob),strict=True)
                if reader.is_encrypted or len(reader.pages)==0: raise ValueError()
            except Exception: raise ValueError('PDF 损坏或加密，未建立新迭代')
        result.append((blob,path,role,str(info.get('pairing_note',''))[:300]))
    return result

@transaction.atomic
def checkin(user,doc_id,version,token,prepared,reason,metadata=None,cad_sources=None,cad_property_sources=None,copy_source=None,*,title_evidence=None):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    require(user,'edit',doc); expected(doc,version)
    if doc.lock_owner_id!=user.pk or str(doc.lock_token)!=str(token) or not doc.lock_until or doc.lock_until<=timezone.now():
        raise Conflict('检出凭据已失效，未提交；请保存本地文件并重新检出')
    rev=active_revision(doc)
    if rev.status!='DRAFT': raise Conflict('当前修订已冻结')
    if not reason.strip(): raise ValueError('请填写检入/变更原因')
    if metadata is not None and (not isinstance(metadata,dict) or set(metadata)-{'attributes'}):raise ValueError('检入元数据须使用技术属性字段')
    content=iteration_metadata(doc,(metadata or {}).get('attributes'))
    if title_evidence is not None:content['title_block']=title_evidence
    if copy_source is not None:content['copied_from']=copy_source
    if cad_sources is None:
        from edm.engineering.cad_renditions import retained_sources
        cad_sources=retained_sources(doc,prepared)
    if cad_sources:content['cad_sources']=cad_sources
    from edm.engineering.cad_properties import retained_property_sources
    inherited=retained_property_sources(rev.head,content['attributes']) if rev.head_id else []
    if cad_property_sources is not None:
        replaced={row['field'] for row in cad_property_sources}
        inherited=[row for row in inherited if row['field'] not in replaced]+cad_property_sources
    if inherited:content['cad_property_sources']=inherited
    iteration=Iteration.objects.create(revision=rev,number=(rev.head.number+1 if rev.head else 1),
        author=user,reason=reason[:500],metadata=content)
    for blob,path,role,pairing in prepared:
        verify(blob)
        attachment=Attachment.objects.create(iteration=iteration,blob=blob,name=Path(path).name,path=path,role=role,pairing_note=pairing)
        if Path(path).suffix.lower() in {'.step','.stp'}:
            from django.conf import settings
            large=blob.size>settings.MAX_FILE_BYTES
            PreviewJob.objects.create(attachment=attachment,requested_by=user,source_hash=blob.sha256,converter=STEP_CONVERTER,
                status='FAILED' if large else 'PENDING',error='大原件超过本机预览限额，请附经过核验的轻量 STEP 与 PDF' if large else '')
    rev.head=iteration;rev.save(update_fields=['head'])
    doc.lock_owner=None;doc.lock_token=None;doc.lock_until=None;doc.version+=1;doc.save()
    from .title_blocks.service import schedule_checkin
    schedule_checkin(user,iteration)
    audit(user,'checkin',doc.pk,iteration=str(iteration.pk),files=len(prepared),reason=reason[:500])
    return doc

def snapshot_manifest(doc,iteration,assembly_ids=()):
    if iteration.metadata.get('cad_sources') or iteration.metadata.get('cad_property_sources'):
        from edm.engineering.cad_renditions import check_provenance
        check_provenance(iteration)
        from edm.engineering.cad_properties import check_property_provenance
        check_property_provenance(iteration)
    files=[]
    for a in iteration.attachments.select_related('blob').order_by('path'):
        verify(a.blob)
        entry={'id':str(a.pk),'blob_id':str(a.blob_id),'name':a.name,'path':a.path,'role':a.role,
               'sha256':a.blob.sha256,'size':a.blob.size,'pairing_note':a.pairing_note}
        if hasattr(a,'preview'):
            job=a.preview
            from django.conf import settings
            if a.blob.size>settings.MAX_FILE_BYTES and a.role!='step':
                entry['preview_policy']='large-original-requires-paired-step'
            else:
                if job.status!='SUCCESS' or not job.output_id: raise Conflict('三维预览尚未成功，请查看转换任务')
                verify(job.output)
                entry['preview']={'job_id':job.pk,'blob_id':str(job.output_id),'sha256':job.output.sha256,
                    'source_hash':job.source_hash,'converter':job.converter,'tree':job.tree}
        files.append(entry)
    if not files: raise ValueError('请先上传并检入文件')
    if not any(x['role']=='pdf' for x in files): raise ValueError('送审需配套 PDF，并选择 PDF 角色')
    if any(Path(x['path']).suffix.lower() in {'.sldprt','.sldasm','.step','.stp'} for x in files) and not any('preview' in x for x in files):
        raise ValueError('三维零件需配套成功转换的 STEP')
    if any(Path(x['path']).suffix.lower()=='.zip' for x in files):
        raise ValueError('压缩包仅归档；正式装配须展开为带相对路径的受控附件')
    if any(Path(x['path']).suffix.lower()=='.sldasm' and x['id'] not in assembly_ids for x in files):
        raise ValueError('装配须在 M2 变更集合中完成精确依赖与重开验证后放行')
    if any(x['role'] in {'pdf','step'} and not x['pairing_note'].strip() for x in files):
        raise ValueError('请在检入时填写配套文件与原件/配置的对应核验说明')
    from .title_blocks.integrity import fixed_reviews
    verified_titles=fixed_reviews(iteration)
    return {'schema':'rt.engineering-snapshot/1','document':{'id':str(doc.pk),'code':doc.code,'namespace':doc.namespace,
        'legacy_code':doc.legacy_code,'title':iteration.metadata.get('title',doc.title),'category':iteration.metadata.get('category',doc.category),'owner_id':doc.owner_id},
        'items':[{'type':'document_iteration','id':str(iteration.pk),'revision':iteration.revision.label,'iteration':iteration.number,
                  'metadata':iteration.metadata,'files':files,**({'title_reviews':verified_titles} if verified_titles else {})}], 'expected_current_release':str(doc.current_release_id) if doc.current_release_id else None}

@transaction.atomic
def submit(user,doc_id,version,reviewer_id,approver_id,engineering=None,*,review_due_on=None,approval_due_on=None):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    require(user,'submit',doc); expected(doc,version)
    if doc.verification not in {'NEW','VERIFIED'}: raise ValueError('历史导入须核验来源；已撤销导入不能送审')
    rev=active_revision(doc)
    if rev.status!='DRAFT' or not rev.head_id or doc.lock_owner_id: raise Conflict('请先完成检入并解除检出')
    if Snapshot.objects.filter(iteration=rev.head).exists(): raise Conflict('该迭代已送审，退回后必须重新检入新迭代')
    reviewer=User.objects.get(pk=reviewer_id); approver=User.objects.get(pk=approver_id)
    for actor,action in [(reviewer,'review'),(approver,'approve')]:
        if not all(can(actor,item,doc) for item in [action,'view','preview']): raise ValueError('审批人缺少有效账号或当前资料范围权限')
    if approver.pk in {user.pk,doc.created_by_id,rev.head.author_id} or reviewer.pk==approver.pk:
        raise ValueError('编制人不能最终自审，审核人与批准人须分离')
    manifest=snapshot_manifest(doc,rev.head,(engineering or {}).get('assembly_ids',()))
    if engineering: manifest['engineering']=engineering
    from .configuration import workflow_definition
    workflow=workflow_definition(doc.category)
    manifest['workflow']={**workflow,'reviewer':reviewer.pk,'approver':approver.pk,'submitted_by':user.pk}
    snap=Snapshot.objects.create(iteration=rev.head,manifest=manifest,sha256=hashlib.sha256(canonical(manifest)).hexdigest())
    approval=Approval.objects.create(snapshot=snap,reviewer=reviewer,approver=approver,template_version=workflow['version'])
    rev.status='REVIEW';rev.save(update_fields=['status']);doc.version+=1;doc.save(update_fields=['version'])
    audit(user,'approval.submit',doc.pk,snapshot=str(snap.pk),sha256=snap.sha256)
    if review_due_on is not None or approval_due_on is not None:
        from .approval_deadlines import initialize
        initialize(user, approval, review_due_on, approval_due_on)
    return approval

@transaction.atomic
def decide(user,approval_id,result,comment,change_id=None,*,delegation_id=None):
    approval=Approval.objects.select_related('snapshot__iteration__revision__document').get(pk=approval_id)
    doc=Document.objects.select_for_update().get(pk=approval.snapshot.iteration.revision.document_id)
    approval=Approval.objects.select_for_update().get(pk=approval_id)
    grouped(approval,change_id)
    from .flow_assignments import actor_ids
    reviewer_id,approver_id=actor_ids('document',approval)
    stage='review' if user.pk==reviewer_id else 'approve' if user.pk==approver_id else ''
    mandate=None
    if delegation_id is not None:
        if change_id is not None:raise Forbidden('配套工程须按原整套流程办理')
        from .approval_policy import delegation_stage
        stage,mandate=delegation_stage(user,approval,delegation_id)
    require(user,stage or 'approve',doc)
    require(user,'view',doc);require(user,'preview',doc)
    if not stage: raise Forbidden('不是当前快照的指派审批人')
    old=approval.decisions.filter(stage=stage).first()
    if old:
        if old.result==result: return approval
        raise Conflict('此节点已经决定，不能改写审批证据')
    if result not in {'APPROVE','REJECT'}: raise ValueError('审批结果无效')
    if approval.status!=('REVIEW' if stage=='review' else 'APPROVAL'): raise Conflict('尚未轮到此审批节点或流程已结束')
    if result=='REJECT' and not comment.strip(): raise ValueError('驳回原因必填')
    if change_id is None and result=='APPROVE':
        from .approval_policy import gate as endorsement_gate
        endorsement_gate(approval)
    if mandate:
        delegation_stage(user,approval,mandate.pk)
    Decision.objects.create(approval=approval,stage=stage,actor=user,result=result,comment=comment[:500])
    if mandate:
        audit(user,'approval.policy.delegated_decision',doc.pk,approval=approval.pk,snapshot=str(approval.snapshot_id),
              stage=stage,principal=mandate.principal_id,delegate=user.pk,mandate=mandate.pk,result=result,comment=comment[:500])
    rev=approval.snapshot.iteration.revision
    if result=='REJECT': approval.status='REJECTED';rev.status='DRAFT'
    elif stage=='review': approval.status='APPROVAL'
    else: approval.status='APPROVED';rev.status='APPROVED'
    approval.save(update_fields=['status']);rev.save(update_fields=['status']);doc.version+=1;doc.save(update_fields=['version'])
    if mandate:
        from .approval_policy import operative,actual
        if not operative(actual(user.pk),approval,stage) or not operative(actual(mandate.principal_id),approval,stage):
            raise Conflict('代办决定期间，委托人或代办人权限发生变化')
    audit(user,'approval.decide',doc.pk,snapshot=str(approval.snapshot_id),stage=stage,result=result,comment=comment[:500])
    return approval

@transaction.atomic
def withdraw(user,approval_id,reason,change_id=None):
    approval=Approval.objects.select_related('snapshot__iteration__revision').get(pk=approval_id)
    doc=Document.objects.select_for_update().get(pk=approval.snapshot.iteration.revision.document_id)
    require(user,'view',doc);require(user,'submit',doc)
    approval=Approval.objects.select_for_update().get(pk=approval_id)
    grouped(approval,change_id)
    if approval.snapshot.manifest['workflow']['submitted_by']!=user.pk: raise Forbidden('仅送审人可撤回或取消')
    if Release.objects.filter(snapshot_id=approval.snapshot_id).exists():
        raise Conflict('该快照已正式发布，不能撤回。请按新修订或作废流程处理')
    if approval.status not in {'REVIEW','APPROVAL','APPROVED'}: raise Conflict('流程已结束')
    rev=active_revision(doc)
    if rev.head_id!=approval.snapshot.iteration_id or rev.status!=('APPROVED' if approval.status=='APPROVED' else 'REVIEW'):
        raise Conflict('送审版本已变化，请刷新后核对')
    if not reason.strip(): raise ValueError('撤回或取消原因必填')
    approval.status='CANCELLED';approval.save(update_fields=['status'])
    rev.status='DRAFT';rev.save(update_fields=['status'])
    doc.version+=1;doc.save(update_fields=['version'])
    audit(user,'approval.withdraw',doc.pk,snapshot=str(approval.snapshot_id),reason=reason)

def independent_publisher(user,approval):
    from .flow_assignments import participants
    from .approval_policy import participant_ids
    iteration=approval.snapshot.iteration
    return user.pk not in participants('document',approval)|participant_ids(approval)|{iteration.author_id,
        iteration.revision.document.created_by_id,approval.snapshot.manifest['workflow']['submitted_by']}


@transaction.atomic
def publish(user,approval_id,change_id=None):
    approval=Approval.objects.select_related('snapshot__iteration__revision').get(pk=approval_id)
    doc=Document.objects.select_for_update().get(pk=approval.snapshot.iteration.revision.document_id)
    require(user,'publish',doc)
    approval.refresh_from_db()
    grouped(approval,change_id)
    existing=Release.objects.filter(snapshot=approval.snapshot).first()
    if existing: return existing
    if not independent_publisher(user,approval):raise Conflict('编制、审核或批准人员不能发布自己参与的快照，请由独立文控处理')
    if approval.status!='APPROVED': raise Conflict('必须完成指定快照的两级审批')
    if change_id is None:
        from .approval_policy import available,publish_gate
        if available(approval):publish_gate(approval)
    snap=approval.snapshot;rev=snap.iteration.revision
    if rev.status!='APPROVED' or rev.head_id!=snap.iteration_id: raise Conflict('当前工作版本与批准快照不一致')
    if snap.sha256!=hashlib.sha256(canonical(snap.manifest)).hexdigest(): raise Conflict('快照摘要不一致')
    if (str(doc.current_release_id) if doc.current_release_id else None)!=snap.manifest['expected_current_release']:
        raise Conflict('生效基线已改变，不能发布过期审批')
    from .flow_assignments import actors
    reviewer,approver=actors('document',approval)
    for actor,action in [(reviewer,'review'),(approver,'approve')]:
        if not all(can(actor,item,doc) for item in [action,'view','preview']): raise Conflict('审批人账号或权限已失效，需重新送审')
    # Recheck every original and selected preview, including actual bytes, immediately before pointer switch.
    current=snapshot_manifest(doc,snap.iteration,snap.manifest.get('engineering',{}).get('assembly_ids',()))
    if current['items']!=snap.manifest['items']: raise Conflict('批准文件集合发生变化')
    manifest_blob=store(io.BytesIO(canonical({'snapshot_id':str(snap.pk),'snapshot_hash':snap.sha256,'content':snap.manifest})))
    previous=doc.current_release
    if change_id is None and available(approval):
        publish_gate(approval)
    release=Release.objects.create(snapshot=snap,revision=rev,actor=user,previous=previous,manifest_blob=manifest_blob)
    if previous and previous.revision.status=='RELEASED':
        previous.revision.status='SUPERSEDED';previous.revision.save(update_fields=['status'])
    rev.status='RELEASED';rev.save(update_fields=['status'])
    doc.current_release=release;doc.version+=1;doc.save(update_fields=['current_release','version'])
    audit(user,'release.publish',doc.pk,release=str(release.pk),snapshot=str(snap.pk),sha256=snap.sha256)
    from .document_notices import record
    record(user,release,'RELEASED')
    return release

@transaction.atomic
def new_revision(user,doc_id,version,reason):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    require(user,'edit',doc);expected(doc,version)
    old=active_revision(doc)
    if old.status not in {'RELEASED','VOID'}: raise Conflict('已有活动工作修订')
    if not reason.strip(): raise ValueError('请填写变更原因')
    n=old.number+1
    label=''; v=n
    while v: v,rem=divmod(v-1,26);label=chr(65+rem)+label
    rev=Revision.objects.create(document=doc,number=n,label=label)
    doc.version+=1;doc.save(update_fields=['version'])
    audit(user,'revision.create',doc.pk,revision=label,reason=reason)
    return rev

@transaction.atomic
def import_manifest(user,key,rows,commit=False,receipt=None):
    if not isinstance(rows,list) or not 1<=len(rows)<=100:raise ValueError('每批限 1—100 条主档清单')
    if not isinstance(key,str) or not key.strip() or len(key)>100 or '\x00' in key:
        raise ValueError('请提供不超过 100 字的稳定批次号')
    digest=hashlib.sha256(canonical(rows)).hexdigest()
    binding=[user.pk,key,digest]
    salt='edm.legacy-import.v1'
    old=ImportBatch.objects.filter(key=key).first()
    if old:
        if old.digest!=digest or old.actor_id!=user.pk:raise Conflict('批次号已使用，内容或操作者不一致')
        for scope in {int(row['scope_id']) for row in rows}:
            require(user,'create',scope=Scope.objects.get(pk=scope))
        return {'existing':True,'items':old.result,'errors':[]}
    errors=[];seen=set();clean=[]
    for i,row in enumerate(rows,1):
        try:
            if not isinstance(row,dict):raise ValueError('行须为对象')
            raw_scope=row.get('scope_id')
            if not str(raw_scope).isascii() or not str(raw_scope).isdecimal() or len(str(raw_scope))>19 or not 0<int(raw_scope)<2**63:
                raise ValueError('请选择可建档的资料区')
            scope=Scope.objects.filter(pk=int(raw_scope)).first()
            if not scope or not can(user,'create',scope=scope):
                raise ValueError('资料区不存在或无权建档，请重新选择')
            owner=str(row.get('owner_id') or user.profile.company_id)
            if owner!=str(user.profile.company_id) or scope.company_id and scope.company_id!=user.profile.company_id:
                raise ValueError('请核对资料区和归属公司')
            values={}
            for field,label,limit,default in (
                ('namespace','命名空间',40,'LEGACY'),('code','图号',100,''),('title','名称',200,''),
                ('source_path','历史来源路径',None,''),('category','分类',80,'机械零件')):
                value=row.get(field,default)
                if not isinstance(value,str) or not value.strip() or '\x00' in value:
                    raise ValueError(f'{label}须为非空文本')
                clean_value=value.strip() if field in ('namespace','code','title') else value
                if limit and len(clean_value)>limit:
                    raise ValueError(f'{label}超过 {limit} 字，请核对原值')
                values[field]=clean_value
            namespace,code=values['namespace'],values['code']
            if '\x00' in legacy_identifier(row.get('legacy_code','')):
                raise ValueError('旧图号含无效字符')
            pair=(namespace,code)
            if pair in seen or Document.objects.filter(namespace=namespace,code=code).exists():raise ValueError('命名空间内重复编号')
            seen.add(pair)
            clean.append((i,scope,{**row,**values}))
        except (ValueError,KeyError,TypeError,Scope.DoesNotExist) as exc:errors.append({'row':i,'error':str(exc)})
    if errors or not commit:
        return {'existing':False,'items':[{'row':i,'code':r['code'],'title':r['title'],'verification':'UNVERIFIED'} for i,_,r in clean],
                'errors':errors,'receipt':None if errors else signing.dumps(binding,salt=salt)}
    try:
        if not isinstance(receipt,str) or signing.loads(receipt,salt=salt,max_age=900)!=binding:
            raise signing.BadSignature()
    except signing.BadSignature:
        raise Conflict('预演已过期或清单、批次、操作者已变化，请重新预演') from None
    batch=ImportBatch.objects.create(key=key,digest=digest,actor=user)
    result=[]
    for _,scope,row in clean:
        doc=create_document(user,scope,row)
        doc.origin={'batch':key,'source_path':str(row['source_path']),'original_code':row['code']}
        doc.verification='UNVERIFIED';doc.save(update_fields=['origin','verification'])
        result.append({'id':str(doc.pk),'code':doc.code,'verification':doc.verification})
    batch.result=result;batch.save(update_fields=['result']);audit(user,'import.commit',batch.pk,key=key,count=len(result),digest=digest)
    return {'existing':False,'items':result,'errors':[]}

@transaction.atomic
def verify_origin(user,doc_id,reason):
    doc=Document.objects.select_for_update().get(pk=doc_id);require(user,'review',doc)
    if doc.verification!='UNVERIFIED':raise Conflict('此主档无需历史来源核验')
    if not reason.strip():raise ValueError('请填写来源核验依据')
    doc.verification='VERIFIED';doc.version+=1;doc.save(update_fields=['verification','version'])
    audit(user,'import.verify',doc.pk,reason=reason,origin=doc.origin)

@transaction.atomic
def request_void(user,doc_id,approver_id,reason,version=None,release_id=None):
    doc=Document.objects.select_for_update().get(pk=doc_id);require(user,'void',doc)
    if version is not None:expected(doc,version)
    if release_id is not None and str(release_id)!=str(doc.current_release_id):raise Conflict('当前正式版已改变，请刷新后核对作废对象')
    if not doc.current_release_id or doc.current_release.revision.status!='RELEASED':raise Conflict('仅当前正式版可申请作废')
    approver=User.objects.get(pk=approver_id)
    if approver.pk==user.pk or not all(can(approver,a,doc) for a in ['approve','view','preview']):raise ValueError('须指定具有本范围批准与查阅权限的其他人员')
    from .configuration import text
    from .void_flows import readable
    reason=text(reason,'作废原因',500)
    if VoidRequest.objects.filter(release=doc.current_release,status='PENDING').exists():raise Conflict('当前正式版已有作废申请')
    obj=VoidRequest.objects.create(release=doc.current_release,requester=user,approver=approver,reason=reason[:500])
    readable(user,'document_void',obj);readable(approver,'document_void',obj)
    audit(user,'void.request',doc.pk,request=obj.pk,release=str(obj.release_id),reason=reason[:500]);return obj

@transaction.atomic
def decide_void(user,request_id,approve,comment):
    from . import void_flows
    from .configuration import text
    from .models import DocumentVoidDecision
    if not isinstance(approve,bool):raise ValueError('请明确通过或驳回作废')
    comment=text(comment,'作废处理意见',500)
    obj=void_flows.load('document_void',request_id,True);doc=void_flows.target('document_void',obj)
    void_flows.readable(user,'document_void',obj);require(user,'approve',doc)
    if void_flows.assignee(obj).pk!=user.pk:raise Forbidden('不是当前指派批准人')
    old=DocumentVoidDecision.objects.filter(request=obj).first()
    if old:
        if old.actor_id==user.pk and old.approve==approve and old.comment==comment:return obj
        raise Conflict('作废决定不能改写')
    if obj.status!='PENDING':raise Conflict('此作废申请已处理；历史意见请查审计记录')
    if approve:
        if not void_flows.current('document_void',obj):raise Conflict('当前正式版已改变，请驳回旧申请后重新评估')
        if not void_flows.eligible(obj.requester,'document_void',obj,'void'):raise Conflict('发起人作废权限已失效')
    DocumentVoidDecision.objects.create(request=obj,actor=user,approve=approve,comment=comment,source_hash=obj.release.snapshot.sha256)
    if approve:
        rev=obj.release.revision;rev.status='VOID';rev.save(update_fields=['status'])
        doc.version+=1;doc.save(update_fields=['version'])
    obj.status='APPROVED' if approve else 'REJECTED';obj.save(update_fields=['status'])
    if approve:
        from .document_notices import record
        record(user,obj.release,'VOID')
    audit(user,'void.decide',doc.pk,request=obj.pk,approved=approve,comment=comment)
    return obj
