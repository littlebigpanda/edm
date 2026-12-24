"""Build an explicitly confirmed new packet from uploads and selected immutable files."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .access import visible_iteration, document_actions
from .document_bundles import actor
from .models import Document
from .services import active_revision, expected, checkin, audit, Conflict, Forbidden
from .storage import validate_path


def source_for(doc):
    revision=active_revision(doc)
    if revision.status!='DRAFT':raise Conflict('只有工作草稿可以选择沿用附件')
    if revision.head_id:return revision.head
    if doc.current_release_id and doc.current_release.revision.status=='RELEASED':
        return doc.current_release.snapshot.iteration
    return None


def validate_selection(user,doc,selection):
    if not isinstance(selection,dict) or set(selection)!={'source','keep','omit','confirmed'} or selection['confirmed'] is not True:
        raise ValueError('请明确核对附件保留清单')
    if not {'view','edit','download'}<=document_actions(user,doc):raise Forbidden()
    source=source_for(doc)
    if not source or str(source.pk)!=selection['source'] or not visible_iteration(user,source):
        raise Conflict('来源迭代已变化，请重新核对')
    keep,omit=selection['keep'],selection['omit']
    if not isinstance(keep,list) or not isinstance(omit,list) or not keep or len(keep)+len(omit)>20:
        raise ValueError('请逐份选择当前来源中要沿用的附件')
    rows=list(source.attachments.select_related('blob').order_by('path','pk'))
    chosen={}
    for item in keep:
        if not isinstance(item,dict) or set(item)!={'id','sha256'} or not isinstance(item['id'],str) or not isinstance(item['sha256'],str):
            raise ValueError('沿用的附件必须绑定文件标识和校验值')
        chosen[item['id']]=item['sha256']
    if (not all(isinstance(key,str) for key in omit) or len(chosen)!=len(keep) or
            len(keep)+len(omit)!=len(rows) or set(chosen)|set(omit)!={str(f.pk) for f in rows}):
        raise Conflict('来源文件有遗漏、重复或已变化，请重新核对全部附件')
    from edm.engineering.models import DependencyManifest
    if (source.metadata.get('cad_sources') or any(f.name.lower().endswith(('.sldasm','.zip')) for f in rows) or
            DependencyManifest.objects.filter(root_attachment__iteration=source).exists()):
        raise ValueError('装配、压缩包或含 CAD 核验来源的资料请重新提交完整附件并核对引用')
    retained=[]
    for f in rows:
        if str(f.pk) not in chosen:continue
        if f.blob.sha256!=chosen[str(f.pk)]:raise Conflict('原件校验值已变化，请重新核对')
        if f.role in {'pdf','step'} and not f.pairing_note.strip():
            raise ValueError('配套文件缺少对应说明，请重新上传并核对')
        retained.append((f.blob,validate_path(f.path),f.role,f.pairing_note))
    return source,retained


def check_packet(retained,added):
    if not added or len(added)+len(retained)>20:
        raise ValueError('请至少上传一份新文件，合并后最多 20 份附件')
    if sum(size for size,path in added)+sum(blob.size for blob,*_ in retained)>settings.MAX_PACKET_BYTES:
        raise ValueError('合并后的完整附件超过普通检入限额，请使用完整附件续传')
    paths=set()
    for path in [row[1] for row in retained]+[row[1] for row in added]:
        key=validate_path(path).casefold()
        if any(p==key or p.startswith(key+'/') or key.startswith(p+'/') for p in paths):
            raise ValueError('沿用或上传的文件路径重复或与目录冲突，请先移除冲突的选择')
        paths.add(key)


@transaction.atomic
def commit(user,doc_id,version,token,prepared,reason,attributes,selection):
    doc=Document.objects.select_for_update().get(pk=doc_id)
    expected(doc,version)
    if doc.lock_owner_id!=user.pk or str(doc.lock_token)!=token or not doc.lock_until or doc.lock_until<=timezone.now():
        raise Conflict('检出凭据已失效，请保留本地文件并重新检出')
    user=actor(user)
    source,retained=validate_selection(user,doc,selection)
    check_packet(retained,[(blob.size,path) for blob,path,*_ in prepared])
    result=checkin(user,doc.pk,version,token,[*prepared,*retained],reason,metadata={'attributes':attributes})
    created=active_revision(result).head
    audit(user,'attachment.reuse',doc.pk,source=str(source.pk),iteration=str(created.pk),
          retained=sorted(row['id'] for row in selection['keep']),omitted=sorted(selection['omit']),uploaded=len(prepared))
    fresh=actor(user)
    if not {'view','edit','download'}<=document_actions(fresh,Document.objects.get(pk=doc.pk)):
        raise Forbidden()
    return result
