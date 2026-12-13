"""Offline image alternatives for upload budgets; no file writes or network.

All alternatives keep the original format and pixel dimensions. Static PNG is
repacked without modifying its filtered pixel stream or ancillary chunks;
paper-like imagery, alpha and signatures are never subjected to lossy encoding.
No heuristic can promise that document-specific rules will accept a file.
"""
import io
import os
import struct
import zlib

from PIL import Image, ImageChops, ImageStat, UnidentifiedImageError
from PIL.JpegImagePlugin import get_sampling

_MAX_BYTES = 48 * 1024 * 1024
_MAX_PIXELS = 24_000_000
_PROTECTED_NAME = ("证", "章", "印鉴", "用印", "签字", "签名", "合同", "公文", "成绩", "准考", "报名表", "扫描",
                   "票据", "发票", "收据", "成绩单", "答题", "文字", "黑白", "文件", "复印", "打印", "手写",
                   "scan", "stamp", "signature", "document", "passport", "certificate", "form",
                   "transcript", "invoice", "receipt", "screenshot", "barcode", "qrcode")
_EXTS = {"JPEG": {".jpg", ".jpeg", ".jfif", ".jpe"}, "PNG": {".png"}, "WEBP": {".webp"}}


def _variant(data, q, label, note):
    return dict(data=data, size=len(data), quality=q, label=label, changed_pages=[] if q == 100 else [1],
                notes=[note], lossless=(q == 100))


def _png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(data, zlib.crc32(tag)) & 0xFFFFFFFF))


def _png_repack(data, width, height):
    # Recompress exactly the original scanline/filter/Adam7 data and retain all
    # non-IDAT chunks byte-for-byte with their original order and contents.
    mv = memoryview(data)
    chunks, pos, state, ended = [], 8, 0, False
    while pos + 12 <= len(mv):
        length = struct.unpack_from(">I", mv, pos)[0]
        end = pos + 12 + length
        if end > len(mv):
            raise ValueError("PNG 数据不完整")
        tag = bytes(mv[pos + 4:pos + 8])
        if (zlib.crc32(mv[pos + 4:end - 4]) & 0xFFFFFFFF) != struct.unpack_from(">I", mv, end - 4)[0]:
            raise ValueError("PNG 数据校验失败")
        if tag in (b"acTL", b"fcTL", b"fdAT", b"dSIG", b"caBX", b"c2pa"):
            return None
        if tag == b"IDAT":
            if state == 2:
                return None
            state = 1
        elif state:
            state = 2
        if len(chunks) >= 16_384:
            return None  # refuse pathological chunk counts without exhausting memory
        chunks.append((tag, pos, end))
        pos = end
        if tag == b"IEND":
            ended = True
            break
    if not ended or pos != len(mv) or not state:
        return None   # e.g. appended data, which may carry provenance
    dec, enc, packed = zlib.decompressobj(), zlib.compressobj(9), io.BytesIO()
    raw_bytes = 0
    # Bound raw stream even on deliberately malformed compressed input.
    limit = min((8 * width + 8) * (height + 8), 200_000_000)
    def put(raw):
        nonlocal raw_bytes
        raw_bytes += len(raw)
        if raw_bytes > limit:
            raise ValueError("PNG 解码数据超过安全上限")
        packed.write(enc.compress(raw))
    for tag, a, b in chunks:
        if tag == b"IDAT":
            for p in range(a + 8, b - 4, 65536):
                piece = mv[p:min(b - 4, p + 65536)]
                while piece:
                    put(dec.decompress(piece, 65536))
                    if dec.unused_data:
                        return None
                    piece = dec.unconsumed_tail
    if not dec.eof:
        raise ValueError("PNG 压缩流不完整")
    put(dec.flush())
    packed.write(enc.flush())
    block = _png_chunk(b"IDAT", packed.getvalue())
    result = io.BytesIO()
    result.write(mv[:8])
    done = False
    for tag, a, b in chunks:
        if tag == b"IDAT":
            if not done:
                result.write(block)
            done = True
        else:
            result.write(mv[a:b])
    return result.getvalue()


def _photo_likely(im, name):
    """Conservative veto, not OCR. Prefer no candidate to damaging form details."""
    if im.mode != "RGB" or min(im.size) < 96 or any(t in name.casefold() for t in _PROTECTED_NAME):
        return False
    thumb = im.resize((96, 96), Image.Resampling.BOX)
    counts, bright, neutral, color = {}, 0, 0, 0
    raw = thumb.tobytes()
    for j in range(0, len(raw), 3):
        r, g, b = raw[j:j + 3]
        spread = max(r,g,b) - min(r,g,b)
        neutral += spread < 16
        bright += min(r,g,b) > 183 and spread < 31
        color += spread > 27
        k = (r >> 4, g >> 4, b >> 4)
        counts[k] = counts.get(k, 0) + 1
    n = len(raw) // 3
    if bright/n > .30 or neutral/n > .70 or color/n < .18 or max(counts.values())/n > .26 or len(counts) < 32:
        return False
    return True


def _same_pixels(a, b):
    if a.mode != b.mode or a.size != b.size:
        return False
    for top in range(0, a.height, 128):
        box = (0, top, a.width, min(top + 128, a.height))
        if a.crop(box).tobytes() != b.crop(box).tobytes():
            return False
    return True


