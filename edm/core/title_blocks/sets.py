"""Fixed source registration, isolated sheet slots and authority of a drawing set."""
from hashlib import sha256
from uuid import uuid4

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q, Sum

from .. import access
from ..models import Attachment, TitleCapture, TitleReview, TitleSet, TitleSetFile, TitleSetRecord
from ..services import Conflict, Forbidden, audit, active_revision
from ..storage import store, verify, validate_path
from . import set_checks, standards
from .schema import DEFAULT_CONFIG, number
from .service import (FILE_RELS, authorize_file, clean_text, editor, file_limit, identifier,
                      intake_scopes, object_data, validate_file)
from .standards import digest

MAX_FILES = 20
MAX_BYTES = 200*1024**2
SOURCE_RELS = ('source', 'intake', 'attachment__blob', 'attachment__iteration__revision__document__scope')


def request_key(user, data):
    key = identifier(object_data(data).get('key'))
    with connection.cursor() as cursor:
        stamp = int.from_bytes(sha256(f'title-set:{user.pk}:{key}'.encode()).digest()[:8], 'big', signed=True)
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [stamp])
    return key


def verify_source(source):
    try:
        verify(source)
    except (ValueError, OSError):
        raise Conflict('原件或核对图校验失败，请联系管理员核查文件库') from None


def check_source(user, batch, source, *, current=False):
    if (source.source_hash != source.source.sha256 or source.batch_id != batch.pk or source.excluded):
        raise Forbidden()
    if source.attachment_id:
        attachment = source.attachment
        doc = authorize_file(user, attachment, current=False)
        if doc.scope_id != batch.scope_id or source.source_id != attachment.blob_id or source.filename != attachment.name:
            raise Forbidden()
        if current and not is_current(source):
            raise Conflict('有引用的图纸草稿已换版或冻结')
    children=[]
    if batch.status=='SEALED' and not source.attachment_id:
        # A mixed batch may have one book plus intact single-code files. Protect both on re-open.
        children=list(Attachment.objects.filter(Q(page_origins__source_capture__batch_source=source)|
                        Q(title_reviews__capture__batch_source=source))
                       .select_related(*FILE_RELS).distinct())
        for child in children:
            if authorize_file(user,child,current=False).scope_id!=batch.scope_id:raise Forbidden()
    source._derived_files=children
    if source.intake_id:
        job = source.intake
        if (job.batch_source_id or job.attachment_id or job.requested_by_id != user.pk
            or job.intake_scope_id != batch.scope_id or job.source_id != source.source_id or job.filename != source.filename):
            raise Forbidden()
        if job.status in ('ACCEPTED','DISMISSED'):
            if job.status == 'DISMISSED':
                raise Forbidden()
            review = job.reviews.select_related('attachment__iteration__revision__document__scope').order_by('-created_at').first()
            if not review:
                review=TitleReview.objects.filter(capture__batch_source=source).select_related(
                    'attachment__iteration__revision__document__scope').first()
            if not review and not children:
                raise Forbidden()
            if review:authorize_file(user, review.attachment, current=False)
            if current:
                raise Conflict('原待建档任务已经完成，请移出后重新选取')
    return source


def is_current(source):
    if source.attachment_id:
        it = source.attachment.iteration
        rev = it.revision
        return rev.status=='DRAFT' and rev.head_id==it.pk and active_revision(rev.document).pk==rev.pk
    return not source.intake_id or source.intake.status not in ('ACCEPTED','DISMISSED')


def authorize_capture(user, job):
    source = job.batch_source
    batch = source.batch
    if (batch.owner_id != user.pk or batch.company_id != user.profile.company_id
            or job.requested_by_id != user.pk or batch.scope_id not in intake_scopes(user)
            or batch.scope_id != job.intake_scope_id or source.source_id != job.source_id
            or source.source_hash != job.source_hash or source.filename != job.filename
            or job.page > max(1,source.pages)):
        raise Forbidden()
    check_source(user,batch,source,current=batch.status!='SEALED')
    return job


def open_set(user, pk, *, lock=False):
    user = editor(user)
    entries = TitleSet.objects.select_related('scope').filter(
        owner=user, company_id=user.profile.company_id, scope_id__in=intake_scopes(user))
    if lock:
        entries = entries.select_for_update(of=('self',))
    batch = entries.get(pk=identifier(pk))
    sources = list(batch.files.filter(excluded=False).select_related(*SOURCE_RELS).order_by('position'))
    for source in sources:
        check_source(user,batch,source)
    return user, batch, sources


def slot_config(config):
    if config.get('match'):
        return {**DEFAULT_CONFIG, 'match': True}
    return config


