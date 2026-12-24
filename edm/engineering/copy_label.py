"""Vector label outside the original drawing at 1:1 scale. No remote QR service."""
from io import BytesIO
from urllib.parse import urlsplit

from edm.core.drawing_links import qr_code
from edm.core.issue_pdf import FONT, font
from .distribution_state import basis


def header_for(distribution, copy_id, origin, serial, recipient):
    from pypdf import PdfReader
    from reportlab.lib.colors import HexColor
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen.canvas import Canvas

    release = distribution.document_release
    information = release.snapshot.manifest['document']
    version = f'{release.revision.label}.{release.snapshot.iteration.number}'
    reference = basis(distribution) == 'REFERENCE'
    face = font().face
    address = ''
    if origin:
        parsed = urlsplit(origin)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or
                parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
            raise ValueError('请使用系统的正式访问地址生成核验码')
        address = origin.rstrip('/') + '/?verify=' + str(copy_id)
    qr = qr_code(address) if address else None
    binding = {'id': str(copy_id), 'kind': 'paper' if serial else 'controlled',
               'version': version, 'reference_only': reference, 'has_qr': bool(qr)}
    cache = {}

    def safe(value):
        return ''.join(c if ord(c) >= 32 and ord(c) in face.charToGlyph else f'[U+{ord(c):04X}]'
                       for c in value)

    def lines(label, size, limit, family=FONT):
        result = []
        segment = ''
        length = 0
        for c in label:
            advance = stringWidth(c, family, size)
            if length + advance > limit and segment:
                result.append(segment)
                segment = ''
                length = 0
            length += advance
            segment += c
        return [(line, size, family) for line in result + [segment]]

    def header(width):
        if width in cache:
            return cache[width]
        side = max(72, 1.1 * (qr.getModuleCount()+8)) if qr else 0
        alongside = bool(qr and width >= 305 + side)
        limit = width - side - 12 if alongside else width
        lead = '历史参考件  /  禁止用于生产' if reference else ('编号纸本' if serial else '受控副本')
        label = f"{lead}     {information['namespace']} / {information['code']}    {version}"
        title = lines(safe(label), 12, limit)
        who = safe(f'接收账号  {recipient.username}  (ID {recipient.pk})')
        code = str(copy_id)
        kind = 'PAPER COPY '+serial if serial else 'CONTROLLED COPY'
        batch = kind+'   |   '+str(distribution.pk)
        control = '核验编号  '+code
        # Keep identifiers contiguous even on a 180 pt sheet so they can be selected or typed.
        info = lines(who, 9, limit)
        if stringWidth(batch, 'Helvetica', 8) <= limit:
            info.append((batch, 8, 'Helvetica'))
        else:
            info += lines(kind, 8, limit, 'Helvetica')
            info.append((str(distribution.pk), 8, 'Courier'))
        if stringWidth(control, FONT, 9) <= limit:
            info.append((control, 9, FONT))
        else:
            info += [('核验编号', 8.5, FONT), (code, 8, 'Courier')]
        info += lines('扫码登录核对版本和分发状态' if qr else '使用系统内的副本核验入口查询状态', 8.5, limit)
        text_height = sum(size + 4 for _, size, _ in title + info) + 3
        height = (max(side, text_height) if alongside else text_height + side) + 20
        buffer = BytesIO()
        pdf = Canvas(buffer, pagesize=(width+36, height), pageCompression=1)
        accent = '#9c4513' if reference else '#005a68'
        pdf.setFillColor(HexColor(accent))
        pdf.rect(18, 3, width, 1, fill=1, stroke=0)
        y = height - 10
        for index, (line, size, family) in enumerate(title + info):
            if index == len(title):
                y -= 3
            pdf.setFont(family, size)
            pdf.setFillColor(HexColor(accent if index < len(title) else '#263b4c'))
            pdf.drawString(18, y-size, line)
            y -= size+4
        if qr:
            count = qr.getModuleCount()
            # Four clear modules on every side, kept inside the new margin.
            pitch = side/(count+8)
            left = 18 + (width-side if alongside else (width-side)/2)
            bottom = (height-side)/2 if alongside else 9
            pdf.setFillColorRGB(0, 0, 0)
            path = pdf.beginPath()
            for row in range(count):
                col = 0
                while col < count:
                    if not qr.isDark(row, col):
                        col += 1
                        continue
                    first = col
                    while col < count and qr.isDark(row, col):
                        col += 1
                    path.rect(left+(4+first)*pitch, bottom+(count+3-row)*pitch, (col-first)*pitch, pitch)
            pdf.drawPath(path, stroke=0, fill=1)
        pdf.showPage()
        pdf.save()
        result = PdfReader(buffer).pages[0], height
        if len(cache) < 20:
            cache[width] = result
        return result

    return header, binding
