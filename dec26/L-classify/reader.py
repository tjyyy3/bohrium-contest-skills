"""Bounded, offline text witnesses. The bytes are never executed."""
from pathlib import Path
from html.parser import HTMLParser
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

try:
    import pypdf
except ImportError:
    pypdf = None

READER = "5-" + (str(pypdf.__version__) if pypdf else ("poppler" if shutil.which("pdftotext") else "text"))
LIMIT = 12_000_000
MAX_PAGES = 60
MAX_CHARS = 480_000
MAX_LINES = 6500


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def clean(s):
    return " ".join(str(s).split())


def decode(b):
    if b.startswith((b"\xff\xfe", b"\xfe\xff")):
        return b.decode("utf-16"), "utf-16"
    if b"\x00" in b:
        raise ValueError("binary")
    try:
        return b.decode("utf-8-sig"), "utf8"
    except UnicodeDecodeError:
        return b.decode("gb18030"), "gb18030-check"


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hide = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.hide += 1
        if tag in {"p", "h1", "tr", "div", "br", "li", "title"}:
            self.parts.append("\n")
        if tag == "meta":
            d = dict(attrs)
            key = d.get("name", "")
            if key.startswith("citation_"):
                self.parts.append("\n" + key[9:] + ": " + (d.get("content") or "") + "\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.hide = max(0, self.hide - 1)
        if tag in {"h1", "title"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hide:
            self.parts.append(data)


def office(path, kind, emit, flags):
    # No extraction to disk, formulas, external links or macros.
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 55_000_000:
            flags.append("office_limit")
            return
        def xml(member):
            data = z.read(member)
            if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
                raise ValueError("xml")
            return ET.fromstring(data)
        if kind == "xlsx":
            shared = []
            if "xl/sharedStrings.xml" in z.namelist():
                for si in xml("xl/sharedStrings.xml"):
                    shared.append("".join(t.text or "" for t in si.findall(".//{*}t")))
            for part in sorted(x for x in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", x)):
                for r in xml(part).findall(".//{*}row"):
                    cells = []
                    for c in r.findall("{*}c"):
                        value = c.findtext("{*}v") or ""
                        if c.get("t") == "s" and value:
                            value = shared[int(value)]
                        if c.get("t") == "inlineStr":
                            value = "".join(t.text or "" for t in c.findall(".//{*}t"))
                        cells.append(c.get("r", "?") + "=" + value)
                    if cells:
                        emit(part + ":row" + r.get("r", "?"), " | ".join(cells))
        else:
            parts = ["word/document.xml"] if kind == "docx" else sorted(
                x for x in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", x))
            for part in parts:
                for i, p in enumerate(xml(part).findall(".//{*}p"), 1):
                    emit(f"{part}:p{i}", "".join(t.text or "" for t in p.findall(".//{*}t")))


def pdf(path, emit, flags):
    if pypdf:
        doc = pypdf.PdfReader(path, strict=False)
        if doc.is_encrypted:
            flags.append("encrypted")
            return
        if len(doc.pages) > MAX_PAGES:
            flags.append("page_limit")
        for i in range(min(len(doc.pages), MAX_PAGES)):
            try:
                txt = doc.pages[i].extract_text() or ""
            except Exception:
                flags.append(f"page_failed:{i+1}")
                continue
            if not clean(txt):
                flags.append(f"empty_page:{i+1}")
            emit(f"p{i+1}:", txt)
        if doc.metadata:
            for k in ("Title", "Author", "Subject"):
                v = doc.metadata.get("/" + k)
                if v:
                    emit("pdf-info:", k + ": " + clean(v))
    elif shutil.which("pdftotext"):
        p = subprocess.run(["pdftotext", "-f", "1", "-l", str(MAX_PAGES + 1), "-enc",
                            "UTF-8", str(path.resolve()), "-"], capture_output=True, timeout=35)
        if p.returncode:
            flags.append("pdf_restricted" if p.returncode == 3 else "pdf_failed")
            return
        pages = p.stdout.decode("utf-8").rstrip("\f").split("\f")
        if len(pages) > MAX_PAGES:
            flags.append("page_limit")
        for i, txt in enumerate(pages[:MAX_PAGES], 1):
            if not clean(txt):
                flags.append(f"empty_page:{i}")
            emit(f"p{i}:", txt)
    else:
        flags.append("pdf_tool_missing")


def extract(path):
    suffix = path.suffix.lower().lstrip(".")
    lines, flags = [], []
    budget = MAX_CHARS
    def emit(loc, text):
        nonlocal budget
        for i, s in enumerate(text.splitlines(), 1):
            if budget <= 0 or len(lines) >= MAX_LINES:
                if "text_limit" not in flags:
                    flags.append("text_limit")
                return
            s = clean(s)
            if s:
                if len(s) > min(3000, budget) and "line_limit" not in flags:
                    flags.append("line_limit")
                s = s[:min(3000, budget)]
                lines.append([loc + "L" + str(i) if loc.endswith(":") or not loc else loc, s])
                budget -= len(s)

    kind = suffix or "text"
    encoding = ""
    table = False
    try:
        with path.open("rb") as f:
            head = f.read(1024)
        if not head:
            flags.append("empty")
        elif head.lstrip().startswith(b"%PDF-") or (suffix=="pdf" and b"%PDF-" in head):
            kind = "pdf"
            if suffix != "pdf":
                flags.append("extension_mismatch")
            if path.stat().st_size > 100_000_000:
                flags.append("pdf_limit")
            else:
                pdf(path, emit, flags)
        elif suffix == "pdf":
            flags.append("invalid_pdf")
        elif suffix in {"docx", "pptx", "xlsx"}:
            office(path, suffix, emit, flags)
            table = suffix == "xlsx" and len(lines) >= 2 and " | " in lines[0][1]
        elif head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"II*\x00", b"MM\x00*")):
            flags.append("image_needs_ocr")
        elif suffix in {"zip","gz","exe","tar","xls","ppt","doc","db","sqlite"}:
            flags.append("unsupported")
        else:
            with path.open("rb") as f:
                b = f.read(LIMIT)
            if path.stat().st_size > LIMIT:
                flags.append("byte_limit")
                if b"\n" in b:
                    b = b[:b.rfind(b"\n")]
            txt, encoding = decode(b)
            if encoding.endswith("check"):
                flags.append("check_encoding")
            if "\ufffd" in txt or sum(ord(c)<32 and c not in "\n\t\r\f" for c in txt)>len(txt)/50:
                flags.append("bad_text")
            if suffix in {"htm","html"}:
                parser = Visible()
                parser.feed(txt)
                emit("visible:", "".join(parser.parts))
            elif suffix == "json" and "byte_limit" not in flags:
                obj = json.loads(txt)
                def walk(val, pointer):
                    if pointer and isinstance(val,list) and val and all(isinstance(a,(str,int,float)) for a in val):
                        emit(pointer,pointer.rsplit("/",1)[-1]+": "+"; ".join(clean(a) for a in val[:100]))
                        if len(val)>100:
                            flags.append("array_limit")
                        return
                    if isinstance(val, (list,dict)):
                        for k, child in (enumerate(val) if isinstance(val, list) else val.items()):
                            if len(lines) >= MAX_LINES or budget <= 0:
                                flags.append("text_limit")
                                return
                            walk(child, pointer + "/" + str(k).replace("~","~0").replace("/","~1"))
                    elif val is not None:
                        emit(pointer, pointer.rsplit("/",1)[-1] + ": " + clean(val))
                walk(obj, "")
                if isinstance(obj,list) and len(obj)>1 or isinstance(obj,dict) and any(isinstance(x,list) and any(isinstance(y,dict) for y in x) for x in obj.values()):
                    flags.append("multi_record")
            else:
                if suffix in {"csv","tsv"}:
                    rows = csv.reader(io.StringIO(txt),delimiter="\t" if suffix=="tsv" else ",")
                    widths = [len(r) for _,r in zip(range(25),rows) if r]
                    table = len(widths)>=2 and min(widths)>=2 and len(set(widths))==1
                    if not table:
                        flags.append("check_table")
                if suffix in {"bib","ris"} and len(re.findall(r"(?im)^\s*(?:@\w+\s*[{(]|TY\s+-)",txt))>1:
                    flags.append("multi_record")
                emit("",txt)
    except PermissionError:
        flags.append("denied")
    except subprocess.TimeoutExpired:
        flags.append("timeout")
    except UnicodeError:
        flags.append("decode_failed")
    except Exception as exc:
        flags.append("read_failed:" + type(exc).__name__)
    if not any(not loc.startswith("pdf-info:") for loc, _ in lines):
        flags.append("no_text")
    return {"format":kind, "encoding":encoding, "lines":lines, "table":table, "flags":sorted(set(flags))}
