"""Bounded local text extraction. No application/database configuration is loaded."""
import json
import os
import sys
import unicodedata


def extract(path):
    from pypdf import PdfReader
    reader = PdfReader(path, strict=True)
    if reader.is_encrypted:
        return {'status': 'ENCRYPTED', 'pages': []}
    if not 1 <= len(reader.pages) <= 300:
        return {'status': 'LIMIT', 'pages': []}
    pages = []
    total = 0
    for page in reader.pages:
        stream = page.get_contents()
        if stream is not None and len(stream.get_data()) > 8 * 1024**2:
            return {'status': 'LIMIT', 'pages': []}
        value = ' '.join(unicodedata.normalize('NFKC', page.extract_text() or '').split())
        total += len(value)
        if total > 1000000:
            return {'status': 'LIMIT', 'pages': []}
        pages.append(value)
    return {'status': 'READY' if any(pages) else 'NO_TEXT', 'pages': pages}


if __name__ == '__main__':
    try:
        if sys.platform != 'win32':
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
            cap=max(2,min(120,int(os.environ.get('EDM_TEXT_EXTRACT_SECONDS','45'))))
            resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
        result = extract(sys.argv[1])
    except Exception:
        result = {'status': 'FAILED', 'pages': []}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))
