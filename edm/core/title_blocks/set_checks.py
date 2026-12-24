"""Deterministic, page-level checks. Physical page indexes never stand in for printed sheet numbers."""
from collections import Counter, defaultdict
import csv
import re
import unicodedata

from .schema import CORE, FIELDS, number
from .service import clean_text, object_data
from .standards import required_fields

MODES = {'drawing': '同图号内连续', 'set': '整套连续', 'single': '独立单张'}
LABELS = {'gap':'漏页与张次', 'duplicate':'重号', 'revision':'版本不一致',
          'missing':'缺失字段', 'review':'待人工核实', 'failed':'识别失败'}
MAX_PAGES = 500
BLANK = {'', '待补', '未填写', '未填', '未读到', '待定', 'NONE', 'NULL', 'TBD'}


def rules(data):
    if set(object_data(data))-{'mode','required','expected_total','expected_revision','namespace','directory','same_revision'}:
        raise ValueError('检查条件中包含无法识别的设置')
    mode = data.get('mode','drawing')
    if not isinstance(mode,str) or mode not in MODES:
        raise ValueError('请选择张次编号方式')
    required = required_fields(data.get('required',list(CORE)))
    if mode != 'single' and 'sheet' not in required:
        required.append('sheet')
    total = data.get('expected_total')
    if total not in (None,''):
        total = number(total,1,MAX_PAGES,'预计总张数')
    if mode == 'single' and total:
        raise ValueError('独立单张模式不设总张数')
    same=data.get('same_revision',False)
    if type(same) is not bool:raise ValueError('整套同版设置无效')
    directory=data.get('directory','')
    if not isinstance(directory,str) or len(directory)>48000:
        raise ValueError('应收目录应为 48000 字符以内的文本')
    result={'mode':mode, 'required':required, 'expected_total':total or None,
            'namespace':clean_text(data.get('namespace','RT'),'编号空间',40),
            'expected_revision':clean_text(data.get('expected_revision',''),'指定图面版本',40,True),
            'same_revision':same,'directory':directory.strip('\r\n')}
    expected=read_directory(result)
    if mode=='set' and expected and total and len(expected)!=total:
        raise ValueError('整套连续模式每张一个独立图号，预计张数应与目录图号数一致')
    if mode=='drawing' and sum(r['total'] or total or 1 for r in expected.values())>MAX_PAGES:
        raise ValueError('目录预计总张数超过本套 500 页上限')
    declared={norm(r['revision']) for r in expected.values() if r['revision']}
    if same and len(declared)>1 or result['expected_revision'] and declared-{norm(result['expected_revision'])}:
        raise ValueError('应收目录与整套版本要求矛盾，请先核对')
    return result


def norm(text):
    s = unicodedata.normalize('NFKC',text).upper().strip()
    s = re.sub('[‐‑‒–—−]', '-', s)
    return re.sub(r'\s*([-./_])\s*',r'\1',' '.join(s.split()))


def empty(value):
    clean = norm(value)
    return clean in BLANK or not any(c.isalnum() for c in clean)


# "第 2 张 共 4 张", "共三页 第2页", "02/04", "Sheet 2 of 4" and a single number.
NUM = r'([0-9]{1,4}|[零〇一二三四五六七八九十百两]{1,7})'
UNIT = r'[张頁页]?'
FIRST = r'(?:第)?'+NUM+UNIT
TOTAL = r'共'+NUM+UNIT
SHEET = re.compile(FIRST+r'(?:[,，;；、]?(?:(?:/|OF)共?|共)'+NUM+UNIT+r')?')
REVERSE = re.compile(TOTAL+r'[,，;；、/]?第'+NUM+UNIT)


def numeral(raw):
    if raw.isascii():
        return int(raw)
    raw = raw.replace('〇','零').replace('两','二')
    digits = '零一二三四五六七八九'
    if '十' not in raw and '百' not in raw:
        return int(''.join(str(digits.index(c)) for c in raw))
    parts = re.fullmatch(r'(?:([一二三四五六七八九])百零?)?(?:([一二三四五六七八九]?)十)?([一二三四五六七八九])?',raw)
    if not parts:
        return 0
    a, b, c = parts.groups()
    return (digits.index(a)*100 if a else 0)+(digits.index(b or '一')*10 if b is not None else 0)+(digits.index(c) if c else 0)


