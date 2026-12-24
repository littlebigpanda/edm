"""Bounded preparation of isolated PDF subsets, and permanent page-to-review evidence."""
from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from django.conf import settings

from edm.processing import child_env
from ..models import Blob, TitlePageOrigin
from ..services import Conflict
from ..storage import file_digest, path_for, store, validate_path
from . import sets
from .service import slot
from .standards import digest
from .worker import scratch, stop_child

MAX_SIZE=20*1024**2
ERRORS={
    'encrypted':'合订 PDF 已加密，不能拆页',
    'interactive':'含签名、批注、表单、附件、图层或外部引用。请先用受权的独立静态 PDF 核对',
    'coverage':'拆页范围重复或不完整，请重新核对',
    'limit':'文件、页数、解压量或派生文件合计超过处理上限，请按小批次整理',
    'invalid':'合订 PDF 的内容结构不支持安全拆页',
    'validation':'派生 PDF 的页内容、画面、方向或尺寸与原页不一致',
    'renderer':'未能完成逐页画面对比，请检查 PDF 或联系管理员核对渲染组件',
}


def target_name(code, source, numbers):
    # Include source position so two independently supplied books can contribute to one document.
    clean=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', code).strip(' .')
    stem=clean[:75] or '图纸'
    first=numbers[0]
    return validate_path(f'拆页-{stem}-S{source.position:02}-P{first:03}.pdf')


def file_entry(source, rows, split, code):
    numbers=[r['page'] for r in rows]
    name=target_name(code,source,numbers) if split else source.filename
    return {'id':str(source.pk),'name':name,'hash':source.source_hash,'pages':len(rows),
            'from_intake':bool(source.intake_id),'role':'pdf' if name.lower().endswith('.pdf') else 'native',
            **({'split':True,'source_name':source.filename,'source_pages':numbers,
                'source_count':source.pages,'part_id':f'{source.pk}-{numbers[0]}'} if split else {})}


