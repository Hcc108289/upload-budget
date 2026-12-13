"""Local conservative PDF variants. No rasterized pages, OCR, AI or network.

Required: pypdf 6.21.4, Pillow 13.0.0. See pdf_tests/README.md.
page numbers in public return values are one-based. Input is never written.
"""
from __future__ import annotations

import hashlib
from io import BytesIO
import math
import re
import zlib
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageStat
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject, StreamObject

MAX_FILE = 40 * 1024 * 1024
MAX_PAGES, MAX_OBJECTS = 120, 12000
MAX_STREAM = 5 * 1024 * 1024  # a single page's operator stream (not an image)
MAX_OPS_TOTAL = 22 * 1024 * 1024
MAX_PIXELS, MAX_SCAN_PIXELS = 22_000_000, 65_000_000
BOX_KEYS = ('/MediaBox', '/CropBox', '/BleedBox', '/TrimBox', '/ArtBox')
OUT = {'safe': False, 'eligible': False, 'pages': 0}
PROTECTED = "文件含签名、表单、附件或交互内容，保留原件。"


class Unsupported(ValueError):
    """A document we intentionally leave alone."""


def _resolve(obj):
    return obj.get_object() if isinstance(obj, IndirectObject) else obj


def _n(obj):
    return str(_resolve(obj)) if obj is not None else ''


def _filters(obj):
    value = _resolve(obj.get('/Filter'))
    if value is None:
        return ()
    return tuple(_n(x) for x in value) if isinstance(value, ArrayObject) else (_n(value),)


def _check_tree(reader):
    """Visit reachable dictionaries, including compressed/nested signature objects."""
    todo = [reader.trailer['/Root']]
    seen, direct, nodes = set(), set(), 0
    nested_draw = False
    while todo:
        obj = todo.pop()
        if isinstance(obj, IndirectObject):
            key = (obj.idnum, obj.generation)
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > MAX_OBJECTS:
                raise Unsupported("PDF 对象过多，本地保守模式不改写。")
            obj = obj.get_object()
        if not isinstance(obj, (DictionaryObject, ArrayObject)):
            continue
        if id(obj) in direct:
            continue
        direct.add(id(obj))
        nodes += len(obj)
        if nodes > 220000:
            raise Unsupported("PDF 结构较复杂，不自动改写。")
        if isinstance(obj, ArrayObject):
            todo.extend(obj)
            continue
        subtype, typ, action = _n(obj.get('/Subtype')), _n(obj.get('/Type')), _n(obj.get('/S'))
        if (any(key in obj for key in ('/AcroForm', '/ByteRange', '/Perms', '/XFA', '/SigFlags',
                                        '/Collection', '/EmbeddedFiles', '/AF', '/JavaScript',
                                        '/JS', '/AA', '/RichMediaContent', '/EF'))
                or typ in ('/Sig', '/DocTimeStamp', '/EmbeddedFile', '/Filespec')
                or _n(obj.get('/FT')) == '/Sig'
                or subtype in ('/Widget', '/RichMedia', '/FileAttachment', '/Movie', '/Sound', '/3D')
                or (typ == '/Annot' and subtype != '/Link')
                or action in ('/Launch', '/JavaScript', '/SubmitForm', '/ImportData', '/GoToE', '/GoToR', '/Rendition')):
            raise Unsupported(PROTECTED)
        if '/OutputIntents' in obj:
            raise Unsupported("文件带有印刷或归档色彩规范，保留原件。")
        # Form XObjects, patterns, soft masks and annotation appearances have their
        # own coordinate systems. Do not guess an image's maximum on-page size.
        if subtype == '/Form' or '/PatternType' in obj or '/SMask' in obj or '/Mask' in obj or '/AP' in obj or '/Type3' == subtype:
            nested_draw = True
        if isinstance(obj, StreamObject) and (typ == '/Metadata' or subtype == '/XML'):
            # A small PDF/A marker can appear without an OutputIntent (e.g. gray).
            if len(obj._data) > 1024 * 1024:
                raise Unsupported("元数据较大，不自动改写。")
            meta = obj.get_data()
            if b'pdfaid:' in meta.lower() or b'pdfuaid:' in meta.lower() or b'ns/pdfa' in meta.lower():
                raise Unsupported("文件声明归档或无障碍标准，保留原件。")
        todo.extend(obj.values())
    return nested_draw


