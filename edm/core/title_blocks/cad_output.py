"""Permission-scoped CAD views, immutable originals, named copies and isolated DWG children."""
import base64
import csv
from hashlib import sha256
from io import BytesIO,StringIO
import json,os,re,shutil,subprocess,sys,time,unicodedata
from pathlib import Path
from uuid import UUID,uuid5
from zipfile import ZipFile,ZIP_DEFLATED
import psutil
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.http import HttpResponse

from edm.processing import child_env
from .. import access
from ..models import TitleCapture,TitleReview
from ..services import Forbidden,Conflict,audit
from ..storage import path_for,file_digest,store,validate_path
from . import service,sets,set_reports,standards,worker,derivatives,panels,cad_dictionary
from .schema import DEFAULT_CONFIG,FIELDS

ERRORS={'crossing':'存在跨框、框外或归属不唯一的实体，请在 CAD 中整理后重试。',
        'overlap':'图框相交或嵌套，不能自动分离。','frame':'没有找到一一对应的独立闭合图框。',
        'objects':'存在不能完整保留的实体或扩展数据。请改用原生 CAD 单独出图。',
        'layout':'仅支持独立模型空间拆图，含其他布局内容时请先分别出图。',
        'validation':'重新打开后实体、属性或矢量画面与原框不符，已停止输出。',
        'limit':'图纸复杂度或处理资源超限，请分批办理。'}
SALT='edm.cad.output.v1'
FIELDS_BY_NAME={'图号':'code','名称':'title','版本':'revision','材料':'material','张次':'sheet',
                '原名':'original','序号':'number','框号':'frame'}


