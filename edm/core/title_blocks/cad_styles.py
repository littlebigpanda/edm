"""Versioned preview settings per company and scope. No font paths or executable patterns."""
from django.db import transaction
from ..models import Configuration,ConfigurationRevision
from ..services import Conflict,Forbidden,audit
from . import standards,service
from .cad_dictionary import name

KIND='cad_view'
FONTS={'noto','sans','serif','mono'}
LINES={'solid','dash','center','dot'}


def parse(data):
    if set(service.object_data(data))!={'fonts','lines','scale','weight'}:raise ValueError('显示设置不完整')
    result={}
    for key,allowed in [('fonts',FONTS),('lines',LINES)]:
        items=data[key]
        if not isinstance(items,list) or len(items)>64:raise ValueError('字体或线型映射不能超过 64 条')
        output=[]
        seen=set()
        for row in items:
            if set(service.object_data(row))!={'source','target'}:raise ValueError('无效的映射')
            source=service.clean_text(row['source'],'样式或图层名称',100)
            if name(source) in seen:raise ValueError('同一名称不能重复设置')
            if not isinstance(row['target'],str) or row['target'] not in allowed:raise ValueError('仅支持内置字体及线型')
            seen.add(name(source))
            output.append(dict(source=source,target=row['target']))
        result[key]=output
    for key in ('scale','weight'):
        v=data[key]
        if type(v) not in (int,float) or not .25<=v<=4:raise ValueError('线型比例及线宽倍数须在 0.25 到 4 之间')
        result[key]=round(v,3)
    return result


def snapshot(company,scope):
    key=f'{company}/{scope}'
    entry=Configuration.objects.select_related('head').filter(kind=KIND,key=key).first()
    if not entry:return {'version':0,'profile':dict(fonts=[],lines=[],scale=1,weight=1)}
    r=entry.head
    if not entry.active or not r or (r.number,r.key,r.kind)!=(entry.version,key,KIND) or standards.digest(r.content)!=r.sha256:
        raise Conflict('显示设置校验失败')
    return {'version':r.number,'profile':parse(r.content['profile']),'sha256':r.sha256}


def listing(user,scope):
    user,allowed=standards.rights(user)
    if scope not in allowed:raise Forbidden()
    company=user.profile.company_id
    history=[]
    if allowed[scope]['manage']:
        for rev in ConfigurationRevision.objects.filter(kind=KIND,key=f'{company}/{scope}').order_by('-number')[:20]:
            if standards.digest(rev.content)!=rev.sha256:raise Conflict('历史版本校验失败')
            history.append(dict(version=rev.number,**rev.content,at=rev.created_at.isoformat()))
    return dict(scope=scope,manage=allowed[scope]['manage'],history=history,**snapshot(company,scope))


@transaction.atomic
def save(user,data):
    user,allowed=standards.rights(user)
    if set(service.object_data(data))!={'scope','version','profile','reason'}:raise ValueError('请核对显示设置')
    scope=data['scope']
    if type(scope)!=int or not allowed.get(scope,{}).get('manage'):raise Forbidden()
    content=dict(profile=parse(data['profile']),reason=service.clean_text(data['reason'],'变更依据',300))
    key=f'{user.profile.company_id}/{scope}'
    entry,_=Configuration.objects.get_or_create(kind=KIND,key=key)
    entry=Configuration.objects.select_for_update().get(pk=entry.pk)
    if type(data['version'])!=int or entry.version!=data['version']:raise Conflict('设置已更新，请重新载入')
    if entry.version:snapshot(user.profile.company_id,scope)
    r=ConfigurationRevision.objects.create(kind=KIND,key=key,number=entry.version+1,actor=user,
        content=content,sha256=standards.digest(content))
    entry.version=r.number
    entry.head=r
    entry.save()
    audit(user,'cad.styles',entry.pk,scope=scope,version=r.number,sha256=r.sha256)
    result=listing(user,scope)
    if not result['manage'] or result['version']!=r.number:raise Forbidden()
    return result