def _open(data):
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise Unsupported("不是有效的 PDF 文件。")
    if len(data) > MAX_FILE:
        raise Unsupported("PDF 超过 40 MiB，本地保守模式不自动压缩。")
    if not bytes(data[:1024]).lstrip().startswith(b'%PDF-'):
        raise Unsupported("文件内容不是可识别的 PDF。")
    reader = PdfReader(BytesIO(data), strict=True, xref_stream_maximum_entries=MAX_OBJECTS * 2)
    if reader.is_encrypted:
        raise Unsupported("PDF 受密码或权限保护，保留原件。")
    if '/Prev' in reader.trailer or re.search(rb'/ByteRange\s*\[', data):
        raise Unsupported("PDF 含签名标记或增量修订，保留原件。")
    if int(reader.trailer.get('/Size', 0)) > MAX_OBJECTS or len(reader.xref_objStm) > MAX_OBJECTS:
        raise Unsupported("PDF 对象过多，本地保守模式不改写。")
    nested = _check_tree(reader)
    n = len(reader.pages)
    if not 1 <= n <= MAX_PAGES:
        raise Unsupported("PDF 页数不在本版自动处理范围（1 至 120 页）内。")
    for page in reader.pages:
        for ann_ref in (_resolve(page.get('/Annots')) or ()):
            ann = _resolve(ann_ref)
            if not isinstance(ann, DictionaryObject) or _n(ann.get('/Subtype')) != '/Link':
                raise Unsupported(PROTECTED)
    return reader, nested


def pdf_status(data: bytes) -> dict:
    """Return a UI-safe policy verdict (not a promise of a smaller candidate)."""
    try:
        reader, nested = _open(data)
        return {'safe': True, 'eligible': True, 'pages': len(reader.pages),
                'reason': ('含复合图形或遮罩，仅尝试无损。' if nested else '可尝试无损整理及高分辨率扫描图优化。')}
    except Unsupported as e:
        return {**OUT, 'reason': str(e)}
    except Exception:
        return {**OUT, 'reason': '文件损坏、加密或本地解析器无法安全读取；保留原件。'}


def _digest(b):
    return hashlib.sha256(b).digest()


def _page_sig(reader):
    """Fingerprint exact drawing streams, extracted text and exact page geometry.
    Does not reconstruct text from the raster and never flattens OCR.
    """
    result = []
    total = 0
    for pg in reader.pages:
        # Individual streams, not reserialized tokens: vector/text operators, inline
        # images, fonts selected, positions and their order must be literally intact.
        contents = _resolve(pg.get('/Contents'))
        array = list(contents) if isinstance(contents, ArrayObject) else ([contents] if contents is not None else [])
        hashes = []
        for ref in array:
            stream = _resolve(ref)
            if not isinstance(stream, StreamObject):
                raise Unsupported("页面绘制流异常，保留原件。")
            raw = stream.get_data()
            total += len(raw)
            if len(raw) > MAX_STREAM or total > MAX_OPS_TOTAL:
                raise Unsupported("页面内容较复杂，不自动改写。")
            hashes.append(_digest(raw))
        geo = tuple(tuple(float(i) for i in _resolve(pg.get(k))) if pg.get(k) is not None else None for k in BOX_KEYS)
        txt = pg.extract_text() or ''
        result.append((tuple(hashes), _digest(txt.encode('utf-8', 'surrogatepass')), geo,
                       float(pg.get('/UserUnit', 1)), int(pg.get('/Rotate', 0)) % 360))
    return tuple(result)


