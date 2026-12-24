"""Conservative, local PDF sheet extraction. No models, user paths, office software or network."""
from copy import copy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import re
import shutil
import subprocess

if __name__=='__main__' and os.name!='nt':
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(65,68))
    resource.setrlimit(resource.RLIMIT_AS,(840*1024**2,840*1024**2))
    resource.setrlimit(resource.RLIMIT_FSIZE,(20*1024**2,20*1024**2))

from pypdf import PdfReader,PdfWriter
from pypdf.generic import ArrayObject,ContentStream,DictionaryObject,NameObject,IndirectObject,StreamObject

MAX_PDF=20*1024**2
MAX_BYTES=200*1024**2
PAGE_KEYS={'/Type','/Resources','/Contents','/MediaBox','/CropBox','/TrimBox','/BleedBox','/ArtBox',
           '/UserUnit','/Rotate','/Group'}
UNSUPPORTED={'/AA','/OpenAction','/FileAttachment','/FDF','/JS','/JavaScript','/EmbeddedFiles','/EmbeddedFile',
             '/RichMediaContent','/OCProperties','/XFA','/AcroForm','/Collection','/Metadata','/AF','/PieceInfo',
             '/Launch','/URI','/EF','/Ref','/OPI','/PresSteps','/SubmitForm','/ImportData','/GoToR','/GoToE'}
TYPES={'/Page','/Pages','/Catalog','/Filespec','/EmbeddedFile','/Annot','/Action','/Sig','/OCG','/OCMD'}


class Refuse(Exception):
    pass


def limits(ok):
    if not ok:raise Refuse('limit')


def static_graph(obj,visited,depth=0):
    """Do not follow another page, action, external stream or attachment via page resources."""
    if depth>64 or len(visited)>60000:raise Refuse('limit')
    if isinstance(obj,IndirectObject):
        k=(obj.idnum,obj.generation)
        if k in visited:return
        visited.add(k)
        obj=obj.get_object()
    if isinstance(obj,DictionaryObject):
        if (str(obj.get('/Type','')) in TYPES or UNSUPPORTED.intersection(obj)
                or isinstance(obj,StreamObject) and '/F' in obj):
            raise Refuse('interactive')
        if isinstance(obj,StreamObject) and '/Resources' in obj and '/XObject' in obj['/Resources']:
            # A nested form can itself carry the shared image dictionary of an entire book.
            # Never copy unreachable drawings from it. Do not rewrite a signed or complex form.
            ref=getattr(obj,'indirect_reference',None)
            commands=ContentStream(obj,getattr(ref,'pdf',None))
            used={args[0] for args,op in commands.operations if op==b'Do' and len(args)==1}
            if set(obj['/Resources']['/XObject'])!=used:raise Refuse('interactive')
        for value in obj.values():static_graph(value,visited,depth+1)
    elif isinstance(obj,ArrayObject):
        for value in obj:static_graph(value,visited,depth+1)


def blocked_catalog(reader):
    catalog=reader.root_object
    if any(k in catalog for k in ('/AcroForm','/Perms','/OCProperties','/Collection','/AF','/AA','/OpenAction')):
        return True
    return '/Names' in catalog and any(k in catalog['/Names'] for k in ('/EmbeddedFiles','/JavaScript'))


def blocked_page(page):
    return bool(page.get('/Annots') and page['/Annots']) or any(k in page for k in ('/AA','/AF','/PresSteps'))


def prepare(page):
    if blocked_page(page):raise Refuse('interactive')
    safe=copy(page)
    for k in list(safe):
        if k not in PAGE_KEYS:del safe[k]
    resources=DictionaryObject(page['/Resources']) if '/Resources' in page else DictionaryObject()
    # A PDF may share a dictionary of entire page images/forms. Keep only the XObjects painted here.
    if '/XObject' in resources:
        table=resources['/XObject']
        commands=page.get_contents()
        used={args[0] for args,operator in commands.operations if operator==b'Do' and len(args)==1} if commands is not None else set()
        if not used.issubset(table.keys()):raise Refuse('invalid')
        selected=DictionaryObject()
        for k in sorted(used,key=str):selected[k]=table.raw_get(k)
        resources[NameObject('/XObject')]=selected
    safe[NameObject('/Resources')]=resources
    seen=set()
    for entry in safe.values():static_graph(entry,seen)
    return safe


