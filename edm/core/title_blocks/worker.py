"""Recoverable single-page jobs. No long transaction or web request around parsing."""
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import uuid
from contextlib import contextmanager

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from edm.processing import ATTEMPT_LIMIT, backoff, child_env
from ..gate import gate
from ..models import TitleCapture, TitleSet
from ..services import Conflict, Forbidden, audit
from ..storage import file_digest, path_for, store, verify
from .schema import FAILURES, FIELDS, VERSION
from .service import JOB_RELS, authorize, editor, file_limit


def timeout():
    return settings.EDM_PROCESSING.ocr+88


def lease_seconds():
    return timeout()+90


def engine():
    mode=settings.EDM_OCR_ENGINE+'-'+settings.EDM_OCR_LANGUAGE if settings.EDM_OCR_ENABLED else 'text'
    return (VERSION+'-'+mode)[:160]


def _fail(job,code):
    retry=code in ('timeout','io','interrupted') and job.attempts<ATTEMPT_LIMIT
    job.status='PENDING' if retry else 'FAILED'
    job.due_at=timezone.now()+timedelta(seconds=backoff(job.attempts)) if retry else None
    job.lease=None
    job.failure=code if code in FAILURES else 'invalid'
    job.save()
    audit(None,'title.read.failed',job.pk,code=job.failure,attempt=job.attempts,retry=retry)


def check(job,user):
    try:
        authorize(editor(user),job,internal=True)
    except (Forbidden,ObjectDoesNotExist):return 'access'
    except Conflict:return 'stale'
    if not 0<job.source.size<=file_limit(job.filename):return 'limit'
    if job.engine!=engine():return 'interrupted'
    return ''


@transaction.atomic
def claim(pk=None):
    now=timezone.now()
    jobs=TitleCapture.objects.filter(
        Q(status='PENDING',due_at=None) | Q(status__in=('PENDING','RUNNING'),due_at__lte=now)
    ).filter(Q(batch_source=None)|Q(batch_source__batch__status='OPEN',batch_source__excluded=False)
    ).select_for_update(of=('self',),skip_locked=True).select_related(*JOB_RELS,'batch_source__batch')
    if pk:jobs=jobs.filter(pk=pk)
    job=jobs.order_by('updated','id').first()
    if not job:return None
    if job.attempts>=ATTEMPT_LIMIT:
        _fail(job,'interrupted')
        return job
    job.status='RUNNING'
    job.engine=engine()
    job.failure=''
    job.attempts+=1
    job.lease=uuid.uuid4()
    job.due_at=now+timedelta(seconds=lease_seconds())
    job.save()
    return job


@contextmanager
def scratch():
    base=(settings.RUNTIME/'tmp').resolve()
    uid=uuid.uuid4().hex
    folder=base/uid
    if os.name=='nt':folder.mkdir()
    else:folder.mkdir(mode=0o700)
    try:yield folder
    finally:
        if folder.resolve().parent==base and folder.resolve().name==uid:
            shutil.rmtree(folder,ignore_errors=True)


def stop_child(p):
    if p.poll() is not None:return
    if os.name=='nt':
        import psutil
        try:children=psutil.Process(p.pid).children(recursive=True)
        except psutil.Error:children=[]
        for child in reversed(children):
            try:child.kill()
            except psutil.Error:pass
        p.kill()
    else:
        try:os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError:pass
    p.wait(timeout=10)


