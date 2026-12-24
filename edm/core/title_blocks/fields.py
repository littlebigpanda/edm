"""Drawing labels, candidate pairing and evidence. No document metadata is used as a guess."""
from dataclasses import dataclass
import re
import unicodedata

from .geometry import Box, SHEET, cell_at, center, contains, envelope

from .schema import FIELDS, CORE

LEADS=':：=·#_./- '
CJK='\u3400-\u9fff'


def normalized(text):
    value=unicodedata.normalize('NFKC',text).replace('\x00','')
    value=' '.join(value.split()).strip(' |│\t')
    return re.sub(fr'(?<=[{CJK}])\s+(?=[{CJK}])','',value)


def label_key(s):
    return re.sub(r'[\s_.:：/＃#\-]+','',normalized(s)).upper()


LABELS={label_key(token):k for k,(_,_,names) in FIELDS.items() for token in names}
# A bounded match over explicit labels. No unlabeled drawing number is promoted from a filename.
INLINE=re.compile(r'(?<![A-Za-z0-9])('+'|'.join(
    r'[\s_.-]*'.join(map(re.escape,token.replace(' ',''))) for token in
    sorted({t for x in FIELDS.values() for t in x[2]},key=lambda x:(-len(x),x)))+
    r')\.?(?=[\s:=#：]|$)',re.I)


@dataclass(frozen=True)
class Word:
    text:str
    box:Box
    source:str='pdf'
    tag:str=''
    score:float|None=None


def sorted_rows(words):
    lines=[]
    for word in sorted(words,key=lambda w:(center(w.box)[1],w.box[0])):
        y=center(word.box)[1]
        if lines and abs(y-center(lines[-1][0].box)[1])<max(22,min(word.box[3]-word.box[1],
              lines[-1][0].box[3]-lines[-1][0].box[1])*.60):
            lines[-1].append(word)
        else:lines.append([word])
    return [sorted(line,key=lambda w:w.box[0]) for line in lines]


def joined(words):
    return normalized(' '.join(' '.join(w.text for w in row) for row in sorted_rows(words)))


def decode_label(text):
    """Whole-cell label, including bilingual aliases."""
    key=label_key(text)
    if key in LABELS:return LABELS[key]
    keys={LABELS.get(label_key(t)) for t in re.split(r'[/\n]|(?<=[\u3400-\u9fff])\s+(?=[a-z])',text,flags=re.I) if t.strip()}
    return next(iter(keys)) if len(keys)==1 and None not in keys else None


def valid_value(key,value):
    v=normalized(value).strip(':= \t│|')
    if key in ('code','revision','format','scale','sheet','material'):
        v=re.sub(r'\s*([./:\-_])\s*',r'\1',v)
    if not v or len(v)>FIELDS[key][1] or not any(c.isalnum() for c in v):return ''
    if decode_label(v):return ''
    if key=='revision' and (len(v)>24 or re.search(r'\s.{5,}',v)):return ''
    if key=='code' and (re.search(r'[Ø±×]|^[+]=?',v) or len(v.split())>5):return ''
    return v


def label_count(words,area):
    found=set()
    for w in words:
        if not contains(area,center(w.box)):continue
        if w.tag:found.add(w.tag)
        else:
            match=INLINE.match(w.text[:75])
            if match:found.add(LABELS.get(label_key(match[1])))
    return len(found.intersection(CORE))*4+len(found-{None})


def paired_cell(scope,cell,labels,h,v):
    x,y,r,b=cell
    right=cell_at(scope,(r+45,(y+b)/2),h,v) if r+45<scope[2] else None
    below=cell_at(scope,((x+r)/2,b+45),h,v) if b+45<scope[3] else None
    left=cell_at(scope,(x-45,(y+b)/2),h,v) if x-45>scope[0] else None
    if (labels.get(right) or labels.get(left)) and not labels.get(below):return below
    return right


def scan_targets(words,area,h,v,zones):
    cells={}
    for word in words:
        if contains(area,center(word.box)):
            cells.setdefault(cell_at(area,center(word.box),h,v),[]).append(word)
    labels={b:decode_label(joined(group)) for b,group in cells.items()}
    targets=[]
    for cell,key in labels.items():
        if key in ('revision','code','material','scale','format','sheet') and key not in zones:
            other=paired_cell(area,cell,labels,h,v)
            if other and not labels.get(other):
                targets.append((key,other))
    for key,zone in zones.items():
        if key in ('revision','code','material','scale','format','sheet'):
            targets.append((key,zone))
    return targets[:12]


