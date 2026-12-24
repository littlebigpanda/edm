"""Axis-aligned frame and title grid detection. All public coordinates use 1/10000 of the upright sheet."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np
from PIL import Image

SHEET = (0, 0, 10000, 10000)
Box = tuple[int, int, int, int]


def normalize(box, width, height):
    return tuple(max(0, min(10000, round(v * 10000 / scale))) for v, scale in zip(box, (width,height)*2))


def pixels(box, size):
    return tuple(round(v * n / 10000) for v,n in zip(box, size*2))


def contains(box, point, pad=0):
    x,y=point
    return box[0]-pad<=x<=box[2]+pad and box[1]-pad<=y<=box[3]+pad


def center(box):
    return ((box[0]+box[2])/2,(box[1]+box[3])/2)


def envelope(boxes, dx=0, dy=0):
    if not boxes:return None
    return (max(0,min(b[0] for b in boxes)-dx),max(0,min(b[1] for b in boxes)-dy),
            min(10000,max(b[2] for b in boxes)+dx),min(10000,max(b[3] for b in boxes)+dy))


def rotate(box, angle):
    x,y,r,b=box
    if angle==90:return 10000-b,x,10000-y,r
    if angle==180:return 10000-r,10000-b,10000-x,10000-y
    if angle==270:return y,10000-r,b,10000-x
    return box


@dataclass(frozen=True)
class Line:
    pos:int
    lo:int
    hi:int

    @property
    def length(self):return self.hi-self.lo


def segments(ink):
    """Join a few missing pixels, then find long straight ink runs in one orientation."""
    height,width=ink.shape
    distance=max(1,min(3,width//500))
    mask=ink.copy()
    for gap in range(1,distance+1):
        bridged=ink[:,:-gap-1] & ink[:,gap+1:]
        for step in range(1,gap+1):
            mask[:,step:step+bridged.shape[1]] |= bridged
    # Band thickness is not the number of real grid lines.
    edges=np.diff(np.pad(mask.astype(np.int8),((0,0),(1,1))),axis=1)
    y,lo=np.nonzero(edges==1)
    _,hi=np.nonzero(edges==-1)
    indexes=np.flatnonzero((hi-lo)>=max(13,width*.032))
    if len(indexes)>14000:return []
    clusters=[]
    for i in indexes:
        a,b,row=int(lo[i]),int(hi[i]),int(y[i])
        for last in reversed(clusters[-24:]):
            if row-last[1]>2:continue
            if min(b,last[3])-max(a,last[2])>=.86*max(b-a,last[3]-last[2]):
                last[1]=row
                if b-a>last[3]-last[2]:last[2:]=[a,b]
                break
        else:clusters.append([row,row,a,b])
    result=[Line(round((top+bottom)*5000/height),round(a*10000/width),round(b*10000/width))
            for top,bottom,a,b in clusters if bottom-top<max(10,height*.018)]
    return sorted(result,key=lambda line:-line.length)[:240]


def _close(line,start,end,delta=65):
    return line.lo<=start+delta and line.hi>=end-delta


def find_frame(horiz,vert):
    candidates=[]
    for upper in (l for l in horiz if l.pos<=2400 and l.length>=5550):
        for lower in (l for l in horiz if l.pos>=7600 and l.length>=5550):
            left,right=max(upper.lo,lower.lo),min(upper.hi,lower.hi)
            if right-left<5500:continue
            edges=[l for l in vert if _close(l,upper.pos,lower.pos,90)]
            if not edges:continue
            a=min(edges,key=lambda l:abs(l.pos-left))
            b=min(edges,key=lambda l:abs(l.pos-right))
            if abs(a.pos-left)>100 or abs(b.pos-right)>100:continue
            # A scanned page edge (almost full bleed) is not itself a drawing frame.
            if min(a.pos,upper.pos,10000-b.pos,10000-lower.pos)<6:continue
            error=sum(abs(i-j) for i,j in ((a.lo,upper.pos),(b.lo,upper.pos),
                    (a.hi,lower.pos),(b.hi,lower.pos),(a.pos,left),(b.pos,right)))
            if b.pos-a.pos<5500:continue
            size=(b.pos-a.pos)*(lower.pos-upper.pos)
            candidates.append((size/1e5-error*.14,(a.pos,upper.pos,b.pos,lower.pos)))
    return max(candidates)[1] if candidates else None


def _axes(lines,lo,hi,minimum):
    """Candidate ends observed on multiple separators or a single edge of the sheet."""
    counts=Counter()
    for line in lines:
        if minimum<=line.length<=8000 and line.lo>=lo-130 and line.hi<=hi+130:
            pair=next((pair for pair in counts if abs(pair[0]-line.lo)<50 and abs(pair[1]-line.hi)<50),None)
            counts[pair or (line.lo,line.hi)]+=1
    return [pair for pair,n in counts.most_common(28)]


def find_grids(horiz,vert,frame):
    """Pair separator extents and score intersections, rather than assuming a fixed corner."""
    x0,y0,x1,y1=frame or SHEET
    areas={}
    along_x=_axes(horiz,x0,x1,950)
    along_y=_axes(vert,y0,y1,450)
    for x,r in along_x:
        for y,b in along_y:
            width,height=r-x,b-y
            if width*height>31_000_000 or width<height*.22:continue
            h=[line for line in horiz if y-50<=line.pos<=b+50 and _close(line,x,r)]
            v=[line for line in vert if x-50<=line.pos<=r+50 and _close(line,y,b)]
            if len(h)<3 or len(v)<2:continue
            hpos=unique([l.pos for l in h])
            vpos=unique([l.pos for l in v])
            if len(hpos)<3 or len(vpos)<2:continue
            if max(abs(hpos[0]-y),abs(hpos[-1]-b),abs(vpos[0]-x),abs(vpos[-1]-r))>78:continue
            area=(vpos[0],hpos[0],vpos[-1],hpos[-1])
            score=3*min(8,len(hpos))+2*min(7,len(vpos))
            score+=min(8,width*height/1e6)
            if b>y1-450:score+=8
            if x<x0+450 or r>x1-450:score+=4
            if width>=1800:score+=2
            areas[area]=score
    return sorted(areas,key=lambda a:-areas[a])[:12]


def unique(positions,delta=39):
    seen=[]
    for x in sorted(positions):
        if not seen or x-seen[-1]>delta:seen.append(x)
    return seen


def detect(image):
    reduced=image.convert('L')
    reduced.thumbnail((1550,1550),Image.Resampling.LANCZOS)
    gray=np.asarray(reduced)
    ink=gray<173 if gray.mean()>120 else gray>95
    h=segments(ink);v=segments(ink.T)
    frame=find_frame(h,v)
    return frame,find_grids(h,v,frame),h,v


def cell_at(box,point,horiz,vert):
    x,y=point
    hs=[l.pos for l in horiz if l.lo-25<=x<=l.hi+25 and box[1]+35<l.pos<box[3]-35]
    vs=[l.pos for l in vert if l.lo-25<=y<=l.hi+25 and box[0]+35<l.pos<box[2]-35]
    return (max([i for i in vs if i<x]+[box[0]]),max([i for i in hs if i<y]+[box[1]]),
            min([i for i in vs if i>x]+[box[2]]),min([i for i in hs if i>y]+[box[3]]))


def orientations(geometry):
    """Rotate detected segments, not the raster, when ranking the four possible page directions."""
    frame,grids,h,v=geometry
    yield 0,geometry
    for angle in (90,180,270):
        h,v=([Line(l.pos,10000-l.hi,10000-l.lo) for l in v],
             [Line(10000-l.pos,l.lo,l.hi) for l in h])
        frame=rotate(frame,90) if frame else None
        yield angle,(frame,find_grids(h,v,frame),h,v)

def panel_frame(area,horiz,vert):
    """An independent outline around one title. Check all four endpoints, not just intersections."""
    x,y,r,b=area
    width,height=r-x,b-y
    # An interior table rectangle alone is not a sheet boundary.
    upper=[l for l in horiz if l.length>=max(1550,width*1.17)
           and 6<=l.pos<=y+65 and _close(l,x,r,65)][:64]
    lower=[l for l in horiz if l.length>=max(1550,width*1.17)
           and b-65<=l.pos<=9994 and _close(l,x,r,65)][:64]
    matches=[]
    for top in upper:
        for bot in lower:
            if bot.pos-top.pos<max(1100,height*1.14):continue
            if abs(top.lo-bot.lo)>85 or abs(top.hi-bot.hi)>85:continue
            left,right=max(top.lo,bot.lo),min(top.hi,bot.hi)
            if (right-left)*(bot.pos-top.pos)<2.05*width*height:continue
            lines=[v for v in vert if abs(v.lo-top.pos)<85 and abs(v.hi-bot.pos)<85]
            if len(lines)<2:continue
            lo=min(lines,key=lambda v:abs(v.pos-left))
            hi=min(lines,key=lambda v:abs(v.pos-right))
            if lo.pos<6 or hi.pos>9994 or abs(lo.pos-left)>85 or abs(hi.pos-right)>85:continue
            bounds=(lo.pos,top.pos,hi.pos,bot.pos)
            matches.append(((hi.pos-lo.pos)*(bot.pos-top.pos),bounds))
    return min(matches)[1] if matches else None
