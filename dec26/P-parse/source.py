"""Read original PDF pages, in physical order, without importing a model or fetching data."""
import csv
import io
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections import defaultdict

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
        if not hasattr(fitz, "open"):
            fitz = None
    except ImportError:
        fitz = None


class Failure(Exception):
    """A short diagnostic safe to include in the result."""


def box(seq):
    return [round(float(x), 3) for x in seq]


def union(rects):
    x, y, r, b = zip(*rects)
    return [min(x), min(y), max(r), max(b)]


def mid(b):
    return (b[0]+b[2])/2, (b[1]+b[3])/2


def make_line(runs, **kw):
    main = max(runs, key=lambda a: (len(a["text"].strip()), a["size"]))
    return dict(bbox=union([r["bbox"] for r in runs]), runs=runs,
                text="".join(r["text"] for r in runs), size=main["size"],
                base=main["base"], **kw)


def program(args, data=None, timeout=35):
    if not shutil.which(args[0]):
        raise Failure("missing_tool:" + args[0])
    try:
        p = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Failure("timeout:" + args[0])
    if p.returncode:
        if b"password" in p.stderr.lower():
            raise Failure("locked_pdf")
        raise Failure("failed:" + args[0])
    return p.stdout, p.stderr


def word_runs(words):
    runs = []
    for t, b in words:
        if not t:
            continue
        gap = b[0] - runs[-1]["bbox"][2] if runs else 0
        size = round(max(1, b[3]-b[1])*.84, 3)
        sep = " " if runs and gap > .10*size else ""
        runs.append(dict(text=sep+t, bbox=b, base=round(b[3]-.18*size, 3), size=size))
    return runs


def split_words(words, lines, **meta):
    group = []
    for text, b in words:
        if group and b[0] - group[-1][1][2] > max(7, .95*(b[3]-b[1])):
            lines.append(make_line(word_runs(group), **meta))
            group = []
        group.append((text,b))
    if group:
        lines.append(make_line(word_runs(group), **meta))


def words_xml(data):
    node = next(n for n in ET.fromstring(data).iter() if n.tag.split("}")[-1]=="page")
    lines = []
    for i, ln in enumerate(n for n in node.iter() if n.tag.split("}")[-1]=="line"):
        words = []
        for a in ln:
            if a.tag.split("}")[-1]=="word" and a.text:
                words.append((a.text, box(a.attrib[k] for k in ("xMin","yMin","xMax","yMax"))))
        split_words(words, lines, native=i)
    return dict(width=float(node.get("width")), height=float(node.get("height")),
                lines=lines, issues=[], notes=["word_boxes_inferred_spaces"], images=[],
                drawings=[], rules=[], rotation=0, label="")


def ocr_words(data, width, height):
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8", "replace")),
                               delimiter="\t", quoting=csv.QUOTE_NONE))
    sz = next(r for r in rows if r["level"]=="1")
    sx, sy = width/float(sz["width"]), height/float(sz["height"])
    lines = []
    groups = defaultdict(list)
    for r in rows:
        if r["level"] != "5" or not (r.get("text") or "").strip():
            continue
        x,y = int(r["left"])*sx, int(r["top"])*sy
        b = box([x,y,x+int(r["width"])*sx,y+int(r["height"])*sy])
        key = (r["block_num"],r["par_num"],r["line_num"])
        groups[key].append((r["text"], b, float(r["conf"])))
    for i,g in enumerate(groups.values()):
        split_words([(t,b) for t,b,_ in g], lines, native=i, min_conf=min(q for _,_,q in g))
    return lines


def detect_rules(data, width, height):
    """Read a grayscale PGM at a bounded resolution; only long, dark, straight strokes."""
    m = re.match(rb"P5\s+(?:#[^\n]*\n\s*)?(\d+)\s+(\d+)\s+255(?:\r\n|\n| )", data)
    if not m:
        raise Failure("pgm_unsupported")
    w,h = map(int,m.groups())
    pixels = data[m.end():]
    if len(pixels)!=w*h:
        raise Failure("pgm_length")
    out = []
    for axis, step, length, scale, along in (("h",h,w,height/h,width/w),("v",w,h,width/w,height/h)):
        pat = re.compile(rb"[\x00-\xc8]{"+str(round(20/along)).encode()+rb",}")
        for i in range(step):
            scan = pixels[i*w:(i+1)*w] if axis=="h" else pixels[i::w]
            for hit in pat.finditer(scan):
                out.append([axis, *box(((i+.5)*scale,hit.start()*along, hit.end()*along))])
    return out