@dataclass(frozen=True)
class Draw:
    page: int
    name: str
    wpt: float
    hpt: float


def _compose(old, new):
    a, b, c, d, e, f = old
    A, B, C, D, E, F = new
    return (A*a+B*c, A*b+B*d, C*a+D*c, C*b+D*d, E*a+F*c+e, E*b+F*d+f)


def _draws(reader):
    """Direct XObject draws only. If an unknown transform is found, do not downsample."""
    uses = {}
    skipped = set()
    for page_no, pg in enumerate(reader.pages, 1):
        defs = _resolve(_resolve(pg.get('/Resources') or {}).get('/XObject') or {})
        if not defs:
            continue
        unit = float(pg.get('/UserUnit', 1))
        area = abs(float(pg.cropbox.width) * float(pg.cropbox.height)) * unit * unit
        if not math.isfinite(area) or not (0 < unit <= 75000 and area > 0):
            return {}
        cs = pg.get_contents()
        if cs is None:
            continue
        ctm = (1., 0., 0., 1., 0., 0.)
        stack = []
        for operands, op in cs.operations:
            if op == b'q':
                stack.append(ctm)
            elif op == b'Q':
                if not stack:
                    return {}
                ctm = stack.pop()
            elif op == b'cm':
                if len(operands) != 6:
                    return {}
                ctm = _compose(ctm, map(float, operands))
                if not all(map(math.isfinite, ctm)):
                    return {}
            elif op == b'Do':
                if len(operands) != 1 or operands[0] not in defs:
                    return {}
                name = str(operands[0])
                ref = defs.raw_get(name)
                obj = _resolve(ref)
                if not isinstance(ref, IndirectObject) or _n(obj.get('/Subtype')) != '/Image':
                    continue
                key = (ref.idnum, ref.generation)
                a, b, c, d = ctm[:4]
                w, h = math.hypot(a,b)*unit, math.hypot(c,d)*unit
                if (min(w,h) <= 0 or abs(a*c+b*d)*unit*unit > 0.002*w*h or
                    abs(a*d-b*c)*unit*unit < 0.48*area):
                    # Shared with a tiny/oblique use? Leave it alone everywhere.
                    skipped.add(key)
                    continue
                uses.setdefault(key, []).append(Draw(page_no, name, w, h))
        if stack:
            return {}
    return {k: v for k, v in uses.items() if k not in skipped}


def _object_at(doc, draw):
    resources = _resolve(doc.pages[draw.page-1].get('/Resources'))
    return _resolve(_resolve(resources.get('/XObject'))[draw.name])


def _read_image(obj):
    if any(key in obj for key in ('/SMask','/Mask','/ImageMask','/Decode','/Alternates','/OPI','/Intent','/F','/StructParent','/Metadata','/OC')):
        return None
    width, height = int(obj.get('/Width',0)), int(obj.get('/Height',0))
    if min(width,height) < 256 or width*height > MAX_PIXELS or int(obj.get('/BitsPerComponent',0)) != 8:
        return None
    mode = {'/DeviceRGB':'RGB','/DeviceGray':'L'}.get(_n(obj.get('/ColorSpace')))
    if not mode:
        return None
    filters = _filters(obj)
    if filters and filters[0] in ('/ASCII85Decode','/ASCIIHexDecode'):
        filters = filters[1:]
    if filters not in ((),('/DCTDecode',),('/FlateDecode',)):
        return None
    if filters == ('/DCTDecode',) and '/DecodeParms' in obj:
        return None
    raw = obj.get_data()
    if filters == ('/DCTDecode',):
        with Image.open(BytesIO(raw)) as im:
            if im.format != 'JPEG' or im.mode != mode or im.size != (width,height) or im.info.get('icc_profile'):
                return None
            return im.copy()
    if len(raw) != width*height*len(mode):
        return None
    return Image.frombytes(mode, (width,height), raw)


