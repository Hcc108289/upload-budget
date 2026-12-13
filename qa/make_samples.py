"""Generate synthetic submission materials offline. No personal or external data."""
from pathlib import Path
from io import BytesIO
import hashlib, json, math, os
from PIL import Image, ImageDraw, ImageFont
import numpy as np
from reportlab.pdfgen import canvas
from reportlab.lib import colors, rl_accel
from reportlab.lib.utils import ImageReader
from reportlab.lib.pagesizes import A4
from reportlab import rl_config
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
import fitz

ROOT=Path(__file__).resolve().parent
S=ROOT/"samples"; ED=ROOT/"edge_cases"
S.mkdir(exist_ok=True); ED.mkdir(exist_ok=True)
rl_config.useA85=0
pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
FILE1=S/"01-演示简历.pdf"; FILE2=S/"02-扫描证书.pdf"; FILE3=S/"03-示例证件照.jpg"; FILE4=ED/"04-加密报告.pdf"
A4W,A4H=A4; GREEN="#175f54"; DARK="#19332e"; MUTED="#4d6761"; RED="#a64047"
def col(c,v): c.setFillColor(colors.HexColor(v))
def txt(c,x,y,s,size=11,color=DARK,bold=False,cn=True):
    col(c,color); c.setFont("STSong-Light" if cn else ("Helvetica-Bold" if bold else "Helvetica"),size);c.drawString(x,y,s)
def hline(c,x,y,w,c1="#b7c9c1"):
    c.setStrokeColor(colors.HexColor(c1));c.setLineWidth(.55);c.line(x,y,x+w,y)
def box(c,x,y,w,h,color):
    col(c,color);c.rect(x,y,w,h,stroke=0,fill=1)
def base(c,n,total=1):
    box(c,0,0,A4W,A4H,"#FCFCF8");box(c,0,A4H-9,A4W,9,GREEN)
    txt(c,44,A4H-43,"MATERIAL LAB  /  SYNTHETIC SAMPLE",9,GREEN,True,False)
    hline(c,44,55,A4W-88);txt(c,44,37,"仅供本地文件处理测试；人物、机构和成绩皆为虚构。",8,MUTED)
    txt(c,A4W-83,36,f"0{n} / 0{total}",8,MUTED,False,False)
def newpdf(path,title):
    c=canvas.Canvas(str(path),pagesize=A4,pageCompression=1,invariant=1)
    c.setTitle(title);c.setAuthor("Material Lab / synthetic fixture");return c
c=newpdf(FILE1,"Synthetic text resume"); base(c,1)
txt(c,44,714,"沈禾",40,GREEN); txt(c,46,674,"演示简历 / 空间数据整理",17,DARK)
txt(c,46,644,"候选编号：DEMO-017　｜　此页包含可复制文字",11,MUTED)
hline(c,44,616,A4W-88)
for yy,title,sub,lines in [
  (578,"01　项目经验","地图可读性工作坊",("整理八个示例点位的名称、图例和资源索引。","将复核清单整理为一页，便于同伴发现遗漏。")),
  (430,"02　学习记录","资料归档与交付",("完成三次脱机练习：整理、核对、交付。","所有演示信息均为虚构，无身份证号或真实联系方式。")),
  (280,"03　文本校验","供使用者复制核验",("如果导出后仍能选中本行，说明文字没有被整页截成图片。",))
]:
    txt(c,46,yy,title,13,GREEN); txt(c,46,yy-34,sub,19)
    for i,line in enumerate(lines): txt(c,46,yy-64-i*20,line)
txt(c,46,172,"SELECTABLE-RESUME-DEMO-017",11,DARK,True,False)
c.showPage();c.save()

# A clean text index + one large scan: PDF must keep page 1 as text while shrinking page 2.
c=newpdf(FILE2,"Synthetic certificate and scanned training record")
base(c,1,2); txt(c,44,714,"扫描证书",36,GREEN);txt(c,46,670,"附件索引 / 虚构课程",17)
hline(c,44,639,A4W-88)
for i,(a,b) in enumerate([("项目","离线地图识读练习"),("样本编号","SAMPLE-7482"),("文件结构","第一页：可复制索引；第二页：大尺寸模拟彩色扫描件。"),("核对建议","对照第二页的英数小字和红色演示印章。")]):
    y=590-i*68;txt(c,46,y,a,12,GREEN);txt(c,140,y,b,12)
txt(c,46,180,"SELECTABLE-CERT-INDEX-7482",11,DARK,True,False)
txt(c,46,146,"此文件不证明任何资质或资格。",10,MUTED);c.showPage()
W,H=2475,3500; rng=np.random.default_rng(20261105)
noise=rng.normal(0,9,(H,W)).astype(np.int16); out=np.empty((H,W,3),dtype=np.uint8)
for k,offset in enumerate((239,236,223)):
    out[:,:,k]=np.clip(noise+offset,0,255)