def run(job,folder):
    suffix=Path(job.filename).suffix.lower()
    target=folder/('source'+suffix)
    shutil.copyfile(path_for(job.source),target)
    if file_digest(target)!=job.source_hash:return 'source',None
    config=job.config
    if job.batch_source_id and config.get('match') is True:
        config=job.batch_source.batch.config
    request={'format':suffix,'config':config,'page':job.page,'attempt':job.attempts,
             'discover':bool(job.batch_source_id and job.page==1),
             'ocr_enabled':settings.EDM_OCR_ENABLED,'ocr_seconds':settings.EDM_PROCESSING.ocr,
             'engine':settings.EDM_OCR_ENGINE,'language':settings.EDM_OCR_LANGUAGE}
    if suffix in ('.dwg','.dxf'):
        from .cad_dictionary import for_job
        try:request['dictionary']=for_job(job)
        except Conflict:return 'invalid',None
    (folder/'request.json').write_text(json.dumps(request),'utf8')
    p=subprocess.Popen([sys.executable,str(settings.BASE_DIR/'scripts'/'extract_title_block.py')],
           cwd=folder,env=child_env(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
           stderr=subprocess.DEVNULL,start_new_session=os.name!='nt')
    try:
        if p.wait(timeout=timeout())!=0:return 'interrupted',None
    except subprocess.TimeoutExpired:
        return 'timeout',None
    finally:stop_child(p)
    raw=folder/'result.json'
    if not raw.is_file() or raw.stat().st_size>512*1024:return 'invalid',None
    answer=json.loads(raw.read_text('utf8'))
    if not answer.get('ok'):return answer.get('code') or 'invalid',None
    result=answer['reading']
    if (result.get('version')!=VERSION or result.get('page')!=job.page or
            not isinstance(result.get('fields'),dict) or set(result['fields'])-set(FIELDS)):
        return 'invalid',None
    for key,row in result['fields'].items():
        if not isinstance(row.get('value'),str) or len(row['value'])>FIELDS[key][1]:return 'invalid',None
    img=folder/'sheet.png'
    if not img.is_file() or not 0<img.stat().st_size<=20*1024**2:return 'limit',None
    with img.open('rb') as fp:
        if fp.read(8)!=b'\x89PNG\r\n\x1a\n':return 'invalid',None
    return '',result


@transaction.atomic
def finish(job,code,result,folder):
    if job.batch_source_id:
        TitleSet.objects.select_for_update().get(pk=job.batch_source.batch_id)
    row=TitleCapture.objects.select_for_update(of=('self',)).select_related(*JOB_RELS).filter(
        pk=job.pk,generation=job.generation,lease=job.lease,status='RUNNING').first()
    if not row:return
    if row.due_at<=timezone.now():code='interrupted'
    if row.config!=job.config or row.requested_by_id!=job.requested_by_id:code='stale'
    code=check(row,job.requested_by) or code
    if not code:
        try:verify(row.source)
        except (ValueError,OSError):code='source'
    if row.batch_source_id and code not in ('source','access','stale','interrupted'):
        from .sets import expand
        count=(result or {}).get('pages')
        probe=folder/'pages.txt'
        if not count and row.page==1 and probe.is_file() and probe.stat().st_size<=4:
            text=probe.read_bytes()
            if text.isdigit():count=int(text)
        if count:
            code=expand(row,count) or code
        elif not code:code='invalid'
    if code:
        _fail(row,code)
        return
    with (folder/'sheet.png').open('rb') as fp:
        row.preview=store(fp,max_bytes=20*1024**2)
    code=check(row,job.requested_by)
    if code:
        row.preview=None
        _fail(row,code)
        return
    if row.filename.lower().endswith('.dwg'):
        from ..models import AuditEvent
        origin=AuditEvent.objects.filter(action='cad.split.child',object_id=str(row.pk)).first()
        if not origin and row.batch_source_id and row.batch_source.intake_id:
            origin=AuditEvent.objects.filter(action='cad.split.child',object_id=str(row.batch_source.intake_id)).first()
        if origin and origin.detail.get('derived_sha256')==row.source_hash:
            result['cad_origin']={k:origin.detail[k] for k in ('frame','original_sha256','view_sha256','bounds')}
    row.result=result
    row.status='READY'
    row.failure=''
    row.lease=None
    row.due_at=None
    row.save()
    audit(None,'title.read',row.pk,generation=str(row.generation),page=row.page,
          engine=row.engine,fields=len(result['fields']),attempt=row.attempts)


def process_one(pk=None):
    with gate():
        if (settings.RUNTIME/'maintenance.lock').exists():return False
        job=claim(pk)
    if job is None:return False
    if job.status!='RUNNING':return True
    code=check(job,job.requested_by)
    value=None
    with scratch() as folder:
        if not code:
            try:
                verify(job.source)
            except (ValueError,OSError):code='source'
        if not code:
            try:code,value=run(job,folder)
            except OSError:code='io'
            except (KeyError,TypeError,ValueError):code='invalid'
        with gate():
            if not (settings.RUNTIME/'maintenance.lock').exists():
                finish(job,code,value,folder)
    return True


class FairIndex:
    """One bounded job per turn. Let each queue advance even during a long import."""
    def __init__(self,index):
        self.index=index
        self.prefer_title=True

    def __call__(self):
        if self.prefer_title and process_one():
            self.prefer_title=False
            return True
        preferred=self.prefer_title
        self.prefer_title=True
        if self.index():return True
        return not preferred and process_one()
