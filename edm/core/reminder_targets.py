"""Finite adapters for reminders; domain permissions remain authoritative."""
from edm.engineering.access import checked_read
from .services import Forbidden,Conflict

FIELDS={'document':'approval','change':'change','manufacturing':'manufacturing_review','rework':'rework',
    'manufacturing_stop':'stop','document_void':'document_void','engineering_void':'engineering_void'}
LABELS={'document':'图纸审批','change':'工程配套审批','manufacturing':'制造方案审批','rework':'返工审批',
    'manufacturing_stop':'制造发布撤销','document_void':'图纸作废','engineering_void':'物料 / BOM 作废'}
ACTIVE={'REVIEW','APPROVAL','APPROVED'}
ACTIONS={'REVIEW':'review','APPROVAL':'approve','APPROVED':'publish'}

def backend(kind):
    if kind not in FIELDS:raise ValueError('催办流程类型无效')
    if kind in {'document','change'}:
        from . import flow_tracking
        return flow_tracking
    if kind in {'document_void','engineering_void'}:
        from . import void_flows
        return void_flows
    from edm.manufacturing import handover
    return handover

def identity(row):
    for kind,field in FIELDS.items():
        if getattr(row,field+'_id') is not None:return kind,str(getattr(row,field+'_id'))
    raise Conflict('催办缺少固定流程')

def load(kind,key,lock=False):return backend(kind).load(kind,key,lock)
def source(kind,obj):return obj.snapshot.sha256 if kind in {'document','change'} else obj.release.snapshot.sha256 if kind=='document_void' else obj.sha256
def initiator(kind,obj):return backend(kind).initiator(kind,obj)
def state(kind,obj):return backend(kind).state(obj) if kind in {'document_void','engineering_void'} else backend(kind).state(kind,obj)
def transfers(kind,obj):
    if kind in {'document','change'}:
        from .flow_assignments import history
        return history(kind,obj)
    return backend(kind).history(obj)
def version(kind,obj):
    rows=transfers(kind,obj)
    return rows[-1].sequence if rows else 0
def readable(user,kind,obj):
    module=backend(kind)
    return (module.readable if kind in {'document','change','document_void','engineering_void'} else module.check)(user,kind,obj)
def eligible(user,kind,obj,action):return backend(kind).eligible(user,kind,obj,action)
def sender_action(kind):return 'void' if kind in {'document_void','engineering_void','manufacturing_stop'} else 'submit'

def people(kind,obj,publishers):
    stage=state(kind,obj)
    if stage not in ACTIVE:return []
    if stage=='APPROVED':return [person for person in publishers if eligible(person,kind,obj,'publish')]
    if kind in {'document','change'}:
        from .flow_assignments import actors
        return [actors(kind,obj)[0 if stage=='REVIEW' else 1]]
    module=backend(kind)
    if kind in {'document_void','engineering_void'}:return [module.assignee(obj)]
    return [module.actors(obj)[0 if stage=='REVIEW' else 1]]

def candidates(user,kind,obj,people):
    stage=state(kind,obj)
    if stage not in ACTIVE or initiator(kind,obj)!=user.pk or not eligible(user,kind,obj,sender_action(kind)):return []
    return [{'id':person.pk,'name':person.first_name or person.username} for person in people
        if person.pk!=user.pk and eligible(person,kind,obj,ACTIONS[stage])]

def accessible(user,row):
    if user.pk not in {row.sender_id,row.recipient_id}:raise Forbidden()
    kind,key=identity(row)
    def check():
        obj=load(kind,key);readable(user,kind,obj)
        return obj
    obj=checked_read(('reminder-target',user.pk,user.is_active,kind,key),check)
    if source(kind,obj)!=row.source_hash:raise Conflict('催办来源快照不一致')
    return kind,obj

def descriptor(kind,obj):
    """Only fixed navigation metadata; no candidate search or serialized impact graph."""
    from .flow_tracking import LABELS as STAGES
    stage=state(kind,obj)
    result={'kind':kind,'kind_label':LABELS[kind],'id':str(obj.pk),'status':stage,'status_label':STAGES.get(stage,stage),
        'snapshot_hash':source(kind,obj),'assignment_version':version(kind,obj)}
    if kind=='document':
        it=obj.snapshot.iteration;doc=it.revision.document
        result.update(title=it.metadata.get('title',doc.title),code=doc.code,revision=it.revision.label+'.'+str(it.number),
            document_id=str(doc.pk),iteration_id=str(it.pk),approval_id=obj.pk)
    elif kind=='change':result.update(title=obj.snapshot.manifest['title'],code='',change_id=str(obj.pk))
    elif kind in {'document_void','engineering_void'}:
        module=backend(kind);master=module.target(kind,obj)
        rev=obj.release.revision if kind=='document_void' else obj.item_revision if obj.item_revision_id else obj.bom_revision
        title=obj.release.snapshot.iteration.metadata.get('title',master.title) if kind=='document_void' else rev.head.content.get('name',master.code) if obj.item_revision_id else 'BOM '+master.item.code
        result.update(title=title,code=master.code if kind=='document_void' or obj.item_revision_id else master.item.code,revision=rev.label)
    else:
        module=backend(kind);plan=module.plan_for(kind,obj)
        it=obj.iteration if kind=='manufacturing' else obj.target.release.review.iteration if kind=='rework' else obj.release.review.iteration
        result.update(title=it.content['title'],code=plan.code,revision=str(it.number),manufacturing_target={'plan_id':str(plan.pk),'iteration_id':str(it.pk),
            'review_id':str(obj.pk) if kind=='manufacturing' else None,'rework_id':str(obj.pk) if kind=='rework' else None,
            'stop_id':str(obj.pk) if kind=='manufacturing_stop' else None,'source_hash':obj.sha256})
    return result

def current(row,kind,obj):
    if state(kind,obj)!=row.stage or version(kind,obj)!=row.assignment_version:return False
    # A later return to the same person is a different assignment, not a revived reminder.
    if row.stage!='APPROVED' and row.recipient_id not in {person.pk for person in people(kind,obj,[])}:return False
    return eligible(row.recipient,kind,obj,ACTIONS[row.stage])

def inspect(row):
    """History-only invariant check; past staff need not retain today's permissions."""
    kind,key=identity(row);obj=load(kind,key)
    if source(kind,obj)!=row.source_hash or initiator(kind,obj)!=row.sender_id or row.sender_id==row.recipient_id:raise ValueError('reminder identity mismatch')
    records=transfers(kind,obj)
    if row.assignment_version>len(records):raise ValueError('reminder assignment version missing')
    if row.assignment_version and records[row.assignment_version-1].created_at>row.created_at:raise ValueError('reminder predates assignment')
    if row.read_at is not None and row.read_at<row.created_at:raise ValueError('reminder receipt predates creation')
    if row.stage!='APPROVED':
        actor=getattr(obj,'reviewer_id',None) if row.stage=='REVIEW' else obj.approver_id
        for record in records[:row.assignment_version]:
            if getattr(record,'stage','APPROVAL')==row.stage:actor=record.to_user_id
        if actor!=row.recipient_id:raise ValueError('reminder historical assignee mismatch')
