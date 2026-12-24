"""Authenticated stable entry to the current formal drawing; never a file token."""
from ipaddress import ip_address
from urllib.parse import urlsplit
from django.http import HttpResponse
from .access import visible_documents,can
from .services import require,Conflict,audit
from .views import api,attachment_data


def released_document(user,doc_id):
    doc=visible_documents(user).select_related('current_release__revision','current_release__snapshot__iteration').get(pk=doc_id)
    require(user,'preview',doc)
    if (not doc.current_release_id or doc.current_release.revision.status!='RELEASED' or
            doc.current_release.revision.head_id!=doc.current_release.snapshot.iteration_id):
        raise Conflict('此图纸暂无可用的正式版，请联系文控确认')
    return doc


def local_address(url):
    host=urlsplit(url).hostname or ''
    if host=='localhost' or host.endswith('.localhost'):return True
    try:return ip_address(host).is_loopback
    except ValueError:return False


def link_data(request,doc):
    path='/?drawing='+str(doc.pk)
    url=request.build_absolute_uri(path)
    return {'document_id':str(doc.pk),'code':doc.code,'namespace':doc.namespace,
            'url':url,'path':path,'qr_url':f'/api/documents/{doc.pk}/drawing-link/qr',
            'local_only':local_address(url),'requires_login':True,'follows_current_release':True}


def qr_code(value):
    # Use the installed ReportLab QR encoder. No remote generator, fonts or assets.
    from reportlab.graphics.barcode.qrencoder import QRCode,QRErrorCorrectLevel
    if len(value.encode('utf-8'))>1024:raise ValueError('查图地址过长，请使用较短的系统访问域名')
    code=QRCode(None,QRErrorCorrectLevel.M);code.addData(value);code.make()
    return code


def qr_svg(value):
    code=qr_code(value)
    count=code.getModuleCount();size=count+8
    rectangles=[]
    for y in range(count):
        x=0
        while x<count:
            if not code.isDark(y,x):x+=1;continue
            start=x
            while x<count and code.isDark(y,x):x+=1
            rectangles.append(f'<rect x="{start+4}" y="{y+4}" width="{x-start}" height="1"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="300" height="300" shape-rendering="crispEdges">'
            '<title>EDM current formal drawing link</title>'
            f'<rect width="{size}" height="{size}" fill="white"/><g fill="black">'+''.join(rectangles)+'</g></svg>').encode('utf-8')


@api()
def link(request,doc_id):
    doc=released_document(request.user,doc_id)
    return link_data(request,doc)


@api()
def qr(request,doc_id):
    doc=released_document(request.user,doc_id)
    response=HttpResponse(qr_svg(link_data(request,doc)['url']),content_type='image/svg+xml')
    response['Content-Security-Policy']="sandbox; default-src 'none'"
    response['Content-Disposition']='inline; filename="drawing-link.svg"'
    return response


@api()
def current(request,doc_id):
    doc=released_document(request.user,doc_id);release=doc.current_release;iteration=release.snapshot.iteration
    files=[]
    for attachment in iteration.attachments.select_related('blob').order_by('path'):
        row=attachment_data(attachment)
        row['download_allowed']=can(request.user,'download',doc) or (attachment.name.lower().endswith('.pdf') and can(request.user,'download_pdf',doc))
        files.append(row)
    audit(request.user,'drawing.link.open',doc.pk,release=str(release.pk),iteration=str(iteration.pk))
    return {'id':str(doc.pk),'code':doc.code,'namespace':doc.namespace,'legacy_code':doc.legacy_code,
            'title':iteration.metadata.get('title') or release.snapshot.manifest.get('document',{}).get('title') or doc.code,
            'revision':release.revision.label,'iteration_id':str(iteration.pk),'release_id':str(release.pk),
            'released_at':release.created_at,'files':files}
