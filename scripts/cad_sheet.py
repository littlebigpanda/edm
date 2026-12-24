"""Offline CAD rendering and physical separation. All paths relative to a private job folder."""
from pathlib import Path
from hashlib import sha256
from collections import Counter
from xml.etree import ElementTree
import os,sys,json,math,re

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',OMP_THREAD_LIMIT='1',
    XDG_CACHE_HOME=str(Path.cwd()/'cache'),XDG_CONFIG_HOME=str(Path.cwd()/'config'),
    MPLCONFIGDIR=str(Path.cwd()/'mpl'))
if os.name!='nt':
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(78,81))
    resource.setrlimit(resource.RLIMIT_FSIZE,(40*1024**2,40*1024**2))

import ezdxf
from ezdxf import bbox,xref
from ezdxf.fonts import fonts
from ezdxf.addons.drawing import Frontend,RenderContext,svg,layout,config
from edm.core.title_blocks import dwg
from edm.core.title_blocks.readers import dxf_page,CannotRead,cad_text

LIMIT=12*1024**2
SUPPORTED={'INSERT','ATTRIB','ATTDEF','TEXT','MTEXT','LWPOLYLINE','LINE','CIRCLE','ARC',
           'POLYLINE','ELLIPSE','SPLINE','HATCH','SOLID','POINT','TRACE'}
def check(ok,msg):
    if not ok:raise CannotRead(msg)


def vector(doc,space,entities=None,theme='color',hidden=(),profile=None):
    import unicodedata
    profile=profile or {}
    def key(value):return unicodedata.normalize('NFKC',value).strip().casefold()
    faces={'noto':'NotoSansSC.ttf','sans':'DejaVuSans.ttf','mono':'DejaVuSansMono.ttf','serif':'DejaVuSerif.ttf'}
    styles={key(r['source']):faces[r['target']] for r in profile.get('fonts',[])}
    strokes={key(r['source']):r['target'] for r in profile.get('lines',[])}
    patterns={'solid':(),'dash':(6.,3.),'center':(10.,2.,2.,2.),'dot':(.45,2.)}
    if styles:
        import matplotlib
        fonts.font_manager.scan_folder(Path(matplotlib.get_data_path())/'fonts/ttf')
    class ViewContext(RenderContext):
        def resolve_font(self,entity):
            if styles and entity.dxftype() in ('TEXT','MTEXT','ATTRIB','ATTDEF'):
                text=entity.plain_text() if entity.dxftype()=='MTEXT' else entity.dxf.text
                if not text.isascii():return fonts.find_font_face(faces['noto'])
            return super().resolve_font(entity)
        def resolve_linetype(self,entity,*,resolved_layer=None):
            mapped=strokes.get(key(resolved_layer or self.resolve_layer(entity)))
            if mapped:return ('EDM_'+mapped.upper(),patterns[mapped])
            return super().resolve_linetype(entity,resolved_layer=resolved_layer)
    # Resolve only the bundled face. Do not resolve font paths supplied by an uploaded drawing.
    fonts.font_manager.scan_folder(ROOT/'edm/core/fonts')
    for style in doc.styles:
        style.dxf.font=styles.get(key(style.dxf.name),styles.get('*',faces['noto']))
        style.dxf.bigfont=''
    for record in doc.blocks:
        for e in record:
            if e.dxftype() in ('TEXT','ATTRIB','ATTDEF'):e.dxf.text=cad_text(e.dxf.text) if '\\U+' in e.dxf.text else e.dxf.text
    for name in hidden:
        if name in doc.layers:doc.layers.get(name).off()
    context=ViewContext(doc)
    context.linetype_scale*=profile.get('scale',1)
    dark=theme=='dark'
    cfg=config.Configuration(lineweight_scaling=profile.get('weight',1),background_policy=config.BackgroundPolicy.BLACK if dark else config.BackgroundPolicy.WHITE,
        color_policy=config.ColorPolicy.BLACK if theme=='mono' else config.ColorPolicy.COLOR,
        line_policy=config.LinePolicy.ACCURATE,proxy_graphic_policy=config.ProxyGraphicPolicy.IGNORE)
    back=svg.SVGBackend()
    render=Frontend(context,back,config=cfg)
    render.draw_layout(space,filter_func=(lambda e:e in entities) if entities is not None else None)
    s=back.get_string(layout.Page(0,0))
    check(0<len(s)<=LIMIT,'limit')
    root=ElementTree.fromstring(s)
    _,_,w,h=map(float,root.attrib['viewBox'].split())
    check(0<min(w,h)<=max(w,h) and math.isfinite(w+h),'limit')
    scale=2048/max(w,h)
    s=re.sub(r'width="[^"]+" height="[^"]+"',f'width="{max(1,round(w*scale))}" height="{max(1,round(h*scale))}"',s,count=1)
    allowed={'svg','defs','style','rect','g','path','polygon','polyline','circle','line'}
    count=0
    for element in root.iter():
        tag=element.tag.rsplit('}',1)[-1]
        check(tag in allowed and not any(k.lower().startswith('on') or 'href' in k.lower()
              for k in element.attrib),'unsupported')
        if tag=='path':count+=1
    check(count and not any(x in s.lower() for x in ('url(','@import','javascript:','<script')),'unsupported')
    return s.encode(),count


