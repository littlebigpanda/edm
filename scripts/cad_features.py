"""Coordinate comparison of visible 2D CAD geometry with bounded output."""
from collections import Counter
import math
from ezdxf.path import make_path
from ezdxf.disassemble import recursive_decompose
from ezdxf import bbox
from edm.core.title_blocks.readers import CannotRead,cad_text


def rounded(x):
    x=float(x)
    if not math.isfinite(x) or abs(x)>1e10:raise CannotRead('limit')
    return round(x,5) or 0


def point(v):return [rounded(v.x),rounded(v.y)]


def features(doc,space):
    output=[]
    skipped=Counter()
    budget=0
    for i,e in enumerate(recursive_decompose(space)):
        if i>=20000:raise CannotRead('limit')
        kind=e.dxftype()
        if kind in ('ATTDEF','VIEWPORT'):continue
        d=e.dxf
        if d.get('invisible',0) or (kind=='ATTRIB' and d.flags&1):continue
        layer=doc.layers.get(d.layer) if d.layer in doc.layers else None
        if layer and (layer.is_off() or layer.is_frozen()):continue
        style=[d.color,d.get('true_color',None),d.linetype,d.lineweight,
               layer.dxf.color if layer else None,layer.dxf.linetype if layer else None,layer.dxf.lineweight if layer else None]
        text=''
        param=[]
        if kind in ('TEXT','ATTRIB','MTEXT'):
            text=cad_text(e.plain_text() if kind=='MTEXT' else d.text)
            if not text:continue
            if len(text)>1200:raise CannotRead('limit')
            anchor=point(d.insert)
            h=rounded(d.char_height if kind=='MTEXT' else d.height)
            param=[d.style,h,rounded(d.get('rotation',0)),d.tag if kind=='ATTRIB' else '']
            bounds=bbox.extents([e])
            if not bounds.has_data:
                skipped[kind]+=1
                continue
            x,y=point(bounds.extmin)
            r,b=point(bounds.extmax)
            path=[[x,y],[x,b],[r,b],[r,y],[x,y]]
        elif kind in ('ARC','LINE','LWPOLYLINE','POLYLINE','CIRCLE','ELLIPSE','SPLINE'):
            bounds=bbox.extents([e])
            if not bounds.has_data:
                skipped[kind]+=1
                continue
            size=max(bounds.size.x,bounds.size.y)
            path=[point(v) for v in make_path(e).flattening(max(size*.0007,1e-5),segments=6)]
            if not path:
                skipped[kind]+=1
                continue
            if kind in ('CIRCLE','ARC'):
                anchor=point(d.center)
                param=[rounded(d.radius)]
                text='R '+str(param[0])
            else:
                anchor=path[0]
                if kind=='LINE':
                    path=sorted(path)
                    anchor=path[0]
                    text='长度 '+str(rounded((d.end-d.start).magnitude))
        else:
            skipped[kind]+=1
            continue
        budget+=len(path)
        if budget>90000:raise CannotRead('limit')
        output.append(dict(kind=kind,layer=d.layer,anchor=anchor,points=path,text=text,params=param,style=style))
    if not output:raise CannotRead('objects')
    return dict(items=output,skipped=dict(skipped),units=doc.units)