def sheet_number(value):
    text = re.sub(r'\s+', '', norm(value))
    text = re.sub(r'^(?:(?:SHEET|PAGE)(?:NO\.?)?|张次|页次|页码|张号)[:#]?', '', text)
    match = SHEET.fullmatch(text)
    if match:
        pos, total = match.groups()
    else:
        reverse = REVERSE.fullmatch(text)
        if not reverse:
            return None, None
        total, pos = reverse.groups()
    n = numeral(pos)
    count = numeral(total) if total else None
    if not 1 <= n <= MAX_PAGES or count is not None and not 1 <= count <= MAX_PAGES:
        return None, None
    return n, count


def read_directory(rule):
    """Optional pasted register. A fully absent drawing has no physical page to point to."""
    result={}
    for line_no,line in enumerate(rule.get('directory','').splitlines(),1):
        if not line.strip():
            continue
        try:
            parts=(line.split('\t') if '\t' in line else
                   next(csv.reader([line.replace('，',',')],strict=True)))
        except (csv.Error, StopIteration):
            raise ValueError(f'应收目录第 {line_no} 行格式无效') from None
        if len(parts)>4:
            raise ValueError(f'应收目录第 {line_no} 行超过 4 列')
        code,count,revision,title=(s.strip() for s in parts+['']*(4-len(parts)))
        if not result and code.lstrip('\ufeff') in ('图号','图纸编号') and count in ('总张数','张数','预计张数',''):
            continue
        code=clean_text(code.lstrip('\ufeff'),f'目录第 {line_no} 行图号',100)
        if empty(code):raise ValueError(f'目录第 {line_no} 行须填写图号')
        if norm(code) in result:
            raise ValueError(f'应收目录第 {line_no} 行图号 {code} 重复')
        n=number(count,1,MAX_PAGES,f'目录第 {line_no} 行张数') if count else None
        if rule['mode']!='drawing' and n and n!=1:
            raise ValueError(f'应收目录第 {line_no} 行一个图号有多张，请选择同图号内连续')
        if rule['mode']=='drawing' and n and rule['expected_total'] and n!=rule['expected_total']:
            raise ValueError(f'目录第 {line_no} 行和每图预计张数不一致，张数不同时请留空统一张数')
        result[norm(code)]={'code':code,'total':n,'revision':clean_text(revision,f'目录第 {line_no} 行版本',40,True),
                            'title':clean_text(title,f'目录第 {line_no} 行名称',200,True)}
    if sum(item['total'] or 1 for item in result.values())>MAX_PAGES:
        raise ValueError('应收目录超过本套最大 500 张')
    return result


def ranges(values):
    groups = []
    for n in sorted(values):
        if not groups or n > groups[-1][1]+1:
            groups.append([n,n])
        else:
            groups[-1][1]=n
    return '、'.join(str(i) if i==j else f'{i}–{j}' for i,j in groups)


