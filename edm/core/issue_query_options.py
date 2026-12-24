"""Shared allowlisted order and dynamic deadline options for lists and exports."""
from datetime import timedelta
from django.db.models import Case,When,Value,IntegerField,F
from django.utils import timezone

SORTS={'newest','oldest','due_asc','due_desc','priority','updated_desc','updated_asc'}
DUE_WINDOWS={'','today','next7','no_due'}
DEFAULTS={'sort':'newest','due_window':''}


def validate(query):
    sort=query.get('sort','newest');due=query.get('due_window','')
    if not isinstance(sort,str) or sort not in SORTS:raise ValueError('问题排序方式无效')
    if not isinstance(due,str) or due not in DUE_WINDOWS:raise ValueError('问题期限范围无效')
    if due and query.get('overdue')=='1':raise ValueError('逾期和其他期限范围不能同时选择')
    return sort,due


def deadlines(qs,query):
    _,due=validate(query)
    if not due:return qs
    qs=qs.exclude(effective_state='CLOSED');today=timezone.localdate()
    if due=='today':return qs.filter(effective_due=today)
    if due=='next7':return qs.filter(effective_due__gt=today,effective_due__lte=today+timedelta(days=7))
    return qs.filter(effective_due__isnull=True)


def ordered(qs,query):
    sort,_=validate(query)
    if sort=='newest':return qs.order_by('-created_at','pk')
    if sort=='oldest':return qs.order_by('created_at','pk')
    if sort in {'due_asc','due_desc'}:
        due=F('effective_due').asc(nulls_last=True) if sort=='due_asc' else F('effective_due').desc(nulls_last=True)
        return qs.order_by(due,'-created_at','pk')
    if sort=='priority':
        return qs.annotate(priority_order=Case(When(priority='HIGH',then=Value(0)),default=Value(1),output_field=IntegerField())).order_by(
            'priority_order',F('effective_due').asc(nulls_last=True),'-created_at','pk')
    return qs.order_by('-effective_updated' if sort=='updated_desc' else 'effective_updated','pk')
