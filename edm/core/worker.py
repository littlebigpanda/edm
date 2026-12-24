"""Bounded STEP conversion of fixed attachments with lease-fenced delivery."""
from datetime import timedelta
import io
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
import psutil

from edm.processing import ATTEMPT_LIMIT, ProcessingError, MESSAGES, backoff, child_env
from .access import can, visible_iteration
from .gate import gate
from .models import PreviewJob, Snapshot
from .services import Forbidden, audit
from .storage import path_for, verify, store

RETRYABLE={'step_timeout','step_offline','step_busy','step_io','step_lease'}
MAX_PACKET=110*1024**2


def _claim():
    now=timezone.now()
    with gate(),transaction.atomic():
        if (settings.RUNTIME/'maintenance.lock').exists():return None
        pending=Q(status='PENDING') & (Q(next_attempt__isnull=True)|Q(next_attempt__lte=now))
        expired=Q(status='RUNNING') & (Q(lease_until__lt=now)|Q(lease_until__isnull=True))
        frozen=Snapshot.objects.filter(iteration_id=OuterRef('attachment__iteration_id'))
        job=PreviewJob.objects.select_for_update(skip_locked=True,of=('self',)).filter(
            pending|expired,~Exists(frozen)).order_by('pk').first()
        if not job:return None
        if job.attempts>=ATTEMPT_LIMIT:
            _record_failure(job,'step_lease')
            return False
        job.status='RUNNING'
        job.attempts+=1
        job.token=uuid.uuid4()
        job.started_at=now
        job.finished_at=None
        job.next_attempt=None
        job.lease_until=now+timedelta(seconds=settings.EDM_PROCESSING.step_lease)
        job.failure_code=''
        job.error=''
        job.reused=False
        job.save()
        return job


def _record_failure(job,code):
    retry=code in RETRYABLE and job.attempts<ATTEMPT_LIMIT
    job.status='PENDING' if retry else 'FAILED'
    job.error=MESSAGES[code]
    job.failure_code=code
    job.finished_at=timezone.now()
    job.next_attempt=job.finished_at+timedelta(seconds=backoff(job.attempts)) if retry else None
    job.lease_until=None
    job.token=None
    job.save()
    audit(job.requested_by,'preview.rescheduled' if retry else 'preview.failed',
          job.attachment.iteration.revision.document_id,job=job.pk,code=code,
          attempt=job.attempts,next_attempt=job.next_attempt.isoformat() if retry else None)


def _permission(job,user):
    from .document_bundles import actor
    try:
        fresh=actor(user)
    except Forbidden:
        raise ProcessingError('step_access') from None
    iteration=job.attachment.iteration
    doc=iteration.revision.document
    if (not can(fresh,'edit',doc) or not can(fresh,'preview',doc)
            or not visible_iteration(fresh,iteration)):
        raise ProcessingError('step_access')
    return fresh


def _source(job):
    blob=job.attachment.blob
    if blob.size>settings.MAX_FILE_BYTES:
        raise ProcessingError('step_limit')
    if job.source_hash!=blob.sha256:
        raise ProcessingError('step_source')
    try:verify(blob)
    except (OSError,ValueError):raise ProcessingError('step_source') from None
    return blob


def _valid_model(output,tree):
    size=output.stat().st_size
    with output.open('rb') as stream:
        if stream.read(12)!=struct.pack('<4sII',b'glTF',2,size):
            return False
    if not isinstance(tree,dict) or not isinstance(tree.get('roots'),list) or not tree['roots']:
        return False
    bounds=tree.get('bounds_mm')
    return (12<size<=settings.MAX_FILE_BYTES and type(tree.get('nodes')) is int and
            0<tree['nodes']<=1000 and tree.get('source_unit')=='normalized_mm' and
            tree.get('glb_unit')=='meter' and isinstance(bounds,list) and len(bounds)==6 and
            all(type(n) in {int,float} and math.isfinite(n) for n in bounds) and
            all(a<=b for a,b in zip(bounds[:3],bounds[3:])))


