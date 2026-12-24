"""Shared syntax validation for personal and team query shortcuts."""
from urllib.parse import urlencode
from .document_queries import query, SEARCH_KEYS


def validate(user, parameters):
    if not isinstance(parameters,dict) or set(parameters)-SEARCH_KEYS or any(not isinstance(value,str) or len(value)>7000 for value in parameters.values()):
        raise ValueError('保存的查询条件无效')
    if len(urlencode(parameters))>7000:raise ValueError('查询条件过长，请缩短关键词或属性值')
    query(user,parameters)
    return dict(parameters)
