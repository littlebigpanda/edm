"""A bounded, permission-rechecked issue dossier; no formal drawing bytes."""
import hashlib,io,json,threading
from pathlib import Path
from xml.sax.saxutils import escape
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection,transaction
from django.http import HttpResponse
from django.utils import timezone
from . import drawing_issues as issues
from .document_bundles import actor
from .issue_reports import export_documents,STATE_LABELS
from .models import DrawingIssue,DrawingIssueEvidence
from .services import Conflict,Forbidden,audit,canonical
from .storage import path_for

MAX_OUTPUT_BYTES=25*1024*1024
FONT='EDM-NotoSansSC'
_font_lock=threading.Lock()
ACTION_LABELS={'COMMENT':'追加说明','ASSIGN':'调整负责人 / 期限','START':'开始处理','RESOLVE':'提交处理结果','CLOSE':'确认关闭','REOPEN':'重新打开'}


def snapshot(user,issue_id,sequence):
    issue=DrawingIssue.objects.select_related('release__snapshot','release__revision__document','creator').get(pk=issue_id)
    doc,state=issues.access(user,issue)
    if doc.pk not in export_documents(user,{doc.pk}):raise Forbidden()
    if type(sequence) is not int or sequence<0 or state['sequence']!=sequence:
        raise Conflict('问题已有变化，请重新打开详情后导出报告')
    detail=issues.serialize(user,issue,True,state)
    result={key:detail[key] for key in ('id','document_id','document_code','release_id','revision','iteration_id','source_hash',
        'source_current','title','description','priority','created_at','creator','assignee','sequence','state','due_date','overdue')}
    result['namespace']=doc.namespace
    result['placement']={k:v for k,v in (detail['placement'] or {}).items() if k!='can_open'} or None
    result['events']=[]
    for event in detail['events']:
        value={k:v for k,v in event.items() if k!='resolution'}
        value['resolution']={k:v for k,v in (event['resolution'] or {}).items() if k!='can_open'} or None
        result['events'].append(value)
    result['evidence']=[{k:v for k,v in row.items() if k not in {'preview_url','download_url','can_withdraw'}} for row in detail['evidence']]
    if len(result['events'])>200 or len(result['evidence'])>20:raise Conflict('问题记录超过报告限额，请联系管理员核查')
    # Normalize dates/UUIDs before hashing and comparing the exact exported content.
    return json.loads(json.dumps(result,cls=DjangoJSONEncoder,ensure_ascii=False))


def image_copies(issue_id,data):
    from PIL import Image,ImageOps
    from .file_formats import INLINE_IMAGES
    from .issue_evidence import MAX_IMAGE_BYTES
    rows={str(row.pk):row for row in DrawingIssueEvidence.objects.filter(event__issue_id=issue_id).select_related('blob')}
    result={}
    for entry in data['evidence']:
        if entry['withdrawn']:continue
        row=rows.get(entry['id'])
        if not row or row.blob.sha256!=entry['sha256']:raise Conflict('图片证据已变化，请刷新后重试')
        try:
            with path_for(row.blob).open('rb') as source:raw=source.read(MAX_IMAGE_BYTES+1)
        except OSError as exc:raise Conflict('图片证据缺失，未生成报告，请联系管理员') from exc
        if len(raw)!=row.blob.size or len(raw)>MAX_IMAGE_BYTES or hashlib.sha256(raw).hexdigest()!=entry['sha256']:
            raise Conflict('图片证据完整性检查未通过，未生成报告')
        with Image.open(io.BytesIO(raw)) as original:
            if original.format!=INLINE_IMAGES[Path(row.name).suffix.lower()][0] or original.width*original.height>20_000_000 or getattr(original,'n_frames',1)!=1:
                raise Conflict('图片格式或尺寸无效，未生成报告')
            image=ImageOps.exif_transpose(original).convert('RGBA')
            image.thumbnail((1600,1600))
            background=Image.new('RGB',image.size,'white');background.paste(image,mask=image.getchannel('A'))
            content=io.BytesIO();background.save(content,format='JPEG',quality=85);result[entry['id']]=content.getvalue()
    return result