def extents(entity):
    bounds=bbox.extents([entity],fast=False)
    check(bounds.has_data,'objects')
    a,b=bounds.extmin,bounds.extmax
    check(all(math.isfinite(v) and abs(v)<1e9 for v in (*a,*b)) and abs(a.z)<1e-6 and abs(b.z)<1e-6,'objects')
    return (a.x,a.y,b.x,b.y)


def verify_space(space):
    out=[]
    for e in space:
        kind=e.dxftype()
        check(kind in SUPPORTED,'objects')
        extra=[]
        if kind in ('TEXT','MTEXT','ATTRIB'):
            extra=[e.dxf.get('tag','') if kind=='ATTRIB' else '',e.plain_text() if kind=='MTEXT' else e.dxf.text]
        elif kind=='INSERT':
            extra=[e.dxf.name,sorted((a.dxf.tag,a.dxf.text) for a in e.attribs)]
        out.append((kind,e.dxf.layer,*[round(n,5) for n in extents(e)],repr(extra)))
    return sorted(out)


def separate(doc,request,plane):
    space=doc.modelspace()
    panels=request['panels']
    check(2<=len(panels)<=8 and not any(len(p) for p in doc.layouts if not p.is_modelspace),'layout')
    check(len(space)<=12000,'limit')
    for block in doc.blocks:
        for e in block:
            check(e.dxftype() in SUPPORTED and not e.has_extension_dict and not e.xdata,'objects')
    xmin,ymax,factor,width,height=plane
    boxes=[]
    for p in panels:
        check(p.get('frame') and p.get('area'),'frame')
        x,y,u,v=p['frame']
        check(x<u and y<v,'frame')
        boxes.append((xmin+(x*width/10000-42)/factor,ymax-(v*height/10000-42)/factor,
                      xmin+(u*width/10000-42)/factor,ymax-(y*height/10000-42)/factor))
    eps=2.2/factor
    for i,(l,b,r,t) in enumerate(boxes):
        for x,y,u,v in boxes[:i]:
            check(min(u,r)-max(x,l)<=eps or min(t,v)-max(y,b)<=eps,'overlap')
    groups=[[] for box in boxes]
    for entity in space:
        x,y,u,v=extents(entity)
        hits=[i for i,(l,b,r,t) in enumerate(boxes) if x>=l-eps and u<=r+eps and y>=b-eps and v<=t+eps]
        check(len(hits)==1,'crossing')
        groups[hits[0]].append(entity)
    check(all(groups),'frame')
    result=[]
    # Import only selected entities and referenced definitions into a blank document.
    for i,items in enumerate(groups):
        folder=Path('frame-'+str(i))
        folder.mkdir()
        target=ezdxf.new('R2010',units=doc.units)
        target.header['$DIMSTYLE']='Standard'
        selected=set(items)
        importer=xref.Loader(doc,target)
        importer.load_modelspace(filter_fn=lambda e:e in selected)
        importer.execute()
        target.saveas(folder/'part.dxf')
        dwg.decode(folder,write=True)
        dwg.decode(folder)
        reopened=ezdxf.readfile(folder/'decoded.dxf')
        check(not any(len(p) for p in reopened.layouts if not p.is_modelspace),'objects')
        check(verify_space(items)==verify_space(reopened.modelspace()),'validation')
        # Render from an unmodified copy to avoid changing the source style table between outputs.
        fresh=ezdxf.readfile('decoded.dxf')
        handles={e.dxf.handle for e in items}
        chosen={e for e in fresh.modelspace() if e.dxf.handle in handles}
        actual,n=vector(reopened,reopened.modelspace())
        expected,_=vector(fresh,fresh.modelspace(),chosen)
        check(expected==actual,'validation')
        result.append(dict(index=i+1,entities=len(items),paths=n,view_sha256=sha256(actual).hexdigest(),
                           bounds=[round(v,5) for v in boxes[i]]))
    return {'parts':result}


def run():
    spec=json.loads(Path('request.json').read_bytes())
    dw=spec['dwg']
    if dw:dwg.decode(Path.cwd())
    path=Path('decoded.dxf' if dw else 'source.dxf')
    image,_,_,_=dxf_page(path,spec['page'],dwg=dw)
    doc=ezdxf.readfile(path)
    if spec['action']=='split':
        check(dw and spec['page']==1,'layout')
        return separate(doc,spec,image.info['plane'])
    name=image.info.get('cad_layout',{}).get('name','Model')
    space=doc.modelspace()
    if dw and not image.info['cad_layout']['model']:
        spaces=[s for s in doc.layouts if not s.is_modelspace and cad_text(s.name)[:100]==name]
        check(len(spaces)==1,'layout')
        space=spaces[0]
    if spec['action']=='features':
        from scripts.cad_features import features
        return dict(features(doc,space),name=name,layouts=image.info.get('cad_layout',{}).get('layouts',1))
    layers=Counter(e.dxf.layer for e in space)
    check(len(layers)<=512,'limit')
    styles=[s.dxf.name for s in doc.styles][:128]
    svg_data,count=vector(doc,space,theme=spec['theme'],hidden=spec['hidden'],profile=spec.get('profile'))
    Path('view.svg').write_bytes(svg_data)
    return {'name':name,'styles':styles,'layouts':image.info.get('cad_layout',{}).get('layouts',1),'paths':count,'layers':layers,'entities':len(space)}


if __name__=='__main__':
    try:reply={'ok':True,**run()}
    except CannotRead as exc:reply={'ok':False,'error':str(exc)}
    except Exception:reply={'ok':False,'error':'invalid'}
    Path('reply.json').write_text(json.dumps(reply),'utf8')
