"""Read a single sheet. No access to Django, accounts, paths supplied by a client or external services."""
import re
import time

from .geometry import detect, rotate, envelope, orientations, SHEET
from .fields import CORE, FIELDS, Word, collect, scan_targets, valid_value, label_count
from .readers import CannotRead, ocr_latin, ocr_words, pdf_page, image_page, dxf_page

from .schema import VERSION, SUPPORTED
from .panels import discover
from .layout_match import select as select_layout


def combine_columns(primary,secondary):
    """Merge two reads of the same crop, not detections from different title tables."""
    for key,other in secondary.items():
        other={**other,'columns':True}
        first=primary.get(key)
        if not first:
            primary[key]=other
            continue
        if first['value']==other['value']:
            first['confirmed_by_second_read']=True
            continue
        # A correct English name printed after a Chinese label can also be
        # recognized confidently. Prefer another reading only with stronger
        # evidence in the same value cell, retaining both candidates.
        same=first.get('cell')==other.get('cell')
        named=key in ('title','surface_finish','designer')
        prefer=(same and named and other.get('ocr_score',0)>first.get('ocr_score',0)+5 and
                len(re.findall(r'[\u3400-\u9fff]',other['value']))>=2 and
                not re.search(r'[\u3400-\u9fff]',first['value']))
        pick,extra=(other,first) if prefer else (first,other)
        choices=[]
        seen={pick['value']}
        for candidate in [extra,*pick.get('alternatives',[]),*extra.get('alternatives',[])]:
            if candidate['value'] in seen:continue
            seen.add(candidate['value'])
            choices.append({k:v for k,v in candidate.items() if k!='alternatives'})
        primary[key]={**pick,'quality':'conflict','alternatives':choices[:5]}


def add_latin(fields,hits):
    """Disagreements are explicit, even when one reading looks more like a number."""
    for key,cell,raw in hits:
        v=valid_value(key,raw)
        if not v or not re.fullmatch(r'[a-zA-Z0-9._/#:% +×()\-]+',v):continue
        if key=='material' and not re.search(r'\d',v):continue
        if key=='format' and not re.fullmatch(r'[AaBb]\d.*',v):continue
        if key=='scale' and not re.search(r'[:/]',v):continue
        if key=='sheet' and not re.search(r'\d',v):continue
        if key=='code' and not re.search(r'\d',v):continue
        old=fields.get(key)
        if old and old['source']!='ocr':continue
        candidate={'value':v,'source':'latin','rule':'cell','label':FIELDS[key][0],
                   'box':cell,'cell':cell,'quality':'review','alternatives':[]}
        if not old:
            fields[key]=candidate
        elif v==old['value']:
            old['confirmed_by_second_read']=True
        elif not any(a['value']==v for a in old['alternatives']):
            old['quality']='conflict'
            # Only favour a Latin reading when a numeric identifier appears
            # interspersed with ideographs, keeping both for the operator.
            if (key in ('code','revision','material') and re.search(r'[\u3400-\u9fff]',old['value'])
                    and re.search(r'[A-Za-z0-9]',old['value']) and not old['alternatives']):
                candidate['quality']='conflict'
                candidate['alternatives']=[{k:x for k,x in old.items() if k!='alternatives'}]
                fields[key]=candidate
            elif len(old['alternatives'])<5:
                del candidate['alternatives']
                old['alternatives'].append(candidate)


def recover_missing_scan_fields(image, region, grids, h, v, zones, options, until, fields, notes):
    """One bounded alternate scale on the same region. Never infer a key from value shape or filename."""
    if not region or options['engine']!='tesseract':
        return []
    expected = set(CORE) | set(zones) | set(options['config'].get('standard',{}).get('required',[]))
    # Sheet numbering and paper size matter for batch checks even when no template was selected.
    if grids:
        expected.update(('sheet','format'))
    missing = expected - fields.keys()
    remaining = until - time.monotonic()
    if not missing or remaining <= 2:
        return []
    try:
        attempt = 2 if options['attempt']==1 else 1
        tokens = ocr_words(image,region,h,v,'tesseract',options['language'],
                           min(12,remaining-1),attempt)
        _,_,readings = collect(tokens,grids,h,v,region,zones)
        recovered = missing & readings.keys()
        for key in sorted(recovered):
            fields[key]={**readings[key],'rescaled':True}
        if recovered:notes.append('ocr_rescaled')
        return [target for target in scan_targets(tokens,region,h,v,zones) if target[0] in missing]
    except (CannotRead,OSError,ValueError,TypeError,KeyError):
        notes.append('single_engine')
        return []


