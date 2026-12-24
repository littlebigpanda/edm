"""Page-wise local OCR. Original PDFs never leave the host or get modified."""
import re
import shutil
import subprocess
import time
import unicodedata
import uuid
from pathlib import Path

from django.conf import settings

from edm.processing import ProcessingError, child_env

MAX_TEXT = 1_000_000
MAX_IMAGE = 6 * 1024**2
SCALES = (1800, 1500, 1250)


def _remaining(deadline, cap, code):
    left = deadline - time.monotonic()
    if left <= 0:
        raise ProcessingError(code)
    return min(left, cap)


def _invoke(command, seconds, timeout_code, image=None):
    try:
        return subprocess.run(command, input=image, env=child_env(), check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=seconds).stdout
    except subprocess.TimeoutExpired:
        raise ProcessingError(timeout_code) from None
    except (OSError, subprocess.CalledProcessError):
        raise ProcessingError('ocr_failed') from None


def recognize_page(path, number, *, deadline, attempt=1):
    limits = settings.EDM_PROCESSING
    engine = settings.EDM_OCR_ENGINE
    lang = settings.EDM_OCR_LANGUAGE
    if (engine not in {'tesseract', 'windows'} or len(lang)>80 or
            not re.fullmatch(r'[A-Za-z0-9_+-]+',lang)):
        raise ProcessingError('ocr_config')
    rasterizer = shutil.which('pdftoppm')
    ocr = shutil.which('tesseract' if engine=='tesseract' else 'powershell.exe')
    if not rasterizer or not ocr:
        raise ProcessingError('ocr_config')
    scale = SCALES[min(max(attempt-1,0),len(SCALES)-1)]
    image = _invoke([rasterizer,'-f',str(number),'-l',str(number),'-scale-to',str(scale),
                     '-gray','-singlefile','-png',str(path)],
                    _remaining(deadline,limits.render,'ocr_render'),'ocr_render')
    if not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image)>MAX_IMAGE:
        raise ProcessingError('ocr_limit')
    if engine=='tesseract':
        output = _invoke([ocr,'stdin','stdout','-l',lang,'--psm','6'],
                         _remaining(deadline,limits.ocr,'ocr_timeout'),'ocr_timeout',image)
    else:
        dest = settings.RUNTIME/'tmp'/('ocr-'+uuid.uuid4().hex+'.png')
        try:
            with dest.open('xb') as out:
                out.write(image)
            output = _invoke([ocr,'-NoProfile','-NonInteractive','-File',
                              str(settings.BASE_DIR/'scripts/ocr_windows.ps1'),
                              '-ImagePath',str(dest),'-Language',lang],
                             _remaining(deadline,limits.ocr,'ocr_timeout'),'ocr_timeout')
        finally:
            dest.unlink(missing_ok=True)
    if len(output)>4*MAX_TEXT:
        raise ProcessingError('ocr_limit')
    try:
        text=' '.join(unicodedata.normalize('NFKC',output.decode('utf-8-sig')).split())
    except UnicodeDecodeError:
        raise ProcessingError('ocr_failed') from None
    if '\x00' in text:
        raise ProcessingError('ocr_failed')
    # Windows OCR can separate every Han character with ASCII spaces.
    return re.sub(r'(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])','',text)


def recognize(path, data):
    """One bounded, standalone diagnostic. Production uses persistent page batches."""
    pages=list(data['pages'])
    indexes=[i for i,t in enumerate(pages) if not t.strip()]
    if not indexes:
        return data
    if len(indexes)>12:
        return {'status':'LIMIT','pages':[]}
    until=time.monotonic()+settings.EDM_PROCESSING.index_slice
    checked=[]
    for offset in indexes:
        text=recognize_page(Path(path),offset+1,deadline=until)
        if sum(map(len,pages))+len(text)>MAX_TEXT:
            return {'status':'LIMIT','pages':[]}
        pages[offset]=text
        if text:checked.append(offset+1)
    return {'status':'READY' if any(pages) else 'NO_TEXT','pages':pages,'ocr_pages':checked}