def _line_art(im):
    # Deliberately do not JPEG-compress mono scans, screenshots or hard-edged
    # vector-like page drawings. In particular, nearest-neighbour sampling does
    # not create fake colors between black and white pixels.
    scale = min(260/im.width, 260/im.height, 1.)
    t = im.resize((max(1, int(im.width*scale)), max(1, int(im.height*scale))), Image.Resampling.NEAREST)
    if t.getcolors(80) is not None:
        return True
    hist = t.convert('L').histogram()
    total = sum(hist)
    return (sum(hist[:12]) + sum(hist[244:])) / max(1,total) > 0.962


def _new_jpeg(im, size, jq):
    view = im if im.size == size else im.resize(size, Image.Resampling.LANCZOS)
    out = BytesIO()
    view.save(out, 'JPEG', quality=jq, subsampling=0, optimize=True, progressive=False)
    payload = out.getvalue()
    # Compression is accepted only if every channel has low error and large local
    # deviations are rare at the target resolution. This does not certify unreadable
    # source text or substitute for inspecting a scan at 100%.
    with Image.open(BytesIO(payload)) as actual:
        if actual.mode != view.mode or actual.size != size:
            return None
        diff = ImageChops.difference(view, actual)
        if max(ImageStat.Stat(diff).rms) > 6.5:
            return None
        h = diff.histogram()
        pixels = view.width * view.height
        if any(sum(h[i+33:i+256]) > pixels*0.009 for i in range(0, len(h), 256)):
            return None
    return payload


def _save(reader, changes, baseline):
    w = PdfWriter(clone_from=reader, keep_initial_header=True)
    for draw, width, height, jpeg, _dpi in changes:
        obj = _object_at(w, draw)
        obj._data = jpeg  # pypdf 6.x preserves the exact remaining XObject dictionary.
        obj[NameObject('/Filter')] = NameObject('/DCTDecode')
        obj.pop('/DecodeParms', None)
        from pypdf.generic import NumberObject
        obj[NameObject('/Width')], obj[NameObject('/Height')] = NumberObject(width), NumberObject(height)
    # No deduplication/removal of structure, fonts, annotations, or metadata.
    # Deflate the ORIGINAL bytes, never reconstruct/rewrite a page's operators.
    for obj in w._objects:
        # An ASCII85/hex transport wrapper only expands a JPEG/Flate payload.
        # Remove that outer transport without changing the original inner bytes.
        if isinstance(obj, StreamObject) and '/DecodeParms' not in obj and '/F' not in obj:
            filters = _filters(obj)
            if (len(filters) == 2 and filters[0] in ('/ASCII85Decode', '/ASCIIHexDecode')
                    and filters[1] in ('/DCTDecode', '/FlateDecode')):
                from pypdf.filters import ASCII85Decode, ASCIIHexDecode
                decoder = ASCII85Decode if filters[0] == '/ASCII85Decode' else ASCIIHexDecode
                inner = decoder.decode(obj._data)
                if len(inner) < len(obj._data):
                    obj._data = inner
                    obj[NameObject('/Filter')] = NameObject(filters[1])
        if isinstance(obj, StreamObject) and '/Filter' not in obj and '/F' not in obj and '/DecodeParms' not in obj and 190 <= len(obj._data) <= 70_000_000:
            original = obj._data
            packed = zlib.compress(original, 7)
            if len(packed) + 32 < len(original):
                obj._data = packed
                obj[NameObject('/Filter')] = NameObject('/FlateDecode')
    out = BytesIO()
    w.write(out)
    data = out.getvalue()
    verified = PdfReader(BytesIO(data), strict=True, xref_stream_maximum_entries=MAX_OBJECTS*2)
    if verified.pdf_header != reader.pdf_header or _page_sig(verified) != baseline:
        return None
    # Reopen the actual embedded JPEGs from the final artifact as well.
    for draw, width, height, jpeg, dpi in changes:
        obj = _object_at(verified, draw)
        if (int(obj.get('/Width')) != width or int(obj.get('/Height')) != height or
                _filters(obj) != ('/DCTDecode',) or
                _digest(obj.get_data()) != _digest(jpeg) or dpi < 239.99):
            return None
    return data


