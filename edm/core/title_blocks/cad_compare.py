"""Compare exactly two authorized fixed iterations. Never link different masters."""
from collections import defaultdict,Counter
from types import SimpleNamespace
import time
from .. import history,access
from ..document_bundles import actor
from ..models import Attachment
from ..services import Conflict,Forbidden,audit
from . import service,standards,sets,worker,cad_output


def difference(left,right):
    if left['units']!=right['units']:raise Conflict('两个文件的 CAD 单位不一致，请先在原生软件核实')
    remaining=defaultdict(list)
    for row in left['items']:remaining[standards.digest(row)].append(row)
    same=[]
    added=[]
    for row in right['items']:
        match=remaining.get(standards.digest(row))
        if match:same.append(match.pop()['points'])
        else:added.append(row)
    old=[v for group in remaining.values() for v in group]
    key=lambda obj:(obj['kind'],*obj['anchor'])
    a,b=Counter(map(key,old)),Counter(map(key,added))
    pairs={key(r):r for r in added if a[key(r)]==b[key(r)]==1}
    changes=[]
    def append(before,after):
        obj=after or before
        state='added' if before is None else 'removed' if after is None else 'changed'
        delta=[]
        if state=='changed':
            for k,label in [('text','读数'),('points','轮廓'),('style','线型或颜色'),('layer','图层'),('params','参数')]:
                if before[k]!=after[k]:delta.append(label)
        changes.append(dict(state=state,kind=obj['kind'],anchor=obj['anchor'],delta=delta,before=before,after=after))
    for r in old:append(r,pairs.get(key(r)))
    for r in added:
        if key(r) not in pairs:append(None,r)
    counts=Counter(change['state'] for change in changes)
    if len(changes)>3000:raise Conflict('变化超过 3000 项，请按布局分别对比')
    return dict(changes=changes,same=same,counts={k:counts[k] for k in ('added','removed','changed')},units=left['units'])


def compare(user,doc_id,data):
    if set(service.object_data(data))!={'before','after'}:raise ValueError('请选择两个版本')
    refs=[service.object_data(data[k]) for k in ('before','after')]
    if any(set(r)!={'iteration','file','page','sha256'} for r in refs):raise ValueError('请核对文件和空间')
    ids=[service.identifier(r.get('iteration')) for r in refs]
    if ids[0]==ids[1]:raise ValueError('请选择不同的迭代')
    def resolve():
        who=actor(user)
        versions=history._iteration_pair(who,doc_id,ids)
        files=[]
        for ref,version in zip(refs,versions):
            page=ref.get('page')
            if type(page)!=int or not 1<=page<=100:raise ValueError('请核对布局序号')
            entry=next((r for r in version['summary']['cad'] if r['id']==ref.get('file')),None)
            if not entry:raise Forbidden()
            if entry['sha256']!=ref.get('sha256'):raise Conflict('附件已变化，请重新选择')
            file=Attachment.objects.select_related('blob','iteration__revision__document__scope').get(pk=entry['id'])
            if not access.visible_iteration(who,file.iteration) or file.iteration.revision.document.verification in ('DRAFT_WITHDRAWN','IMPORT_RETRACTED'):
                raise Forbidden()
            service.validate_file(file.name,file.blob.size)
            sets.verify_source(file.blob)
            files.append(SimpleNamespace(page=page,filename=file.name,source=file.blob,source_hash=file.blob.sha256))
        return versions,files
    versions,files=resolve()
    results=[]
    deadline=time.monotonic()+90
    for f in files:
        with worker.scratch() as folder:
            results.append(cad_output.compute(f,folder,{'action':'features'},deadline))
    diff=difference(*results)
    if resolve()[0]!=versions:raise Conflict('对比期间版本或访问范围变化，请重新选择')
    audit(user,'cad.comparison',doc_id,files=refs,counts=diff['counts'])
    return {**diff,'files':refs,'spaces':[{k:r[k] for k in ('name','layouts','skipped')} for r in results]}
