#!/usr/bin/env python3
"""Local launch: python launcher.py"""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit
import uuid
import webbrowser
from zipfile import ZipFile, ZIP_STORED
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT=Path(__file__).resolve().parent
MAX_FILE=32*1024*1024
MAX_BATCH=80*1024*1024
MAX_FILES=16
TOKEN=secrets.token_hex(20)
LOCK=threading.Lock()
JOBS={}
MIME={".pdf":"application/pdf",".jpeg":"image/jpeg",".jpg":"image/jpeg",".png":"image/png",".webp":"image/webp"}
def safe_name(value,seen):
    name=re.sub(r'[\x00-\x1f\x7f\\/:*?"<>|]','_',str(value)).strip(" .")
    path=Path(name)
    ext=path.suffix.lower()
    if ext not in MIME:raise ValueError("只接受 PDF、JPG、PNG 和 WebP。")
    stem=path.stem[:100].rstrip(" .") or "材料"
    if re.match(r'^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:[.]|$)',stem,re.I):stem="材料-"+stem
    out=stem+ext
    bump=1
    while out.casefold() in seen:
        bump+=1
        out=f"{stem}-{bump}{ext}"
    seen.add(out.casefold())
    return out
def sniff(data,ext):
    if ext==".pdf": return data.lstrip().startswith(b"%PDF-")
    if ext in (".jpg",".jpeg"): return data.startswith(b"\xff\xd8\xff")
    if ext==".png": return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext==".webp": return len(data)>15 and data[:4]==b"RIFF" and data[8:12]==b"WEBP"
    return False
def sha(data):return hashlib.sha256(data).hexdigest()
def hint_preview(data,ext,page=1):
    # Only our own local result, bounded preview; errors are explicit in the interface.
    try:
        from PIL import Image,ImageOps
        if ext==".pdf":
            poppler=shutil.which("pdftoppm")
            if poppler:
                command=[poppler,"-f",str(page),"-l",str(page),"-scale-to","900","-png","-singlefile","-"]
            else:
                from importlib.util import find_spec
                if not find_spec("pypdfium2"):return None
                command=[sys.executable,"-B",str(ROOT/"preview_pdf.py"),str(page)]
            proc=subprocess.run(command,input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15)
            if proc.returncode or not proc.stdout:return None
            with Image.open(io.BytesIO(proc.stdout)) as sample:im=sample.convert("RGB")
        else:
            with Image.open(io.BytesIO(data)) as sample:
                if sample.width*sample.height>48_000_000:return None
                im=ImageOps.exif_transpose(sample).convert("RGBA")
                white=Image.new("RGBA",im.size,"white")
                white.alpha_composite(im)
                im=white.convert("RGB")
        im.thumbnail((900,900))
        buf=io.BytesIO();im.save(buf,format="JPEG",quality=88)
        return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None
def solve(files,per,total,work):
    from budget_core import budget_choose
    orig_total=sum(len(f["data"]) for f in files)
    # Under a single-file constraint only, protect all compliant originals.
    # Under a total constraint, any file may help, but allocator scores changes.
    items=[]
    for f in files:
        orig=f["data"];ext=Path(f["name"]).suffix.lower()
        reason=None
        variants=[{"data":orig,"quality":100,"label":"原件","changed_pages":[],"notes":[]}]
        if len(orig)>per or orig_total>total:
            try:
                if ext==".pdf":
                    from pdf_core import pdf_variants, pdf_status
                    changed=pdf_variants(orig)
                    if not changed:reason=pdf_status(orig).get("reason")
                else:
                    from image_core import image_variants
                    changed=image_variants(orig,f["name"])
                for v in changed:
                    if isinstance(v,dict) and isinstance(v.get("data"),bytes) and 0<len(v["data"])<len(orig) and sniff(v["data"],ext):
                        variants.append(v)
                if len(variants)==1 and not reason:reason="未找到能安全缩小的版本。"
            except Exception as e:
                reason=str(e)[:160] or "未找到安全压缩方式。"
        items.append({"name":f["name"],"variants":variants,"why":reason})
    verdict=budget_choose(items,per,total)
    key=secrets.token_hex(16);folder=work/key
    if not verdict.get("ok"):
        return {"ok":False,"reason":verdict.get("reason") or "在保守范围内无法达标。",
            "totalBefore":orig_total,"totalSmallest":sum(min(len(x["data"]) for x in f["variants"]) for f in items),
            "files":[{"name":f["name"],"before":len(f["variants"][0]["data"]),"smallest":min(len(x["data"]) for x in f["variants"]),
                "reason":f["why"]} for f in items]}
    ix=verdict.get("choices")
    if not isinstance(ix,(list,tuple)) or len(ix)!=len(items):raise ValueError("预算选择器没有返回有效文件清单。")
    selected=[f["variants"][i] for f,i in zip(items,ix)]
    if any(len(x["data"])>per for x in selected) or sum(len(x["data"]) for x in selected)>total:
        raise ValueError("导出前复核不满足限制；不生成文件。")
    folder.mkdir()
    output=[];entries=[];previews=0
    try:
        for i,(item,k,v) in enumerate(zip(items,ix,selected)):
            original=item["variants"][0]["data"]; new=v["data"];ext=Path(item["name"]).suffix
            p=folder/f"{i}.bin";p.write_bytes(new)
            actual=p.stat().st_size
            if actual!=len(new) or sha(p.read_bytes())!=sha(new):raise ValueError("文件写入复核失败。")
            entries.append((item["name"],p,actual))
            ui={"name":item["name"],"before":len(original),"after":actual,"changed":bool(k),"label":v.get("label",""),"download":f"/item/{key}/{i}"}
            pages=list(v.get("changed_pages") or [])
            if k and previews<3:
                page=pages[0] if pages else 1
                a,b=hint_preview(original,ext,page),hint_preview(new,ext,page)
                if a and b:ui["preview"]={"page":page,"left":a,"right":b};previews+=1
                else:ui["previewUnavailable"]=True
            if k:ui["pages"]=pages[:100];ui["notes"]=list(v.get("notes") or [])[:6]
            output.append(ui)
        with ZipFile(folder/"materials.zip","w",ZIP_STORED) as z:
            for name,p,s in entries:z.write(p,arcname=name)
        with ZipFile(folder/"materials.zip") as z:
            if z.testzip() is not None or [i.file_size for i in z.infolist()]!=[s for _,_,s in entries]:raise ValueError("压缩包回读复核没通过。")
        JOBS[key]={"folder":folder,"entries":entries}
    except Exception:
        import shutil
        shutil.rmtree(folder,ignore_errors=True);raise
    return {"ok":True,"totalBefore":orig_total,"totalAfter":sum(x["after"] for x in output),"verified":True,"files":output,"zip":f"/zip/{key}"}