def _sample_error_ok(original, reencoded):
    # Check distributed full-resolution patches, not just a thumbnail, so blur or
    # gross color changes cannot hide behind an average at overview size.
    w, h = original.size
    side = min(128, w, h)
    for fy in (.12, .50, .88):
        for fx in (.12, .50, .88):
            x = round((w-side)*fx); y = round((h-side)*fy)
            box = (x,y,x+side,y+side)
            a, b = original.crop(box).convert("RGB"), reencoded.crop(box).convert("RGB")
            stat = ImageStat.Stat(ImageChops.difference(a, b))
            if max(stat.mean) > 6.5 or max(stat.rms) > 11:
                return False
    return True


def _jpeg_metadata_safe(im):
    # Unknown APP markers may be a gain map or a provenance token. Do not
    # silently strip one by running the file through a plain photo encoder.
    for tag, value in getattr(im, "applist", ()):
        if (tag == "APP0" and value.startswith(b"JFIF\x00") and len(value) >= 14
                and value[12:14] == b"\x00\x00"):
            continue
        if tag == "APP1" and value.startswith(b"Exif\x00\x00"):
            continue
        if tag == "APP2" and value.startswith(b"ICC_PROFILE\x00"):
            continue
        if tag == "COM" and "comment" in im.info:
            continue
        return False
    return True


def _webp_safe(data):
    # Pillow re-emits only these public chunks. Never drop unknown/signature
    # chunks or trailing payloads to produce an artificial size saving.
    if len(data) < 12 or struct.unpack_from("<I", data, 4)[0] + 8 != len(data):
        return False
    pos = 12
    while pos + 8 <= len(data):
        tag = data[pos:pos+4]
        length = struct.unpack_from("<I", data, pos+4)[0]
        if tag not in (b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ICCP", b"EXIF", b"XMP "):
            return False
        pos += 8 + length + (length % 2)
    return pos == len(data)


def image_variants(data: bytes, name: str):
    """Return smaller same-format alternatives, not the original.

    Unsupported/animated/protected/over-complex files return []. Malformed
    images raise ValueError. JPEG/WebP lossy variants are always explicitly
    marked; transparency is only losslessly optimized, never flattened.
    """
    if not isinstance(data, bytes):
        raise ValueError("需要原始图片字节")
    if len(data) > _MAX_BYTES:
        return []
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            if fmt not in _EXTS:
                return []
            ext = os.path.splitext(str(name))[1].lower()
            if ext and ext not in _EXTS[fmt]:
                return []
            if im.width * im.height > _MAX_PIXELS or getattr(im, "n_frames", 1) != 1:
                return []
            if fmt == "PNG":
                im.load()  # reject truncated or invalid pixel streams; _png_repack checks CRC separately
                result = _png_repack(data, im.width, im.height)
                if result and len(result) < len(data):
                    return [_variant(result, 100, "PNG 无损重排",
                                     "保留原始像素、透明通道、颜色配置及其他 PNG 数据块。")]
                return []
            if fmt == "JPEG" and (not data.endswith(b"\xff\xd9") or not _jpeg_metadata_safe(im)):
                return []
            if fmt == "WEBP" and not _webp_safe(data):
                return []
            im.load()
            if im.mode not in ("RGB", "RGBA", "L"):
                return []
            modes, notes = [], {}
            if fmt == "WEBP":
                modes.append((100, {"lossless":True, "exact":True, "method":4}, "WebP 像素无损"))
                if _photo_likely(im, str(name)):
                    for score, quality in ((93,94), (88,88), (83,82)):
                        modes.append((score, {"quality":quality,"method":4,"exact":True}, "WebP 照片 · 原尺寸"))
            elif _photo_likely(im, str(name)):
                sampling = get_sampling(im)
                if sampling not in (0,1,2):
                    return []
                for score, quality in ((94,94), (89,89), (84,84)):
                    modes.append((score, {"quality":quality,"subsampling":sampling,"optimize":True},
                                  "JPEG 照片 · 原尺寸"))
            if not modes:
                return []
            for key in ("exif", "icc_profile", "xmp", "comment"):
                if im.info.get(key) is not None:
                    notes[key] = im.info[key]
            if fmt == "JPEG" and "dpi" in im.info:
                notes["dpi"] = im.info["dpi"]
            output, best_size = [], len(data)
            for score, opts, label in modes:
                out = io.BytesIO()
                im.save(out, format=fmt, **opts, **notes)
                candidate = out.getvalue()
                if len(candidate) >= best_size:
                    continue
                with Image.open(io.BytesIO(candidate)) as verify:
                    if (verify.format != fmt or verify.size != im.size or
                            any(verify.info.get(k) != v for k, v in notes.items() if k != "dpi")):
                        continue
                    if score == 100:
                        if not _same_pixels(im, verify):
                            continue
                    elif not _sample_error_ok(im, verify):
                        continue
                message = ("已逐行对比像素，保留原图尺寸和透明通道。" if score == 100 else
                           "保持原始像素尺寸；照片重新编码，有细节损失，请对照原件查看小字。")
                output.append(_variant(candidate, score, label + ("" if score == 100 else f"（质量 {opts['quality']}）"), message))
                best_size = len(candidate)
            return output
    except (UnidentifiedImageError, OSError, SyntaxError, struct.error, zlib.error, Image.DecompressionBombError) as error:
        raise ValueError("图片无法完整读取，已保留原文件") from error