def read_drawing(source,options,output,opened=None):
    suffix=source.suffix.lower()
    page=options['page']
    if suffix=='.pdf':image,words,count,medium=pdf_page(source,page)
    elif suffix=='.dxf':image,words,count,medium=dxf_page(source,page,dictionary=options.get('dictionary'))
    elif suffix=='.dwg':
        if not options.get('dwg'):raise CannotRead('dwg_engine')
        image,words,count,medium=dxf_page(source.with_name('decoded.dxf'),page,dwg=True,dictionary=options.get('dictionary'))
    elif suffix in SUPPORTED:image,words,count,medium=image_page(source,suffix,page)
    else:raise CannotRead('unsupported')
    if opened is not None:opened(count)
    smart=options['config'].get('match') if options['config'].get('smart') else None
    base={'method':'auto','rotation':0,'auto_rotate':True} if smart else options['config']
    config,paper,layout_notes=select_layout(base,image,medium,options['ocr_enabled'])
    options={**options,'config':config}
    angle=config['rotation']
    automatic=(not angle and medium not in ('dxf','dwg') and config['method']=='auto' and
        config.get('auto_rotate',True) and not any(config.get(k) for k in ('area','aspect','zones')))
    geometry=detect(image)
    choices=[]
    for a,g in orientations(geometry):
        if not automatic and a!=angle:continue
        frame,grids,h,v=g
        # A corner alone is insufficient. Turning the page must also yield
        # two or more labelled core fields in the candidate orientation.
        if automatic and a and not grids:continue
        spans=words if not a else [Word(w.text,rotate(w.box,a),w.source,w.tag) for w in words]
        score=max([label_count(spans,box)*10+(8 if box[3]>(frame or SHEET)[3]-460 else 0)
                   for box in grids],default=-1)
        choices.append((score,a,g,spans))
        if not automatic:break
    best=None
    deadline=time.monotonic()+options['ocr_seconds']
    for score,a,g,spans in sorted(choices,key=lambda t:-t[0]):
        if best is not None and time.monotonic()>=deadline-.3 and a!=angle:continue
        page_image=image.rotate(-a,expand=True) if a else image
        # Re-measure the selected raster after a turn. Rotating normalized
        # coordinates alone can move a grid stroke by one OCR pixel.
        result=_read_page(page_image,spans,medium,count,options,a,detect(page_image) if a else g,deadline)
        fields=result['fields']
        recognized=len(set(fields).intersection(CORE))
        rank=(recognized,len(fields),a==angle)
        if a!=angle and recognized<2:continue
        if best is None or rank>best[0]:best=(rank,page_image,result,spans)
        if not automatic or recognized>=2 or a==0 and recognized and words:break
    if not best:raise CannotRead('timeout')
    _,page_image,result,winning_words=best
    discover(page_image,winning_words,detect(page_image) if result['rotation'] else geometry,
             result,options,deadline,_read_page)
    if smart:
        from .layout_match import smart_select
        chosen,why=smart_select(smart,image,result,medium,options['ocr_enabled'])
        if chosen:
            config,paper,layout_notes=select_layout(chosen,image,medium,options['ocr_enabled'])
            a=config['rotation']
            page_image=image.rotate(-a,expand=True) if a else image
            spans=words if not a else [Word(w.text,rotate(w.box,a),w.source,w.tag) for w in words]
            result=_read_page(page_image,spans,medium,count,{**options,'config':config},a,
                              detect(page_image) if a else geometry,deadline)
            layout_notes.append('matched')
        else:layout_notes.append('match_ambiguous' if '依据相同' in why else 'match_none')
        result['match_reason']=why
    if config.get('panel_origin'):
        result['panel_origin']=config['panel_origin']
        result['notes'].append('panel_selected')
    if medium in ('dwg','dxf'):
        result['cad_blocks']=image.info.get('cad_blocks',[])
        result['cad_tags']=image.info.get('cad_tags',[])
        if options.get('dictionary'):
            result['dictionary']={k:options['dictionary'][k] for k in ('version','sha256')}
    if image.info.get('attribute_mismatch'):result['notes'].append('attribute_mismatch')
    if image.info.get('pdf_static_issue'):result['pdf_static_issue']=True
    if image.info.get('pdf_mm'):
        result['paper_mm']=image.info['pdf_mm'][::-1] if result['rotation']%180 else image.info['pdf_mm']
        result['paper']=paper
    if medium=='dwg':
        result['cad']={**options['dwg'],**image.info['cad_layout']}
        if result['cad']['warnings']:result['notes'].append('dwg_warning')
    result['notes'].extend(layout_notes)
    if 'standard' in config:result['standard']=config['standard']
    if 'personal' in config:result['personal']=config['personal']
    if result['rotation']!=angle:result['notes'].append('auto_rotated')
    page_image.thumbnail((2200,2200))
    page_image.save(output,'PNG',compress_level=4)
    return result