def pdf_variants(data: bytes) -> list[dict]:
    """Return only smaller, reopened, checked PDFs. A refusal returns []; see pdf_status.
    No more than three alternatives, ranked by decreasing preservation/size.
    """
    variants = []
    try:
        reader, nested = _open(data)
        baseline = _page_sig(reader)
        length, n_pages = len(data), len(baseline)
        verified_note = f'已重新打开并逐页核对 {n_pages} 页的尺寸、旋转、文字和绘制指令。'
        compact = _save(reader, (), baseline)
        best = length
        if compact is not None and len(compact) < best:
            variants.append({'data':compact, 'quality':100,'label':'PDF 无损整理','changed_pages':[],
                             'notes':[verified_note,'未重新编码图像。']})
            best = len(compact)
        if nested or len(data) < 24000:
            return variants
        uses = _draws(reader)
        remaining = MAX_SCAN_PIXELS
        tiers = ((300,94,96),(240,91,90))
        # Work one scan at a time. Keep the compact encodings for each tier, not
        # a fully decoded multi-page document (important on low-memory laptops).
        prepared = {rank: ([],set(),[]) for _,_,rank in tiers}
        for draws in uses.values():
            obj = _object_at(reader, draws[0])
            w,h = int(obj.get('/Width',0)),int(obj.get('/Height',0))
            if min(w,h) < 256 or not 0 < w*h <= min(MAX_PIXELS,remaining):
                continue
            dpi = min(min(w*72/d.wpt, h*72/d.hpt) for d in draws)
            if not math.isfinite(dpi) or dpi < 280:
                continue
            remaining -= w*h
            im = None
            try:
                im = _read_image(obj)
                if im is None or _line_art(im):
                    continue
                source_bytes = len(obj._data)
                for target,jq,rank in tiers:
                    scale = min(1.,target/dpi)
                    # Ceiling (not rounding down) guarantees the stated floor.
                    size = (math.ceil(im.width*scale), math.ceil(im.height*scale))
                    out_dpi = min(min(size[0]*72/d.wpt, size[1]*72/d.hpt) for d in draws)
                    if out_dpi < 239.99:
                        continue
                    encoded = _new_jpeg(im,size,jq)
                    if not encoded or len(encoded) + max(512,source_bytes//50) >= source_bytes:
                        continue
                    changes, pages, dpis = prepared[rank]
                    changes.append((draws[0],*size,encoded,out_dpi))
                    pages.update(d.page for d in draws)
                    dpis.append(out_dpi)
            except (ValueError, OSError, RuntimeError):
                continue
            finally:
                if im is not None:
                    im.close()
                if hasattr(obj,'decoded_self'):
                    obj.decoded_self = None
        for _,_,rank in tiers:
            changes,pages,dpis = prepared[rank]
            if not changes:
                continue
            candidate = _save(reader,changes,baseline)
            if candidate is None or len(candidate) + max(512, best//100) >= best:
                continue
            variants.append({'data':candidate,'quality':rank,'label':f'PDF 扫描图优化（{math.floor(min(dpis)+.001)} dpi）',
                             'changed_pages':sorted(pages),'notes':[verified_note,'仅优化页内的大幅连续色调扫描图，未将整页转成图片。',
                             f'改动图像最低有效分辨率 {math.floor(min(dpis)+.001)} dpi。请放大检查小字、印章和签名笔迹。']})
            best = len(candidate)
        return variants
    except Exception:
        # Unusual or trimmed PDFs can be readable in some viewers while their
        # structure cannot be verified. Never offer an unverified or partial file.
        return variants
