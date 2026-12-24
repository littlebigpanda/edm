"""Bounded page readers for the isolated extraction process. They never resolve CAD external references."""
from __future__ import annotations

import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps
from .geometry import normalize, pixels, rotate
from .fields import Word, decode_label, normalized

ROOT=Path(__file__).resolve().parents[3]
EDGE=2500


class CannotRead(Exception):
    pass


def run(command,timeout,payload=None):
    try:
        p=subprocess.run(command,input=payload,check=True,capture_output=True,timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CannotRead('timeout') from None
    except (subprocess.CalledProcessError,OSError):
        raise CannotRead('engine') from None
    if len(p.stdout)>24*1024**2:raise CannotRead('limit')
    return p.stdout


def _width(text):
    return sum(.56 if ord(c)<256 else 1 for c in text)


def pdf_page(source,page):
    from pypdf import PdfReader
    reader=PdfReader(source,strict=True)
    if reader.is_encrypted:raise CannotRead('encrypted')
    if len(reader.pages)>300:raise CannotRead('limit')
    if not 1<=page<=len(reader.pages):raise CannotRead('page')
    sheet=reader.pages[page-1]
    origin=sheet.cropbox
    wd,ht=float(origin.width),float(origin.height)
    if min(wd,ht)<=0 or max(wd,ht)/min(wd,ht)>15:raise CannotRead('limit')
    render=shutil.which('pdftoppm')
    if not render:raise CannotRead('renderer')
    raw=run([render,'-cropbox','-f',str(page),'-l',str(page),'-scale-to',str(EDGE),'-singlefile','-png',str(source)],32)
    page_image=Image.open(io.BytesIO(raw))
    if max(page_image.size)>EDGE+2:raise CannotRead('limit')
    # Use the text origin and the content transformation together, including
    # the PDF cropbox offset. Page rotation is applied by Poppler as well.
    spans=[]
    length=0
    def visit(s,cm,tm,font,sz):
        nonlocal length
        if not s.strip() or len(spans)>=12000:return
        length+=len(s)
        if length>150000:return
        x=tm[4]*cm[0]+tm[5]*cm[2]+cm[4]-float(origin.left)
        y=tm[4]*cm[1]+tm[5]*cm[3]+cm[5]-float(origin.bottom)
        dx=tm[0]*cm[0]+tm[1]*cm[2]
        dy=tm[0]*cm[1]+tm[1]*cm[3]
        size=abs(float(sz)*math.hypot(dx,dy))
        if not all(map(math.isfinite,(x,y,size))) or not .1<=size<=ht*.4:return
        a=math.atan2(dy,dx)
        u,v=math.cos(a),math.sin(a)
        for j,t in enumerate(s.strip().splitlines()[:32]):
            content=normalized(t)
            if not content or '\ufffd' in content or len(content)>600:continue
            span=size*_width(content)
            pts=[(x+u*h-v*k,ht-y-v*h-u*k) for h in (0,span)
                 for k in [(-.18-1.2*j)*size,(.9-1.2*j)*size]]
            a0,b0=zip(*pts)
            box=rotate(normalize((min(a0),min(b0),max(a0),max(b0)),wd,ht),int(sheet.rotation)%360)
            if box[2]>box[0] and box[3]>box[1]:spans.append(Word(content,box))
    try:sheet.extract_text(visitor_text=visit)
    except (MemoryError,OverflowError):raise
    except Exception:spans=[]
    unit=float(sheet.get('/UserUnit',1))
    if not math.isfinite(unit) or not 0<unit<=75000:raise CannotRead('limit')
    result=page_image.convert('RGB')
    mm=[round(x*unit*25.4/72,2) for x in (wd,ht)]
    result.info['pdf_mm']=mm[::-1] if int(sheet.rotation)%180 else mm
    if len(reader.pages)>1:
        from scripts.split_title_pdf import blocked_catalog,blocked_page
        if blocked_catalog(reader) or blocked_page(sheet):result.info['pdf_static_issue']=True
    return result,spans,len(reader.pages),'pdf'


def image_page(source,kind,page):
    try:
        im=Image.open(source)
        if im.format!={'.png':'PNG','.jpg':'JPEG','.jpeg':'JPEG','.webp':'WEBP','.tif':'TIFF','.tiff':'TIFF'}[kind]:
            raise CannotRead('invalid')
        count=getattr(im,'n_frames',1)
        if count>100 or count!=1 and im.format!='TIFF':raise CannotRead('limit')
        if page>count:raise CannotRead('page')
        im.seek(page-1)
        if im.width*im.height>40_000_000 or min(im.size)<48:raise CannotRead('limit')
        im=ImageOps.exif_transpose(im)
        im.thumbnail((EDGE,EDGE),Image.Resampling.LANCZOS)
        if im.mode in ('RGBA','LA','P'):
            layer=im.convert('RGBA');im=Image.new('RGB',layer.size,'white');im.paste(layer,mask=layer.getchannel('A'))
        return im.convert('RGB'),[],count,'image'
    except Image.DecompressionBombError:raise CannotRead('limit') from None


def cad_text(value):
    """Pre-2007 files may keep Chinese text in escaped Unicode or MIF form."""
    import re
    from ezdxf.lldxf.encoding import decode_mif_to_unicode,has_mif_encoding
    if has_mif_encoding(value):
        try:value=decode_mif_to_unicode(value)
        except (LookupError,ValueError):pass
    text=re.sub(r'\\U\+([0-9a-fA-F]{4})',lambda m:chr(int(m[1],16)),value)
    text=text.encode('utf-16-le','surrogatepass').decode('utf-16-le','replace')
    return normalized(text.replace('\x00',' '))


def dxf_page(source,page,*,dwg=False,dictionary=None):
    import unicodedata
    norm=lambda s:unicodedata.normalize('NFKC',s).strip().casefold()
    mapping={(norm(r['block']),norm(r['tag'])):r['field'] for r in (dictionary or {}).get('rules',[])}
    observed={}
    mapped=set()
    import ezdxf
    if page!=1 and not dwg:raise CannotRead('page')
    doc=ezdxf.readfile(source)
    if len(doc.entitydb)>50000:raise CannotRead('limit')
    if any(b.block.is_xref or b.block.is_xref_overlay for b in doc.blocks):
        raise CannotRead('unsupported')
    illegal={'IMAGE','PDFUNDERLAY','DWFUNDERLAY','DGNUNDERLAY','3DSOLID','BODY','REGION','MESH','3DFACE','SURFACE','OLE2FRAME','ACAD_PROXY_ENTITY'}
    layouts=[doc.modelspace()]
    if dwg:
        # Paper-space viewports refer to model geometry and are not a title block in their own right.
        papers=[s for s in doc.layouts if not s.is_modelspace and any(
            e.dxftype() in ('TEXT','MTEXT','INSERT','ATTRIB') for e in s)]
        if papers and not any(e.dxftype() in ('TEXT','MTEXT','INSERT','ATTRIB') for e in layouts[0]):
            layouts=[]
        layouts.extend(sorted(papers,key=lambda s:(s.dxf.taborder,s.name.casefold())))
    if len(layouts)>100:raise CannotRead('limit')
    if not 1<=page<=len(layouts):raise CannotRead('page')
    layout=layouts[page-1]
    paths=[];tags=[];circles=[];total=0;attribute_groups=[]
    def xy(point):
        x,y=point[:2] if isinstance(point,(tuple,list)) else (point.x,point.y)
        if not all(math.isfinite(float(i)) and abs(i)<1e9 for i in [x,y]):raise CannotRead('limit')
        return float(x),float(y)
    # Some DWG writers serialize ATTRIBs alongside INSERT without the DXF 66/SEQEND link.
    # Only reuse a prompt when both its tag and the transformed definition position agree.
    extra={}
    separate=set()
    if dwg:
        owner=None
        for entity in layout:
            if entity.dxftype()=='ATTRIB' and owner is not None:
                extra.setdefault(id(owner),[]).append(entity)
                separate.add(id(entity))
            else:
                owner=entity if entity.dxftype()=='INSERT' and not entity.attribs else None
    prompts={}
    block_names=set()
    positions={}
    via_prompt=set()
    conflict=False
    def read(e,depth,labels=None,block_name=None):
        nonlocal total,conflict
        total+=1
        if total>40000 or depth>6:raise CannotRead('limit')
        typ=e.dxftype()
        if typ in illegal:raise CannotRead('unsupported')
        if not e.is_alive:return
        if e.dxf.is_supported('extrusion') and tuple(e.dxf.get('extrusion',(0,0,1)))!=(0,0,1):raise CannotRead('unsupported')
        if e.dxf.is_supported('invisible') and e.dxf.get('invisible',0):return
        if e.dxf.is_supported('layer') and e.dxf.layer in doc.layers:
            layer=doc.layers.get(e.dxf.layer)
            if layer.is_frozen() or layer.is_off():return
        for attr in ('insert','start','end','center','elevation'):
            if not e.dxf.is_supported(attr):continue
            val=e.dxf.get(attr,None)
            z=val.z if hasattr(val,'z') else val if attr=='elevation' and isinstance(val,(int,float)) else 0
            if abs(z)>1e-8:raise CannotRead('unsupported')
        if typ=='LINE':paths.append([xy(e.dxf.start),xy(e.dxf.end)])
        if typ in ('LWPOLYLINE','POLYLINE'):
            if typ=='POLYLINE' and not e.is_2d_polyline:raise CannotRead('unsupported')
            if len(e.vertices if typ=='POLYLINE' else e)>15000:raise CannotRead('limit')
            points=[xy(p) for p in (e.get_points('xy') if typ=='LWPOLYLINE' else e.points())]
            total+=len(points)
            if len(points)>1:
                if e.is_closed:points.append(points[0])
                paths.append(points)
        if typ=='CIRCLE':
            r=e.dxf.radius
            if 0<r<1e7:circles.append((xy(e.dxf.center),r))
        if typ in ('TEXT','MTEXT','ATTRIB') and not (typ=='ATTRIB' and bool(e.dxf.flags & 1)):
            raw=e.plain_text() if typ=='MTEXT' else e.dxf.text
            key=decode_label(cad_text(e.dxf.tag)) if typ=='ATTRIB' else None
            prompted=explicit=False
            if typ=='ATTRIB' and block_name:
                tag=cad_text(e.dxf.tag)
                token=norm(tag)
                override=mapping.get((norm(block_name),token),mapping.get(('*',token)))
                if len(observed)<128:observed[(block_name[:100],tag[:100])]=override or key or ''
                if override:
                    if key and key!=override:conflict=True
                    key=override
                    explicit=True
            if typ=='ATTRIB' and labels:
                hint=labels.get(e.dxf.tag.casefold())
                if key and hint and key!=hint:
                    conflict=True
                elif hint and not key:
                    key=hint
                    prompted=True
            val=cad_text(raw)
            if val and len(val)<=512 and len(tags)<9000:
                ht=e.dxf.char_height if typ=='MTEXT' else e.dxf.height
                if not 0<ht<1e7:raise CannotRead('limit')
                if prompted:via_prompt.add(len(tags))
                if explicit:mapped.add(len(tags))
                tags.append((xy(e.dxf.insert),val,ht,key))
        if typ=='INSERT':
            if e.mcount>1:raise CannotRead('unsupported')
            start=len(tags)
            name=e.dxf.name.casefold()
            if len(block_names)<256 and len(name)<=100:block_names.add(cad_text(e.dxf.name))
            loose=extra.get(id(e),[])
            if (e.attribs or loose) and name not in prompts:
                block=e.block()
                by_tag={}
                positions[name]={}
                if block:
                    for definition in block.attdefs():
                        tag=definition.dxf.tag.casefold()
                        if not tag:continue
                        hint=decode_label(cad_text(definition.dxf.get('prompt','')).strip(' :：'))
                        positions[name][tag]=definition.dxf.insert if tag not in by_tag else None
                        by_tag[tag]=hint if tag not in by_tag or by_tag[tag]==hint else None
                prompts[name]=by_tag
            for child in e.attribs:read(child,depth+1,prompts.get(name),e.dxf.name)
            if loose:
                matrix=e.matrix44()
                for child in loose:
                    point=positions[name].get(child.dxf.tag.casefold())
                    matches=(point is not None and
                        matrix.transform(point).distance(child.dxf.insert)<=max(1e-6,abs(child.dxf.height)*.005))
                    read(child,depth+1,prompts[name] if matches else None,e.dxf.name if matches else None)
                    if not matches:conflict=True
            if len(tags)-start>=2:attribute_groups.append((start,len(tags)))
            for child in e.virtual_entities():
                if child.dxftype()!='ATTDEF':read(child,depth+1)
    for e in layout:
        if id(e) not in separate:read(e,0)
    pts=[p for a in paths for p in a]+[p for p,*_ in tags]
    pts.extend((p[0]+_width(t)*h,p[1]+h) for p,t,h,_ in tags)
    for (x,y),r in circles:pts.extend([(x-r,y-r),(x+r,y+r)])
    if not pts:raise CannotRead('unsupported')
    xs,ys=zip(*pts);dx=max(xs)-min(xs);dy=max(ys)-min(ys)
    if max(dx,dy)<1e-8:raise CannotRead('limit')
    factor=(EDGE-84)/max(dx,dy)
    w,h=max(160,int(dx*factor)+84),max(160,int(dy*factor)+84)
    def pixel(pt):return (42+(pt[0]-xmin)*factor,42+(ymax-pt[1])*factor)
    xmin,ymax=min(xs),max(ys)
    sheet=Image.new('RGB',(w,h),'white')
    draw=ImageDraw.Draw(sheet)
    for path in paths:draw.line([pixel(p) for p in path],fill='#153746',width=2)
    for (x,y),r in circles:draw.ellipse([pixel((x-r,y+r)),pixel((x+r,y-r))],outline='#153746',width=2)
    fonts={};words=[]
    for pt,t,ht,key in tags:
        x,y=pixel(pt);n=int(min(135,max(8,ht*factor*1.17)))
        if n not in fonts:fonts[n]=ImageFont.truetype(str(ROOT/'edm/core/fonts/NotoSansSC.ttf'),size=n)
        draw.text((x,y),t,fill='#18313b',font=fonts[n],anchor='ls')
        rect=draw.textbbox((x,y),t,font=fonts[n],anchor='ls')
        via='dictionary' if len(words) in mapped else 'attribute_prompt' if len(words) in via_prompt else 'attribute'
        words.append(Word(t,normalize(rect,w,h),via if key else ('dwg' if dwg else 'dxf'),key or ''))
    sheet.info['plane']=[xmin,ymax,factor,w,h]
    sheet.info['cad_blocks']=sorted(block_names)
    sheet.info['cad_tags']=[dict(block=b,tag=t,field=k) for (b,t),k in observed.items()]
    if conflict:sheet.info['attribute_mismatch']=True
    if attribute_groups:
        from .geometry import envelope
        sheet.info['attribute_groups']=[envelope([word.box for word in words[i:j]],48,45)
          for i,j in attribute_groups if 'code' in {word.tag for word in words[i:j]}]
    if dwg:
        sheet.info['cad_layout']={'name':cad_text(layout.name)[:100], 'model':layout.is_modelspace,
                                  'layouts':len(layouts)}
    return sheet,words,len(layouts),'dwg' if dwg else 'dxf'


def ocr_words(image,area,horiz,vert,engine,lang,timeout,attempt,*,columns=False):
    if engine not in ('tesseract','windows') or not re.fullmatch('[A-Za-z0-9_+.-]{1,80}',lang):
        raise CannotRead('ocr_config')
    program=shutil.which('powershell.exe' if engine=='windows' else 'tesseract')
    if not program:raise CannotRead('ocr_config')
    l,t,r,b=pixels(area,image.size)
    piece=ImageOps.autocontrast(image.crop((l,t,r,b)).convert('L'))
    if piece.resize((1,1)).getpixel((0,0))<120:piece=ImageOps.invert(piece)
    # Remove only known long ruling lines in the OCR input; keep the preview unmodified.
    draw=ImageDraw.Draw(piece)
    width=max(3,round(max(image.size)*.0036))
    for axis,lines in enumerate([horiz,vert]):
        for line in lines:
            if line.length<400:continue
            x1,y1,x2,y2=pixels((line.pos,line.lo,line.pos,line.hi) if axis else
                                (line.lo,line.pos,line.hi,line.pos),image.size)
            draw.line((x1-l,y1-t,x2-l,y2-t),fill=255,width=width)
    size=(1680,1440,1210)[min(2,attempt-1)]
    ratio=min(3.,size/max(piece.size))
    rw,rh=max(1,round(piece.width*ratio)),max(1,round(piece.height*ratio))
    piece=ImageOps.expand(piece.resize((rw,rh),Image.Resampling.LANCZOS),border=24,fill=255)
    if engine=='windows':
        target=Path.cwd()/'region.png'
        piece.save(target)
        try:
            raw=run([program,'-NoProfile','-NonInteractive','-File',str(ROOT/'scripts/ocr_windows.ps1'),
                     '-ImagePath',str(target),'-Language',lang,'-WordBoxes'],timeout)
        finally:target.unlink(missing_ok=True)
        parts=json.loads(raw.decode('utf-8-sig'))
    else:
        buf=io.BytesIO();piece.save(buf,'PNG')
        raw=run([program,'stdin','stdout','-l',lang,'--psm','4' if columns else '6','tsv'],timeout,buf.getvalue())
        parts=[]
        for line in raw.decode('utf-8-sig').splitlines()[1:]:
            cols=line.split('\t',11)
            if len(cols)==12 and cols[0]=='5':
                parts.append(dict(zip(('left','top','width','height','score','text'),cols[6:])))
    words=[]
    for w in parts[:12000]:
        value=normalized(w['text'])
        if not value or len(value)>500:continue
        x=l+(float(w['left'])-24)*(r-l)/rw
        y=t+(float(w['top'])-24)*(b-t)/rh
        rect=normalize((x,y,x+float(w['width'])*(r-l)/rw,y+float(w['height'])*(b-t)/rh),*image.size)
        if rect[0]<rect[2] and rect[1]<rect[3]:
            score=float(w.get('score',-1))
            words.append(Word(value,rect,'ocr',score=round(score,1) if 0<=score<=100 else None))
    return words


def ocr_latin(image,targets,engine,timeout):
    """Read isolated alphanumeric cells with a separate English recognizer.

    Linux has a native engine, while the optional Windows helper runs local
    LSTM data in WebAssembly. Only the temporary crop bytes reach either one.
    """
    if not targets:return []
    out=Path.cwd()
    slices=[]
    try:
        for i,(key,rect) in enumerate(targets):
            x,y,r,b=pixels(rect,image.size)
            dx=min((r-x)//10,round(max(image.size)*.005))
            dy=min((b-y)//10,round(max(image.size)*.005))
            if r-x<8 or b-y<8:continue
            piece=image.crop((x+dx,y+dy,r-dx,b-dy)).convert('L')
            if piece.resize((1,1)).getpixel((0,0))<120:piece=ImageOps.invert(piece)
            piece=ImageOps.autocontrast(piece)
            bbox=piece.point(lambda p:255 if p<150 else 0).getbbox()
            if not bbox or bbox[3]-bbox[1]<5:continue
            piece=piece.crop(bbox)
            scale=min(4,52/piece.height,900/piece.width)
            piece=ImageOps.expand(piece.resize((max(1,round(scale*piece.width)),max(1,round(scale*piece.height))),
                                                Image.Resampling.LANCZOS),border=22,fill=255)
            slices.append((key,rect,piece))
        if not slices:return []
        if engine=='windows':
            node=shutil.which('node.exe') or shutil.which('node')
            if not node or not (ROOT/'node_modules/tesseract.js-core').is_dir():return []
            for i,(_,_,piece) in enumerate(slices):piece.save(out/f'cell-{i}.png')
            raw=run([node,str(ROOT/'scripts/title_latin.mjs'),str(len(slices))],timeout)
            return [(k,rect,s) for (k,rect,_),s in zip(slices,json.loads(raw.decode('utf8'))) if s]
        # One bounded invocation regardless of the number of cells. Match each
        # result by coordinates so blank cells never shift following rows.
        raster=Image.new('L',(max(p.width for k,b,p in slices)+16,len(slices)*136),'white')
        for i,(_,_,p) in enumerate(slices):raster.paste(p,(8,i*136+(136-p.height)//2))
        buf=io.BytesIO();raster.save(buf,'PNG')
        raw=run(['tesseract','stdin','stdout','-l','eng','--psm','6','tsv'],timeout,buf.getvalue())
        groups=[[] for _ in slices]
        for line in raw.decode('utf8').splitlines()[1:]:
            cols=line.split('\t',11)
            if len(cols)==12 and cols[0]=='5' and cols[11].strip():
                index=(int(cols[7])+int(cols[9])//2)//136
                if 0<=index<len(groups):groups[index].append(cols[11].strip())
        return [(key,rect,' '.join(words)) for (key,rect,_),words in zip(slices,groups) if words]
    finally:
        if engine=='windows':
            for i in range(len(slices)):(out/f'cell-{i}.png').unlink(missing_ok=True)
