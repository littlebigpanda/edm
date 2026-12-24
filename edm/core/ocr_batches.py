"""Resumable PDF text batches stored against a single immutable attachment.

The text lives in TextIndexUnit rows. Progress holds only page numbers and
counters. A retry picks up missing pages, never guesses the next document.
"""
import time
from django.conf import settings

from edm.processing import ATTEMPT_LIMIT, MESSAGES, ProcessingError
from . import content_search, local_ocr
from .storage import path_for, verify


def reset_failed_pages(row):
    """Reset per-page attempts for a confirmed retry without discarding good text."""
    if row.progress.get('failed'):
        row.progress={**row.progress, 'failed':{k:0 for k in row.progress['failed']}}


def resume(file,row):
    state=row.progress
    if state.get('page_count'):
        verify(file.blob)
        units=list(row.locations.order_by('position').values('position','location','text'))
        if len(units)!=state['page_count'] or any(
                u['position']!=i or u['location'].get('page')!=i+1 for i,u in enumerate(units)):
            raise ProcessingError('text_source')
        pages=[u['text'] for u in units]
        recognized={i+1 for i,u in enumerate(units) if u['location'].get('ocr')}
        remaining=list(state['remaining'])
        failed=dict(state['failed'])
        reduced=set(state['reduced'])
        blanks=set(state['blank'])
        scanned=state['scan_count']
        code=row.failure_code
    else:
        native=content_search.index(file,[1],native_only=True)
        if native['status'] not in {'READY','NO_TEXT'}:
            return native
        pages=list(native['pages'])
        remaining=[i+1 for i,s in enumerate(pages) if not s.strip()]
        scanned=len(remaining)
        recognized,reduced,blanks=set(),set(),set()
        failed={}
        code=''

    # Finish the untried pages before revisiting a failed one. A failure on
    # page 1 cannot bury searchable content on the remaining pages.
    limits=settings.EDM_PROCESSING
    deadline=time.monotonic()+limits.index_slice
    retryable=sorted(int(k) for k,n in failed.items() if n<ATTEMPT_LIMIT)
    batch=(remaining or retryable)[:limits.pages]
    total=sum(map(len,pages))
    for page in batch:
        if time.monotonic()>=deadline:
            break
        key=str(page)
        if page in remaining:
            remaining.remove(page)
        attempt=failed.get(key,0)+1
        try:
            text=local_ocr.recognize_page(path_for(file.blob),page,deadline=deadline,attempt=attempt)
            if total+len(text)>local_ocr.MAX_TEXT:
                raise ProcessingError('ocr_limit')
        except ProcessingError as exc:
            failed[key]=ATTEMPT_LIMIT if exc.code in {'ocr_config','ocr_limit'} else attempt
            code=exc.code
            if exc.code=='ocr_config':
                failed.update({str(n):ATTEMPT_LIMIT for n in remaining})
                remaining.clear()
                break
            continue
        if not text and attempt>1:
            # A timeout followed by an empty lower-resolution result is not proof
            # of an empty page. Keep the failure visible for manual inspection.
            failed[key]=attempt
            code='ocr_failed'
            continue
        failed.pop(key,None)
        if text:
            pages[page-1]=text
            recognized.add(page)
            total+=len(text)
            if attempt>1:reduced.add(page)
        else:
            blanks.add(page)

    progress={'page_count':len(pages),'scan_count':scanned,'remaining':remaining,
              'failed':failed,'reduced':sorted(reduced),'blank':sorted(blanks),
              'recognized':len(recognized),'completed':len(pages)-len(remaining)-len(failed)}
    omissions={key:len(val) for key,val in (
        ('ocr_remaining',remaining),('ocr_failed',failed),('ocr_blank',blanks)) if val}
    # Delay retries after a full pass, not after each individual page.
    pending=[n for n in failed.values() if n<ATTEMPT_LIMIT]
    if remaining:
        status='PENDING'
    elif failed:
        status='FAILED'
    else:
        status='READY' if any(pages) else 'NO_TEXT'
    return {'status':status,'pages':pages,'ocr_pages':sorted(recognized),
            'progress':progress,'omissions':omissions,
            'failure_code':(code if code in MESSAGES else 'ocr_failed') if failed else '',
            'retry_round':min(pending) if pending else None}
