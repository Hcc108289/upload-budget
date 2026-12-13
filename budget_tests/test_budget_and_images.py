import io
import itertools
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from budget_core import budget_choose
from image_core import image_variants
from PIL import Image, ImageDraw, PngImagePlugin, features


def item(name, *spec):
    return {"name":name, "variants":[
        {"size":z[0], "quality":z[1], "changed_pages":z[2] if len(z)>2 else int(i!=0)}
        for i,z in enumerate(spec)]}


class BudgetTests(unittest.TestCase):
    def test_exact_limits_are_inclusive_and_originals_kept(self):
        items=[item("a",(100,100),(65,100)), item("b",(50,100),(40,96))]
        out=budget_choose(items,100,150)
        self.assertEqual((out["ok"],out["choices"],out["total"]),(True,[0,0],150))

    def test_one_byte_over_total_is_not_a_match(self):
        result=budget_choose([item("a",(26,100)),item("b",(18,100))],26,43)
        self.assertFalse(result["ok"])
        self.assertIn("1 字节",result["reason"])
        self.assertEqual(result["total"],44)

    def test_one_byte_over_per_file_even_if_total_fits(self):
        result=budget_choose([item("a",(52,100)),item("b",(18,100))],51,100)
        self.assertFalse(result["ok"])
        self.assertIn("a",result["reason"])

    def test_data_takes_precedence_over_claim_and_exact_roundtrip(self):
        files=[{"name":"X", "variants":[{"data":b"x"*12,"size":5},{"data":b"x"*11,"size":100,"quality":100}]}]
        result=budget_choose(files,11,11)
        self.assertEqual((result["choices"],result["total"]),([1],11))

    def test_choose_lossless_even_if_two_need_repacking(self):
        batch=[item("a",(14,100),(12,100),(7,90)),item("b",(14,100),(10,100))]
        self.assertEqual(budget_choose(batch,14,22)["choices"],[1,1])

    def test_worst_grade_wins_before_number_changed(self):
        batch=[item("a",(12,100),(10,92),(5,84)),item("b",(12,100),(9,92))]
        self.assertEqual(budget_choose(batch,12,19)["choices"],[1,1])

    def test_normal_files_left_alone_when_unneeded(self):
        batch=[item("a",(200,100),(100,80)),item("b",(100,100),(85,100)),item("c",(90,100),(40,94))]
        self.assertEqual(budget_choose(batch,120,290)["choices"],[1,0,0])

    def test_fewer_lossy_files_and_fewer_pages(self):
        self.assertEqual(budget_choose([item("m",(160,100),(100,90,[1,2,3]),(115,90,[1]))],120,120)["choices"],[2])

    def test_empty_batch(self):
        self.assertEqual(budget_choose([],0,0)["choices"],[])

    def test_no_solution_with_encoded_minimum(self):
        out=budget_choose([item("a",(200,100),(181,90)),item("b",(47,100),(40,80))],180,220)
        self.assertEqual((out["ok"],out["choices"],out["total"]),(False,[1,1],221))
        self.assertIn("单文件",out["reason"])
        self.assertIn("总上限",out["reason"])

    def test_invalid_limits_file_and_score(self):
        for a,b in [(-1,10),(5,2.5),(False,1)]:
            with self.assertRaises(ValueError): budget_choose([],a,b)
        with self.assertRaises(ValueError):budget_choose([{"name":"a","variants":[]}],10,10)
        with self.assertRaises(ValueError):budget_choose([item("a",(4,100),(1,112))],10,10)

    def test_compare_to_exhaustive_search_200_batches(self):
        r=random.Random(312091)
        for trial in range(200):
            files=[]
            for i in range(r.randint(1,5)):
                base=r.randint(7,55)
                specs=[(base,100)]
                for _ in range(r.randrange(1,5)):
                    specs.append((r.randint(1,base+4),r.choice([72,79,85,90,94,100]),r.randrange(1,5)))
                files.append(item(str(i),*specs))
            percap=r.randint(8,57)
            totalcap=r.randint(4,50)*len(files)
            result=budget_choose(files,percap,totalcap)
            costs=[]
            def objective(path):
                vs=[files[i]["variants"][j] for i,j in enumerate(path)]
                qs=[v["quality"] for v in vs]
                return (-min(qs),sum(q<100 for q in qs),sum(j!=0 for j in path),
                        sum(100-q for q in qs),sum(int(v["changed_pages"]) for v in vs),
                        sum(v["size"] for v in vs))
            for path in itertools.product(*[range(len(f["variants"])) for f in files]):
                sizes=[files[i]["variants"][j]["size"] for i,j in enumerate(path)]
                if max(sizes)<=percap and sum(sizes)<=totalcap:
                    costs.append(objective(path))
            self.assertEqual(result["ok"],bool(costs),trial)
            if costs:
                self.assertTrue(result["optimal"])
                self.assertEqual(objective(result["choices"]),min(costs),trial)
                self.assertEqual(result["total"],min(costs)[-1],trial)


def pack(im,fmt,**kwargs):
    b=io.BytesIO()
    im.save(b,format=fmt,**kwargs)
    return b.getvalue()


