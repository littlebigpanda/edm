"""Deterministic sheet selection in the isolated reader, without access to the database."""
from .readers import CannotRead

FORMATS = {'A0': (841,1189), 'A1': (594,841), 'A2': (420,594),
           'A3': (297,420), 'A4': (210,297), 'A5': (148,210)}


def paper_size(mm):
    if not mm:
        return ''
    short, long = sorted(mm)
    return next((name for name,(a,b) in FORMATS.items() if abs(short-a)<=3 and abs(long-b)<=3), '')


def aligned(config, width, height):
    if config.get('rotation',0) in (90,270):
        width, height = height, width
    return 'aspect' not in config or abs(config['aspect']/(width/height)-1) <= .05


def select(config, image, medium, ocr):
    dimensions = image.info.get('pdf_mm')
    paper = paper_size(dimensions)
    notes = []
    if config.get('match'):
        # A specified paper size must be established, never guessed from aspect alone.
        matches = []
        for option in config['match']:
            expected = option['standard']['paper']
            if expected and expected != paper:
                continue
            if option['method']=='ocr' and (not ocr or medium in ('dxf','dwg')):
                continue
            if aligned(option, *image.size):
                matches.append(option)
        precise = [r for r in matches if r['standard']['paper']]
        candidates = precise or matches
        if len(candidates) == 1:
            config = candidates[0]
            notes.append('matched')
        else:
            config = {'method':'auto', 'rotation':0, 'auto_rotate':True}
            notes.append('match_ambiguous' if candidates else 'match_none')
    expected = config.get('standard',{}).get('paper')
    if expected:
        if dimensions and paper != expected:
            raise CannotRead('paper')
        if not dimensions:
            notes.append('paper_unknown')
    if config['method']=='ocr' and (not ocr or medium in ('dxf','dwg')):
        raise CannotRead('ocr_disabled')
    return config, paper, notes

def smart_select(options,image,result,medium,ocr):
    """Require positive evidence; ties never depend on database order."""
    from .panels import unresolved
    from .geometry import rotate
    import unicodedata
    norm=lambda s:unicodedata.normalize('NFKC',s).strip().casefold()
    if unresolved(result):return None,'多栏或未检查完，保留整页候选'
    paper=paper_size(image.info.get('pdf_mm'))
    blocks={norm(n):set() for n in image.info.get('cad_blocks',[])}
    for item in image.info.get('cad_tags',[]):
        blocks.setdefault(norm(item['block']),set()).add(norm(item['tag']))
    ranked=[]
    for option in options:
        meta=option['standard']
        if not aligned(option,*image.size):continue
        if option['method']=='ocr' and (not ocr or medium in ('dwg','dxf')):continue
        if option['method']=='text' and medium=='image':continue
        if meta['paper'] and paper and paper!=meta['paper']:continue
        block=norm(meta.get('block',''))
        tags=set(map(norm,meta.get('tags',[])))
        if (block or tags) and not any((not block or block==name) and tags<=found for name,found in blocks.items()):
            continue
        if meta['paper'] and not paper and not (block or tags):continue
        proof=[]
        if block:proof.append('块名 '+meta['block'])
        if tags:proof.append(f'{len(tags)} 个标记')
        if paper and meta['paper']:proof.append(paper+' 实测图幅')
        hit=False
        if option.get('area') and result.get('block'):
            l,t,r,b=rotate(result['block'],(option['rotation']-result['rotation'])%360)
            a,c,u,v=option['area']
            shared=max(0,min(r,u)-max(l,a))*max(0,min(b,v)-max(t,c))
            hit=shared>=.68*max((r-l)*(b-t),(u-a)*(v-c))
            if hit:proof.append('图签位置')
        if not proof:continue
        ranked.append(((bool(block),len(tags),bool(paper and meta['paper']),hit),option,'、'.join(proof)))
    if not ranked:return None,'没有足够的图幅、图签位置或 CAD 属性依据'
    best=max(item[0] for item in ranked)
    winners=[item for item in ranked if item[0]==best]
    if len(winners)!=1:return None,f'{len(winners)} 个模板依据相同，请手动核实'
    return winners[0][1],winners[0][2]