def slot(source, page, config):
    batch = source.batch
    return TitleCapture(batch_source=source, source=source.source, source_hash=source.source_hash,
                        filename=source.filename, page=page, intake_scope_id=batch.scope_id,
                        requested_by_id=batch.owner_id, intake_key=uuid4(), config=slot_config(config))


def expand(job, count):
    """Worker holds the set lock. Count the original once, including a failed first layout."""
    source = job.batch_source
    if type(count) is not int or not 1 <= count <= 300:
        return 'limit'
    if source.pages:
        return '' if count == source.pages else 'source'
    if job.page != 1:
        return 'source'
    rest = source.batch.files.exclude(pk=source.pk).filter(excluded=False)
    reserved = (rest.aggregate(n=Sum('pages'))['n'] or 0) + rest.filter(pages=0).count()
    if count + reserved > set_checks.MAX_PAGES:
        return 'set_limit'
    source.pages = count
    source.save(update_fields=['pages'])
    if count > 1:
        TitleCapture.objects.bulk_create([slot(source,p,job.config) for p in range(2,count+1)], batch_size=50)
    return ''


def event_digest(batch_id, version, owner, kind, capture, generation, reason, payload):
    return digest([str(batch_id), version, owner, kind, str(capture or ''), str(generation or ''), reason, payload])


def record(batch, user, kind, key, request_hash, reason, payload, *, capture=None):
    if kind!='START':
        batch.version += 1
        batch.save(update_fields=['version','status','rules','updated'])
    generation = capture.generation if capture else None
    proof = event_digest(batch.pk,batch.version,user.pk,kind,capture.pk if capture else None,generation,reason,payload)
    event = TitleSetRecord.objects.create(batch=batch,number=batch.version,actor=user,kind=kind,key=key,
        request_hash=request_hash,reason=reason,payload=payload,sha256=proof,capture=capture,generation=generation)
    audit(user,'title.set.'+kind.lower(),batch.pk,number=event.number,record=event.pk,sha256=proof)
    open_set(user,batch.pk)
    return receipt(event)


def receipt(event):
    return {'id':str(event.batch_id), 'version':event.number, 'operation':event.kind, 'proof':event.sha256,
            **({'documents':event.payload['documents']} if event.kind=='DRAFT' else {})}


def replay(user, key, fingerprint):
    prior = TitleSetRecord.objects.filter(actor=user,key=key).first()
    if prior:
        if prior.request_hash!=fingerprint:
            raise Conflict('请求编号已用于另一项操作，请刷新核对')
        user,_,_=open_set(user,prior.batch_id)
        if prior.kind=='DRAFT':
            ids={item['id'] for item in prior.payload['documents']}
            if access.visible_documents(user).filter(pk__in=ids).count()!=len(ids):raise Forbidden()
        return receipt(prior)


def version_check(batch, data):
    if type(data.get('version')) is not int or data['version']!=batch.version:
        raise Conflict('套内记录已变化，请重新载入后核对')
    if batch.status=='SEALED':
        raise Conflict('已确认的成套记录不可修改')


def request_details(data, files):
    if not isinstance(data,dict) or not isinstance(data.get('sources',[]),list):
        raise ValueError('请检查成套清单')
    refs = data.get('sources',[])
    if not 1 <= len(files)+len(refs) <= MAX_FILES:
        raise ValueError('每批请选择 1 至 20 份原件')
    if sum(file.size for file in files) > min(MAX_BYTES,settings.MAX_PACKET_BYTES):
        raise ValueError('成套原件总量不得超过 200 MiB')
    uploads = []
    for file in files:
        name = validate_path(file.name)
        if '/' in name:
            raise ValueError('请保留原文件名')
        validate_file(name,file.size)
        value=sha256()
        for chunk in file.chunks():
            value.update(chunk)
        file.seek(0)
        uploads.append((name,file.size,value.hexdigest()))
    return uploads


def resolve_inputs(user,batch,refs,files,uploads):
    refs_resolved = []
    seen = set()
    for ref in refs:
        if set(object_data(ref)) not in ({'attachment'}, {'intake'}):
            raise ValueError('请选择现有草稿附件或本人待建档原件')
        field, raw = next(iter(ref.items()))
        pk = identifier(raw)
        if (field,pk) in seen:
            raise ValueError('同一份原件只需选择一次，系统将读取全部页')
        seen.add((field,pk))
        if field=='attachment':
            item=Attachment.objects.select_related(*FILE_RELS).get(pk=pk)
            doc=authorize_file(user,item)
            if doc.scope_id!=batch.scope_id:
                raise Forbidden()
            blob=item.blob
            filename=item.name
        else:
            item=TitleCapture.objects.select_related('source').get(pk=pk,requested_by=user,attachment=None,
                intake_scope=batch.scope,batch_source=None)
            if item.status in ('DISMISSED','ACCEPTED'):
                raise Conflict('待建档任务已结束')
            blob=item.source
            filename=item.filename
        validate_file(filename,blob.size)
        verify_source(blob)
        refs_resolved.append((blob,filename,{field:item}))
    for upload, (name,size,expected) in zip(files,uploads):
        blob=store(upload,max_bytes=file_limit(name))
        if blob.size != size or blob.sha256 != expected:
            raise Conflict('上传内容发生变化，未建立成套识别任务')
        refs_resolved.append((blob,name,{}))
    return refs_resolved


