"""Read-only extractors. Coordinates refer to the specified extractor, never rendered guesses."""
import csv
import io
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path

TEXT = set("txt md markdown rst tex log bib ris enex yaml yml xml json jsonl ndjson csv tsv html htm srt org dat fasta rtf".split())
FORMATS = TEXT | {"pdf","docx","xlsx","pptx"}
class Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag in ("script","style"):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script","style"):
            self.skip = max(0,self.skip-1)
    def handle_data(self, text):
        if not self.skip and text.strip():
            self.parts.append((self.getpos(), text))

def decode(data, encoding=None):
    if encoding is None:
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = data.decode(encoding)
    if "\x00" in text:
        raise ValueError("NUL in text; check encoding or file type")
    return text, encoding

def pdf_pages(data, info):
    try:
        import fitz
        if not hasattr(fitz, "open"):
            raise ImportError
    except ImportError:
        pass
    else:
        info["reader"] = "PyMuPDF "+str(getattr(fitz, "VersionBind", ""))
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("locked PDF")
            for page in doc:
                yield page.get_text()
        return
    if shutil.which("pdftotext"):
        info["reader"] = "pdftotext -layout"
        run = subprocess.run(["pdftotext","-layout","-enc","UTF-8","-","-"],
                             input=data,capture_output=True,timeout=60,check=True)
        pages = run.stdout.decode("utf-8").split("\f")
        if len(pages)>1 and not pages[-1].strip():
            pages.pop()
        yield from pages
        return
    import pypdf
    info["reader"] = "pypdf "+pypdf.__version__
    doc = pypdf.PdfReader(io.BytesIO(data))
    if doc.is_encrypted:
        raise ValueError("locked PDF")
    for page in doc.pages:
        yield page.extract_text() or ""

def office(data, ext):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(f.file_size for f in z.infolist())>96*1024**2:
            raise ValueError("uncompressed Office file over 96 MiB")
        def xml(name):
            return ET.fromstring(z.read(name))
        def words(el):
            return "".join(e.text or "" for e in el.iter() if e.tag.rsplit("}",1)[-1]=="t")
        if ext=="docx":
            for i,par in enumerate(xml("word/document.xml").iterfind(".//{*}p"),1):
                yield f"word/document.xml ¶{i}", words(par)
        elif ext=="pptx":
            names = sorted(n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml",n))
            for n in names:
                for i,par in enumerate(xml(n).iterfind(".//{*}p"),1):
                    yield f"{n} ¶{i}", words(par)
        else:
            shared = [words(s) for s in xml("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in z.namelist() else []
            for n in sorted(z.namelist()):
                if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml",n):
                    continue
                for row in xml(n).iterfind(".//{*}row"):
                    cells = []
                    for cell in row.findall("{*}c"):
                        val = cell.findtext("{*}v","")
                        if cell.get("t")=="s":
                            val = shared[int(val)]
                        elif cell.get("t")=="inlineStr":
                            val = words(cell)
                        if val:
                            cells.append(cell.get("r","?")+"="+val)
                    yield f"{n} row {row.get('r','?')}", " | ".join(cells)

BOUNDARY = re.compile(r"""(?:[。！？；]|[.!?;](?=\s|$))["'”’）)]*""")
SHORT = re.compile(r"(?i)(?:\b(?:figs?|eqs?|refs?|no|dr|vs|vol|pp|al|prof)|\b[a-z])\.$")
PROSE = {"txt","md","markdown","rst","pdf","docx","pptx","html","htm","org","tex"}

def spans(text,ext):
    """Keep sentence offsets in the extracted line. Preserve table rows as units."""
    start=0
    if ext in PROSE and text.count("|")<2 and "\t" not in text:
        last=len(text.rstrip())
        for match in BOUNDARY.finditer(text):
            end=match.end()
            if match[0]=="." and SHORT.search(text[max(0,end-12):end]):
                continue
            if end<last:
                yield start,end
                start=end
    if start<len(text):
        yield start,len(text)

def extract(data, ext, encoding=None):
    info = {"reader":ext,"warnings":[]}
    chunks = []
    def emit(loc,text):
        if not text.strip():
            return
        for left,right in spans(text,ext):
            for start in range(left,right,1000):
                part=text[start:min(right,start+1000)]
                if part.strip():
                    label=loc if len(part)==len(text) else loc+f" chars {start+1}-{start+len(part)}"
                    chunks.append({"loc":label,"text":part})
    if ext=="pdf":
        info["pages"]=0
        for i,page in enumerate(pdf_pages(data,info),1):
            info["pages"]=i
            if not page.strip():
                info["warnings"].append(f"p{i} no text; inspect image, OCR if authorized")
            if "\ufffd" in page:
                info["warnings"].append(f"p{i} encoding suspect; inspect rendering")
            for j,line in enumerate(page.splitlines(),1):
                emit(f"p{i} L{j}",line)
    elif ext in ("docx","pptx","xlsx"):
        info["reader"]="OOXML text/cached values"
        for loc,text in office(data,ext):
            emit(loc,text)
    elif ext in TEXT:
        text,enc = decode(data,encoding)
        info["encoding"]=enc
        if ext in ("htm","html"):
            parser = Body()
            parser.feed(text)
            parser.close()
            for (ln,col),part in parser.parts:
                emit(f"L{ln} col{col+1} HTML text",part)
        elif ext in ("csv","tsv"):
            lines = text.splitlines(keepends=True)
            rows = csv.reader(io.StringIO(text,newline=""),delimiter="\t" if ext=="tsv" else ",",strict=True)
            start=0
            for i,_ in enumerate(rows,1):
                end=rows.line_num
                emit(f"row{i} L{start+1}-{end}", "".join(lines[start:end]).rstrip("\r\n"))
                start=end
        elif ext=="json":
            def walk(obj,ptr):
                if isinstance(obj,(dict,list)):
                    if isinstance(obj,dict) and all(not isinstance(x,(dict,list)) for x in obj.values()) and obj and len(json.dumps(obj,ensure_ascii=False))<=900:
                        emit("JSON #"+ptr,json.dumps(obj,ensure_ascii=False))
                    else:
                        for k,v in (obj.items() if isinstance(obj,dict) else enumerate(obj)):
                            walk(v,ptr+"/"+str(k).replace("~","~0").replace("/","~1"))
                else:
                    emit("JSON #"+ptr, json.dumps(obj,ensure_ascii=False))
            walk(json.loads(text),"")
        else:
            for i,line in enumerate(text.splitlines(),1):
                emit(f"L{i}",line)
    else:
        raise ValueError("unsupported format; supply authorized text derivative")
    if not chunks:
        info["warnings"].append("no usable text; inspect file, encoding or scan")
    return info,chunks