def compute(job,folder,options,deadline):
    suffix=Path(job.filename).suffix.lower()
    if suffix not in ('.dwg','.dxf'):raise ValueError('请选二维 DWG 或 DXF')
    target=folder/('source'+suffix)
    shutil.copyfile(path_for(job.source),target)
    if file_digest(target)!=job.source_hash:raise Conflict('原件已变化')
    spec={**options,'page':job.page,'dwg':suffix=='.dwg'}
    (folder/'request.json').write_text(json.dumps(spec),'ascii')
    proc=subprocess.Popen([sys.executable,str(settings.BASE_DIR/'scripts/cad_sheet.py')],cwd=folder,
        env=child_env(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        start_new_session=os.name!='nt')
    try:
        while proc.poll() is None:
            if time.monotonic()>deadline:raise Conflict('CAD 处理超时，请分批办理')
            try:
                p=psutil.Process(proc.pid)
                mem=p.memory_info().rss
                for sub in p.children(recursive=True):
                    try:mem+=sub.memory_info().rss
                    except psutil.NoSuchProcess:pass
                if mem>720*1024**2:raise Conflict(ERRORS['limit'])
            except psutil.NoSuchProcess:break
            try:proc.wait(timeout=.16)
            except subprocess.TimeoutExpired:pass
        if proc.wait(timeout=3):raise Conflict('CAD 处理进程已中止')
    finally:worker.stop_child(proc)
    report=folder/'reply.json'
    if not report.is_file() or report.stat().st_size>(8*1024**2 if options['action']=='features' else 256*1024):raise Conflict('未取得 CAD 校验结果')
    data=json.loads(report.read_bytes())
    if not data.get('ok'):raise Conflict(ERRORS.get(data.get('error'),'未能完整读取二维图面。请使用独立原件核对。'))
    return data


def vector(user,pk,data,*,library=False):
    from . import cad_styles
    allowed={'generation','theme','hidden','original_style'}|({'page'} if library else {'batch'})
    if set(service.object_data(data))-allowed:raise ValueError('预览参数无效')
    theme=data.get('theme','color')
    hidden=data.get('hidden',[])
    if (theme not in ('color','mono','dark') or not isinstance(hidden,list) or len(hidden)>512
        or any(not isinstance(s,str) or len(s)>255 for s in hidden)):raise ValueError('图层或颜色设置无效')
    def authorized():
        if library:
            from types import SimpleNamespace
            from ..models import Attachment
            from ..document_bundles import actor
            who=actor(user)
            file=Attachment.objects.select_related('blob','iteration__revision__document__scope').get(pk=pk)
            doc=file.iteration.revision.document
            if (access.role(who)=='production' or not access.visible_iteration(who,file.iteration)
                or not access.can(who,'preview',doc) or doc.verification in ('DRAFT_WITHDRAWN','IMPORT_RETRACTED')):
                raise Forbidden()
            if data.get('generation')!=file.blob.sha256:raise Conflict('当前附件已变化，请刷新')
            page=data.get('page',1)
            if type(page)!=int or not 1<=page<=100:raise ValueError('布局序号无效')
            service.validate_file(file.name,file.blob.size)
            sets.verify_source(file.blob)
            return SimpleNamespace(source=file.blob,source_id=file.blob_id,filename=file.name,page=page,
                                   generation=file.blob.sha256,source_hash=file.blob.sha256,intake_scope_id=doc.scope_id)
        who=service.editor(user)
        if data.get('batch'):_,job=set_reports.get_sheet(who,data['batch'],pk)
        else:job=service.get_job(who,pk)
        service.current_generation(job,data)
        if job.status!='READY':raise Conflict('请等待本页完成识别')
        sets.verify_source(job.source)
        return job
    def styles(job):
        scope=job.intake_scope_id or job.attachment.iteration.revision.document.scope_id
        return cad_styles.snapshot(user.profile.company_id,scope)
    job=authorized()
    current=styles(job)
    custom=data.get('original_style') is not True
    with worker.scratch() as folder:
        result=compute(job,folder,dict(action='vector',theme=theme,hidden=hidden,profile=current['profile'] if custom else {}),time.monotonic()+60)
        p=folder/'view.svg'
        if p.is_symlink() or not p.is_file() or not 0<p.stat().st_size<=12*1024**2:raise Conflict(ERRORS['limit'])
        result['image']='data:image/svg+xml;base64,'+base64.b64encode(p.read_bytes()).decode()
    fresh=authorized()
    if current!=styles(fresh):raise Conflict('预览期间显示设置已变化，请重读')
    if (fresh.source_id,fresh.page,fresh.source_hash)!=(job.source_id,job.page,job.source_hash):raise Conflict('原件已变化')
    audit(user,'cad.file.vector' if library else 'cad.vector',pk,generation=str(job.generation),page=job.page,theme=theme)
    return dict(result,generation=str(job.generation),style_version=current['version'] if custom else 0)


def naming(pattern,values,suffix):
    if not isinstance(pattern,str) or not 1<=len(pattern)<=120:raise ValueError('请填写命名规则，最多 120 字')
    tokens=re.findall(r'\{([^{}]*)\}',pattern)
    if not tokens or set(tokens)-set(FIELDS_BY_NAME) or re.search(r'[{}]',re.sub(r'\{[^{}]*\}','',pattern)):
        raise ValueError('请使用列出的命名占位符')
    missing=[k for k in tokens if not values.get(FIELDS_BY_NAME[k],'').strip()]
    if missing:return '', '缺少'+ '、'.join(dict.fromkeys(missing))
    def cleaned(value):
        return re.sub(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]','_',value).strip(' .')
    base=cleaned(re.sub(r'\{([^{}]+)\}',lambda m:cleaned(values[FIELDS_BY_NAME[m[1]]]),pattern))
    if base.lower().endswith(suffix):base=base[:-len(suffix)]
    if not base or len((base+suffix).encode())>240:return '', '名称为空或过长'
    try:return validate_path(base+suffix),''
    except ValueError:return '','名称含保留字或非法字符'


def ranges(job,data):
    entries=job.result['panels']
    if 'ranges' not in data:return entries
    boxes=data['ranges']
    if not isinstance(boxes,list) or len(boxes)!=len(entries):
        raise ValueError('请逐一保留所有图框')
    checked=[]
    for item,box in zip(entries,boxes):
        if not isinstance(box,list) or len(box)!=4 or any(type(v)!=int or not 0<=v<=10000 for v in box):
            raise ValueError('图框坐标超出原图范围')
        x,y,r,b=box
        a,c,u,v=item['area']
        if min(r-x,b-y)<100 or x>a+10 or y>c+10 or r<u-10 or b<v-10:
            raise ValueError(f"第 {item['index']} 框必须包含对应标题栏")
        for other in checked:
            l,t,h,k=other['frame']
            if min(r,h)>max(x,l) and min(b,k)>max(y,t):
                raise ValueError('图框重叠，请调整范围')
        checked.append({**item,'frame':box})
    return checked


def prepare(user,data,lock=False):
    who=service.editor(user)
    mode=data.get('mode')
    refs=data.get('jobs')
    pattern=data.get('pattern')
    if (mode not in ('split','name') or not isinstance(refs,list) or not 1<=len(refs)<=20
        or mode=='split' and len(refs)!=1):raise ValueError('重命名可选 1 至 20 份原件，拆图每次选 1 份 DWG')
    if set(data)-({'ranges'} if mode=='split' else set())!={'mode','jobs','pattern'}:raise ValueError('请重新生成方案')
    if any(set(service.object_data(ref))!={'id','generation'} for ref in refs):raise ValueError('任务参数无效')
    scopes=service.intake_scopes(who)
    ids=[service.identifier(ref['id']) for ref in refs]
    if len(set(ids))!=len(ids):raise ValueError('不能重复选用同一任务')
    jobs={pk:service.get_job(who,pk,lock=lock) for pk in sorted(ids)}
    rows=[]
    sources=set()
    scope_ids=set()
    total=0
    for ref,pk in zip(refs,ids):
        job=jobs[pk]
        service.current_generation(job,ref)
        if job.status!='READY':raise Conflict('请先完成识别并刷新列表')
        doc=job.attachment.iteration.revision.document if job.attachment_id else None
        sid=doc.scope_id if doc else job.intake_scope_id
        scope_ids.add(sid)
        if sid not in scopes or len(scope_ids)!=1 or not access.can(who,'download',doc=doc,scope=None if doc else scopes[sid]):
            raise Forbidden()
        if job.source_id in sources:raise Conflict('每份原件只可选一次')
        sources.add(job.source_id)
        total+=job.source.size
        if total>min(settings.MAX_PACKET_BYTES,200*1024**2):raise ValueError('请将原件分批处理')
        sets.verify_source(job.source)
        suffix=Path(job.filename).suffix.lower()
        reading=job.result
        if mode=='split':
            if (suffix!='.dwg' or job.page!=1 or reading.get('rotation') or not reading.get('cad',{}).get('model')
                    or 'panel_limit' in reading.get('notes',[]) or not 2<=len(reading.get('panels',[]))<=8):
                raise Conflict('请对模型空间的独立多框 DWG 以原方向自动识别整页，再选取该任务拆图。')
            current=cad_dictionary.for_job(job)
            if (reading.get('dictionary') or {}).get('version')!=current.get('version'):
                raise Conflict('企业 CAD 字典已变化，请重新识别原图')
            parts=ranges(job,data)
        else:
            if panels.unresolved(reading):raise Conflict('有未选定的标题栏，请先核对或单独拆图')
            accepted=TitleReview.objects.filter(attachment_id=job.attachment_id,page=job.page,
                target_generation=job.generation).first() if doc else None
            values=accepted.evidence['values'] if accepted else set_reports.reading(job)
            parts=[dict(index=0,values=values)]
        for part in parts:
            values={**part['values'],'original':Path(job.filename).stem,'number':str(len(rows)+1).zfill(2),
                    'frame':str(part['index']).zfill(2) if part['index'] else ''}
            name,error=naming(pattern,values,suffix)
            if mode=='split' and (not part.get('frame') or not values.get('code') or part.get('conflicts')):
                error='缺少独立外框、图号或存在候选冲突，请核实原图'
            rows.append(dict(id=str(pk),generation=str(job.generation),source=job.filename,hash=job.source_hash,
                page=job.page,index=part['index'],frame=part.get('frame'),name=name,values=values,error=error,scope=sid,
                proof=standards.digest(reading),version=(reading.get('dictionary') or {}).get('version')))
    seen={}
    for row in rows:
        key=unicodedata.normalize('NFKC',row['name']).casefold()
        if key and key in seen:row['error']=seen[key]['error']='输出文件重名，请增加序号或框号'
        seen[key]=row
    return rows,jobs


def preview(user,data):
    rows,jobs=prepare(user,data)
    if any(r['error'] for r in rows):return {'rows':rows,'token':''}
    if data['mode']=='split':
        with worker.scratch() as folder:
            parts=split(next(iter(jobs.values())),folder,data)
            for row,part in zip(rows,parts):row['geometry']=part
    if prepare(user,data)[0]!=[{k:v for k,v in row.items() if k!='geometry'} for row in rows]:
        raise Conflict('预览期间原件或核对结果变化')
    claim=dict(user=user.pk,data=data,proof=standards.digest(rows))
    return {'token':signing.dumps(claim,salt=SALT,compress=True),'rows':rows}


def split(job,folder,data):
    parts=compute(job,folder,dict(action='split',panels=ranges(job,data)),time.monotonic()+95)['parts']
    if len(parts)!=len(job.result['panels']):raise Conflict('图框数量不一致')
    return parts

def export(user,params,*,enqueue=False):
    if set(service.object_data(params))!={'token','confirmed'} or params['confirmed'] is not True or not isinstance(params['token'],str):
        raise ValueError('请预览并确认所有名称和图框')
    try:claim=signing.loads(params['token'],salt=SALT,max_age=900)
    except signing.BadSignature:raise Conflict('预览已失效，请重新核对') from None
    if user.pk!=claim['user']:raise Forbidden()
    data=claim['data']
    rows,jobs=prepare(user,data)
    separate=data['mode']=='split'
    if enqueue and not separate:raise ValueError('仅拆出的独立 DWG 可转入待建档')
    initial=standards.digest(rows)
    with worker.scratch() as folder:
        if separate:
            parts=split(next(iter(jobs.values())),folder,data)
            for row,part in zip(rows,parts):row['geometry']=part
        if claim['proof']!=standards.digest(rows) or any(r['error'] for r in rows):
            raise Conflict('原件、图框或命名依据已变化')
        paths=[]
        for i,row in enumerate(rows):
            source=jobs[UUID(row['id'])]
            path=folder/f'frame-{i}'/'source.dwg' if separate else path_for(source.source)
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:raise Conflict('输出文件不完整')
            paths.append(path)
        if sum(p.stat().st_size for p in paths)>min(settings.MAX_PACKET_BYTES,200*1024**2):
            raise Conflict('输出总量超过限制，请分批办理')
        if enqueue:
            with derivatives.new_outputs() as created,transaction.atomic():
                if standards.digest(prepare(user,data,True)[0])!=initial:raise Conflict('待建档依据已改变')
                children=[]
                for row,path in zip(rows,paths):
                    identity=uuid5(UUID(row['id']),f"cad071/{user.pk}/{row['hash']}/{row['geometry']['view_sha256']}/{row['index']}")
                    prior=TitleCapture.objects.filter(requested_by=user,intake_key=identity).first()
                    if prior:
                        if prior.filename!=row['name'] or prior.intake_scope_id!=row['scope'] or prior.batch_source_id:
                            raise Conflict('已有拆图任务使用其他名称或资料区，请返回任务列表核对')
                        children.append(str(prior.pk))
                        continue
                    with path.open('rb') as stream:blob=store(stream,max_bytes=20*1024**2)
                    created.append(blob)
                    child=TitleCapture.objects.create(requested_by=user,intake_key=identity,
                       intake_scope_id=row['scope'],filename=row['name'],source=blob,source_hash=blob.sha256,
                       config=DEFAULT_CONFIG.copy())
                    audit(user,'cad.split.child',child.pk,source_capture=row['id'],generation=row['generation'],
                        original_sha256=row['hash'],derived_sha256=blob.sha256,frame=row['index'],
                        adjusted='ranges' in data,bounds=row['geometry']['bounds'],view_sha256=row['geometry']['view_sha256'],plan=claim['proof'])
                    children.append(str(child.pk))
                if standards.digest(prepare(user,data)[0])!=initial:raise Conflict('原件或权限变化')
                return dict(jobs=children,created=len(created))
        output=BytesIO()
        ledger=StringIO()
        writer=csv.writer(ledger)
        writer.writerow(['原件','原件 SHA-256','框号','输出文件','输出 SHA-256','图号','字典版本','矢量摘要'])
        def safe(cell):
            return "'"+cell if isinstance(cell,str) and cell.lstrip().startswith(('=','+','-','@')) else cell
        with ZipFile(output,'w',ZIP_DEFLATED,compresslevel=3) as z:
            for row,path in zip(rows,paths):
                raw=path.read_bytes()
                checksum=sha256(raw).hexdigest()
                if not separate and checksum!=row['hash']:raise Conflict('原件摘要不匹配')
                z.writestr(row['name'],raw)
                writer.writerow(map(safe,[row['source'],row['hash'],row['index'] or '',row['name'],checksum,
                    row['values'].get('code',''),row['version'] or '',row.get('geometry',{}).get('view_sha256','')]))
            z.writestr('文件对照表.csv',ledger.getvalue().encode('utf-8-sig'))
        if standards.digest(prepare(user,data)[0])!=initial:raise Conflict('原件或权限变化，停止下载')
        raw=output.getvalue()
        audit(user,'cad.split.download' if separate else 'drawing.named.download',claim['proof'],
            tasks=[r['id'] for r in rows],outputs=len(rows),sha256=sha256(raw).hexdigest())
        return HttpResponse(raw,content_type='application/zip',headers={'Content-Disposition':'attachment; filename="drawings.zip"',
            'Cache-Control':'private, no-store','X-Content-SHA256':sha256(raw).hexdigest()})