def fingerprint(page):
    content=page.get_contents()
    data=content.get_data() if content is not None else b''
    limits(0<len(data)<=48*1024**2)
    geometry=[float(x) for x in [*page.mediabox,*page.cropbox,*page.trimbox,*page.bleedbox,*page.artbox,
                                 page.rotation,page.user_unit]]
    if not all(math.isfinite(x) for x in geometry):raise Refuse('invalid')
    return geometry,sha256(data).hexdigest()


RENDER_EDGE=1120


def render_hashes(file,count):
    """Compare visible pixels with the same engine used to display the source. Keep no raster copy."""
    renderer=shutil.which('pdftoppm')
    if not renderer:raise Refuse('renderer')
    values=[]
    for start in range(1,count+1,4):
        end=min(start+3,count)
        try:
            data=subprocess.run([renderer,'-q','-cropbox','-f',str(start),'-l',str(end),'-scale-to',str(RENDER_EDGE),
                                str(file.resolve())],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL,check=True,timeout=18).stdout
        except (OSError,subprocess.SubprocessError) as error:
            raise Refuse('renderer') from error
        offset=0
        for n in range(start,end+1):
            head=re.compile(rb'P6\r?\n(\d{1,5}) (\d{1,5})\r?\n255\r?\n').match(data,offset)
            if not head:raise Refuse('renderer')
            width,height=map(int,head.groups())
            limits(0<min(width,height) and max(width,height)<=RENDER_EDGE+2)
            stop=head.end()+3*width*height
            if stop>len(data):raise Refuse('renderer')
            values.append(sha256(memoryview(data)[offset:stop]).hexdigest())
            offset=stop
        if offset!=len(data):raise Refuse('renderer')
    return values


def produce(src, mapping, directory, maximum=MAX_BYTES):
    limits(src.is_file() and 0<src.stat().st_size<=MAX_PDF)
    reader=PdfReader(src,strict=True)
    if reader.is_encrypted:raise Refuse('encrypted')
    limits(1<=len(reader.pages)<=300 and isinstance(mapping,list) and 2<=len(mapping)<=len(reader.pages))
    if blocked_catalog(reader) or any(blocked_page(p) for p in reader.pages):raise Refuse('interactive')
    if not all(isinstance(group,list) and 0<len(group)<=len(reader.pages) for group in mapping):
        raise Refuse('coverage')
    indexes=[n for group in mapping for n in group]
    if (not all(type(n) is int for n in indexes) or any(group!=sorted(group) for group in mapping)
            or sorted(indexes)!=list(range(1,len(reader.pages)+1))):
        raise Refuse('coverage')
    original_views=render_hashes(src,len(reader.pages))
    results=[]
    count=0
    for index,group in enumerate(mapping):
        file=directory/f'part-{index:04}.pdf'
        w=PdfWriter()
        if reader.pdf_header in ('%PDF-1.4','%PDF-1.5','%PDF-1.6','%PDF-1.7','%PDF-2.0'):
            w.pdf_header=reader.pdf_header
        proofs=[]
        for n in group:
            page=reader.pages[n-1]
            proofs.append(fingerprint(page))
            safe=prepare(page)
            # A writer can deduplicate source references within this group but never across outputs.
            w.add_page(safe)
        with file.open('xb') as stream:
            w.write(stream)
        size=file.stat().st_size
        count+=size
        limits(0<size<=MAX_PDF and count<=min(maximum,MAX_BYTES))
        out=PdfReader(file,strict=True)
        if len(out.pages)!=len(group) or [fingerprint(p) for p in out.pages]!=proofs:
            raise Refuse('validation')
        views=render_hashes(file,len(group))
        if views!=[original_views[n-1] for n in group]:raise Refuse('validation')
        results.append({'hash':sha256(file.read_bytes()).hexdigest(),'size':size,'pages':group,
                        'render_hashes':views,'render_edge':RENDER_EDGE})
    return results


if __name__=='__main__':
    try:
        data=json.loads(Path('parts.json').read_text('ascii'))
        results=produce(Path('original.pdf'),data['mapping'],Path.cwd(),data['budget'])
        payload={'ok':True,'parts':results}
    except Refuse as exc:
        payload={'ok':False,'reason':str(exc)}
    except (MemoryError,OverflowError,RecursionError):
        payload={'ok':False,'reason':'limit'}
    except Exception:
        payload={'ok':False,'reason':'invalid'}
    Path('verified.json').write_text(json.dumps(payload),'ascii')