scan=Image.fromarray(out); del noise,out
d=ImageDraw.Draw(scan)
zh="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
zb="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
latin="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
latinb="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
def ft(n,b=False,cn=False): return ImageFont.truetype((zb if b else zh) if cn else (latinb if b else latin),n,index=2 if cn else 0)
def center(y,s,sz,cc,cn=False,b=False):
    d.text((W//2,y),s,fill=cc,font=ft(sz,b,cn),anchor="mt")
navy=(40,66,62); green=(39,98,85); sage=(145,165,145); brick=(155,57,66)
for i,cc in [(125,green),(141,sage),(168,green)]:
    d.rectangle((i,i,W-i,H-i),outline=cc,width=3 if i==141 else 7)
for x in (205,W-205):
    for y in (205,H-205):
        d.polygon([(x,y-26),(x+26,y),(x,y+26),(x-26,y)],fill=green)
center(345,"M A T E R I A L   L A B    /    0 2",42,green,b=True)
center(675,"课程练习证书",144,navy,True,True)
center(910,"CERTIFICATE   /   TRAINING SAMPLE",48,green,b=True)
d.line((435,1040,W-435,1040),fill=sage,width=6)
center(1190,"此份合成扫描件专供比较文件压缩效果",63,navy,True)
center(1320,"与个人身份、实际机构或真实资质无关。",52,navy,True)
center(1630,"离线地图识读练习",100,navy,True,True);center(1820,"FICTIONAL PROGRAM   017",40,green,b=True)
# Test types have graduated sizes. Explicit marker rectangles enable an independent raster crop.
d.text((350,2160),"核对小字 / REFERENCE DETAILS",font=ft(45,True,True),fill=green)
d.line((350,2246,W-350,2246),fill=sage,width=4)
d.text((350,2320),"CHECK CODE: SAMPLE-7482",font=ft(40,True),fill=navy)
d.text((350,2420),"Mini reference: ORBIT 7319 / 8B6Q",font=ft(28),fill=navy)
d.text((350,2505),"小字样张：东岸七号　记录序列：甲乙丙丁",font=ft(32,False,True),fill=navy)
xs,ys,r=1830,2705,192
for rad in (r,r-17):
    d.ellipse((xs-rad,ys-rad,xs+rad,ys+rad),outline=brick,width=6)
d.text((xs,ys-30),"演示",fill=brick,font=ft(85,True,True),anchor="mm")
d.text((xs,ys+70),"DEMO",fill=brick,font=ft(46,True),anchor="mm")
d.text((350,2745),"NOT VALID FOR SUBMISSION",font=ft(35,True),fill=brick)
center(3150,"EXAMPLE  /  NOT AN OFFICIAL DOCUMENT",31,green)
b=BytesIO(); scan.save(b,format="JPEG",quality=97,subsampling=0,dpi=(300,300)); scan.close()
b.seek(0);c.drawImage(ImageReader(b),0,0,width=A4W,height=A4H);c.showPage();c.save()

# Synthetic passport-format illustration, not someone's photo. Flat editorial artwork with paper grain.
pw,ph=750,1000;rng=np.random.default_rng(392)
pp=rng.normal(0,3,(ph,pw)).astype(np.int16);bg=np.stack([np.clip(pp+v,0,255) for v in (198,224,224)],axis=-1).astype("uint8")
p=Image.fromarray(bg);q=ImageDraw.Draw(p)
q.ellipse((164,363,586,958),fill=(65,63,63))
q.rounded_rectangle((315,516,437,746),radius=56,fill=(199,137,104));q.ellipse((196,172,557,626),fill=(225,167,129));q.ellipse((172,154,545,388),fill=(54,52,53))
q.polygon([(180,335),(220,423),(288,348),(377,299),(491,257),(552,395),(560,245),(451,158),(287,170)],fill=(54,52,53))
for xx in (209,544):q.ellipse((xx-18,393,xx+18,465),fill=(222,161,124))
q.line((265,421,305,415),fill=(73,59,54),width=6);q.line((438,414,478,422),fill=(73,59,54),width=6)
q.ellipse((282,431,295,446),fill=(55,55,52));q.ellipse((450,431,463,446),fill=(55,55,52))
q.line((378,443,361,491,379,494),fill=(177,116,97),width=4)
q.arc((332,479,422,542),start=21,end=168,fill=(142,82,76),width=5)
q.polygon([(42,999),(81,844),(151,761),(281,698),(374,752),(466,698),(590,751),(686,848),(713,999)], fill=(40,79,78))
q.polygon([(283,697),(375,753),(326,827),(245,718)],fill=(238,232,207));q.polygon([(374,753),(467,697),(506,716),(426,826)],fill=(238,232,207))
q.ellipse((35,36,65,66),fill=(40,79,78));q.text((83,40),"DEMO  /  ILLUSTRATION",font=ft(21,True),fill=(40,79,78))
p.save(FILE3,format="JPEG",quality=92,subsampling=0,dpi=(300,300))

# Already locked example; no real-world identity or password. Do not convert or remove the protection.
with fitz.open(FILE1) as locked:
    locked.save(FILE4,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw="DEMO",owner_pw="DEMO-QA-OWNER",permissions=0)
manifest={}
for f in (FILE1,FILE2,FILE3,FILE4):
    blob=f.read_bytes()
    manifest[f.relative_to(ROOT).as_posix()]={"bytes":len(blob),"sha256":hashlib.sha256(blob).hexdigest()}
(ROOT/"fixtures.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(manifest,ensure_ascii=False,indent=2))
