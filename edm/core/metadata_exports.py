"""Bounded, serialized metadata exports with fresh delivery authorization."""
from contextlib import contextmanager
from django.db import connection,transaction
from .document_bundles import actor
from .services import Conflict

LOCK_NAMESPACE=872103827


def parameters(params,allowed):
    if set(params)-set(allowed):raise ValueError('导出含未知条件或页码，请按已应用的完整查询导出')
    result={}
    for key in params:
        if hasattr(params,'getlist') and len(params.getlist(key))!=1:raise ValueError('导出条件不能重复')
        value=params[key]
        if not isinstance(value,str):raise ValueError('导出条件须为文本')
        result[key]=value
    return result


@contextmanager
def generation(user):
    with transaction.atomic():
        user=actor(user)
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_xact_lock(%s,%s)',[LOCK_NAMESPACE,user.pk])
            if not cursor.fetchone()[0]:raise Conflict('当前账号正在生成另一份图纸或审计台账，请稍后重试')
        yield user


def identifier(value):
    return "'"+value if value.isdigit() and (value.startswith('0') or len(value)>15) else value
