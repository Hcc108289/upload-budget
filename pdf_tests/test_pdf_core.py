"""Original synthetic fixtures: no third-party PDF, no external assets or network."""
from __future__ import annotations
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pdf_core as pc


def _pdf(callback, size=(288,360), compress=0):
    out=BytesIO(); c=canvas.Canvas(out,pagesize=size,pageCompression=compress, invariant=True)
    callback(c)
    c.save(); return out.getvalue()


def text_fixture():
    def draw(c):
        for i in range(2):
            c.setFont('Helvetica',10)
            for j in range(20):
                c.drawString(18,330-j*14,f'Class {i+1} | sample {j:02d} | protected selectable text')
            c.linkURL('https://example.org', (18,24,75,36), relative=0)
            c.showPage()
    return _pdf(draw)


def scan_image(size=(1260,1575), mono=False):
    # Draw scan-like continuous-tone colors, deterministic fine texture, original
    # stripes, a seal and text. Explicitly synthetic, not an official document.
    w,h = size
    if mono:
        im=Image.new('L',size,255)
    else:
        lr=Image.new('RGB',(35,45))
        for y in range(lr.height):
            for x in range(lr.width):
                lr.putpixel((x,y),(148+x*3%75,139+(x+2*y)%98,156+(2*x+y)%80))
        im=lr.resize(size,Image.Resampling.BILINEAR)
    d=ImageDraw.Draw(im); ink=10 if mono else (24,49,73)
    for y in range(50,h-60,65):
        d.line((45,y+22,w-52,y+22),fill=ink,width=1)
        d.text((50,y),f'Field note / series 04 / {y:04d} small scan text', fill=ink)
    d.ellipse((w-260,h-340,w-80,h-160),outline=(10 if mono else (151,43,39)),width=10)
    return im


def mixed_fixture(shared=False,low=False,mono=False):
    im=scan_image((320,400) if low else (1260,1575),mono)
    def draw(c):
        c.setFont('Helvetica-Bold',13); c.drawString(18,280,'Page 1 - vector cover, never rasterize');c.showPage()
        for i in range(2 if shared else 1):
            c.drawImage(ImageReader(im),0,0,288,360)
            # Original invisible OCR is a real PDF text run; retaining only
            # visible overlay text would miss this regression.
            t=c.beginText(25,80);t.setTextRenderMode(3);t.textOut('Hidden OCR 001234');c.drawText(t)
            c.setFont('Helvetica',12); c.drawString(12,20,'Selectable caption 2026 '+str(i+1));c.showPage()
    return _pdf(draw)


def form_fixture():
    def draw(c):
        c.drawString(12,320,'A form whose value must be kept')
        c.acroForm.textfield(name='name',value='My original',x=10,y=240,width=170,height=24)
        c.showPage()
    return _pdf(draw)


