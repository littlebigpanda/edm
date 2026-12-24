"""Bounded query inputs and metadata-only CSV responses."""
import csv,hashlib,io
from datetime import date,datetime,time,timedelta
from django.http import HttpResponse
from django.utils import timezone

def text(value,label,limit=200):
    if not isinstance(value,str) or len(value)>limit:raise ValueError(label+'无效或过长')
    return value.strip()

def number(value,label,minimum=1,maximum=100000):
    try:
        value=str(value)
        if not value.isascii() or not value.isdigit() or len(value)>20:raise ValueError()
        result=int(value)
        if not minimum<=result<=maximum:raise ValueError()
        return result
    except (ValueError,TypeError):raise ValueError(label+'超出允许范围') from None

def dates(params):
    result={}
    for key in ['created_from','created_to']:
        value=params.get(key,'')
        if value:
            try:
                normalized=text(value,'日期',10);parsed=date.fromisoformat(normalized)
                if parsed.isoformat()!=normalized:raise ValueError()
                result[key]=parsed
            except ValueError:raise ValueError('日期须为 YYYY-MM-DD') from None
    if len(result)==2 and result['created_from']>result['created_to']:raise ValueError('起始日期不能晚于结束日期')
    return result

def apply_dates(qs,params,*,field='created_at'):
    interval=dates(params)
    if 'created_from' in interval:
        start=timezone.make_aware(datetime.combine(interval['created_from'],time.min))
        qs=qs.filter(**{field+'__gte':start})
    if 'created_to' in interval:
        try:end=interval['created_to']+timedelta(days=1)
        except OverflowError:raise ValueError('结束日期超出允许范围') from None
        qs=qs.filter(**{field+'__lt':timezone.make_aware(datetime.combine(end,time.min))})
    return qs

def safe_cell(value):
    value='' if value is None else str(value)
    return "'"+value if value.lstrip()[:1] in {'=','+','-','@'} or value.startswith(('\t','\r','\n')) else value

def csv_response(columns,rows,filename):
    target=io.StringIO(newline='');writer=csv.writer(target);writer.writerow(columns)
    for row in rows:
        writer.writerow([safe_cell(value) for value in row])
        if target.tell()>4*1024**2:raise ValueError('导出文本超过限额，请缩小查询范围')
    content=target.getvalue().encode('utf-8-sig')
    if len(content)>8*1024**2:raise ValueError('导出超过 8 MB，请缩小查询范围')
    response=HttpResponse(content,content_type='text/csv; charset=utf-8')
    response['Content-Disposition']='attachment; filename="'+filename+'"'
    response['X-Content-SHA256']=hashlib.sha256(content).hexdigest()
    return response