def reusable_result(previous,user,document,blob,converter):
    """Require the same source, document, converter, visible iteration and valid output."""
    if (not previous or previous.status!='SUCCESS' or not previous.output_id or
            previous.converter!=converter or previous.source_hash!=blob.sha256 or
            previous.attachment.blob.sha256!=blob.sha256 or previous.attachment.blob.size!=blob.size or
            previous.attachment.iteration.revision.document_id!=document.pk or
            blob.size>settings.MAX_FILE_BYTES or not can(user,'preview',document) or
            not visible_iteration(user,previous.attachment.iteration)):
        return False
    try:
        verify(previous.output)
        return _valid_model(path_for(previous.output),previous.tree)
    except (OSError,ValueError,OverflowError,struct.error):
        return False


def _reuse(job,user):
    # No cross-document cache lookup. Another drawing may have entirely different
    # access rules even when the binary is identical.
    candidates=PreviewJob.objects.filter(
        attachment__iteration__revision__document_id=job.attachment.iteration.revision.document_id,
        status='SUCCESS',source_hash=job.source_hash,converter=job.converter,output__isnull=False,
        attachment__blob__sha256=job.source_hash,attachment__blob__size=job.attachment.blob.size,
    ).exclude(pk=job.pk).select_related(
        'output','attachment__blob','attachment__iteration__revision__document__current_release__snapshot'
    ).order_by('-pk')
    doc=job.attachment.iteration.revision.document
    for previous in candidates[:8]:
        if reusable_result(previous,user,doc,job.attachment.blob,job.converter):
            return previous
    return None