def photo(w=440,h=302):
    # A textured continuous-tone gradient, not text/flat-color artwork.
    r=random.Random(88416)
    raw=bytearray()
    for y in range(h):
        for x in range(w):
            noise=r.randint(-9,9)
            raw.extend((int(32+182*x/w)+noise,int(31+183*y/h)+noise,int(215-141*x*y/(w*h))+noise))
    return Image.frombytes("RGB",(w,h),bytes(raw))


class ImageTests(unittest.TestCase):
    def test_png_alpha_metadata_and_hidden_rgb_not_flattened(self):
        im=Image.new("RGBA",(145,118),(195,4,33,0))
        draw=ImageDraw.Draw(im)
        draw.ellipse((11,4,107,110),fill=(22,114,228,119))
        draw.line((0,0,144,117), fill=(212,16,26,229), width=1)
        meta=PngImagePlugin.PngInfo();meta.add_text("author","原件");meta.add(b"sRGB",b"\x00")
        raw=pack(im,"PNG",compress_level=0,pnginfo=meta,dpi=(240,240))
        alts=image_variants(raw,"盖章.png")
        self.assertTrue(alts)
        for alt in alts:
            self.assertEqual(alt["quality"],100)
            self.assertLess(len(alt["data"]),len(raw))
            with Image.open(io.BytesIO(alt["data"])) as b:
                self.assertEqual((b.mode,b.size,b.tobytes()),(im.mode,im.size,im.tobytes()))
                self.assertEqual(b.info["author"],"原件");self.assertIn("srgb",b.info)
                self.assertAlmostEqual(b.info["dpi"][0],240,delta=1)

    def test_palette_png_transparency_is_unchanged(self):
        im=Image.new("P",(128,64));im.putpalette([0,72,125,85,253,110]+[0]*762)
        ImageDraw.Draw(im).ellipse((4,4,90,62), fill=1)
        raw=pack(im,"PNG",compress_level=0,transparency=bytes([0,170]))
        alts=image_variants(raw,"picture.png")
        self.assertTrue(alts)
        with Image.open(io.BytesIO(raw)) as a, Image.open(io.BytesIO(alts[0]["data"])) as b:
            self.assertEqual(a.convert("RGBA").tobytes(),b.convert("RGBA").tobytes())

    def test_jpeg_photo_smaller_same_size_orientation_and_checks(self):
        im=photo()
        exif=im.getexif();exif[274]=6
        raw=pack(im,"JPEG",quality=99,subsampling=0,exif=exif,dpi=(300,300))
        alts=image_variants(raw,"landscape.jpg")
        self.assertGreaterEqual(len(alts),2)
        self.assertEqual([a["size"] for a in alts],sorted((a["size"] for a in alts),reverse=True))
        self.assertTrue(all(a["quality"]<100 and a["changed_pages"]==[1] and len(a["data"])<len(raw) for a in alts))
        for a in alts:
            with Image.open(io.BytesIO(a["data"])) as b:
                self.assertEqual((b.format,b.size,b.getexif()[274],b.info["dpi"]),("JPEG",im.size,6,(300,300)))
        target=alts[-1]["size"]
        found=budget_choose([{"name":"landscape.jpg", "variants":[{"data":raw}]+alts}],target,target)
        self.assertTrue(found["ok"])
        self.assertEqual(found["total"],target)

    def test_text_and_named_documents_not_reencoded_lossily(self):
        scan=Image.new("RGB",(510,333),"white");d=ImageDraw.Draw(scan)
        for y in range(6,314,18):
            d.text((8,y),"Name   00001234  |   A test document   |",fill="black")
        d.ellipse((300,80,428,210),outline="red",width=5)
        self.assertEqual(image_variants(pack(scan,"JPEG",quality=99),"unnamed.jpg"),[])
        self.assertEqual(image_variants(pack(photo(),"JPEG",quality=99),"v2-报名表.jpg"),[])

    def test_invalid_mismatch_and_animation(self):
        a=Image.new("RGBA",(128,112),"red");b=Image.new("RGBA",a.size,"blue")
        for fmt,ext in (("GIF","gif"),("PNG","png")):
            raw=pack(a,fmt,save_all=True,append_images=[b],duration=140,loop=0)
            self.assertEqual(image_variants(raw,"anim."+ext),[])
        self.assertEqual(image_variants(pack(a,"PNG"),"misnamed.jpg"),[])
        with self.assertRaises(ValueError):
            image_variants(b"broken image not recognized","x.png")

    @unittest.skipUnless(features.check("webp"),"Pillow WebP codec not installed")
    def test_webp_photos_and_alpha(self):
        im=photo()
        raw=pack(im,"WEBP",lossless=True,method=0,exact=True)
        alts=image_variants(raw,"photo.webp")
        self.assertTrue(alts)
        self.assertTrue(any(alt["quality"]<100 for alt in alts))
        rgba=im.convert("RGBA");rgba.putalpha(Image.linear_gradient("L").resize(im.size))
        raw=pack(rgba,"WEBP",lossless=True,method=0,exact=True)
        alts=image_variants(raw,"alpha.webp")
        self.assertTrue(alts)
        for alt in alts:
            self.assertEqual(alt["quality"],100)
            with Image.open(io.BytesIO(raw)) as a, Image.open(io.BytesIO(alt["data"])) as b:
                self.assertEqual(a.convert("RGBA").tobytes(),b.convert("RGBA").tobytes())


if __name__=="__main__":
    unittest.main()
