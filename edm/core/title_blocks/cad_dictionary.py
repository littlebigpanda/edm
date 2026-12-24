"""Company and scope specific, immutable CAD block/tag mappings."""
import unicodedata
from django.db import transaction
from ..models import Configuration,ConfigurationRevision
from ..services import Conflict,Forbidden,audit
from . import standards
from .schema import FIELDS
from .service import clean_text,object_data

KIND='cad_dictionary'


def name(value):
    return unicodedata.normalize('NFKC',value).strip().casefold()


def rules(rows):
    if not isinstance(rows,list) or len(rows)>128:raise ValueError('每个资料区最多 128 条映射')
    result=[]
    used=set()
    for row in rows:
        if set(object_data(row))!={'block','tag','field'}:raise ValueError('映射列无效')
        block=clean_text(row['block'],'块名',100)
        tag=clean_text(row['tag'],'属性标记',100)
        field=row['field']
        if not isinstance(field,str) or field not in FIELDS:raise ValueError('请选择有效的标题栏字段')
        k=name(block),name(tag)
        if k in used:raise ValueError('同一块名和属性标记只能指定一个字段')
        if '*' in tag or ('*' in block and block!='*'):raise ValueError('仅允许单独用 * 表示全部块')
        used.add(k)
        result.append(dict(block=block,tag=tag,field=field))
    return result


def snapshot(company,scope):
    key=f'{company}/{scope}'
    entry=Configuration.objects.select_related('head').filter(kind=KIND,key=key).first()
    if not entry:return dict(version=0,rules=[],active=False)
    rev=entry.head
    if (not rev or rev.number!=entry.version or rev.key!=key or rev.kind!=KIND
        or standards.digest(rev.content)!=rev.sha256 or rev.content['active']!=entry.active):
        raise Conflict('企业 CAD 字典版本校验失败')
    return {**rev.content,'version':rev.number,'sha256':rev.sha256}


def for_job(job):
    scope=job.intake_scope_id or job.attachment.iteration.revision.document.scope_id
    current=snapshot(job.requested_by.profile.company_id,scope)
    return {k:current[k] for k in ('version','sha256','rules')} if current['active'] else {}


def listing(user,scope):
    user,allowed=standards.rights(user)
    if scope not in allowed:raise Forbidden()
    company=user.profile.company_id
    current=snapshot(company,scope)
    history=[]
    if allowed[scope]['manage']:
        for rev in ConfigurationRevision.objects.filter(kind=KIND,key=f'{company}/{scope}').order_by('-number')[:20]:
            if standards.digest(rev.content)!=rev.sha256:raise Conflict('历史版本校验失败')
            history.append(dict(version=rev.number,**rev.content,at=rev.created_at.isoformat()))
    return dict(scope=scope,manage=allowed[scope]['manage'],history=history,**current)


@transaction.atomic
def save(user,data):
    user,allowed=standards.rights(user)
    if set(object_data(data))!={'scope','version','active','rules','reason'}:raise ValueError('请核对字典参数')
    scope=data['scope']
    if type(scope)!=int or not allowed.get(scope,{}).get('manage'):raise Forbidden()
    if type(data['active'])!=bool or type(data['version'])!=int:raise ValueError('版本或启停设置无效')
    content=dict(active=data['active'],rules=rules(data['rules']),reason=clean_text(data['reason'],'变更依据',300))
    if not content['rules']:raise ValueError('请至少保留一条映射，暂停使用可取消启用')
    key=f'{user.profile.company_id}/{scope}'
    entry,_=Configuration.objects.get_or_create(kind=KIND,key=key)
    entry=Configuration.objects.select_for_update().get(pk=entry.pk)
    if entry.version!=data['version']:raise Conflict('字典已更新，请重新载入后核对')
    if entry.version:snapshot(user.profile.company_id,scope)
    rev=ConfigurationRevision.objects.create(kind=KIND,key=key,number=entry.version+1,content=content,
        sha256=standards.digest(content),actor=user)
    entry.version=rev.number
    entry.head=rev
    entry.active=content['active']
    entry.save()
    audit(user,'cad.dictionary',entry.pk,scope=scope,version=entry.version,sha256=rev.sha256)
    reply=listing(user,scope)
    if not reply['manage'] or reply['version']!=rev.number:raise Forbidden()
    return reply