def extract_vectors(page, info, matrix):
    def xy(p):
        return p * matrix
    def segment(a, b):
        x,y = xy(a)
        u,v = xy(b)
        if abs(y-v)<.6 and abs(x-u)>7:
            info["rules"].append(["h",*box([(y+v)/2,min(x,u),max(x,u)])])
        if abs(x-u)<.6 and abs(y-v)>7:
            info["rules"].append(["v",*box([(x+u)/2,min(y,v),max(y,v)])])
    for d in page.get_drawings():
        a = d["rect"] * matrix
        if a.width>1 and a.height>1:
            info["drawings"].append(box(a))
        for item in d["items"]:
            if item[0]=="l":
                segment(*item[1:3])
            elif item[0]=="re":
                r = item[1]
                if r.width < 2 or r.height < 2:
                    segment(r.tl, r.br if min(r.width,r.height)<.6 else
                            (r.tr if r.width>r.height else r.bl))
                elif d["type"]!="f":
                    for p,q in ((r.tl,r.tr),(r.tr,r.br),(r.br,r.bl),(r.bl,r.tl)):
                        segment(p,q)


def native(page):
    matrix = page.rotation_matrix
    info = dict(width=page.rect.width, height=page.rect.height, rotation=page.rotation,
                label=page.get_label() or "", lines=[], images=[], rules=[], drawings=[],
                issues=[], notes=[])
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    data = page.get_text("rawdict", flags=flags, sort=False)
    if page.rotation:
        info["notes"].append("display_rotation_applied")
    for b in data["blocks"]:
        for ln in b.get("lines", []):
            dx,dy = ln["dir"]
            vx = dx * matrix.a + dy * matrix.c
            runs = []
            for s in ln["spans"]:
                rect = fitz.Rect(s["bbox"]) * matrix
                chars = s["chars"]
                first = next((c for c in chars if c["c"].strip()), s)
                base = fitz.Point(first["origin"]) * matrix
                runs.append(dict(text="".join(c["c"] for c in chars), bbox=box(rect), size=round(s["size"],3),
                                 base=round(base.y,3), font=s["font"], flags=s["flags"]))
                blanks = [i for i,c in enumerate(chars) if c.get("synthetic")]
                if blanks:
                    runs[-1]["inferred"] = blanks
            if runs and any(s["text"].strip() for s in runs):
                line = make_line(runs, native=b["number"])
                if vx < .9:
                    line["direction"] = box((vx,dx*matrix.b + dy*matrix.d))
                    info["issues"].append("vertical_or_reversed_text")
                info["lines"].append(line)
    try:
        for image in page.get_image_info():
            rect = (fitz.Rect(image["bbox"]) * matrix) & page.rect
            if not rect.is_empty:
                info["images"].append(box(rect))
        extract_vectors(page,info,matrix)
    except Exception as e:
        info["issues"].append("graphics_unavailable:"+type(e).__name__)
    return info


