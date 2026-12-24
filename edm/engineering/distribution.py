"""Authenticated controlled PDF copies; original PDFs are never edited."""
import io,math,uuid
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from edm.core.models import Document, Release as DocumentRelease,Iteration as DocumentIteration
from edm.core.document_bundles import actor as fresh_actor
from . import distribution_state as lifecycle
from edm.core.access import document_actions,visible_iteration as doc_visible
from edm.core.services import audit,Forbidden,Conflict
from edm.core.storage import verify,path_for,store
from .models import Distribution,DistributionRecipient,Receipt,ControlledCopy,EngineeringRelease
from .catalog import text
from .workflow import permitted
from .access import checked_read


def check_drawing(user,action,doc):
    # Cache is scoped by read_permissions(), never shared by two reads or requests.
    return action in checked_read(('distribution-doc',user.pk,doc.pk),lambda:document_actions(user,doc))

def iterations(distribution):
    if distribution.document_release_id:return [distribution.document_release.snapshot.iteration]
    return [DocumentIteration.objects.get(pk=entry['iteration_id']) for entry in distribution.engineering_release.snapshot.manifest['referenced_documents']]

def issuer(user,distribution):
    if distribution.document_release_id:
        if not check_drawing(user,'publish',distribution.document_release.revision.document):raise Forbidden()
    else:permitted(user,distribution.engineering_release.snapshot.change,'publish')

def metadata_access(user,distribution):
    """Receipt tracking may describe old releases, but never grants file access."""
    if not user.is_authenticated or not user.is_active:raise Forbidden()
    if distribution.engineering_release_id:
        change=distribution.engineering_release.snapshot.change
        permitted(user,change,'view');permitted(user,change,'preview')
    sources=iterations(distribution)
    if not sources:raise Forbidden()
    for iteration in sources:
        doc=iteration.revision.document
        if doc.verification=='IMPORT_RETRACTED' or not check_drawing(user,'view',doc) or not check_drawing(user,'preview',doc):raise Forbidden()
    return sources

def files_for(user,distribution,delivery=True,*,verify_bytes=True):
    if delivery and (distribution.status!='ACTIVE' or (distribution.expires and distribution.expires<=timezone.now())):raise Conflict('此分发已回收、撤销或到期')
    result=[]
    for iteration in metadata_access(user,distribution):
        doc=iteration.revision.document
        if iteration.revision.status not in {'RELEASED','SUPERSEDED'}:raise Conflict('分发包含已作废或未发布的文件')
        if not doc_visible(user,iteration,permission_check=check_drawing) or not check_drawing(user,'preview',doc) or not (check_drawing(user,'download_pdf',doc) or check_drawing(user,'download',doc)):raise Forbidden()
        if delivery and distribution.document_release_id:
            lifecycle.require_open(distribution)
        pdfs=getattr(iteration,'distribution_pdfs',None) if not verify_bytes else None
        if pdfs is None:
            pdfs=iteration.attachments.select_related('blob').filter(role='pdf').order_by('path','pk')
        for file in pdfs:
            if verify_bytes:verify(file.blob)
            result.append(file)
    if not result:raise ValueError('此基线没有可分发的正式 PDF')
    return result

def receiver_restriction(user, doc):
    if not user.is_active:
        return '账号已停用'
    if not hasattr(user, 'profile') or user.profile.must_change_password:
        return '账号尚未就绪'
    actions = document_actions(user, doc)
    if not {'view', 'preview'} <= actions or not {'download_pdf', 'download'} & actions:
        return '缺少当前图纸查阅或下载权限'
    return ''


def recipient(user,distribution):
    if not user.is_active or not distribution.recipients.filter(user=user).exists():raise Forbidden()

