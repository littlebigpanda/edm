"""Read bounded OOXML, TXT and CSV locally, without Office or network access."""
import csv
import io
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
import unicodedata
import zipfile

from defusedxml import ElementTree as XML

MAX_PART = 8 * 1024**2
MAX_EXPANDED = 64 * 1024**2
MAX_UNITS = 10000
MAX_TEXT = 1000000
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
S = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
P = '{http://schemas.openxmlformats.org/package/2006/relationships}'
C = '{http://schemas.openxmlformats.org/package/2006/content-types}'
SLIDE = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
DRAWING = '{http://schemas.openxmlformats.org/drawingml/2006/main}'


class Limit(Exception):
    pass


class Unsupported(Exception):
    pass


def normalize(value):
    return ' '.join(unicodedata.normalize('NFKC', value).split())


class Package:
    def __init__(self, path):
        self.archive = zipfile.ZipFile(path)
        self.names = set()
        expanded = 0
        entries = self.archive.infolist()
        if len(entries) > 2000:
            raise Limit()
        for entry in entries:
            name = entry.filename
            parts = PurePosixPath(name).parts
            if (name != entry.orig_filename or not parts or name.startswith('/') or chr(92) in name or ':' in name or
                    '..' in parts or name.casefold() in self.names):
                raise Unsupported()
            self.names.add(name.casefold())
            if entry.flag_bits & 1:
                raise Unsupported()
            expanded += entry.file_size
            if expanded > MAX_EXPANDED or entry.file_size > 200 * max(entry.compress_size, 1024):
                raise Limit()
            if name.casefold().endswith(('/vbaproject.bin', '/vbadata.xml')):
                raise Unsupported()

    def xml(self, name):
        entry = self.archive.getinfo(name)
        if entry.file_size > MAX_PART:
            raise Limit()
        with self.archive.open(entry) as stream:
            data = stream.read(MAX_PART + 1)
        if len(data) > MAX_PART:
            raise Limit()
        return XML.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)

    def relationships(self, part=''):
        folder, name = posixpath.split(part)
        path = posixpath.join(folder, '_rels', name + '.rels') if part else '_rels/.rels'
        root = self.xml(path)
        if root.tag != P + 'Relationships':
            raise Unsupported()
        result = {}
        for rel in root:
            if rel.tag != P + 'Relationship':
                continue
            ident = rel.get('Id')
            if not ident or ident in result:
                raise Unsupported()
            # External hyperlinks, data sources and targets are never opened.
            if rel.get('TargetMode', 'Internal') != 'Internal':
                result[ident] = (rel.get('Type', ''), None)
                continue
            target = rel.get('Target', '')
            if not target or chr(92) in target or ':' in target or '?' in target or '#' in target:
                raise Unsupported()
            path = posixpath.normpath(posixpath.join(folder, target)) if not target.startswith('/') else target[1:]
            if path.startswith('../') or path in {'.', '..'}:
                raise Unsupported()
            result[ident] = (rel.get('Type', ''), path)
        return result

    def main(self, kind):
        candidates = [path for typ, path in self.relationships().values() if typ.endswith('/officeDocument') and path]
        if len(candidates) != 1:
            raise Unsupported()
        main = candidates[0]
        root = self.xml('[Content_Types].xml')
        expected = {'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml',
                    'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml',
                    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'}[kind]
        if root.tag != C + 'Types' or not any(e.tag == C + 'Override' and
                e.get('PartName') == '/' + main and e.get('ContentType') == expected for e in root):
            raise Unsupported()
        return main


def append(units, text, location, total):
    value = normalize(text)
    if value:
        total[0] += len(value)
        if len(units) >= MAX_UNITS or total[0] > MAX_TEXT:
            raise Limit()
        units.append({'text': value, 'location': location})


def word(package, main):
    root = package.xml(main)
    if root.tag != W + 'document' or root.find(W + 'body') is None:
        raise Unsupported()
    units, total = [], [0]
    paragraphs = 0

    def text(node):
        if node.tag in {W + 'del', W + 'drawing', W + 'pict', W + 'object'}:
            return ''
        if node.tag == W + 't':
            return node.text or ''
        if node.tag in {W + 'tab', W + 'br', W + 'cr'}:
            return ' '
        return ''.join(text(child) for child in node)

    def visit(node, deleted=False):
        nonlocal paragraphs
        if node.tag in {W + 'drawing', W + 'pict', W + 'object'}:
            return
        deleted = deleted or node.tag == W + 'del'
        if node.tag == W + 'p':
            paragraphs += 1
            if paragraphs > MAX_UNITS:
                raise Limit()
            if not deleted:
                append(units, text(node), {'kind': 'paragraph', 'paragraph': paragraphs}, total)
            return
        for child in node:
            visit(child, deleted)

    visit(root.find(W + 'body'))
    return units, {}


def spreadsheet(package, main):
    root = package.xml(main)
    sheets = root.find(S + 'sheets')
    if root.tag != S + 'workbook' or sheets is None:
        raise Unsupported()
    if len(sheets) > 50:
        raise Limit()
    relations = package.relationships(main)
    strings = []
    shared = [path for typ, path in relations.values() if typ.endswith('/sharedStrings') and path]
    if len(shared) > 1:
        raise Unsupported()
    if shared:
        table = package.xml(shared[0])
        if table.tag != S + 'sst':
            raise Unsupported()
        string_size = 0
        for entry in table.findall(S + 'si'):
            # Phonetic guides are annotations, not the cell's visible text.
            strings.append(''.join((t.text or '') for child in entry if child.tag in {S + 't', S + 'r'}
                                   for t in ([child] if child.tag == S + 't' else child.findall(S + 't'))))
            string_size += len(strings[-1])
            if len(strings) > 100000 or string_size > MAX_TEXT:
                raise Limit()
    units, total, cells, formulas = [], [0], 0, 0
    names = set()
    for sheet in sheets:
        name = sheet.get('name', '')
        if not name or len(name) > 31 or name.casefold() in names:
            raise Unsupported()
        names.add(name.casefold())
        typ, path = relations.get(sheet.get(R + 'id'), ('', None))
        if not typ.endswith('/worksheet') or not path:
            raise Unsupported()
        worksheet = package.xml(path)
        if worksheet.tag != S + 'worksheet':
            raise Unsupported()
        seen = set()
        for cell in worksheet.findall('./' + S + 'sheetData/' + S + 'row/' + S + 'c'):
            cells += 1
            if cells > 100000:
                raise Limit()
            coordinate = cell.get('r', '')
            match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', coordinate)
            if not match or coordinate in seen or int(match[2]) > 1048576:
                raise Unsupported()
            column = 0
            for char in match[1]:
                column = column * 26 + ord(char) - 64
            if column > 16384:
                raise Unsupported()
            seen.add(coordinate)
            if cell.find(S + 'f') is not None:
                formulas += 1
                continue
            value = cell.findtext(S + 'v', default='')
            kind = cell.get('t', 'n')
            if kind == 's':
                if not value.isdecimal() or int(value) >= len(strings):
                    raise Unsupported()
                value = strings[int(value)]
            elif kind == 'inlineStr':
                inline = cell.find(S + 'is')
                value = '' if inline is None else ''.join((t.text or '') for child in inline if child.tag in {S + 't', S + 'r'}
                    for t in ([child] if child.tag == S + 't' else child.findall(S + 't')))
            elif kind not in {'n', 'str', 'b', 'e', 'd'}:
                raise Unsupported()
            append(units, value, {'kind': 'cell', 'sheet': name, 'cell': coordinate}, total)
    return units, {'formula_cells_skipped': formulas} if formulas else {}


def presentation(package, main):
    """Follow presentation order, never ZIP order, slide filenames, notes or external targets."""
    root = package.xml(main)
    ids = root.find(SLIDE + 'sldIdLst')
    if root.tag != SLIDE + 'presentation' or ids is None:
        raise Unsupported()
    if len(ids) > 300:
        raise Limit()
    relations = package.relationships(main)
    units, total, seen, omissions = [], [0], set(), {}
    for n, ref in enumerate(ids, 1):
        typ, part = relations.get(ref.get(R + 'id'), ('', None))
        if ref.tag != SLIDE + 'sldId' or typ != R[1:-1] + '/slide' or not part or part in seen:
            raise Unsupported()
        seen.add(part)
        slide = package.xml(part)
        tree = slide.find(SLIDE + 'cSld/' + SLIDE + 'spTree')
        if slide.tag != SLIDE + 'sld' or tree is None:
            raise Unsupported()
        if slide.get('show', '1') in {'0', 'false', 'off'}:
            omissions['hidden_slides_skipped'] = omissions.get('hidden_slides_skipped', 0) + 1
            continue
        paragraphs = 0
        start = len(units)
        for body in tree.iter():
            if body.tag not in {SLIDE + 'txBody', DRAWING + 'txBody'}:
                continue
            for paragraph in body.findall(DRAWING + 'p'):
                paragraphs += 1
                if paragraphs > MAX_UNITS:
                    raise Limit()
                runs = [x.findtext(DRAWING + 't', '') if x.tag == DRAWING + 'r' else ' '
                        for x in paragraph if x.tag in {DRAWING + 'r', DRAWING + 'br', DRAWING + 'fld'}]
                append(units, ''.join(runs), {'kind': 'slide', 'slide': n, 'paragraph': paragraphs}, total)
        if len(units) == start:
            omissions['slides_without_text'] = omissions.get('slides_without_text', 0) + 1
    return units, omissions


def plain_text(path, kind):
    # Do not guess a legacy code page. Preserve physical line and logical CSV record numbers.
    if Path(path).stat().st_size > 4 * 1024**2:
        raise Limit()
    raw = Path(path).read_bytes()
    encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    try:
        value = raw.decode(encoding)
    except UnicodeError:
        raise Unsupported() from None
    if re.search(r'[\x00-\x08\x0b\x0e-\x1f]', value):
        raise Unsupported()
    stream = io.StringIO(value, newline='')
    units, total = [], [0]
    if kind == 'txt':
        for line, item in enumerate(stream, 1):
            if line > MAX_UNITS:
                raise Limit()
            append(units, item, {'kind': 'line', 'line': line}, total)
    else:
        reader = csv.reader(stream, strict=True)
        begin = 1
        try:
            for record, row in enumerate(reader, 1):
                if len(row) > 1024 or reader.line_num > 100000 or record > MAX_UNITS:
                    raise Limit()
                for col, item in enumerate(row, 1):
                    append(units, item, {'kind': 'csv', 'record': record, 'column': col, 'line': begin}, total)
                begin = reader.line_num + 1
        except csv.Error:
            raise Unsupported() from None
    return units, {}


def extract(path, kind):
    if kind not in {'docx', 'xlsx', 'pptx', 'txt', 'csv'}:
        return {'status': 'UNSUPPORTED', 'units': [], 'omissions': {}}
    if Path(path).stat().st_size > 20 * 1024**2:
        raise Limit()
    if kind in {'txt', 'csv'}:
        units, omissions = plain_text(path, kind)
        return {'status': 'READY' if units else 'NO_TEXT', 'units': units, 'omissions': omissions}
    with open(path, 'rb') as stream:
        if stream.read(8) == bytes.fromhex('D0CF11E0A1B11AE1'):
            return {'status': 'ENCRYPTED', 'units': [], 'omissions': {}}
    package = Package(path)
    try:
        main = package.main(kind)
        reader = {'docx': word, 'xlsx': spreadsheet, 'pptx': presentation}[kind]
        units, omissions = reader(package, main)
        return {'status': 'READY' if units else 'NO_TEXT', 'units': units, 'omissions': omissions}
    finally:
        package.archive.close()


if __name__ == '__main__':
    try:
        if sys.platform != 'win32':
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
            resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        result = extract(sys.argv[1], sys.argv[2])
    except Limit:
        result = {'status': 'LIMIT', 'units': [], 'omissions': {}}
    except Unsupported:
        result = {'status': 'UNSUPPORTED', 'units': [], 'omissions': {}}
    except Exception:
        result = {'status': 'FAILED', 'units': [], 'omissions': {}}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))
