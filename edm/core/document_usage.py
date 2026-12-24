"""Reverse engineering references to an explicit document iteration, filtered before counting."""
from django.db.models import Q
from .models import Iteration
from .access import visible_iteration as document_visible
from .services import require,Forbidden,Conflict,audit
from edm.engineering.models import Item,ItemDocumentLink,BOM,BOMLine,BOMIteration,ChangeSet
from edm.engineering.access import visible_iteration,visible
from edm.engineering.bom import walk
from edm.engineering.workflow import permitted,read_snapshot

def data(user,doc_id,iteration_id):
    source=Iteration.objects.select_related('revision__document').get(pk=iteration_id,revision__document_id=doc_id)
    require(user,'view',source.revision.document)
    if not document_visible(user,source):raise Forbidden()
    items=[];item_iterations=set();limit=100
    for link in ItemDocumentLink.objects.filter(document_iteration=source,iteration__revision__item_id__in=visible(user,Item).values('pk')).select_related('iteration__revision__item').order_by('pk'):
        iteration=link.iteration
        if not visible_iteration(user,iteration):continue
        items.append({'id':str(iteration.revision.item_id),'iteration_id':str(iteration.pk),'code':iteration.revision.item.code,
            'name':iteration.content['name'],'revision':iteration.revision.label,'iteration_number':iteration.number,
            'status':iteration.revision.status,'role':link.role,'configuration':link.configuration,'kind':'items'})
        if len(items)>limit:break
        item_iterations.add(iteration.pk)
    boms=[];seen=set()
    for iteration in BOMIteration.objects.filter(parent_iteration_id__in=item_iterations,revision__bom_id__in=visible(user,BOM).values('pk')).select_related('revision__bom__item').order_by('pk'):
        if not visible_iteration(user,iteration):continue
        try:walk(user,iteration)
        except (Forbidden,Conflict):continue
        boms.append({'id':str(iteration.revision.bom_id),'iteration_id':str(iteration.pk),'code':iteration.revision.bom.item.code,
            'revision':iteration.revision.label,'iteration_number':iteration.number,'status':iteration.revision.status,'position':'父项定义',
            'child_code':'','quantity':str(iteration.base_quantity),'unit':iteration.revision.bom.item.unit,'kind':'boms'})
        if len(boms)>limit:break
    for line in BOMLine.objects.filter(child_iteration_id__in=item_iterations,iteration__revision__bom_id__in=visible(user,BOM).values('pk')).select_related('iteration__revision__bom__item','child_iteration__revision__item').order_by('pk'):
        iteration=line.iteration
        if not visible_iteration(user,iteration):continue
        try:walk(user,iteration)
        except (Forbidden,Conflict):continue
        key=(iteration.pk,line.position)
        if key in seen:continue
        seen.add(key);boms.append({'id':str(iteration.revision.bom_id),'iteration_id':str(iteration.pk),'code':iteration.revision.bom.item.code,
            'revision':iteration.revision.label,'iteration_number':iteration.number,'status':iteration.revision.status,'position':line.position,
            'child_code':line.child_iteration.revision.item.code,'quantity':str(line.quantity),'unit':line.unit,'kind':'boms'})
        if len(boms)>limit:break
    changes=[]
    # Frozen approval references and still-current unsubmitted membership are separate paths.
    candidates=ChangeSet.objects.filter(Q(document_approvals__approval__snapshot__iteration=source)
        |Q(snapshot__manifest__referenced_documents__contains=[{'iteration_id':str(source.pk)}])
        |Q(status='DRAFT',members__document_revision=source.revision,members__document_revision__head=source)).distinct().order_by('-created_at')
    for change in candidates:
        try:
            members=permitted(user,change)
            if hasattr(change,'snapshot'):read_snapshot(user,change.snapshot)
            else:
                if any(not visible_iteration(user,revision.head) for group in ['items','boms'] for revision in members[group]):raise Forbidden()
                if any(not document_visible(user,revision.head) for revision in members['documents']):raise Forbidden()
        except (Forbidden,Conflict):continue
        changes.append({'id':str(change.pk),'title':change.title,'status':change.status,'kind':'changes'})
        if len(changes)>limit:break
    audit(user,'document.usage.read',doc_id,iteration=str(source.pk))
    return {'document_id':str(doc_id),'iteration_id':str(source.pk),'revision':source.revision.label,'iteration_number':source.number,
        'items':items[:limit],'boms':boms[:limit],'changes':changes[:limit],
        'limited':{'items':len(items)>limit,'boms':len(boms)>limit,'changes':len(changes)>limit},
        'note':'仅列当前账号可读的固定关联与直接使用位置；空列表不表示全库没有引用。'}