@transaction.atomic
def create_distribution(user,data):
    user=fresh_actor(user)
    doc=None
    if data.get('document_release_id'):
        doc_id=DocumentRelease.objects.values_list('revision__document_id',flat=True).get(pk=data['document_release_id'])
        Document.objects.select_for_update().get(pk=doc_id)
        doc=DocumentRelease.objects.select_related('revision__document').get(pk=data['document_release_id'])
    engineering=EngineeringRelease.objects.get(pk=data['engineering_release_id']) if data.get('engineering_release_id') else None
    if bool(doc)==bool(engineering):raise ValueError('请选择一个正式图纸基线或工程基线')
    expires=None
    if data.get('expires'):
        from django.utils.dateparse import parse_datetime
        expires=parse_datetime(data['expires'])
        if not expires or timezone.is_naive(expires) or expires<=timezone.now():raise ValueError('分发到期时间须为未来带时区时间')
    distribution=Distribution.objects.create(document_release=doc,engineering_release=engineering,title=text(data.get('title'),'分发标题',200),
        reason=text(data.get('reason'),'分发依据',1000),created_by=user,expires=expires)
    issuer(user,distribution)
    if doc:
        # A stale current selection must never silently become a historical issue.
        reference=data.get('reference_only',False)
        if type(reference) is not bool or reference!=(lifecycle.basis(distribution)=='REFERENCE'):
            raise Conflict('正式版已变化，请重新选择。历史参考件须单独确认')
    files_for(user,distribution)
    ids=data.get('recipient_ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(i) is not int or not 1<=i<=2147483647 for i in ids) or len(set(ids))!=len(ids):raise ValueError('请选择 1—100 个不重复接收账号')
    for pk in ids:
        actor=User.objects.get(pk=pk)
        if not actor.is_active:raise ValueError('接收账号已禁用')
        files_for(actor,distribution,verify_bytes=False);DistributionRecipient.objects.create(distribution=distribution,user=actor)
    audit(user,'distribution.create',distribution.pk,recipients=ids,document_release=str(doc.pk) if doc else None,
          engineering_release=str(engineering.pk) if engineering else None,**({'reference_only':reference} if doc else {}))
    if data.get('receive_due_on') not in (None,''):
        from .distribution_deadlines import change
        change(user,distribution.pk,{'stage':'RECEIVED','due_on':data['receive_due_on'],'expected_version':0,
            'key':str(uuid.uuid4()),'reason':'创建分发时设置签收期限'})
    user=fresh_actor(user)
    issuer(user,distribution)
    files_for(user,distribution,verify_bytes=False)
    for member in User.objects.filter(pk__in=ids):
        files_for(member,distribution,verify_bytes=False)
    return distribution

@transaction.atomic
def revoke_distribution(user,distribution_id,reason):
    distribution=lifecycle.locked(distribution_id);user=fresh_actor(user)
    issuer(user,distribution);reason=text(reason,'回收原因',1000)
    metadata_access(user,distribution)
    if distribution.status=='RECALLED':return distribution
    distribution.status='RECALLED';distribution.save(update_fields=['status'])
    user=fresh_actor(user);issuer(user,distribution);metadata_access(user,distribution)
    audit(user,'distribution.recall',distribution.pk,reason=reason,visible_to_recipients=True)
    return distribution

@transaction.atomic
def receipt(user,distribution_id,stage,comment):
    distribution=lifecycle.locked(distribution_id);user=fresh_actor(user);recipient(user,distribution)
    metadata_access(user,distribution)
    if stage not in {'RECEIVED','RETURNED'}:raise ValueError('签收类型无效')
    if stage=='RECEIVED':files_for(user,distribution)
    elif distribution.status!='RECALLED':raise Conflict('尚未发起回收')
    old=Receipt.objects.filter(distribution=distribution,actor=user,stage=stage).first()
    if old:return old
    result=Receipt.objects.create(distribution=distribution,actor=user,stage=stage,comment=text(comment,'签收或回收依据',500))
    user=fresh_actor(user);metadata_access(user,distribution)
    if stage=='RECEIVED':files_for(user,distribution,verify_bytes=False)
    audit(user,'distribution.receipt',distribution.pk,stage=stage,receipt=result.pk,comment=result.comment);return result

def remind(user,distribution_id,comment):
    # Internal compatibility entry; HTTP callers must supply a frozen stage/version/key.
    from .distribution_reminders import send
    from .distribution_deadlines import current
    value=Distribution.objects.get(pk=distribution_id)
    version,_=current(value.deadline_events.all())
    return send(user,distribution_id,{'comment':comment,'stage':'RETURNED' if value.status=='RECALLED' else 'RECEIVED',
        'expected_version':version,'key':str(uuid.uuid4())})


def watermarked_pdf(user,distribution,files,created_at,*,paper_serial=None,copy_id=None,origin=None):
    from pypdf import PdfReader,PdfWriter,PageObject,Transformation
    from reportlab.pdfgen import canvas
    writer=PdfWriter();manifest=[];pages=0
    header=None;fixed={}
    if distribution.document_release_id and copy_id:
        from .copy_label import header_for
        header,binding=header_for(distribution,copy_id,origin,paper_serial,user)
        fixed={'verification':binding,'release_id':str(distribution.document_release_id),
               'snapshot_sha256':distribution.document_release.snapshot.sha256}
    for file in files:
        reader=PdfReader(path_for(file.blob),strict=True)
        if reader.is_encrypted or not 1<=len(reader.pages)<=200:raise ValueError('受控副本仅支持未加密且每文件不超过 200 页的 PDF')
        manifest.append({'attachment_id':str(file.pk),'iteration_id':str(file.iteration_id),'sha256':file.blob.sha256,'path':file.path,'pages':len(reader.pages)})
        for number,original in enumerate(reader.pages,1):
            pages+=1
            if pages>500:raise ValueError('每批受控 PDF 最多 500 页')
            original.transfer_rotation_to_content();unit=float(original.get('/UserUnit',1));width=float(original.mediabox.width)*unit;height=float(original.mediabox.height)*unit
            if not math.isfinite(unit) or not 0<unit or not 180<=width<=20000 or not 20<=height<=20000:raise ValueError('PDF 页面大小或用户单位超出受控副本范围（宽度至少 180 pt）')
            # Add an external border at 1:1 content scale; no watermark overlays
            # dimensions or the original title block. Physical printing is a separate action.
            recipient_name=user.username.encode('ascii','backslashreplace').decode()[:100]
            top=f'CONTROLLED COPY | recipient {recipient_name} (user {user.pk}) | distribution {distribution.pk}'
            if paper_serial:top=f'PAPER COPY {paper_serial} | '+top
            bottom=f'SOURCE {file.blob.sha256} | {created_at.isoformat()} | page {number}/{len(reader.pages)}'
            from reportlab.pdfbase.pdfmetrics import stringWidth
            def wrapped(label):
                result=[];line=''
                for character in label:
                    if line and stringWidth(line+character,'Helvetica',8)>width:result.append(line);line=''
                    line+=character
                if line:result.append(line)
                return result
            top_lines=wrapped(top)
            bottom_lines=wrapped(bottom)
            if len(bottom_lines)>1:
                sha=file.blob.sha256
                bottom_lines=([f'SOURCE {sha}'] if stringWidth('SOURCE '+sha,'Helvetica',8)<=width else
                              ['SOURCE',sha[:32],sha[32:]])
                bottom_lines+=wrapped(f'{created_at.isoformat()} | page {number}/{len(reader.pages)}')
            top_margin=max(36,(len(top_lines)+1)*10)
            bottom_margin=max(36,(len(bottom_lines)+1)*10)
            if header:
                heading,top_margin=header(width)
                top_lines=[]
            page=PageObject.create_blank_page(width=width+36,height=height+top_margin+bottom_margin)
            transform=Transformation().translate(-float(original.mediabox.left),-float(original.mediabox.bottom)).scale(unit).translate(18,bottom_margin)
            page.merge_transformed_page(original,transform)
            if header:
                page.merge_transformed_page(heading,Transformation().translate(0,height+bottom_margin))
            overlay=io.BytesIO();drawing=canvas.Canvas(overlay,pagesize=(width+36,height+top_margin+bottom_margin),pageCompression=1)
            drawing.setFillColorRGB(.25,.3,.4);drawing.setFont('Helvetica',8)
            for index,line in enumerate(top_lines):drawing.drawString(18,height+bottom_margin+top_margin-15-index*10,line)
            for index,line in enumerate(bottom_lines):drawing.drawString(18,bottom_margin-14-index*10,line)
            drawing.showPage();drawing.save();overlay.seek(0);page.merge_page(PdfReader(overlay).pages[0]);writer.add_page(page)
    writer.add_metadata({'/Title':'Controlled engineering copy','/Subject':'Recipient-specific copy; original source files unchanged','/Author':'Ruite EDM'})
    output=io.BytesIO();writer.write(output);output.seek(0)
    return output,{**fixed,'schema':'rt.controlled-copy/1','distribution_id':str(distribution.pk),'recipient_id':user.pk,'recipient_username':user.username,
        'created_at':created_at.isoformat(),'files':manifest,'pages':pages,'content_scale':1,'horizontal_border_points':18,'vertical_border_min_points':36,
        'limitations':['expanded page border; choose suitable paper and actual-size printing','download records do not prove physical printing or destruction of offline copies']}

@transaction.atomic
def create_copy(user,distribution_id,purpose='READ',*,origin=None):
    distribution=lifecycle.locked(distribution_id);user=fresh_actor(user);recipient(user,distribution)
    if purpose not in {'READ','PRINT'}:raise ValueError('副本用途无效')
    files=files_for(user,distribution);copy_id=uuid.uuid4()
    output,manifest=watermarked_pdf(user,distribution,files,timezone.now(),copy_id=copy_id,origin=origin)
    blob=store(output)
    user=fresh_actor(user);files_for(user,distribution,verify_bytes=False)
    copy=ControlledCopy.objects.create(id=copy_id,distribution=distribution,actor=user,output=blob,manifest=manifest,purpose=purpose)
    audit(user,'distribution.print' if purpose=='PRINT' else 'distribution.copy',distribution.pk,copy=str(copy.pk),sha256=blob.sha256,pages=manifest['pages'])
    return copy

def copy_file(user,copy):
    if copy.actor_id!=user.pk:raise Forbidden()
    distribution=Distribution.objects.get(pk=copy.distribution_id)
    user=fresh_actor(user);recipient(user,distribution);files_for(user,distribution)
    if distribution.document_release_id:
        from .copy_verification import bound
        if not bound(copy,distribution,user.pk):raise Conflict('副本与原发布依据不一致，请联系文控')
    verify(copy.output)
    files_for(fresh_actor(user),Distribution.objects.get(pk=copy.distribution_id),verify_bytes=False)
    return path_for(copy.output)