def remote_conversion(url,source,output,metadata):
    token=os.environ.get('EDM_CONVERTER_TOKEN')
    if not token:raise ProcessingError('step_config')
    request=urllib.request.Request(url.rstrip('/')+'/convert',data=source.read_bytes(),
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/step'},method='POST')
    try:
        with urllib.request.urlopen(request,timeout=settings.EDM_PROCESSING.step_response) as response:
            payload=response.read(MAX_PACKET+1)
            method=response.headers.get('X-Conversion-Method','isolated-process')
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code in (408,504):raise ProcessingError('step_timeout') from None
            if exc.code in (429,503):raise ProcessingError('step_busy') from None
            if exc.code in (401,403,404):raise ProcessingError('step_config') from None
            if exc.code>=500:raise ProcessingError('step_offline') from None
            code='step_invalid'
            try:
                detail=json.loads(exc.read(2048))
                if detail.get('code') in ('step_timeout','step_limit','step_result'):
                    code=detail['code']
            except (AttributeError,ValueError):
                pass
            raise ProcessingError(code) from None
    except TimeoutError:raise ProcessingError('step_timeout') from None
    except OSError:raise ProcessingError('step_offline') from None
    if len(payload)>MAX_PACKET:raise ProcessingError('step_limit')
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as packet:
            if (sorted(packet.namelist())!=['preview.glb','tree.json']
                    or sum(i.file_size for i in packet.infolist())>MAX_PACKET
                    or packet.getinfo('tree.json').file_size>4*1024**2):
                raise ProcessingError('step_result')
            output.write_bytes(packet.read('preview.glb'))
            metadata.write_bytes(packet.read('tree.json'))
    except (zipfile.BadZipFile,KeyError,RuntimeError):
        raise ProcessingError('step_result') from None
    return method if method in {'isolated-preload','isolated-process'} else 'isolated-process'


def _current(job):
    locked=PreviewJob.objects.select_for_update().filter(pk=job.pk,token=job.token,status='RUNNING').first()
    if not locked or Snapshot.objects.filter(iteration_id=locked.attachment.iteration_id).exists():
        return None
    return locked


def _publish(job,user,output,tree,previous,method):
    with gate(),transaction.atomic():
        locked=_current(job)
        if not locked:return
        if not locked.lease_until or locked.lease_until<=timezone.now():
            raise ProcessingError('step_lease')
        if (locked.attachment_id,locked.requested_by_id,locked.source_hash,locked.converter)!=(
                job.attachment_id,job.requested_by_id,job.source_hash,job.converter):
            raise ProcessingError('step_changed')
        _source(locked)
        fresh=_permission(locked,user)
        if previous is not None:
            old=PreviewJob.objects.select_related('output','attachment__iteration__revision__document').get(pk=previous.pk)
            if (old.status!='SUCCESS' or old.output_id!=previous.output_id or old.tree!=tree or
                    old.source_hash!=locked.source_hash or old.converter!=locked.converter or
                    old.attachment.iteration.revision.document_id!=locked.attachment.iteration.revision.document_id
                    or not visible_iteration(fresh,old.attachment.iteration)):
                raise ProcessingError('step_access')
            verify(old.output)
            blob=old.output
        else:
            with output.open('rb') as stream:blob=store(stream)
        if locked.lease_until<=timezone.now():raise ProcessingError('step_lease')
        locked.output=blob
        locked.tree=tree
        locked.reused=previous is not None
        locked.status='SUCCESS'
        locked.error=''
        locked.failure_code=''
        locked.lease_until=None
        locked.next_attempt=None
        locked.token=None
        locked.finished_at=timezone.now()
        locked.save()
        audit(fresh,'preview.success',locked.attachment.iteration.revision.document_id,
              job=job.pk,source_hash=job.source_hash,output_hash=blob.sha256,method=method,
              attempt=job.attempts,elapsed_ms=round((locked.finished_at-locked.started_at).total_seconds()*1000))


def process_one():
    job=_claim()
    if job is None:return False
    if job is False:return True
    work=settings.RUNTIME/'conversion'/str(job.token)
    try:
        user=_permission(job,job.requested_by)
        source_blob=_source(job)
        previous=_reuse(job,user)
        if previous:
            _publish(job,user,None,previous.tree,previous,'same-document')
            return True
        work.mkdir(parents=True,exist_ok=False)
        source=work/'source.step'
        shutil.copyfile(path_for(source_blob),source)
        output=work/'preview.glb'
        metadata=work/'tree.json'
        url=os.environ.get('EDM_CONVERTER_URL')
        if url:
            method=remote_conversion(url,source,output,metadata)
            peak=0
        else:
            peak=run_local_conversion(work,source,output,metadata)
            method='local-process'
        if not output.is_file() or not metadata.is_file() or metadata.stat().st_size>4*1024**2:
            raise ProcessingError('step_result')
        tree=json.loads(metadata.read_text(encoding='utf8'))
        if not _valid_model(output,tree):raise ProcessingError('step_result')
        tree['peak_rss_bytes']=peak
        _publish(job,user,output,tree,None,method)
    except Exception as exc:
        code=(exc.code if isinstance(exc,ProcessingError) else
              'step_timeout' if isinstance(exc,(TimeoutError,subprocess.TimeoutExpired)) else
              'step_io' if isinstance(exc,OSError) else 'step_failed')
        with gate(),transaction.atomic():
            locked=_current(job)
            if locked:_record_failure(locked,code)
    finally:
        # This private, token-specific work area never contains an original.
        if work.parent==settings.RUNTIME/'conversion' and not work.is_symlink():
            shutil.rmtree(work,ignore_errors=True)
    return True


def run_local_conversion(work,source,output,metadata,script='convert_step.py',extra=()):
    drawing=script=='convert_dxf.py'
    limits=settings.EDM_PROCESSING
    timeout=120 if drawing else limits.step
    env={**child_env(),'EDM_STEP_CPU_SECONDS':str(limits.step_cpu)}
    with (work/'diagnostic.log').open('wb') as diagnostic:
        proc=subprocess.Popen([sys.executable,str(settings.BASE_DIR/'scripts'/script),str(source),str(output),str(metadata),*extra],
            cwd=work,env=env,stdout=diagnostic,stderr=diagnostic,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        start=time.monotonic()
        peak=0
        try:
            while proc.poll() is None:
                try:rss=psutil.Process(proc.pid).memory_info().rss
                except psutil.NoSuchProcess:rss=0
                peak=max(peak,rss)
                if time.monotonic()-start>timeout or rss>1500*1024**2:
                    if drawing:raise ValueError('DXF 转换超过时间或内存限制')
                    raise ProcessingError('step_limit' if rss>1500*1024**2 else 'step_timeout')
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if proc.returncode:
        if not drawing:
            raise ProcessingError('step_limit' if proc.returncode in (-9,-24) else 'step_invalid')
        error=(work/'diagnostic.log').read_text(encoding='utf-8',errors='replace')[-400:]
        raise ValueError('DXF 转换失败：'+error)
    return peak