def collect(words,grids,h,v,area=None,zones=None):
    """Associate a label with its own value cell. Never skip an empty cell to find a value."""
    words=[w for w in words if w.text and len(w.text)<=600 and w.box[2]>w.box[0] and w.box[3]>w.box[1]]
    zones=zones or {}
    original=words
    if not area and grids:
        area=max(grids,key=lambda g:label_count(words,g))
    mode='table' if area in grids else 'custom' if area else 'labels'
    if not area:
        anchors=[w for w in words if w.tag or INLINE.match(w.text[:90])]
        fields={w.tag or decode_label(INLINE.match(w.text[:90])[1]) for w in anchors}
        if len(fields.intersection(CORE))>=2:
            box=envelope([w.box for w in anchors],160,165)
            area=(*box[:2],min(10000,box[2]+3100),min(10000,box[3]+390))
        elif not any(w.tag for w in anchors):
            # For a single printed label, surface a hint but do not claim a frame was found.
            words=anchors
    scope=area or SHEET
    local=[w for w in words if contains(scope,center(w.box),25)]
    by_key={k:[] for k in FIELDS}
    def add(key,raw,group,cell,kind,match=''):
        if not key or not group:return
        value=valid_value(key,raw)
        if not value:return
        box=envelope([t.box for t in group])
        source='ocr' if any(t.source=='ocr' for t in group) else group[0].source
        band='review' if source=='ocr' or kind=='near' else 'direct'
        item={'value':value,'box':box,'cell':cell or box,'source':source,
              'rule':kind,'quality':band,'label':match[:52]}
        scores=[w.score for w in group if w.score is not None]
        if scores:item['ocr_score']=round(sum(scores)/len(scores),1)
        candidates=by_key[key]
        if all(c['value']!=value for c in candidates) and len(candidates)<6:
            candidates.append(item)
    def read_inline(group):
        s=joined(group)
        matches=list(INLINE.finditer(s[:600]))
        if not matches or matches[0].start()>0:return False
        for i,match in enumerate(matches):
            right=matches[i+1].start() if i+1<len(matches) else len(s)
            raw=s[match.end():right].lstrip(' :=#')
            if raw:
                key=LABELS.get(label_key(match[1]))
                add(key,raw,group,None,'inline',match[1])
        return True
    for w in local:
        if w.tag in by_key:add(w.tag,w.text,[w],None,'attribute',FIELDS[w.tag][0])
    # A grid provides the strongest association, even on pages containing unrelated callouts.
    cells={}
    grid=bool(area and h and v and any(
        (abs(l.pos-area[1])<125 or area[1]<l.pos<area[3]) and
        l.lo<area[0]+300 and l.hi>area[2]-300 for l in h))
    if grid:
        for word in local:
            cell=cell_at(scope,center(word.box),h,v)
            cells.setdefault(cell,[]).append(word)
        labels={b:decode_label(joined(group)) for b,group in cells.items()}
        for cell,group in sorted(cells.items(),key=lambda p:(p[0][1],p[0][0])):
            key=labels[cell]
            if not key:
                read_inline(group)
                continue
            target=paired_cell(scope,cell,labels,h,v)
            if target and target in cells and not labels.get(target):
                vals=cells[target]
                if not any(w.tag and w.tag!=key for w in vals):
                    add(key,joined(vals),vals,target,'cell',joined(group))
    if not grid or len(cells)<=1:
        for row in sorted_rows(local):
            if len(row)==1 and not row[0].tag:read_inline(row)
            elif len(row)>1:
                # Multiple text runs on a single horizontal baseline.
                segments=[]
                for w in row:
                    if not segments:
                        segments.append([w]);continue
                    prior=segments[-1][-1]
                    if w.box[0]-prior.box[2]<=max(40,(w.box[3]-w.box[1])*.6):segments[-1].append(w)
                    else:segments.append([w])
                for i,group in enumerate(segments):
                    label=joined(group)
                    key=decode_label(label)
                    if key and i+1<len(segments):
                        nxt=segments[i+1]
                        if not decode_label(joined(nxt)) and nxt[0].box[0]-group[-1].box[2]<3300:
                            add(key,joined(nxt),nxt,None,'near',label)
                    else:read_inline(group)
    if area and not by_key['sheet'] and 'sheet' not in zones:
        # Chinese title blocks frequently print "共 N 张 / 第 M 张" with no label.
        # Restrict this inference to the identified title area and two explicit units.
        numeric=r'[0-9一二三四五六七八九十百零〇两]{1,7}'
        current=rf'第\s*{numeric}\s*[张页頁]'
        total=rf'共\s*{numeric}\s*[张页頁]'
        tokens=[]
        for group in sorted_rows(local):
            line=joined(group)
            match=re.search(rf'{current}[\s,，、/]*{total}|{total}[\s,，、/]*{current}',line)
            if match:
                add('sheet',match[0].replace('/',' '),group,None,'pagination')
            else:
                for w in group:
                    if re.fullmatch(current+'|'+total,w.text):
                        tokens.append(w)
        if len(tokens)==2 and len({x.text[0] for x in tokens})==2 and not by_key['sheet']:
            add('sheet',joined(tokens),tokens,None,'pagination')
    for key,zone in zones.items():
        selected=[w for w in original if contains(zone,center(w.box))]
        by_key[key]=[]
        if selected:add(key,joined(selected),selected,zone,'zone',FIELDS[key][0])
    items={}
    for key,values in by_key.items():
        if not values:continue
        pick=values[0].copy()
        pick['alternatives']=values[1:]
        if len(values)>1:pick['quality']='conflict'
        items[key]=pick
    if mode=='labels' and area:
        areas=[item['box'] for item in items.values()]+[w.box for w in local if INLINE.match(w.text[:80])]
        if areas:area=envelope(areas,95,120)
    return area,mode,items