class PDFTests(unittest.TestCase):
    def test_selectable_text_lossless_nonzero(self):
        source=text_fixture(); variants=pc.pdf_variants(source)
        self.assertTrue(pc.pdf_status(source)['safe'])
        self.assertTrue(variants)
        for v in variants:
            self.assertEqual(v['quality'],100)
            self.assertLess(len(v['data']),len(source))
            self.assertEqual(v['changed_pages'],[])
            rd=PdfReader(BytesIO(v['data']), strict=True)
            self.assertEqual(rd.pages[0]['/Annots'][0].get_object()['/A']['/URI'],'https://example.org')
            self.assertEqual(pc._page_sig(PdfReader(BytesIO(source))),pc._page_sig(rd))

    def test_mixed_scan_preserves_vector_ocr_and_pages(self):
        source = mixed_fixture(shared=True); variants = pc.pdf_variants(source)
        self.assertTrue(pc.pdf_status(source)['safe'])
        self.assertGreaterEqual(len(variants),1)
        self.assertTrue(any(v['quality']<100 for v in variants), [(v['quality'],len(v['data'])) for v in variants])
        before=PdfReader(BytesIO(source)); base=pc._page_sig(before)
        for v in variants:
            rd=PdfReader(BytesIO(v['data']),strict=True)
            self.assertEqual(pc._page_sig(rd),base)
            self.assertIn('Hidden OCR 001234',rd.pages[1].extract_text())
            self.assertIn('Selectable caption 2026',rd.pages[1].extract_text())
            self.assertEqual(len(rd.pages),3)
            if v['quality']<100:
                self.assertEqual(v['changed_pages'],[2,3]); self.assertLess(len(v['data']),len(source))
                res=rd.pages[1]['/Resources']['/XObject']
                obj=list(res.values())[0].get_object()
                self.assertGreaterEqual(int(obj['/Width'])/4,240)
                self.assertEqual(obj['/Filter'],'/DCTDecode')
        self.assertEqual([len(v['data']) for v in variants],sorted([len(v['data']) for v in variants],reverse=True))

    def test_low_resolution_and_line_art_are_not_reencoded(self):
        for source in [mixed_fixture(low=True), mixed_fixture(mono=True)]:
            self.assertTrue(all(v['quality']==100 for v in pc.pdf_variants(source)))

    def test_shared_at_large_scale_preserves_every_use(self):
        im=scan_image()
        def draw(c):
            for side in (288,900):
                c.drawImage(ImageReader(im),0,0,side,side*1.25)
                c.showPage()
        src=_pdf(draw)
        self.assertTrue(pc.pdf_status(src)['safe'])
        self.assertTrue(all(v['quality']==100 for v in pc.pdf_variants(src)))

    def test_nested_form_and_image_mask_are_lossless_only(self):
        im=scan_image()
        def form(c):
            c.beginForm('scan'); c.drawImage(ImageReader(im),0,0,288,360)
            c.endForm(); c.doForm('scan'); c.showPage()
        def mask(c):
            c.drawImage(ImageReader(im),0,0,288,360,mask=[254,255,254,255,254,255]); c.showPage()
        for source in (_pdf(form),_pdf(mask)):
            self.assertTrue(pc.pdf_status(source)['safe'])
            self.assertIn('仅尝试无损',pc.pdf_status(source)['reason'])
            self.assertTrue(all(v['quality']==100 for v in pc.pdf_variants(source)))

    def test_archive_and_attachment_refusals(self):
        for kind in ['pdfa','attachment']:
            w=PdfWriter(clone_from=PdfReader(BytesIO(text_fixture())))
            if kind=='pdfa':
                w.root_object[NameObject('/OutputIntents')]=ArrayObject([])
            else:
                w.add_attachment('sample.txt',b'Original synthetic extra payload')
            out=BytesIO();w.write(out)
            self.assertFalse(pc.pdf_status(out.getvalue())['safe'])
            self.assertEqual(pc.pdf_variants(out.getvalue()),[])

    def test_jpeg_and_crop_rotate(self):
        im=scan_image(); j=BytesIO();im.save(j,'JPEG',quality=99,subsampling=0)
        def draw(c):
            c.drawImage(ImageReader(BytesIO(j.getvalue())),0,0,288,360);c.drawString(10,20,'JPEG caption');c.showPage()
        fn=_pdf(draw); w=PdfWriter(clone_from=PdfReader(BytesIO(fn)))
        page=w.pages[0];page.rotate(90);page.cropbox.lower_left=(3,4);page.cropbox.upper_right=(282,354)
        page.trimbox.lower_left=(5,6);page.trimbox.upper_right=(280,352)
        out=BytesIO();w.write(out);src=out.getvalue()
        variants=pc.pdf_variants(src);self.assertTrue(any(v['quality']<100 for v in variants))
        for v in variants:
            r=PdfReader(BytesIO(v['data']))
            self.assertEqual(r.pages[0].rotation,90); self.assertEqual(tuple(r.pages[0].cropbox),(3,4,282,354))
            self.assertEqual(tuple(r.pages[0].trimbox),(5,6,280,352))
            self.assertIn('JPEG caption',r.pages[0].extract_text())

    @unittest.skipUnless(shutil.which('pdftotext'),'optional CJK independent extraction')
    def test_chinese_text_layer(self):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
        def draw(c):
            c.setFont('STSong-Light',16);c.drawString(24,310,'材料测试：初审通过，二次核验。');c.showPage()
            c.drawImage(ImageReader(scan_image()),0,0,288,360)
            c.setFont('STSong-Light',16);c.drawString(24,65,'附件：扫描记录二〇二六。');c.showPage()
        src=_pdf(draw); variants=pc.pdf_variants(src)
        self.assertTrue(any(v['quality']<100 for v in variants))
        texts=[subprocess.run(['pdftotext','-layout','-','-'],input=b,capture_output=True,check=True).stdout
               for b in [src]+[v['data'] for v in variants]]
        self.assertTrue(all(t==texts[0] for t in texts))
        self.assertIn('扫描记录二〇二六'.encode(),texts[0])

    def test_refuses_form_encryption_and_marked_signature(self):
        form=form_fixture()
        w=PdfWriter(clone_from=PdfReader(BytesIO(text_fixture())));w.encrypt('unit-test-password')
        enc=BytesIO();w.write(enc)
        w=PdfWriter(clone_from=PdfReader(BytesIO(text_fixture())))
        s=DictionaryObject({NameObject('/Type'):NameObject('/Sig'),
            NameObject('/ByteRange'):ArrayObject([NumberObject(0),NumberObject(1),NumberObject(2),NumberObject(3)])})
        w.root_object[NameObject('/SyntheticSignatureMarker')] = w._add_object(s)
        signed=BytesIO();w.write(signed)
        for source in [form, enc.getvalue(), signed.getvalue(), b'%PDF-1.5\ninvalid', b'plain text']:
            self.assertFalse(pc.pdf_status(source)['safe'])
            self.assertEqual(pc.pdf_variants(source),[])

    @unittest.skipUnless(shutil.which('pdftotext') and shutil.which('pdftoppm'),'independent Poppler is optional')
    def test_independent_poppler(self):
        src=mixed_fixture(); variants=pc.pdf_variants(src)
        self.assertTrue(any(v['quality'] < 100 for v in variants))
        with tempfile.TemporaryDirectory() as td:
            td=Path(td); one=td/'source.pdf'; one.write_bytes(src)
            def txt(p):
                return subprocess.run(['pdftotext','-layout',str(p),'-'],capture_output=True,check=True).stdout
            def pix(p,n):
                root=td/'pix'
                subprocess.run(['pdftoppm','-f',str(n),'-l',str(n),'-scale-to','500','-singlefile','-png',str(p),str(root)],check=True,capture_output=True)
                with Image.open(td/'pix.png') as im: return im.convert('RGB').copy()
            text=txt(one)
            self.assertIn(b'Hidden OCR 001234',text)
            cover=pix(one,1); scan=pix(one,2)
            from PIL import ImageChops,ImageStat
            for v in variants:
                p=td/'candidate.pdf';p.write_bytes(v['data'])
                self.assertEqual(txt(p),text)
                im=pix(p,1)
                self.assertEqual(im.size,cover.size); self.assertIsNone(ImageChops.difference(im,cover).getbbox())
                im=pix(p,2); self.assertEqual(im.size,scan.size)
                diff=ImageChops.difference(im,scan)
                if v['quality']==100:
                    self.assertIsNone(diff.getbbox())
                else:
                    self.assertLess(max(ImageStat.Stat(diff).rms),7)
if __name__=='__main__':
    unittest.main(verbosity=2)