def get_inputs(header,stream,n):
    try:k=int(header)
    except (ValueError,TypeError):k=0
    if not 0<k<=48000 or k>=n:raise ValueError("本地请求格式不正确。")
    manifest=json.loads(stream.read(k))
    per,total=manifest.get("per"),manifest.get("total")
    for v in (per,total):
        if type(v)is not int or not 0<v<=10**9:raise ValueError("请输入有效体积限制。")
    declared=manifest.get("files")
    if not isinstance(declared,list) or not 1<=len(declared)<=MAX_FILES:raise ValueError("一次最多检查 16 份材料。")
    sizes=[f.get("size") for f in declared]
    if any(type(s)is not int or not 0<s<=MAX_FILE for s in sizes) or sum(sizes)!=n-k or sum(sizes)>MAX_BATCH:
        raise ValueError("单份或总大小超过该版本的处理上限。")
    out=[];seen=set()
    for f,s in zip(declared,sizes):
        m=safe_name(f.get("name",""),seen);data=stream.read(s)
        if len(data)!=s or not sniff(data,Path(m).suffix):raise ValueError(f"文件格式不符或读取失败：{m}")
        out.append({"name":m,"data":data})
    return out,per,total
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def local(self):return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
    def output(self,body,ctype="application/json; charset=utf-8",status=200,name=None):
        if isinstance(body,dict):body=json.dumps(body,ensure_ascii=False,separators=(",",":")).encode()
        if isinstance(body,str):body=body.encode()
        self.send_response(status);self.send_header("Content-Type",ctype);self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if name:
            from urllib.parse import quote
            fallback = 'material' + Path(name).suffix.lower()
            self.send_header("Content-Disposition", f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}")
        self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        if not self.local():return self.output({"error":"仅允许本机"},status=403)
        path=urlsplit(self.path).path
        if path=="/":
            return self.output((ROOT/"local-ui.html").read_text(encoding="utf-8").replace("__TOKEN__",TOKEN),"text/html; charset=utf-8")
        parts=path.split("/")
        if len(parts)==3 and parts[1]=="zip" and parts[2] in JOBS:
            f=JOBS[parts[2]]["folder"]/"materials.zip"
            return self.output(f.read_bytes(),"application/zip",name="达标材料.zip")
        if len(parts)==4 and parts[1]=="item" and parts[2] in JOBS and parts[3].isdigit():
            i=int(parts[3]);files=JOBS[parts[2]]["entries"]
            if 0<=i<len(files):
                name,f,_=files[i]
                return self.output(f.read_bytes(),MIME[Path(name).suffix],name=name)
        return self.output({"error":"没有该文件"},status=404)
    def do_POST(self):
        if not self.local() or self.headers.get("X-Budget-Token")!=TOKEN:
            return self.output({"error":"本机校验不通过"},status=403)
        if self.path!="/compress":return self.output({"error":"没有该操作"},status=404)
        try:n=int(self.headers.get("Content-Length","0"))
        except ValueError:n=0
        if not 0<n<=MAX_BATCH+48000:return self.output({"error":"文件超过处理上限"},status=400)
        if not LOCK.acquire(blocking=False):return self.output({"error":"上一批还在处理中"},status=429)
        try:
            if len(JOBS)>=8:raise ValueError("本次会话结果已满。请下载需要的副本后重启工具。")
            files,per,total=get_inputs(self.headers.get("X-Manifest-Len"),self.rfile,n)
            self.output(solve(files,per,total,Path(self.server.work)))
        except (ValueError,OSError,ImportError,KeyError,TypeError) as e:
            self.output({"error":str(e)[:180]},status=400)
        finally:LOCK.release()
def main():
    arg=argparse.ArgumentParser();arg.add_argument("--no-open",action="store_true");arg.add_argument("--port",type=int,default=0);v=arg.parse_args()
    # On normal process termination, unwind the temporary directory as on Ctrl+C.
    # OS-level forced termination and crashes cannot guarantee cleanup.
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    with tempfile.TemporaryDirectory(prefix="upload-budget-") as work, ThreadingHTTPServer(("127.0.0.1",v.port),Handler) as s:
        s.work=work; url=f"http://127.0.0.1:{s.server_port}/";print(url,flush=True)
        if not v.no_open:webbrowser.open(url)
        try:s.serve_forever()
        except KeyboardInterrupt:pass
if __name__=="__main__":main()

