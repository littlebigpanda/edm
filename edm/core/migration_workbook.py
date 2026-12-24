"""Read an XLSX as inert OOXML. Only the explicit sheet and mapped columns are applied."""
import hashlib
import io
import json
import re
import zipfile
from pathlib import PurePath

from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError
from django.core import signing
from scripts.extract_office_text import Package, S, R, Limit, Unsupported
from .models import Scope
from .services import require
from .storage import validate_path
from .views import api

SALT = 'edm.migration.xlsx-row.v1'
FIELDS = {'anchor','title','code','legacy_code','category','source_revision','source_modified','namespace'}


def parsed_cells(package, sheet_name):
    main = package.main('xlsx')
    workbook = package.xml(main)
    sheets = workbook.findall(S+'sheets/'+S+'sheet')
    if not 1 <= len(sheets) <= 50:
        raise ValueError('工作表数量须为 1—50')
    names = [s.get('name', '') for s in sheets]
    if len(set(names)) != len(names) or any(not n or len(n)>31 for n in names):
        raise ValueError('工作表名称无效')
    if not sheet_name:
        return names, {}, {}
    if sheet_name not in names:
        raise ValueError('工作表已变化')
    relations = package.relationships(main)
    typ, path = relations[sheets[names.index(sheet_name)].get(R+'id')]
    if not typ.endswith('/worksheet') or not path:
        raise ValueError('请选择内部数据工作表')
    def rich_text(element):
        return ''.join(t.text or '' for child in element for t in (
            [child] if child.tag==S+'t' else child.findall(S+'t') if child.tag==S+'r' else []))
    strings = []
    for typ, target in relations.values():
        if typ.endswith('/sharedStrings') and target:
            strings = [rich_text(entry) for entry in package.xml(target).findall(S+'si')]
            if len(strings)>30000:
                raise Limit()
    headers = {}; rows = {}; cells = 0
    worksheet = package.xml(path)
    for row in worksheet.findall(S+'sheetData/'+S+'row'):
        for cell in row.findall(S+'c'):
            cells += 1
            if cells>30000: raise Limit()
            coord = re.fullmatch(r'([A-Z]{1,2})([1-9][0-9]{0,6})',cell.get('r',''))
            if not coord: raise ValueError('工作表包含无效单元格坐标')
            col, n = coord[1], int(coord[2]); kind = cell.get('t','n')
            value = cell.findtext(S+'v', default='')
            if cell.find(S+'f') is not None: kind = 'formula'; value = ''
            elif kind=='s':
                if not value.isdecimal() or int(value)>=len(strings): raise Unsupported()
                kind='text';value=strings[int(value)]
            elif kind=='inlineStr':
                inline=cell.find(S+'is');value=rich_text(inline) if inline is not None else '';kind='text'
            elif kind=='str': kind='text'
            if value=='' and kind!='formula':continue
            if len(value)>2000 or n>1048576: raise Limit()
            if n==1:
                if kind!='text' or not value.strip() or len(value)>100 or col in headers or value in headers.values():
                    raise ValueError('首行须为唯一、不重复的文本列名')
                headers[col]=value
            else:
                data=rows.setdefault(n,{})
                if col in data: raise ValueError('工作表包含重复单元格')
                data[col]=(kind,value)
            if len(rows)>500 or len(headers)>50: raise Limit()
    if not headers or not rows:raise ValueError('首行需有列名，表内至少一行数据')
    return names,headers,rows


def parse_upload(user,scope,upload,sheet='',mapping=None):
    require(user,'create',scope=scope)
    if not upload or not upload.name.lower().endswith('.xlsx') or not 0<upload.size<=5*1024**2:
        raise ValueError('请选择不超过 5 MiB 的 .xlsx 工作簿')
    raw=upload.read(5*1024**2+1)
    if len(raw)!=upload.size:raise ValueError('工作簿长度不一致，请重新选择')
    try:
        package=Package(io.BytesIO(raw))
        try:names,headers,rows=parsed_cells(package,sheet)
        finally:package.archive.close()
    except (Limit,Unsupported,zipfile.BadZipFile,KeyError,ParseError,DefusedXmlException,RuntimeError) as exc:
        raise ValueError('工作簿损坏、含宏或超过解析限额，请提供最多 500 行、50 列的标准 XLSX') from exc
    result={'sheets':names,'headers':list(headers.values()),'rows':[],'errors':[]}
    if mapping is None:return result
    if not isinstance(mapping,dict) or not {'anchor','title'}<=mapping.keys() or mapping.keys()-FIELDS:
        raise ValueError('请至少映射附件相对路径和资料名称')
    reverse={label:col for col,label in headers.items()}
    if any(not isinstance(h,str) or h not in reverse for h in mapping.values()):
        raise ValueError('映射所用列不存在，请按当前表头重新核对')
    digest=hashlib.sha256(raw).hexdigest()
    for n,cells in sorted(rows.items()):
        values={}
        try:
            for field,header in mapping.items():
                kind,val=cells.get(reverse[header],('text',''))
                if kind=='formula':raise ValueError(f'{header} 为公式，请使用核对后的固定值')
                if kind=='e':raise ValueError(f'{header} 含 Excel 错误值')
                if field in {'code','legacy_code','anchor'} and val and kind!='text':
                    raise ValueError(f'{header} 须为文本，防止丢失前导零或自动改写编号')
                values[field]=val
            anchor=validate_path(values.pop('anchor'))
            if not values['title'].strip():raise ValueError('资料名称不能为空')
            if len(values.get('legacy_code',''))>100 or len(values.get('code',''))>100:
                raise ValueError('原图号或旧编号超过 100 个字符，未截短')
            origin={'workbook':PurePath(upload.name).name,'sha256':digest,'sheet':sheet,'row':n,
                    'anchor':anchor,'mapping':mapping,'values':values}
            proof=signing.dumps([user.pk,scope.pk,origin],salt=SALT,compress=True)
            result['rows'].append({'row':n,'anchor':anchor,'values':values,'origin':origin,'proof':proof})
        except ValueError as error:result['errors'].append({'row':n,'error':str(error)})
    return result


def origin_for(user,scope,row,files):
    try:
        actor,scope_id,origin=signing.loads(row.get('workbook_proof',''),salt=SALT)
        if actor!=user.pk or scope_id!=scope.pk or origin!=row.get('workbook_origin') or origin['anchor'] not in {f['path'] for f in files}:
            raise ValueError()
        return origin
    except (ValueError,KeyError,TypeError,signing.BadSignature) as exc:
        raise ValueError('Excel 来源核对失败，请重新映射原工作簿与目标资料区') from exc


@api(('POST',))
def read_workbook(request):
    scope=Scope.objects.get(pk=request.POST.get('scope_id'))
    mapping=json.loads(request.POST['mapping']) if 'mapping' in request.POST else None
    result=parse_upload(request.user,scope,request.FILES.get('workbook'),request.POST.get('sheet',''),mapping)
    from .document_bundles import actor
    require(actor(request.user),'create',scope=Scope.objects.get(pk=scope.pk))
    return result
