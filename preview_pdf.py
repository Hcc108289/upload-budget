"""Single-page PDFium thumbnail process. Input: PDF from stdin; output: PNG."""
import math
import sys


def main():
    from pypdfium2 import PdfDocument
    data = sys.stdin.buffer.read(32*1024*1024 + 1)
    if not data or len(data)>32*1024*1024:
        return 2
    index = int(sys.argv[1]) - 1
    document = PdfDocument(data)
    try:
        if not 0 <= index < len(document):
            return 2
        page = document[index]
        try:
            w, h = page.get_size()
            if any(not math.isfinite(n) or n < 1 or n > 200000 for n in (w, h)):
                return 2
            bitmap = page.render(scale=900/max(w,h))
            try:
                image = bitmap.to_pil().convert("RGB")
                image.save(sys.stdout.buffer,"PNG")
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        document.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
