"""Resolve effective participants without rewriting frozen approval identities."""
from django.db.models import BigIntegerField,F,Func,Value,UUIDField
from .models import FlowHandover


def root(kind,obj):
    if kind=='document' and hasattr(obj,'change_binding'):
        return 'change',obj.change_binding.change
    return kind,obj


def history(kind,obj):
    kind,obj=root(kind,obj)
    return sorted(obj.handovers.all(),key=lambda row:row.sequence)


def actor_ids(kind,obj):
    if hasattr(obj,'effective_reviewer_id'):
        return obj.effective_reviewer_id,obj.effective_approver_id
    reviewer,approver=obj.reviewer_id,obj.approver_id
    for row in history(kind,obj):
        if row.stage=='REVIEW':reviewer=row.to_user_id
        else:approver=row.to_user_id
    return reviewer,approver


def actors(kind,obj):
    from django.contrib.auth.models import User
    ids=actor_ids(kind,obj);originals={obj.reviewer_id:obj.reviewer,obj.approver_id:obj.approver}
    missing=set(ids)-set(originals)-{None}
    if missing:originals.update(User.objects.filter(pk__in=missing).select_related('profile').in_bulk())
    return tuple(originals.get(identity) for identity in ids)


def participants(kind,obj):
    result={obj.reviewer_id,obj.approver_id}
    for row in history(kind,obj):result.update((row.from_user_id,row.to_user_id))
    return result


def annotated(query,kind):
    # The database function also resolves a document's whole-change binding.
    approval=F('pk') if kind=='document' else Value(None,output_field=BigIntegerField())
    change=F('pk') if kind=='change' else Value(None,output_field=UUIDField())
    return query.annotate(**{name:Func(approval,change,Value(stage),function='rt_flow_actor',output_field=BigIntegerField())
        for name,stage in [('effective_reviewer_id','REVIEW'),('effective_approver_id','APPROVAL')]})


def handover_queryset():
    return FlowHandover.objects.select_related('from_user','to_user','actor').order_by('sequence')
