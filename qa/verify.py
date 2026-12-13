"""End-to-end offline round trip with an actual localhost HTTP client, Poppler, pypdf, Pillow, and English OCR on test marks."""
import base64, hashlib, io, json, re, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path
from pypdf import PdfReader
from PIL import Image, ImageChops, ImageStat
import numpy as np
Q=Path(__file__).resolve().parent; ROOT=Q.parent; SRC=Q/"samples"; OUT=Q/"results"; OUT.mkdir(exist_ok=True)
(OUT/"visual").mkdir(exist_ok=True); (OUT/"optimized").mkdir(exist_ok=True)
FILES=sorted(SRC.iterdir()); LOCKED=next((Q/"edge_cases").glob("*.pdf"))
def sha(data): return hashlib.sha256(data).hexdigest()
def text(path):
    return subprocess.run(["pdftotext","-enc","UTF-8","-raw",str(path),"-"],capture_output=True,check=True).stdout
def render(path,page,long_edge):
    pix=subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-scale-to",str(long_edge),"-png","-singlefile",str(path)],check=True,capture_output=True).stdout
    return Image.open(io.BytesIO(pix)).convert("RGB")
def bbox(im,box):
    return im.crop(tuple(round(v*(im.width/2475 if i%2==0 else im.height/3500)) for i,v in enumerate(box)))
def ocr(image):
    b=io.BytesIO();image.save(b,format="PNG")
    raw=subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm","7"],input=b.getvalue(),capture_output=True,check=True).stdout.decode().strip()
    return raw
def tnorm(s):
    return re.sub("[^A-Z0-9]","",s.upper())
def proof(image):
    check=ocr(bbox(image,(322,2302,1360,2390)))
    tiny=ocr(bbox(image,(330,2395,1320,2488)))
    badge=bbox(image,(1590,2480,2060,2940))
    arr=np.asarray(badge).astype(np.int16)
    red_mask=(arr[:,:,0]-arr[:,:,1]>45)&(arr[:,:,0]-arr[:,:,2]>30)
    return {"check_code_ocr":check,"small_reference_ocr":tiny,"stamp_red_pixel_count":int(red_mask.sum())}
def pdfdoc(path):
    doc=PdfReader(path)
    return [(str(p.mediabox),int(p.get("/Rotate",0))) for p in doc.pages]