def font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    with _font_lock:
        if FONT not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(FONT,str(Path(__file__).parent/'fonts/NotoSansSC.ttf')))
    return pdfmetrics.getFont(FONT)


def render(data,images,generated,exporter):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,Image,PageBreak
    from django.utils.dateparse import parse_datetime
    face=font().face
    # Retain unsupported symbols as visible code points rather than missing glyphs.
    def safe(value):
        text=str(value if value is not None else '未指定').replace('\r\n','\n').replace('\r','\n')
        text=''.join(c if c in '\n\t' or (ord(c)>=32 and ord(c) in face.charToGlyph) else f'[U+{ord(c):04X}]' for c in text)
        return escape(text).replace('\t','    ').replace('\n','<br/>')
    normal=ParagraphStyle('body',fontName=FONT,fontSize=10,leading=16,spaceAfter=7,wordWrap='CJK',splitLongWords=True,alignment=TA_LEFT)
    small=ParagraphStyle('small',parent=normal,fontSize=8,leading=12,textColor=colors.HexColor('#536579'),spaceAfter=5)
    heading=ParagraphStyle('heading',parent=normal,fontSize=14,leading=21,spaceBefore=13,spaceAfter=9,textColor=colors.HexColor('#173f60'),keepWithNext=True)
    title=ParagraphStyle('title',parent=normal,fontSize=23,leading=32,spaceAfter=14,textColor=colors.HexColor('#12344d'))
    def p(value,style=normal):return Paragraph(safe(value),style)
    def date(value):
        parsed=parse_datetime(value) if value and 'T' in str(value) else None
        return timezone.localtime(parsed).strftime('%Y-%m-%d %H:%M:%S') if parsed else value or '未指定'
    def pair(label,value):
        table=Table([[p(label,small),p(value)]],colWidths=[86,425],hAlign='LEFT')
        table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
        return table
    story=[p('EDM / 问题处理报告',small),p(data['title'],title),
           p(f"{data['namespace']} / {data['document_code']}    ·    {STATE_LABELS[data['state']]}    ·    处理记录 {data['sequence']}"),
           p('此报告为导出时的问题记录副本。图纸使用以在线正式发布及固定批次规则为准。',small),Spacer(1,8),
           pair('问题 ID',data['id']),pair('反馈人 / 时间',data['creator']['name']+' / '+date(data['created_at'])),
           pair('当前负责人',data['assignee']['name']),pair('处理期限',str(data['due_date'] or '未指定')+(' / 已逾期' if data['overdue'] else '')),
           pair('优先级','优先处理' if data['priority']=='HIGH' else '一般'),p('原始反馈',heading),p(data['description']),
           p('反馈所依据的正式版本',heading),pair('正式修订',data['revision']+(' / 仍为当前正式版' if data['source_current'] else ' / 已被替代或作废')),
           pair('发布 ID',data['release_id']),pair('快照 SHA-256',data['source_hash'])]
    if data['placement']:
        loc=data['placement'];story.extend([pair('图面位置',f"{loc['path']} / 第 {loc['page']} 页 / 横向 {float(loc['x']):.2%}，纵向 {float(loc['y']):.2%}"),pair('定位文件摘要',loc['sha256'])])
    story.extend([p('处理记录',heading),p('按原处理顺序保留。关闭问题不代表修改、审批或发布图纸。',small)])
    if not data['events']:story.append(p('尚无后续处理记录。'))
    for entry in data['events']:
        story.extend([p(f"{entry['sequence']:03d}  {ACTION_LABELS[entry['action']]} · {entry['actor']['name']}",heading),
            p(f"{date(entry['created_at'])} / {STATE_LABELS[entry['state']]} / 负责人：{entry['assignee']['name']} / 期限：{entry['due_date'] or '未指定'}",small),p(entry['text'])])
        basis=entry['resolution']
        if basis:
            story.extend([p('处理依据：正式修订 '+basis['revision']+(' / 当前有效' if basis['current'] else ' / 已被替代或作废'),small),
                p('发布 ID：'+basis['release_id'],small),p('快照 SHA-256：'+basis['snapshot_sha256'],small)])
    if data['evidence']:
        story.extend([PageBreak(),p('现场图片证据',title),p('以下图片为适配报告的缩放副本，摘要对应系统保存的原图。已撤下图片仅保留撤下记录。',small)])
        for index,entry in enumerate(data['evidence'],1):
            story.extend([p(f"{index:02d}  {entry['name']}"+(' / 已撤下' if entry['withdrawn'] else ''),heading),
                p(f"第 {entry['sequence']} 次处理 / {entry['actor']['name']} / {date(entry['created_at'])}",small),
                p(entry['description']),p('原图 SHA-256：'+entry['sha256'],small)])
            if entry['withdrawn']:
                removed=entry['withdrawal'];story.append(p('撤下依据：'+removed['text']+' / '+removed['actor']['name']+' / '+date(removed['created_at'])))
            else:
                image=Image(io.BytesIO(images[entry['id']]))
                scale=min(511/image.imageWidth,320/image.imageHeight,1)
                image.drawWidth=image.imageWidth*scale;image.drawHeight=image.imageHeight*scale;image.hAlign='LEFT';story.extend([image,Spacer(1,12)])
    story.extend([p('导出信息',heading),pair('导出人员',exporter),pair('导出时间',timezone.localtime(generated).strftime('%Y-%m-%d %H:%M:%S')+' / Asia/Shanghai'),
        p('本报告不含正式图纸原件或定位底图。字体未收录的字符以 [U+编码] 表示。离线副本不随后续处理自动更新。',small)])
    stream=io.BytesIO()
    def page(canvas,document):
        canvas.saveState();canvas.setFont(FONT,8);canvas.setFillColor(colors.HexColor('#536579'))
        canvas.drawString(42,27,'EDM / 问题记录副本');canvas.drawRightString(A4[0]-42,27,f"{data['id'][:8]} / 第 {document.page} 页")
        canvas.restoreState()
    document=SimpleDocTemplate(stream,pagesize=A4,leftMargin=42,rightMargin=42,topMargin=38,bottomMargin=48,
        title='图纸问题处理报告',author=exporter,pageCompression=1)
    document.build(story,onFirstPage=page,onLaterPages=page)
    content=stream.getvalue()
    if len(content)>MAX_OUTPUT_BYTES:raise Conflict('报告超过 25 MiB，未交付，请联系管理员处理')
    return content


@transaction.atomic
def export(user,issue_id,sequence):
    user=actor(user)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s,%s)',[872103822,user.pk])
        if not cursor.fetchone()[0]:raise Conflict('当前账号正在生成另一份问题报告，请稍后重试')
    data=snapshot(user,issue_id,sequence);images=image_copies(issue_id,data);generated=timezone.now()
    content=render(data,images,generated,user.first_name or user.username)
    fresh=snapshot(actor(user),issue_id,sequence)
    if fresh!=data:raise Conflict('生成期间问题、图片或版本状态已变化，请刷新后重新导出')
    digest=hashlib.sha256(content).hexdigest()
    response=HttpResponse(content,content_type='application/pdf')
    response['Content-Disposition']=f'attachment; filename="issue-{data["id"]}.pdf"'
    response['X-Content-SHA256']=digest;response['X-EDM-Issue-Sequence']=str(sequence);response['X-EDM-Generated-At']=generated.isoformat()
    audit(user,'drawing.issue.report',data['document_id'],issue=data['id'],sequence=sequence,sha256=digest,
          content_sha256=hashlib.sha256(canonical(data)).hexdigest(),images=len(images),generated_at=generated.isoformat())
    return response
