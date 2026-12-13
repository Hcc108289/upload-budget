"""Offline localhost browser proof (developer-only: Playwright + Chromium + Poppler + Tesseract)."""
import hashlib, os, subprocess, sys, zipfile
from pathlib import Path
from PIL import ImageChops
from playwright.sync_api import sync_playwright
from verify import render, text, proof, tnorm, pdfdoc

ROOT = Path(__file__).resolve().parent.parent
out = Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True, parents=True)
samples = sorted((ROOT / 'qa' / 'samples').iterdir())
source = {p.name:p.read_bytes() for p in samples}
s = subprocess.Popen([sys.executable,'-I','-B','start.py','--no-open'], cwd=ROOT, text=True, stdout=subprocess.PIPE)
try:
    base = next(line.strip() for line in iter(s.stdout.readline,'') if line.startswith('http://127.0.0.1:'))
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(executable_path=os.getenv('BUDGET_CHROMIUM') or None)
        ctx = chromium.new_context(viewport={'width':1060,'height':900})
        pg = ctx.new_page()
        errors, outside = [], []
        def route(r):
            if r.request.url.startswith(base):
                r.continue_()
            else:
                outside.append(r.request.url)
                r.abort()
        ctx.route('**/*',route)
        pg.on('pageerror',lambda err:errors.append(str(err)))
        pg.goto(base)
        pg.locator('#limitOne').fill('1.001')
        pg.locator('#limitAll').fill('5')
        for n in (1000999,1001000,1001001):
            pg.locator('#in').set_input_files({'name':'size.jpg','mimeType':'image/jpeg','buffer':bytes(n)})
            assert pg.locator('#compress').is_visible() == (n>1001000)
            assert ('单份超限' in pg.locator('#files').inner_text()) == (n>1001000)
        pg.locator('#limitAll').fill('1.001')
        pg.locator('#limitOne').fill('5')
        for n in (1000999,1001000,1001001):
            pg.locator('#in').set_input_files({'name':'size.jpg','mimeType':'image/jpeg','buffer':bytes(n)})
            assert pg.locator('#compress').is_visible() == (n>1001000)
            assert ('总大小超出' in pg.locator('#total').inner_text()) == (n>1001000)
        print('PASS per-file and batch boundary for 1,000,999/1,001,000/1,001,001 bytes')
        pg.locator('#in').set_input_files({'name':'reject.txt','mimeType':'text/plain','buffer':b'invalid'})
        assert not pg.locator('#compress').is_visible()
        assert not pg.locator('#review').is_visible()
        assert '请选' in pg.locator('#status').inner_text()
        print('PASS rejected input clears stale selection')
        pg.locator('#limitOne').fill('2')
        pg.locator('#limitAll').fill('3')
        with pg.expect_file_chooser() as ch:
            pg.locator('#drop').click()
        ch.value.set_files(samples)
        pg.screenshot(path=out/'home.png',full_page=True)
        pg.locator('#compress').click()
        pg.get_by_role('heading', name='实际复核：大小达标').wait_for(timeout=120_000)
        assert '改动 1 份' in pg.locator('#result').inner_text()
        assert '改到的页：2' in pg.locator('#result').inner_text()
        preview = pg.locator('#result details')
        preview.locator('summary').click()
        preview.get_by_role('button', name='放大原件').click()
        assert pg.locator('#zoom').is_visible()
        pg.locator('#close').click()
        pg.screenshot(path=out/'result.png',full_page=True)
        with pg.expect_download() as dl:
            pg.get_by_role('link',name='下载全部材料 ZIP').click()
        assert dl.value.suggested_filename == '达标材料.zip'
        dl.value.save_as(out/'actual.zip')
        with pg.expect_download() as dl:
            pg.get_by_role('link',name='下载这份').nth(1).click()
        assert dl.value.suggested_filename == samples[1].name
        dl.value.save_as(out/samples[1].name)
        pg.locator('#limitOne').fill('0.001')
        pg.locator('#limitAll').fill('0.002')
        pg.locator('#compress').click()
        pg.get_by_role('heading',name='没有在保守范围内找到达标副本').wait_for(timeout=120_000)
        assert pg.locator('#result [href^="/zip/"]').count()==0
        mobile = chromium.new_page(viewport={'width':360,'height':640},is_mobile=True,has_touch=True)
        mobile.goto(base)
        assert mobile.evaluate('document.documentElement.scrollWidth <= innerWidth')
        chromium.close()
        assert not outside and not errors, (outside,errors)
        print('PASS browser chooser, preview zoom, actual individual and ZIP downloads, no output for impossible budget, 360px layout and no external requests')
    with zipfile.ZipFile(out/'actual.zip') as z:
        assert z.testzip() is None and z.namelist()==list(source)
        blobs = {n:z.read(n) for n in z.namelist()}
    for p in samples:
        assert p.read_bytes()==source[p.name]
    assert set(k for k in source if source[k]!=blobs[k]) == {samples[1].name}
    assert max(map(len,blobs.values())) <= 2_000_000 and sum(map(len,blobs.values())) <= 3_000_000
    assert (out/samples[1].name).read_bytes()==blobs[samples[1].name]
    src, dst = samples[1], out/samples[1].name
    assert pdfdoc(src)==pdfdoc(dst)
    assert text(src)==text(dst) and b'SELECTABLE-CERT-INDEX-7482' in text(dst)
    assert ImageChops.difference(render(src,1,1000),render(dst,1,1000)).getbbox() is None
    checks = [proof(render(p,2,2600)) for p in (src,dst)]
    for c in checks:
        assert 'SAMPLE7482' in tnorm(c['check_code_ocr']) and 'ORBIT7319' in tnorm(c['small_reference_ocr']), c
    print(f'PASS browser export {sum(map(len,source.values()))} -> {sum(map(len,blobs.values()))} bytes; first PDF and JPEG exact, PDF page 1 text and pixels exact, OCR of scan proof {checks}')
    for name, blob in blobs.items():
        print(f'{name}: {len(blob)} bytes, SHA256 {hashlib.sha256(blob).hexdigest()}')
finally:
    s.terminate()
    s.wait(timeout=15)