def run():
    manifest=json.loads((Q/"fixtures.json").read_text())
    sources={p.name:p.read_bytes() for p in FILES}
    before_hash={p.name:sha(p.read_bytes()) for p in FILES+[LOCKED]}
    assert all(before_hash[Path(k).name]==v["sha256"] for k,v in manifest.items()),"source differs from committed manifests"
    report={"fixture_manifest":manifest,"verified_with":"Python HTTP client / ZipFile; Poppler pdftotext + pdftoppm; pypdf; Pillow; Tesseract EN, two synthetic strings only.", "checks":{}}
    server=subprocess.Popen([sys.executable,"-B",str(ROOT/"launcher.py"),"--no-open"],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        base=server.stdout.readline().strip().rstrip("/")
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+",base),base
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def download(path):return opener.open(base+path,timeout=40).read()
        page=download("/").decode("utf-8")
        token=re.search(r'\btoken\s*=\s*"([a-f0-9]{40})"',page).group(1)
        def submit(files,per,total):
            head=json.dumps({"per":per,"total":total,"files":[{"name":name,"size":len(blob)} for name,blob in files]},ensure_ascii=False,separators=(",",":")).encode()
            body=head+b"".join(blob for _,blob in files)
            req=urllib.request.Request(base+"/compress",data=body,method="POST",headers={"Content-Type":"application/octet-stream","X-Manifest-Len":str(len(head)),"X-Budget-Token":token})
            return json.loads(opener.open(req,timeout=150).read())
        batch=list(sources.items());res=submit(batch,2_000_000,3_000_000)
        assert res["ok"] and res["verified"] and len(res["files"])==3,res.get("reason",res.get("error",res.get("files")))
        cleaned={k:v for k,v in res.items() if k not in {"files","zip"}}
        cleaned["before_sha256_by_name"]={p.name:before_hash[p.name] for p in FILES};cleaned["per_limit_bytes"]=2_000_000;cleaned["total_limit_bytes"]=3_000_000
        arc=download(res["zip"]);(OUT/"达标材料.zip").write_bytes(arc)
        data_by_name={}
        with zipfile.ZipFile(io.BytesIO(arc)) as z:
            assert z.testzip() is None and z.namelist()==list(sources)
            all_files=[]
            for v in res["files"]:
                name=v["name"]; actual=download(v["download"]);zbytes=z.read(name)
                assert zbytes==actual and 0<len(actual)<=2_000_000 and len(actual)==v["after"] and len(sources[name])==v["before"]
                assert sha(actual)!=sha(sources[name]) if v["changed"] else actual==sources[name]
                (OUT/"optimized"/name).write_bytes(actual);data_by_name[name]=actual
                all_files.append({**{k:v[k] for k in ("name","before","after","changed","label","pages") if k in v},"sha256":sha(actual),"real_preview":bool(v.get("preview"))})
            cleaned["files"]=all_files
        assert sum(map(len,data_by_name.values()))==res["totalAfter"]<=3_000_000
        assert res["totalBefore"]==sum(map(len,sources.values()))
        assert [f["changed"] for f in res["files"]]==[False,True,False],cleaned
        assert res["files"][1]["pages"]==[2],cleaned
        preview=res["files"][1].get("preview")
        assert preview and preview["page"]==2
        for lr in ("left","right"):
            raw=base64.b64decode(preview[lr].split(",",1)[1]);im=Image.open(io.BytesIO(raw));im.verify()
        report["checks"]["main_http_export"]=cleaned
        for p in FILES[:2]:
            dest=OUT/"optimized"/p.name
            assert pdfdoc(p)==pdfdoc(dest)
            t1,t2=text(p),text(dest)
            assert t1==t2 and (b"SELECTABLE-RESUME-DEMO-017" if p==FILES[0] else b"SELECTABLE-CERT-INDEX-7482") in t2
            report["checks"][p.name+": independent_pdf"]={"pages":len(pdfdoc(dest)),"text_bytes":len(t2),"extracted_text_unchanged":True,"page_boxes_and_rotation_unchanged":True}
        photo=Image.open(io.BytesIO(data_by_name[FILES[2].name])); photo.load()
        assert photo.format=="JPEG" and photo.size==(750,1000)
        report["checks"]["JPEG"]= {"dimensions":photo.size,"exact_source_bytes":True}
        p=FILES[1];outp=OUT/"optimized"/p.name
        cover_src,cover_out=(render(x,1,1000) for x in (p,outp))
        assert ImageChops.difference(cover_src,cover_out).getbbox() is None,"PDF index page changed at pixel level"
        high=[render(x,2,2600) for x in (p,outp)]
        proofs=[proof(im) for im in high]
        for r in proofs:
            assert "SAMPLE7482" in tnorm(r["check_code_ocr"]),r
            assert "ORBIT7319" in tnorm(r["small_reference_ocr"]),r
        assert .78<proofs[1]["stamp_red_pixel_count"]/proofs[0]["stamp_red_pixel_count"]<1.30,proofs
        report["checks"]["scan_at_2600px"]={"source":proofs[0],"export":proofs[1],"index_page_exact_at_1000px":True,"scope":"OCR only tests the specified synthetic marks; does not certify other materials or acceptance."}
        cr=[bbox(im,(295,2270,2075,2950)) for im in high]
        proofimg=Image.new("RGB",(cr[0].width,cr[0].height*2+15),"white");proofimg.paste(cr[0],(0,0));proofimg.paste(cr[1],(0,cr[0].height+15))
        proofimg.save(OUT/"visual"/"scan-comparison.jpg",quality=90)
        # Inclusive equality must not rewrite either small PDF or photo.
        small=[batch[0],batch[2]]; exact_total=sum(len(b) for _,b in small);eq=submit(small,max(len(b) for _,b in small),exact_total)
        assert eq["ok"] and eq["totalAfter"]==exact_total and all(not x["changed"] and download(x["download"])==sources[x["name"]] for x in eq["files"])
        report["checks"]["equal_boundary"]={"actual_bytes":eq["totalAfter"],"all_bytes_unchanged":True}
        # Entire batch over its total despite each original fitting the single-file limit.
        rv=submit(batch,6_000_000,3_000_000)
        assert all(len(v)<=6_000_000 for v in sources.values()) and rv["ok"] and rv["totalAfter"]<=3_000_000
        report["checks"]["total_only_limit"]={"actual_bytes":rv["totalAfter"],"changed":[x["name"] for x in rv["files"] if x["changed"]]}
        # Read protection; test under its limit and over it. Reader identifies actual encryption without unlocking.
        assert PdfReader(LOCKED).is_encrypted
        lock=LOCKED.read_bytes();rr=submit([(LOCKED.name,lock)],len(lock),len(lock))
        assert rr["ok"] and not rr["files"][0]["changed"] and download(rr["files"][0]["download"])==lock
        no=submit([(LOCKED.name,lock)],1000,1000)
        assert not no["ok"] and not no.get("zip") and no["totalSmallest"]==len(lock)
        assert any(word in (no["files"][0].get("reason") or "") for word in ("加密","保护","密码")),"protected file should have an actionable explanation"
        report["checks"]["protected_pdf"]={"bytes":len(lock),"within_budget_original_exact":True,"outside_budget_no_export":True,"explanation":no.get("reason"),"file_note":no["files"][0].get("reason")}
        tiny=submit(batch,1000,1000)
        assert not tiny["ok"] and not tiny.get("zip") and tiny["totalSmallest"]>1000
        report["checks"]["impossible_batch"]={"no_export":True,"smallest_known_bytes":tiny["totalSmallest"]}
        assert before_hash=={p.name:sha(p.read_bytes()) for p in FILES+[LOCKED]}
        report["checks"]["source_files_on_disk_unchanged"]=True;report["status"]="PASS"
        (OUT/"verification.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        print(json.dumps(report["checks"],ensure_ascii=False,indent=2))
    finally:
        server.terminate()
        try:server.wait(5)
        except subprocess.TimeoutExpired:server.kill()
if __name__=="__main__":run()