def _read_page(image,words,medium,count,options,angle,geometry,deadline):
    config=options['config']
    page=options['page']
    aspect=image.width/image.height
    frame,grids,h,v=geometry
    manual=tuple(config['area']) if config.get('area') else None
    zones={k:tuple(b) for k,b in config.get('zones',{}).items()}
    if config.get('aspect') and abs(config['aspect']/aspect-1)>.05:
        raise CannotRead('layout')
    area,method,fields=collect(words,grids,h,v,manual,zones)
    notes=[]
    ocr_engine=''
    use_ocr=(medium not in ('dxf','dwg') and config['method']!='text' and
        (config['method']=='ocr' or medium=='image' or not words or
         not set(fields).intersection(CORE) and (area is not None or not label_count(words,SHEET))
         or any(k not in fields for k in zones)))
    if use_ocr and not options['ocr_enabled']:
        notes.append('ocr_off')
    if medium in ('dxf','dwg'):notes.append(medium)
    if use_ocr and options['ocr_enabled']:
        ocr_engine=options['engine']
        until=deadline
        crop=manual or area or SHEET
        if zones:crop=envelope([crop,*zones.values()])
        try:
            remaining=until-time.monotonic()
            if remaining<=.25:raise CannotRead('timeout')
            scans=ocr_words(image,crop,h,v,options['engine'],options['language'],remaining,options['attempt'])
            block,via,scanned=collect(scans,grids,h,v,manual,zones)
            extra_targets=[]
            # Mixed-language OCR and single-column Chinese segmentation lose
            # different labels on ruled drawings. Both share one page budget.
            if (ocr_engine=='tesseract' and 'chi_sim' in options['language'].split('+') and
                    (block or area or zones) and until-time.monotonic()>2 and
                    (any(k not in scanned for k in CORE) or
                     any(re.search(r'[\u3400-\u9fff]',w.text) for w in scans))):
                try:
                    second=ocr_words(image,crop,h,v,ocr_engine,'chi_sim',
                          min(18,until-time.monotonic()),options['attempt'],columns=True)
                    fixed=manual or block or area
                    block2,via2,other=collect(second,grids,h,v,fixed,zones)
                    if not block and block2:block,via=block2,via2
                    if fixed or block==block2:
                        combine_columns(scanned,other)
                        extra_targets=scan_targets(second,block or crop,h,v,zones)
                except (CannotRead,OSError,ValueError,TypeError,KeyError):
                    notes.append('single_engine')
            extra_targets.extend(recover_missing_scan_fields(image,manual or block or area,
                grids,h,v,zones,options,until,scanned,notes))
            if config['method']=='ocr' or not fields:
                fields=scanned;area=block;method=via
            else:
                for k,x in scanned.items():fields.setdefault(k,x)
                if not area and block:area=block;method=via
            left=until-time.monotonic()
            if left>1 and (area or zones):
                targets=scan_targets(scans,area or crop,h,v,zones)
                targets.extend(x for x in extra_targets if x not in targets)
                targets=targets[:12]
                try:
                    hits=ocr_latin(image,targets,options['engine'],min(left,28))
                    add_latin(fields,hits)
                    if targets and not hits:notes.append('single_engine')
                except (CannotRead,OSError,ValueError,TypeError):
                    notes.append('single_engine')
        except CannotRead as e:
            if e.args[0]=='timeout' and options['attempt']<3:raise
            notes.append('ocr_timeout' if e.args[0]=='timeout' else 'ocr_unavailable')
        except (TypeError,ValueError,KeyError):
            notes.append('ocr_unavailable')
    if not frame:notes.append('frame_missing')
    if not area:notes.append('block_missing')
    elif not fields:notes.append('no_fields')
    if manual:method='custom'
    if any(f['quality']=='conflict' for f in fields.values()):notes.append('conflict')
    width,height=image.size
    return {'version':VERSION,'medium':medium,'pages':count,'page':page,'frame':frame,'block':area,
        'rotation':angle,'width':width,'height':height,'aspect':round(aspect,6),'method':method,
        'fields':fields,'notes':list(dict.fromkeys(notes)),'ocr_engine':ocr_engine,'missing':[key for key in CORE if key not in fields],
        'regions':grids[:5]}