def inspect(rows, rule, existing=()):
    """Each finding has precise affected pages. Missing sheet ranges are one finding per series."""
    findings = []
    by_code = defaultdict(list)
    series = defaultdict(list)
    issues = Counter()
    pending = 0
    mode = rule['mode']
    expected_revision = norm(rule['expected_revision'])
    directory=read_directory(rule)
    absent_codes=[]
    missing_count=0

    def report(kind, message, affected, *, blocking=True, field='', missing=None, expected=None):
        key = len(findings)+1
        findings.append({'id':key,'kind':kind,'message':message,'field':field,'blocking':blocking,
                         'pages':[r['id'] for r in affected], 'missing':missing or [],
                         **({'expected':expected} if expected else {})})
        issues[kind] += 1
        for row in affected:
            row['issues'].append(key)

    for row in rows:
        row['issues'] = []
        row['sheet'] = row['total'] = None
        if row['status']=='FAILED':
            report('failed', row['failure'] or '识别失败', [row])
            continue
        if row['status']!='READY':
            pending += 1
            continue
        if row.get('needs_panel'):
            count=row['panel_count']
            report('review',f'发现 {count} 个标题栏，请选择本页主栏重读' if count>1 else
                   '还有未核实的候选区域，请框选实际标题栏重读',[row],field='code')
            continue
        values = row['values']
        required = set(rule['required']) | set((row.get('standard') or {}).get('required', []))
        missing = [k for k in FIELDS if k in required and empty(values.get(k,''))]
        if missing:
            report('missing','缺少'+'、'.join(FIELDS[k][0] for k in missing),[row],field=missing[0])
        code = norm(values.get('code',''))
        revision = norm(values.get('revision',''))
        if not empty(code):
            by_code[code].append(row)
        if expected_revision and not empty(revision) and revision != expected_revision:
            report('revision',f'图面版本为 {revision}，指定版本为 {rule["expected_revision"]}',[row],field='revision')
        target = row.get('document')
        if target:
            if not empty(code) and code != norm(target['code']):
                report('review',f'图号与关联草稿 {target["code"]} 不同',[row],blocking=not row.get('confirmed'),field='code')
            if not empty(revision) and revision != norm(target['revision']):
                report('revision',f'图面版本与草稿修订 {target["revision"]} 不同',[row],
                       blocking=not row.get('confirmed'),field='revision')
        if row.get('warnings') and not row.get('confirmed'):
            report('review','、'.join(row['warnings']),[row])
        sheet = values.get('sheet','')
        if not empty(sheet):
            pos, count = sheet_number(sheet)
            row['sheet'], row['total'] = pos, count
            if not pos:
                report('gap','张次无法解析，请核对为“第几张/总张数”',[row],field='sheet')
            elif count and pos > count:
                report('gap',f'第 {pos} 张超出本页声明的 {count} 张',[row],field='sheet')
            elif mode=='single' and (pos != 1 or count not in (1,None)):
                report('gap','张次显示为多张，请检查编号方式和其余图页',[row],field='sheet')
        if mode=='set':
            series['整套'].append(row)
        elif mode=='drawing' and not empty(code):
            series[code].append(row)

    # Unreadable originals and unidentified sheets can account for apparent gaps.
    # Distinguish a provisional unmatched position from an actually absent drawing.
    for row in rows:
        row['unresolved_field']=''
        if row['status']=='FAILED' or row['status']=='READY' and empty(row['values'].get('code','')):
            row['unresolved_field']='code'
        elif row['status']=='READY' and mode!='single' and not row['sheet']:
            row['unresolved_field']='sheet'
    unresolved=sum(bool(row['unresolved_field']) for row in rows)
    if not pending:
        for code,required in directory.items():
            if code in by_code:continue
            absent_codes.append(required['code'])
            count=required['total'] or (rule['expected_total'] if mode=='drawing' else 1)
            if mode!='set':missing_count+=count or 0
            state='尚未匹配，请先核实失败页和未读清的图号或张次' if unresolved else '整份未收到'
            report('gap', f'应收图号 {required["code"]} {state}'+(f'，应有 {count} 张' if count else ''),
                   [],field='code',missing=[] if mode=='set' else list(range(1,(count or 0)+1)),expected=required)
    for code, group in by_code.items():
        listed=directory.get(code)
        if directory and not listed:
            report('review',f'图号 {code} 不在应收目录内，请核实原件和目录',group,field='code')
        if listed:
            for field,kind in [('revision','revision'),('title','review')]:
                expected=listed[field]
                if not expected or field=='revision' and expected_revision:
                    continue
                off=[r for r in group if not empty(r['values'].get(field,'')) and norm(r['values'][field])!=norm(expected)]
                if off:
                    report(kind,f'{code} 与应收目录不符，要求{FIELDS[field][0]} {expected}',off,field=field,expected=listed)
        numbers = [r['sheet'] for r in group]
        if len(group)>1 and (mode!='drawing' or not all(numbers)):
            report('duplicate',f'图号 {code} 重复'+('，张次不完整' if mode=='drawing' else ''),group,field='code')
        versions = sorted({norm(r['values'].get('revision','')) for r in group if not empty(r['values'].get('revision',''))})
        if len(versions)>1:
            report('revision',f'{code} 同图号有多个图面版本：'+'、'.join(versions),group,field='revision')
        if code in existing:
            unmatched = [r for r in group if not r.get('document') or norm(r['document']['code'])!=code
                         or r['document']['namespace']!=rule['namespace']]
            if unmatched:
                report('duplicate',f'{rule["namespace"]} 下已有可见图号 {code}，请核对既有档案',
                       unmatched,blocking=False,field='code')
                formal=existing.get(code) if isinstance(existing,dict) else ''
                different=[r for r in unmatched if formal and not empty(r['values'].get('revision',''))
                           and norm(r['values']['revision'])!=norm(formal)]
                if different:
                    report('revision',f'{code} 图面版本与可见库内当前正式修订不同',different,
                           blocking=not all(r.get('confirmed') for r in different),field='revision')
        if mode=='drawing' and len(group)>1:
            for field in ('title','material'):
                populated = {norm(r['values'].get(field,'')) for r in group if not empty(r['values'].get(field,''))}
                if len(populated)>1:
                    report('review',f'{code} 同图号各张的{FIELDS[field][0]}不同',group,field=field,
                           blocking=not all(r.get('confirmed') for r in group))
    if (mode=='set' or rule.get('same_revision')) and not expected_revision:
        ready=[r for r in rows if r['status']=='READY']
        groups = {norm(r['values'].get('revision','')) for r in ready
                  if not empty(r['values'].get('revision',''))}
        if len(groups)>1 and len(by_code)>1:
            strict=rule.get('same_revision',False)
            report('revision','要求整套同版，发现 '+'、'.join(sorted(groups)) if strict else
                   '整套存在多个图面版本，请核实是否允许不同图号使用不同版次',
                   ready,blocking=strict or not all(r.get('confirmed') for r in ready),field='revision')
    for name, group in series.items():
        if not group:
            continue
        positions = defaultdict(list)
        for row in group:
            if row['sheet']:
                positions[row['sheet']].append(row)
        for n, repeated in positions.items():
            if len(repeated)>1:
                report('duplicate',f'{name} 第 {n} 张重复，共 {len(repeated)} 页',repeated,field='sheet')
        totals = {r['total'] for r in group if r['total']}
        target=(directory.get(name,{}).get('total') if mode=='drawing' else None) or rule['expected_total']
        if not target and mode=='set' and directory:target=len(directory)
        if target:
            totals.add(target)
        if len(totals)>1:
            report('gap',f'{name} 总张数不一致：'+'、'.join(map(str,sorted(totals))),group,field='sheet')
        if totals:
            upper = target or max(totals)
            outside = [r for r in group if r['sheet'] and r['sheet']>upper and not (r['total'] and r['sheet']>r['total'])]
            if outside:
                report('gap',f'{name} 张次超出预计的 {upper} 张',outside,field='sheet')
        else:
            upper = max(positions,default=0)
            if positions:
                report('gap',f'{name} 未声明总张数，无法判断尾页是否缺失',group,field='sheet')
        # Unread pages may be the missing sheets. Wait for them before claiming a gap.
        absent = [] if pending else sorted(set(range(1,upper+1))-positions.keys())
        if absent:
            missing_count += len(absent)
            state='尚未匹配第' if unresolved else '缺第'
            report('gap',f'{name} {state} {ranges(absent)} 张（1 至 {upper}）',group,field='sheet',missing=absent)
    counts = {k:issues[k] for k in LABELS}
    return {'items':rows,'findings':findings,'counts':counts,'pending':pending,'missing_sheets':missing_count,'unresolved':unresolved,
            'directory_count':len(directory),'directory_seen':len(set(directory) & set(by_code)),'absent_codes':absent_codes,
            'blocked':sum(1 for item in findings if item['blocking']),
            'flagged':sum(bool(row['issues']) for row in rows),
            'can_seal':bool(rows) and pending==0 and not any(item['blocking'] for item in findings)}