def split_file(source, parts, folder, budget, deadline):
    if not source.filename.lower().endswith('.pdf') or source.attachment_id:
        raise Conflict('拆页仅适用于新收的独立静态 PDF')
    sets.verify_source(source.source)
    folder.mkdir() if os.name=='nt' else folder.mkdir(mode=0o700)
    target=folder/'original.pdf'
    shutil.copyfile(path_for(source.source),target)
    if file_digest(target)!=source.source_hash:raise Conflict('合订原件已变化')
    mapping=[f['source_pages'] for f in parts]
    (folder/'parts.json').write_text(json.dumps({'mapping':mapping,'budget':budget}),'ascii')
    if time.monotonic()>=deadline:raise Conflict('整套拆页超时，请分批办理')
    p=subprocess.Popen([sys.executable,str(settings.BASE_DIR/'scripts/split_title_pdf.py')],
        cwd=folder,env=child_env(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,start_new_session=os.name!='nt')
    try:
        import psutil
        while p.poll() is None:
            if time.monotonic()>=deadline:
                raise Conflict('拆页超时，请分批办理')
            try:
                parent=psutil.Process(p.pid)
                usage=parent.memory_info().rss
                for child in parent.children(recursive=True):
                    try:usage+=child.memory_info().rss
                    except psutil.NoSuchProcess:pass
                if usage>635*1024**2:
                    raise Conflict('拆页内存超限，请使用较小的合订件')
            except psutil.NoSuchProcess:
                break
            try:p.wait(timeout=.18)
            except subprocess.TimeoutExpired:pass
        if p.wait(timeout=3)!=0:raise Conflict('拆页处理被中断，请核实原件并重试')
    finally:
        stop_child(p)
    receipt=folder/'verified.json'
    if not receipt.is_file() or receipt.stat().st_size>512*1024:
        raise Conflict('未取得有效的拆页校验结果')
    reply=json.loads(receipt.read_bytes())
    if not reply.get('ok'):
        raise Conflict(source.filename+' · '+ERRORS.get(reply.get('reason'),ERRORS['invalid']))
    if len(reply['parts'])!=len(parts):
        raise Conflict('拆页文件数量不一致，整批未提交')
    for i,(item,value) in enumerate(zip(parts,reply['parts'])):
        path=folder/f'part-{i:04}.pdf'
        if (not path.is_file() or path.is_symlink() or path.stat().st_size!=value['size']
            or not 0<value['size']<=min(MAX_SIZE,budget) or file_digest(path)!=value['hash']
            or value['pages']!=item['source_pages'] or value.get('render_edge')!=1120
            or len(value.get('render_hashes',[]))!=item['pages']
            or not all(re.fullmatch('[0-9a-f]{64}',v) for v in value['render_hashes'])):
            raise Conflict('拆页文件或页码校验失败')
        budget-=value['size']
        item.update(output_hash=value['hash'],bytes=value['size'],render_hashes=value['render_hashes'],render_edge=value['render_edge'])
        yield item['part_id'],path


@contextmanager
def prepared(plan,sources):
    parts=defaultdict(list)
    for group in plan['groups']:
        for entry in group['files']:
            if entry.get('split'):parts[entry['id']].append(entry)
    if not parts:
        yield {}
        return
    budget=min(sets.MAX_BYTES,settings.MAX_PACKET_BYTES)
    deadline=time.monotonic()+90
    with scratch() as work:
        paths={}
        try:
            for source in sources:
                entries=parts.get(str(source.pk))
                if not entries:continue
                for key,path in split_file(source,entries,work/str(source.pk),budget,deadline):
                    if key in paths:raise Conflict('派生文件编号重复')
                    budget-=path.stat().st_size
                    paths[key]=path
        except (OSError,subprocess.SubprocessError,json.JSONDecodeError) as e:
            raise Conflict('准备拆页文件失败，请核实可用空间和 PDF 格式') from e
        if len(paths)!=plan['split_files']:
            raise Conflict('部分拆页来源缺失')
        yield paths


@contextmanager
def new_outputs():
    """After rollback remove only files just allocated for this request, never a registered object."""
    created=[]
    try:
        yield created
    except Exception:
        import logging
        for blob in created:
            try:
                path=path_for(blob)
                if (not Blob.objects.filter(pk=blob.pk).exists() and not path.is_symlink()
                        and path.is_file() and path.stat().st_size==blob.size and file_digest(path)==blob.sha256):
                    path.unlink()
            except Exception:
                # A dead connection cannot prove that the insert rolled back. Retain for inspection.
                logging.getLogger(__name__).warning('Cannot verify rolled-back PDF output %s',blob.pk)
        raise


def materialize(entry,paths,created):
    with paths[entry['part_id']].open('rb') as stream:
        blob=store(stream,max_bytes=MAX_SIZE)
    created.append(blob)
    if (blob.size,blob.sha256)!=(entry['bytes'],entry['output_hash']):
        raise Conflict('派生文件与建档预览不一致')
    return blob


def destination(user,original,file,entry,page):
    """Keep the old capture immutable. The new job refers to the actual one-document PDF only."""
    target,_=slot(user,file,page)
    if (target.status!='PENDING' or target.attempts or target.source_hash!=entry['output_hash']
        or original.source_hash!=entry['hash'] or original.page!=entry['source_pages'][page-1]):
        raise Conflict('合订来源或新图面状态已变化，请重新核对')
    reading=deepcopy(original.result)
    reading.update(page=page,pages=entry['pages'])
    target.config=original.config
    target.engine=original.engine
    target.status='READY'
    target.preview=original.preview
    target.result=reading
    target.save()
    origin={'source_file':str(original.batch_source_id),'source_capture':str(original.pk),
        'source_page':original.page,'source_count':entry['source_count'],'page':page,
        'pages':entry['pages'],'original_generation':str(original.generation),
        'original_sha256':original.source_hash,'original_reading':digest([original.engine,original.config,original.result]),
        'render_sha256':entry['render_hashes'][page-1],'render_edge':entry['render_edge'],
        'derived_sha256':target.source_hash,'method':'pdf-page-v1'}
    return target,origin


def page_hash(review,original,seal):
    return digest([str(review.pk),review.sha256,str(original.pk),str(original.generation),
                   original.source_hash,seal.sha256,str(review.attachment_id),review.page])


def link(review,original,seal):
    TitlePageOrigin.objects.create(review=review,source_capture=original,seal=seal,attachment=review.attachment,
        page=review.page,sha256=page_hash(review,original,seal))
