"""Independent title blocks on one physical sheet. Never merge values from separate regions."""
import time

from .fields import INLINE, collect, decode_label
from .readers import CannotRead
from .geometry import panel_frame
from .schema import CORE, FIELDS

LIMIT = 8


def _overlaps(a, b):
    overlap=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return overlap > .55*min((r[2]-r[0])*(r[3]-r[1]) for r in (a,b))


def _anchors(words):
    # For unruled tags require well-separated drawing-number labels. A repeated reading inside
    # one cell is a local conflict, not another drawing. Never guess from a bare part number.
    anchors=[]
    for word in words:
        match=INLINE.match(word.text[:100])
        key=word.tag or decode_label(match[1] if match else word.text[:100])
        if key=='code':
            x,y=word.box[:2]
            if not any(abs(x-a)<1500 and abs(y-b)<1500 for a,b in anchors):
                anchors.append((x,y))
        if len(anchors)>LIMIT:break
    if len(anchors)<2:return []
    boxes=[]
    for x,y in anchors:
        right=min([a-100 for a,b in anchors if a>x+1450 and abs(y-b)<1600]+[10000])
        bottom=min([b-100 for a,b in anchors if b>y+1450 and abs(x-a)<1600]+[10000])
        boxes.append((max(0,x-80),max(0,y-110),min(x+3900,right),min(y+4200,bottom)))
    return boxes


def _eligible(fields):
    present=set(fields)&set(CORE)
    return ('code' in present and len(present)>=2) or len(present)>=3


def compact(area, fields, via, media):
    return {'area':list(area),'method':via,'medium':media,
            'values':{k:v['value'] for k,v in fields.items() if k in FIELDS},
            'conflicts':[k for k,v in fields.items() if v.get('quality')=='conflict'],
            'missing':[k for k in CORE if k not in fields]}


def discover(image, words, geometry, result, options, deadline, read_page):
    config=options['config']
    _,grids,h,v=geometry
    if config.get('area') or config.get('zones') or config.get('panel_origin'):
        if config.get('area'):
            frame=panel_frame(config['area'],h,v)
            if frame:
                result['frame']=frame
                result['notes']=[n for n in result['notes'] if n!='frame_missing']
        return
    tagged=image.info.get('attribute_groups',[]) if not result['rotation'] else []
    regions=[(a,'table') for a in grids]
    regions.extend((a,'attribute') for a in tagged)
    if len(grids)<2 and len(tagged)<2:
        anchors=_anchors(words)
        if len(anchors)>LIMIT:
            result['notes'].append('panel_limit')
        regions.extend((a,'labels') for a in anchors[:LIMIT])
    if len(regions)<2:
        return
    matches=[]
    medium=result['medium']
    exhausted=False
    reads=0
    for area,via in regions:
        if len(matches)>=LIMIT:
            exhausted=True
            break
        if any(_overlaps(area,r['area']) for r in matches):
            continue
        if result.get('block') and tuple(result['block'])==tuple(area):
            fields=result['fields']
        else:
            _,_,fields=collect(words,grids,h,v,area)
            if (not _eligible(fields) and via=='table' and options['ocr_enabled'] and
                medium in ('pdf','image') and config['method']!='text' and (not words or medium=='image' or config['method']=='ocr')):
                if time.monotonic()+1.5>=deadline or reads>=LIMIT-1:
                    exhausted=True
                    continue
                reads+=1
                local={**options,'config':{**config,'area':list(area),'auto_rotate':False}}
                try:
                    candidate=read_page(image, words, medium, result['pages'], local,
                                        result['rotation'], geometry, deadline)
                    fields=candidate['fields']
                    if any(n in candidate['notes'] for n in ('ocr_timeout','ocr_unavailable')):
                        exhausted=True
                except (CannotRead,RuntimeError,OSError,ValueError):
                    exhausted=True
                    continue
        if _eligible(fields) and (via!='labels' or 'title' in fields and len(fields)>=3):
            matches.append(compact(area,fields,via,medium))
    if exhausted:
        result['notes'].append('panel_limit')
    if len(matches)<2:
        return
    # Keep near-aligned cells on the same row in the order the operator sees them.
    ordered=[]
    while matches:
        top=min(r['area'][1] for r in matches)
        row=sorted([r for r in matches if r['area'][1]<=top+150],key=lambda r:r['area'][0])
        ordered.extend(row)
        matches=[r for r in matches if r not in row]
    for i,r in enumerate(ordered,1):
        r['index']=i
    frames=[]
    for candidate in ordered:
        frame=panel_frame(candidate['area'],h,v)
        if frame:
            candidate['frame']=list(frame)
            if frame not in frames:frames.append(frame)
    if frames:
        result['frames']=frames
        result['notes']=[n for n in result['notes'] if n!='frame_missing']
    result['panels']=ordered
    result['notes']=[n for n in result['notes'] if n not in ('conflict','no_fields','block_missing')]
    result['notes'].append('multiple_blocks')
    result.update(fields={},missing=list(CORE),block=None,method='multiple')


def codes(result):
    return [v['values']['code'] for v in result.get('panels',[]) if v.get('values',{}).get('code')]


def unresolved(result):
    return len(result.get('panels',[]))>1 or 'panel_limit' in result.get('notes',[])


def choice(job, value):
    """Resolve one indexed area from the current server-side reading, never client supplied geometry."""
    from .service import object_data
    from .standards import digest
    from ..services import Conflict
    if set(object_data(value))!={'kind','index'} or value.get('kind')!='panel' or type(value['index']) is not int:
        raise ValueError('请按编号选择本页的一个标题栏')
    entries=job.result.get('panels',[])
    index=value['index']
    if job.status!='READY' or not 1<=index<=len(entries):
        raise Conflict('标题栏候选项已变化，请重新载入本页')
    selected=entries[index-1]
    if selected['index']!=index:raise Conflict('候选次序不符，请重新识别')
    return {'method':job.config.get('method','auto'),'rotation':job.result['rotation'],'auto_rotate':False,
        'area':selected['area'], 'aspect':job.result['aspect'],
        'panel_origin':{'index':index,'count':len(entries),'area':selected['area'],
            'generation':str(job.generation),'source_hash':job.source_hash,'page':job.page,
            'selection_hash':digest(selected)}}
