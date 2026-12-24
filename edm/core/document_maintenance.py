"""Correct work-in-progress metadata without changing any existing iteration."""
from django.db import transaction
from django.utils import timezone
from .models import Document
from .services import require, expected, active_revision, checkin, audit, Conflict
from .configuration import text


@transaction.atomic
def amend(user, doc_id, data,*,title_evidence=None):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    require(user,'view',doc);require(user,'edit',doc);expected(doc,data.get('version'))
    revision=active_revision(doc)
    if revision.status!='DRAFT' or doc.verification=='IMPORT_RETRACTED':
        raise Conflict('仅能修改活动草稿；请先建立新修订')
    if doc.lock_owner_id!=user.pk or str(doc.lock_token)!=str(data.get('token')) or not doc.lock_until or doc.lock_until<=timezone.now():
        raise Conflict('请先检出当前草稿，过期凭据不能修改资料')
    if set(data)-{'version','token','title','category','attributes','reason'}:
        raise ValueError('仅允许维护名称、分类和对应技术属性；编号与归属保持不变')
    reason=text(data.get('reason',''),'维护原因',500)
    before={'title':doc.title,'category':doc.category}
    doc.title=text(data.get('title',''),'名称',200)
    doc.category=text(data.get('category',''),'分类',80)
    doc.save(update_fields=['title','category'])
    if revision.head_id:
        old=revision.head
        prepared=[(a.blob,a.path,a.role,a.pairing_note) for a in old.attachments.select_related('blob').order_by('path')]
        if not prepared:raise Conflict('当前工作内容没有附件，请先完整检入')
        attributes=data.get('attributes',old.metadata.get('attributes',{}))
        doc=checkin(user,doc.pk,doc.version,data['token'],prepared,reason,{'attributes':attributes},title_evidence=title_evidence)
        # Copy successful, exact-source renditions; no bytes or old records are changed.
        new=active_revision(doc).head
        from .worker import reusable_result
        old_files={a.path:a for a in old.attachments.select_related('blob','preview__output')}
        for attachment in new.attachments.select_related('blob','preview'):
            source=getattr(old_files[attachment.path],'preview',None)
            target=getattr(attachment,'preview',None)
            if (target and target.status=='PENDING' and target.source_hash==attachment.blob.sha256 and
                    reusable_result(source,user,doc,attachment.blob,target.converter)):
                target.status='SUCCESS'
                target.output=source.output
                target.tree=source.tree
                target.reused=True
                target.finished_at=timezone.now()
                target.save()
                audit(user,'preview.success',doc.pk,job=target.pk,source_hash=target.source_hash,
                      output_hash=target.output.sha256,method='unchanged-attributes',attempt=0)
        iteration_id=str(new.pk)
    else:
        doc.lock_owner=None;doc.lock_token=None;doc.lock_until=None;doc.version+=1;doc.save()
        iteration_id=None
    audit(user,'document.metadata.amend',doc.pk,before=before,after={'title':doc.title,'category':doc.category},iteration=iteration_id,reason=reason)
    return {'version':doc.version,'iteration_id':iteration_id}
