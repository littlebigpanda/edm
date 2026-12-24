"""Measured coverage of the current read, independent of human confirmation or accuracy claims."""
from ..services import Conflict
from .schema import FIELDS
from .set_checks import empty

COLUMNS = ['套图','资料区','编号空间','核对序号','确认状态','待处理页','失败页','统计范围','读图方式','版式标识',
           '模板','模板版本','已识别页','已逐页核实','有修正页','字段','必填次数','原读数非空','原读数空缺',
           '当前仍缺','人工修正次数','其中补录','其中改值','其中清空','待选栏页','确认凭据']


def bucket(kind, template):
    return {'kind':kind, 'vendor':template.get('vendor',''), 'name':template.get('name',''),
        'version':template.get('version'), 'pages':0, 'checked':0, 'changed':0, 'required':0,
        'detected':0, 'remaining':0, 'fields':{}}


def include(group, current, original, required, changed, confirmed):
    group['pages']+=1
    group['checked']+=int(confirmed)
    group['changed']+=bool(changed)
    for key in FIELDS:
        if key not in required and key not in changed:
            continue
        row=group['fields'].setdefault(key, {'key':key, 'required':0, 'detected':0, 'remaining':0,
            'fixed':0, 'filled':0, 'replaced':0, 'cleared':0})
        before=not empty(original.get(key,''))
        after=not empty(current.get(key,''))
        if key in required:
            for stats in (row,group):
                stats['required']+=1
                stats['detected']+=int(before)
                stats['remaining']+=int(not after)
        if key in changed:
            row['fixed']+=1
            row['cleared' if not after else 'replaced' if before else 'filled']+=1


def metrics(report, edits):
    total=bucket('全部',{})
    groups={}
    links={}
    pending_panels=0
    for item in report['items']:
        if item['status']!='READY':
            continue
        if item.get('needs_panel'):
            pending_panels+=1
            continue
        standard=item.get('standard') or {}
        personal=item.get('personal') or {}
        template=standard or personal
        kind='企业模板' if standard else '个人模板' if personal else '自动或自定框位'
        identity=(kind,template.get('id'),template.get('version'))
        group=groups.setdefault(identity,bucket(kind,template))
        values=item['values']
        original=values
        if item['edit']:
            event=edits.get(item['edit'])
            if (not event or str(event.capture_id)!=item['id'] or str(event.generation)!=item['generation']
                    or event.payload.get('values')!=values):
                raise Conflict('页面与人工修正依据不一致，请刷新')
            original=event.payload['original']
        required=set(report['rules']['required'])|set(standard.get('required',[]))
        changed=[k for k in FIELDS if original.get(k,'')!=values.get(k,'')]
        for target in (group,total):
            include(target,values,original,required,changed,item['confirmed'])
        links[item['id']]={'fixed':changed,
             'blank':[k for k in FIELDS if k in required and empty(original.get(k,''))],
             'remaining':[k for k in FIELDS if k in required and empty(values.get(k,''))]}
    return {'total':total, 'groups':list(groups.values()), 'links':links,'pending_panels':pending_panels}


def table(data):
    prefix=[data['name'],data['scope_name'],data['rules']['namespace'],data['version'],
            '已确认' if data['seal'] else '核对中',data['pending'],data['counts']['failed']]
    rows=[]
    quality=data['quality']
    for i,group in enumerate([quality['total'],*quality['groups']]):
        category=prefix+['全套' if not i else '按模板', group['kind'], group['vendor'], group['name'],
            group['version'] or '', group['pages'],group['checked'],group['changed']]
        for k in FIELDS:
            f=group['fields'].get(k)
            if f:
                rows.append(category+[FIELDS[k][0],f['required'],f['detected'],f['required']-f['detected'],
                    f['remaining'],f['fixed'],f['filled'],f['replaced'],f['cleared'],quality['pending_panels'],
                    data['seal']['proof'] if data['seal'] else ''])
    if not rows:
        raise Conflict('本套暂时没有可统计的已识别页面')
    return rows