class PDF:
    def __init__(self, path, backend="auto"):
        self.path = path.resolve()
        if not self.path.is_file():
            raise Failure("missing_pdf")
        with self.path.open("rb") as fh:
            if b"%PDF-" not in fh.read(1024):
                raise Failure("invalid_pdf_header")
        self.issues = []
        self.doc = None
        if backend!="poppler" and fitz:
            try:
                self.doc = fitz.open(self.path, filetype="pdf")
                if self.doc.needs_pass:
                    self.doc.close()
                    raise Failure("locked_pdf")
                if self.doc.is_repaired:
                    self.issues.append("pdf_repaired")
                self.count = len(self.doc)
                self.engine = "pymupdf " + fitz.VersionBind
            except Failure:
                raise
            except Exception as e:
                self.doc = None
                if backend=="pymupdf" or not shutil.which("pdfinfo"):
                    raise Failure("pdf_open_failed:"+type(e).__name__)
                self.issues.append("primary_reader_failed")
        elif backend=="pymupdf":
            raise Failure("missing_tool:pymupdf")
        if self.doc is None:
            meta, err = program(["pdfinfo",str(self.path)])
            count = re.search(rb"(?m)^Pages:\s+(\d+)",meta)
            if not count:
                raise Failure("page_count_unavailable")
            self.count = int(count[1])
            self.engine = "poppler"
            if not shutil.which("pdftotext"):
                if not shutil.which("pdftoppm"):
                    raise Failure("missing_tool:pdftotext_and_pdftoppm")
                self.engine="poppler-render"
                self.issues.append("missing_tool:pdftotext")
            if err.strip():
                self.issues.append("pdfinfo_warning")
        if not self.count:
            raise Failure("empty_page_tree")

    def close(self):
        if self.doc is not None:
            self.doc.close()

    def poppler(self, n, dim, fmt):
        return program(["pdftoppm","-f",str(n),"-l",str(n),"-singlefile","-cropbox",
                        "-scale-to",str(dim),"-"+fmt,str(self.path)])[0]

    def image(self, n, dim=2000):
        if self.doc is None:
            return self.poppler(n,dim,"png")
        p = self.doc[n-1]
        z = dim / max(p.rect.width,p.rect.height)
        return p.get_pixmap(matrix=fitz.Matrix(z,z), colorspace=fitz.csGRAY,
                            alpha=False, annots=False).tobytes("png")

    def render_only(self,n,reason):
        data,_=program(["pdfinfo","-f",str(n),"-l",str(n),"-box",str(self.path)])
        crop=re.search(rb"CropBox:\s+([0-9. -]+)",data)
        rot=re.search(rb"rot:\s+(\d+)",data)
        if not crop:
            raise Failure("missing_crop_box")
        x,y,r,b=map(float,crop[1].split())
        w,h=r-x,b-y
        angle=int(rot[1]) if rot else 0
        if angle in (90,270):
            w,h=h,w
        return dict(width=w,height=h,rotation=angle,label="",lines=[],images=[],drawings=[],
                    notes=[],issues=[reason],rules=[],method="render_only")

    def read(self, n, ocr="auto", lang="eng"):
        if self.doc is not None:
            p=self.doc[n-1]
            a=native(p)
            a["method"]="native"
            large=[q for q in a["images"] if (q[2]-q[0])*(q[3]-q[1])>.055*a["width"]*a["height"]]
            if large:
                try:
                    z=1600/max(a["width"],a["height"])
                    pix=p.get_pixmap(matrix=fitz.Matrix(z,z),colorspace=fitz.csGRAY,alpha=False,annots=False)
                    strokes=detect_rules(pix.tobytes("pnm"),a["width"],a["height"])
                    for axis,k,left,right in strokes:
                        x,y=((left+right)/2,k) if axis=="h" else (k,(left+right)/2)
                        if any(q[0]<=x<=q[2] and q[1]<=y<=q[3] for q in large):
                            a["rules"].append([axis,k,left,right])
                    a["raster_regions"]=large
                except Exception as e:
                    a["issues"].append("image_rules_failed:"+type(e).__name__)
        else:
            if self.engine=="poppler-render":
                a=self.render_only(n,"text_tool_unavailable")
            else:
                try:
                    data,err=program(["pdftotext","-f",str(n),"-l",str(n),"-cropbox","-bbox-layout",
                                      "-enc","UTF-8",str(self.path),"-"])
                    a=words_xml(data)
                    a["method"]="bbox"
                    if err.strip():
                        a["issues"].append("pdftotext_warning")
                except (Failure,ET.ParseError,ValueError,KeyError,StopIteration):
                    a=self.render_only(n,"bbox_extraction_failed")
            try:
                a["rules"]=detect_rules(self.poppler(n,1600,"gray"),a["width"],a["height"])
                a["notes"].append("raster_rules_no_object_inventory")
                a["raster_regions"]=[[0,0,a["width"],a["height"]]]
            except Failure as e:
                a["issues"].append(str(e))
        a["page"]=n
        text = "".join(l["text"].strip() for l in a["lines"])
        area = max(1,a["width"]*a["height"])
        cover = max(((q[2]-q[0])*(q[3]-q[1])/area for q in a["images"]), default=0)
        suspect = bool(re.search(r"[\ufffd\ue000-\uf8ff\x00-\x08]|\(cid:\d+\)",text))
        if suspect:
            a["issues"].append("suspect_glyphs")
        scan = (cover>.5 and len(text)<260) or (self.doc is None and len(text)<20)
        if scan:
            a["issues"].append("sparse_text_check_image")
        if not text:
            a["issues"].append("no_native_text")
        if ocr=="force" or (ocr=="auto" and (not text or scan or suspect)):
            try:
                if not shutil.which("tesseract"):
                    raise Failure("missing_tool:tesseract")
                tsv,err = program(["tesseract","stdin","stdout","-l",lang,"--psm","3","tsv"],
                                  self.image(n,2400),timeout=45)
                lines = ocr_words(tsv,a["width"],a["height"])
                if not lines:
                    raise Failure("ocr_no_words")
                a["issues"].append("ocr_verify_against_pixels")
                if ocr=="force" or (len(text)<sum(len(l["text"]) for l in lines) and (not suspect or len(text)<50)):
                    a["alternate_native"] = a["lines"]
                    a["lines"] = lines
                    a["method"] = "ocr"
                else:
                    a["alternate_ocr"] = lines
                if any(l["min_conf"]<65 for l in lines):
                    a["issues"].append("ocr_low_confidence")
                a["ocr_lang"] = lang
            except Exception as e:
                a["issues"].append(str(e) if isinstance(e,Failure) else "ocr_failed:"+type(e).__name__)
        if not a["lines"]:
            a["issues"].append("unreadable_or_blank")
        a["issues"] = sorted(set(a["issues"]))
        return a