def addition_config(user,batch,choice):
    if choice is not None:
        return standards.resolve(user,batch.scope_id,choice)
    pinned=batch.config
    if pinned.get('match'):
        selection={'kind':'smart'} if pinned.get('smart') else {'kind':'match','vendor':pinned.get('vendor','')}
    elif 'standard' in pinned or 'personal' in pinned:
        kind='standard' if 'standard' in pinned else 'personal'
        selection={'kind':kind,'id':pinned[kind]['id'],'version':pinned[kind]['version']}
    else:
        return pinned
    from django.core.exceptions import ObjectDoesNotExist
    try:
        if standards.resolve(user,batch.scope_id,selection,allow_match=True)==pinned:
            return pinned
    except (ObjectDoesNotExist,ValueError):
        pass
    raise Conflict('原模板已更改或停用，请为补件明确选择自动定位或可用模板')


@transaction.atomic
def register(user, data, files=(), pk=None):
    user=editor(user)
    base={'key','sources'}
    allowed=base|({'version','reason','template'} if pk else {'name','rules','template','scope'})
    if set(object_data(data))-allowed:
        raise ValueError('成套识别参数无效')
    uploads=request_details(data,files)
    key=request_key(user,data)
    fingerprint=digest([str(pk or ''),data,uploads])
    previous=replay(user,key,fingerprint)
    if previous:
        return previous
    if pk:
        user,batch,sources=open_set(user,pk,lock=True)
        version_check(batch,data)
        reason=clean_text(data.get('reason'),'补件依据',500)
        config=addition_config(user,batch,data.get('template'))
        kind='ADD'
    else:
        where=number(data.get('scope'),1,2147483647,'资料区')
        if where not in intake_scopes(user):
            raise Forbidden()
        config=standards.resolve(user,where,data.get('template',{'kind':'auto'}),allow_match=True)
        batch=TitleSet.objects.create(name=clean_text(data.get('name'),'套图名称',120),company_id=user.profile.company_id,
               owner=user,scope_id=where,config=config,rules=set_checks.rules(data.get('rules',{})))
        sources=[]
        kind='START'
        reason='登记成套识别原件'
    first=(batch.files.order_by('-position').values_list('position',flat=True).first() or 0)+1
    amount=len(files)+len(data.get('sources',[]))
    if len(sources)+amount>MAX_FILES or first+amount>101:
        raise ValueError('每套最多同时保留 20 份原件，累计补件上限 100 份')
    if sum(max(1,s.pages) for s in sources)+amount>set_checks.MAX_PAGES:
        raise ValueError('每套最多识别 500 页，请拆分或移出不需要的文件')
    resolved=resolve_inputs(user,batch,data.get('sources',[]),files,uploads)
    if sum(s.source.size for s in sources)+sum(blob.size for blob,_,_ in resolved)>min(MAX_BYTES,settings.MAX_PACKET_BYTES):
        raise ValueError('每套原件总量不得超过 200 MiB')
    created=[]
    for offset,(blob,name,extra) in enumerate(resolved):
        item=TitleSetFile.objects.create(batch=batch,position=first+offset,source=blob,
            source_hash=blob.sha256,filename=name,**extra)
        created.append(item)
    TitleCapture.objects.bulk_create([slot(s,1,config) for s in created])
    if pk:
        if addition_config(user,batch,data.get('template'))!=config:raise Conflict('补件模板已变化')
    else:
        if standards.resolve(user,batch.scope_id,data.get('template',{'kind':'auto'}),allow_match=True)!=batch.config:
            raise Conflict('企业模板已变化，请刷新后重新选择')
    payload={'config':config,'files':[{'id':str(s.pk),'position':s.position,'sha256':s.source_hash,'name':s.filename,
                       'attachment':str(s.attachment_id or ''),'intake':str(s.intake_id or '')} for s in created]}
    if not pk:
        payload.update(name=batch.name,scope=batch.scope_id,company=batch.company_id,
                       rules=batch.rules,config=batch.config)
    return record(batch,user,kind,key,fingerprint,reason,payload)
