"""Local, rebuildable document text cache; authorization precedes output and counts."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
import subprocess
import sys
import uuid

from django.conf import settings
from edm.processing import ProcessingError, child_env
from .services import canonical
from .storage import path_for, verify

EXTRACTOR = 'pypdf-6.20.1-text-v1'
OFFICE_EXTRACTOR = 'ooxml-text-v1'
TEXT_FORMATS = {'docx', 'xlsx', 'pptx', 'txt', 'csv'}
FORMATS = {'all', 'pdf'} | TEXT_FORMATS
STATUSES = {'READY', 'NO_TEXT', 'LIMIT', 'ENCRYPTED', 'FAILED', 'UNSUPPORTED'}


def valid(data, kind):
    if not isinstance(data, dict) or data.get('status') not in STATUSES:
        return False
    if kind == 'pdf':
        pages = data.get('pages')
        ocr = data.get('ocr_pages',[])
        return (isinstance(pages, list) and len(pages) <= 300 and
                all(isinstance(p, str) and '\x00' not in p for p in pages) and sum(map(len, pages)) <= 1000000
                and isinstance(ocr,list) and len(ocr)<=len(pages)
                and all(type(n) is int and 1<=n<=len(pages) for n in ocr))
    if kind not in TEXT_FORMATS:return False
    units, omissions = data.get('units'), data.get('omissions')
    permitted={'xlsx':{'formula_cells_skipped'},'pptx':{'hidden_slides_skipped','slides_without_text'}}.get(kind,set())
    if (not isinstance(units, list) or len(units) > 10000 or not isinstance(omissions, dict) or
            set(omissions) - permitted or any(type(v) is not int or not 0 <= v <= 100000 for v in omissions.values())):
        return False
    total = 0
    for unit in units:
        if not isinstance(unit, dict) or set(unit) != {'text', 'location'} or not isinstance(unit['text'], str):
            return False
        if '\x00' in unit['text']:return False
        total += len(unit['text'])
        loc = unit['location']
        if not isinstance(loc, dict):
            return False
        if kind!='xlsx':
            name,limits=LOCATIONS[kind]
            if loc.get('kind')!=name or set(loc)!={'kind',*limits}:return False
            if any(type(loc[key]) is not int or not 1<=loc[key]<=limit for key,limit in limits.items()):return False
        elif (set(loc) != {'kind', 'sheet', 'cell'} or loc['kind'] != 'cell' or
                not isinstance(loc['sheet'], str) or '\x00' in loc['sheet'] or not 1 <= len(loc['sheet']) <= 31 or
                not isinstance(loc['cell'], str) or not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]{0,6}', loc['cell'])):
            return False
    return total <= 1000000 and (data['status'] in {'READY', 'NO_TEXT'} or not units)


LOCATIONS={
    'docx': ('paragraph',{'paragraph':10000}),
    'pptx': ('slide',{'slide':300,'paragraph':10000}),
    'txt': ('line',{'line':10000}),
    'csv': ('csv',{'record':10000,'column':1024,'line':100000}),
}


def text_payload(data, kind):
    if kind=='pdf' and data.get('ocr_pages'):
        return {'pages':data['pages'],'ocr_pages':data['ocr_pages']}
    return data['pages'] if kind == 'pdf' else {'units': data['units'], 'omissions': data['omissions']}


def index(file, budget, *, native_only=False):
    verify(file.blob)
    kind = Path(file.name).suffix.lower()[1:]
    extractor = EXTRACTOR if native_only and kind=='pdf' else extractor_id(kind)
    empty = {'pages': []} if kind == 'pdf' else {'units': [], 'omissions': {}}
    key = hashlib.sha256((extractor + ':' + file.blob.sha256).encode()).hexdigest()
    folder = settings.RUNTIME / 'text-index'
    path = folder / (key + '.json')
    try:
        if path.stat().st_size > 8 * 1024**2:
            raise ValueError()
        cached = json.loads(path.read_text('utf-8'))
        if (cached['extractor'] != extractor or cached['sha256'] != file.blob.sha256 or
                not valid(cached, kind) or
                cached['text_sha256'] != hashlib.sha256(canonical(text_payload(cached, kind))).hexdigest()):
            raise ValueError()
        now=time.time()
        if cached['status'] != 'FAILED' or now < float(cached.get('retry_after', 0)) <= now+30:
            return cached
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if budget[0] <= 0:
        return {'status': 'PENDING', **empty}
    budget[0] -= 1
    if file.blob.size > 20 * 1024**2:
        data = {'status': 'LIMIT', **empty}
    else:
        env = child_env()
        env['EDM_TEXT_EXTRACT_SECONDS']=str(settings.EDM_PROCESSING.extract)
        try:
            command = [sys.executable, str(settings.BASE_DIR / ('scripts/extract_pdf_text.py' if kind == 'pdf' else 'scripts/extract_office_text.py')), str(path_for(file.blob))]
            if kind != 'pdf':
                command.append(kind)
            output = subprocess.run(command,
                env=env, capture_output=True, timeout=settings.EDM_PROCESSING.extract, check=True)
            data = json.loads(output.stdout)
            if not valid(data,kind):
                raise ValueError('Invalid text extraction response')
            if not native_only and kind == 'pdf' and data['status'] in {'READY','NO_TEXT'} and getattr(settings,'EDM_OCR_ENABLED',False):
                from .local_ocr import recognize
                data = recognize(path_for(file.blob),data)
            if not valid(data, kind):
                raise ValueError('Invalid text extraction response')
        except subprocess.TimeoutExpired:
            data = {'status': 'FAILED', 'failure_code':'text_timeout', **empty}
        except ProcessingError as exc:
            data = {'status': 'FAILED', 'failure_code':exc.code, **empty}
        except (OSError, subprocess.SubprocessError, ValueError):
            data = {'status': 'FAILED', **empty}
    if data['status']=='FAILED':
        data['retry_after']=time.time()+30
    data.update(extractor=extractor, sha256=file.blob.sha256)
    data['text_sha256'] = hashlib.sha256(canonical(text_payload(data, kind))).hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / (key + '-' + uuid.uuid4().hex + '.tmp')
    try:
        with temp.open('x', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return data


def extractor_id(kind):
    if kind in {'txt','csv'}:return 'plain-text-v1:'+kind
    if kind != 'pdf':
        return OFFICE_EXTRACTOR + ':' + kind
    if getattr(settings, 'EDM_OCR_ENABLED', False):
        return EXTRACTOR + ':ocr-v2:' + settings.EDM_OCR_ENGINE + ':' + settings.EDM_OCR_LANGUAGE
    return EXTRACTOR


def search(user, params):
    from .indexed_search import search as indexed
    return indexed(user,params)
