"""Bounded tabular import, explicit mapping, preflight, atomic commit and safe export."""
import csv,hashlib,io
from django.db import transaction
from edm.core.services import canonical,audit,Conflict,Forbidden
from .models import ItemIteration,BOM,ExchangeBatch
from .catalog import text,expected
from .access import require,visible_iteration
from .bom import quantity,save_bom,walk,flatten,summary

FIELDS=['position','namespace','code','revision','iteration','configuration','quantity','unit','child_bom_iteration_id','refdes','notes']

def read_table(upload):
    if upload.size>5*1024*1024:raise ValueError('导入文件上限 5 MB')
    suffix=upload.name.rsplit('.',1)[-1].lower()
    if suffix=='csv':
        text_data=upload.read().decode('utf-8-sig');rows=list(csv.reader(io.StringIO(text_data)))
    elif suffix=='xlsx':
        from openpyxl import load_workbook
        import zipfile
        raw=upload.read()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(info.file_size for info in archive.infolist())>30*1024*1024:raise ValueError('Excel 解压大小超过 30 MB')
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        try:
            if len(book.sheetnames)!=1:raise ValueError('请提供只有一个工作表的交换文件')
            sheet=book.active;rows=[]
            for row in sheet.iter_rows():
                if len(rows)>2001 or len(row)>50:raise ValueError('Excel 超过 2000 行或 50 列')
                if any(cell.data_type=='f' for cell in row):raise ValueError('交换文件禁止公式；请转换为已核对的固定值')
                rows.append(['' if cell.value is None else str(cell.value) for cell in row])
        finally:book.close()
    else:raise ValueError('仅支持 UTF-8 CSV 或无公式的 XLSX')
    if not 2<=len(rows)<=2001 or len(rows[0])>50:raise ValueError('需表头和 1—2000 行，最多 50 列')
    headers=[str(value).strip() for value in rows[0]]
    if any(not value or len(value)>100 for value in headers) or len(set(headers))!=len(headers):raise ValueError('表头为空、重复或过长')
    if any(len(row)!=len(headers) for row in rows[1:]):raise ValueError('数据行列数与表头不一致')
    return headers,[dict(zip(headers,row)) for row in rows[1:] if any(str(value).strip() for value in row)]


def prepare(user,rows,mapping):
    if not isinstance(rows,list) or not 1<=len(rows)<=2000:raise ValueError('需 1—2000 行交换数据')
    if not isinstance(mapping,dict) or set(mapping)-set(FIELDS) or any(not isinstance(value,str) for value in mapping.values()):raise ValueError('字段映射无效')
    required={'position','code','revision','iteration','quantity'}
    if not required<=set(mapping):raise ValueError('须映射行号、物料号、修订、工作版本和数量')
    clean=[];errors=[];positions=set();refs=set()
    for index,row in enumerate(rows,2):
        try:
            if not isinstance(row,dict):raise ValueError('行格式无效')
            data={field:row.get(column,'') for field,column in mapping.items()}
            position=text(str(data.get('position','')),'行号',40)
            if position in positions:raise ValueError('行号重复')
            positions.add(position)
            candidates=ItemIteration.objects.select_related('revision__item').filter(revision__item__namespace=data.get('namespace') or 'RT',
                revision__item__code=str(data['code']).strip(),revision__label=str(data['revision']).strip(),number=int(data['iteration']),
                revision__configuration=str(data.get('configuration') or 'Default'))
            item=candidates.first()
            if not item or not visible_iteration(user,item):raise ValueError('指定物料版本不存在或未授权')
            unit=str(data.get('unit') or item.revision.item.unit).strip()
            if unit!=item.revision.item.unit:raise ValueError('单位与物料基本单位不一致')
            row_refs=[part.strip() for part in str(data.get('refdes','')).split(';') if part.strip()]
            if len(set(row_refs))!=len(row_refs) or refs.intersection(row_refs):raise ValueError('位号重复')
            refs.update(row_refs)
            clean.append({'position':position,'child_iteration_id':str(item.pk),'quantity':str(quantity(data['quantity'])),'unit':unit,
                'child_bom_iteration_id':str(data.get('child_bom_iteration_id') or '').strip() or None,'refdes':row_refs,
                'notes':text(str(data.get('notes','')),'备注',500,False)})
        except (ValueError,TypeError,KeyError) as error:errors.append({'row':index,'error':str(error)})
    return clean,errors


@transaction.atomic
def import_bom(user,bom_id,version,key,rows,mapping,commit=False,base_quantity='1'):
    bom=BOM.objects.select_for_update().get(pk=bom_id);require(user,'edit',bom);key=text(key,'稳定批次号',100)
    digest=hashlib.sha256(canonical({'bom_id':str(bom.pk),'rows':rows,'mapping':mapping,'base_quantity':str(base_quantity)})).hexdigest()
    old=ExchangeBatch.objects.filter(key=key).first()
    if old:
        if old.actor_id!=user.pk or old.digest!=digest:raise Conflict('批次号已用于其他内容或操作者')
        return {**old.result,'idempotent':True}
    expected(bom,version);clean,errors=prepare(user,rows,mapping)
    # Run the real writer in a rollback-only savepoint during preflight. This
    # catches cycles and missing sub-BOMs without persisting rows or audit events.
    if not errors:
        try:
            with transaction.atomic():
                iteration=save_bom(user,bom.pk,version,{'lines':clean,'base_quantity':base_quantity,'reason':'交换批次 '+key})
                if not commit:transaction.set_rollback(True)
        except (ValueError,Forbidden,ItemIteration.DoesNotExist) as error:errors.append({'row':None,'error':str(error)})
    result={'key':key,'digest':digest,'errors':errors,'preview':clean,'committed':bool(commit and not errors),'idempotent':False}
    if commit and not errors:
        result['iteration_id']=str(iteration.pk);ExchangeBatch.objects.create(key=key,digest=digest,actor=user,result=result)
        audit(user,'bom.import',bom.pk,key=key,iteration=str(iteration.pk),rows=len(clean))
    return result


def safe_cell(value):
    value=str(value)
    return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value

def export_rows(user,iteration,mode='structure'):
    tree=walk(user,iteration)
    if mode=='summary':
        fields=['namespace','code','revision','configuration','iteration_id','quantity','unit'];rows=summary(tree)
    elif mode=='structure':
        fields=FIELDS;rows=[]
        for line in iteration.lines.select_related('child_iteration__revision__item'):
            child=line.child_iteration;item=child.revision.item
            rows.append({'position':line.position,'namespace':item.namespace,'code':item.code,'revision':child.revision.label,'iteration':child.number,
                'configuration':child.revision.configuration,'quantity':str(line.quantity),'unit':line.unit,
                'child_bom_iteration_id':str(line.child_bom_iteration_id or ''),'refdes':';'.join(line.refdes),'notes':line.notes})
    elif mode=='expanded':
        fields=['position','namespace','code','revision','configuration','iteration_id','quantity','unit'];rows=list(flatten(tree))
    else:raise ValueError('导出模式无效')
    return fields,[[safe_cell(row.get(field,'')) for field in fields] for row in rows]

def csv_bytes(fields,rows):
    stream=io.StringIO(newline='');writer=csv.writer(stream);writer.writerow(fields);writer.writerows(rows)
    return b'\xef\xbb\xbf'+stream.getvalue().encode('utf-8')
