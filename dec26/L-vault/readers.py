"""Bounded local text extraction. Locations always refer to the source."""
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

TEXT = set("txt md markdown rst tex bib ris csv tsv json jsonl ndjson yaml yml xml html htm log cfg ini py r rmd org dat".split())
LIMIT = 8 * 1024 * 1024
MAX_CHARS = 1000000
MAX_ROWS = 30000
DOI = re.compile(r"(?i)\b10\.\d{4,9}/[-._;()/:A-Z0-9]+")
LINK = re.compile(r"\[[^\]]*\]\((?:<([^>]+)>|([^)]+))\)|\[\[([^]|]+)(?:\|[^]]*)?\]\]")


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "template"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("style", "script", "template"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.text.append(data.strip())


def canonical(value):
    return re.sub(r"[\s_.-]+", "", str(value).casefold())


def decode(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    if b"\0" in raw:
        raise ValueError("binary data")
    try:
        return raw.decode("utf-8-sig"), "utf-8"
    except UnicodeError:
        return raw.decode("gb18030"), "gb18030 (inferred)"


def json_rows(data, path="$", depth=0):
    """Return records plus JSON paths. Avoid treating arbitrary strings as paths."""
    if depth > 8:
        return
    if isinstance(data, list):
        for i, obj in enumerate(data):
            yield from json_rows(obj, f"{path}[{i}]", depth+1)
    if not isinstance(data, dict):
        return
    yield path, data
    for key, obj in data.items():
        sub = f"{path}.{key}"
        kind = canonical(key)
        if kind in {"outputcontract", "schema", "examples"}:
            continue
        if kind in {"aliases", "aliasmap", "别名"} and isinstance(obj, dict):
            for alias, target in obj.items():
                if isinstance(target, str):
                    yield sub+"."+alias, {"alias": alias, "target": target}
                elif isinstance(target, list):
                    for i, a in enumerate(target):
                        if isinstance(a, str):
                            yield f"{sub}.{alias}[{i}]", {"alias": a, "target": alias}
        if isinstance(obj, dict) and re.search(r"\.[A-Za-z0-9]{1,8}$",key):
            yield sub, {"path": key, **obj}
        yield from json_rows(obj, sub, depth+1)


def markdown_rows(lines, report):
    """Simple GFM tables, one physical row per record."""
    def split(line):
        return [v.strip().strip(chr(96)) for v in re.split(r"(?<!\\)\|",line.strip().strip("|"))]
    fields=[]
    previous=""
    for pos,text in enumerate(lines,1):
        if "|" not in text:
            fields=[]
        elif "|" in previous and all(re.fullmatch(r":?-{3,}:?",v) for v in split(text)):
            fields=split(previous)
            if len(set(fields))!=len(fields):
                report("duplicate_column",f"L{pos-1}")
                fields=[]
        elif fields:
            values=split(text)
            if len(values)==len(fields):
                yield f"L{pos}",dict(zip(fields,values))
            else:
                report("uneven_table",f"L{pos}")
                fields=[]
        previous=text


def pdf_pages(source, report):
    if source.stat().st_size > 128*1024*1024:
        report("pdf_size_limit", "128 MiB")
        return
    failures = []
    try:
        import pypdf
        doc = pypdf.PdfReader(str(source), strict=False)
        if doc.is_encrypted and not doc.decrypt(""):
            report("encrypted_pdf", "needs authorized copy")
            return
        for key, name in (("/Title","title"),("/Author","author")):
            val = (doc.metadata or {}).get(key)
            if val:
                yield "Info"+key, str(val), name
        for page_num, page in enumerate(doc.pages,1):
            try:
                yield f"p{page_num}", page.extract_text() or "", ""
            except Exception as exc:
                report("page_unreadable", f"p{page_num} {type(exc).__name__}")
        return
    except Exception as exc:
        failures.append("pypdf "+type(exc).__name__)
    if shutil.which("pdftotext"):
        try:
            raw = subprocess.run(["pdftotext","-enc","UTF-8",str(source.absolute()),"-"],
                                 timeout=35, check=True, capture_output=True).stdout
            for i, page in enumerate(raw.decode("utf8").rstrip("\f").split("\f"),1):
                yield f"p{i}", page, ""
            return
        except Exception as exc:
            failures.append("pdftotext "+type(exc).__name__)
    try:
        import fitz
        with fitz.open(str(source)) as doc:
            if doc.needs_pass:
                report("encrypted_pdf", "locked")
                return
            for i, page in enumerate(doc,1):
                yield f"p{i}", page.get_text(), ""
        return
    except Exception as exc:
        failures.append("fitz "+type(exc).__name__)
    report("pdf_not_extracted", ", ".join(failures))


def read_file(p, report):
    ext = p.suffix.lower().lstrip(".")
    info = {"format":ext or "no_extension", "text_status":"inventory_only"}
    lines, facts, links, records = [], [], [], []
    total = 0

    def add(loc, line):
        nonlocal total
        line = line.strip()
        if not line:
            return
        if total + len(line) > MAX_CHARS or len(lines) >= MAX_ROWS:
            left = MAX_CHARS-total
            if left > 0 and len(lines)<MAX_ROWS:
                lines.append([loc,line[:left]])
            info["text_status"] = "truncated"
            report("index_limit", f"{MAX_CHARS} chars / {MAX_ROWS} lines")
            raise StopIteration
        lines.append([loc,line])
        total += len(line)

    def add_rows(items):
        for loc, row in items:
            if len(records) >= MAX_ROWS:
                report("table_limit", f"first {MAX_ROWS}")
                break
            records.append((loc,row))

    try:
        if p.stat().st_size == 0:
            info["text_status"] = "empty"
            report("empty_file","0 bytes")
        elif ext == "pdf":
            info["text_status"] = "extracted"
            for loc, page, field in pdf_pages(p,report):
                if field:
                    facts.append((field,page,loc))
                    continue
                if not page.strip():
                    report("no_page_text",loc)
                for i, t in enumerate(page.splitlines(),1):
                    add(f"{loc}:L{i}", t)
        elif ext in ("docx","pptx","xlsx","zip"):
            with zipfile.ZipFile(p) as z:
                names = z.namelist()
                info["members"] = len(names)
                if ext=="zip":
                    info["text_status"] = "member_names_only"
                    for i, name in enumerate(names,1):
                        add(f"member{i}",name)
                    return info, lines, facts, links, records
                remaining = 2*LIMIT
                for name in names:
                    if not re.fullmatch(r"word/document\.xml|ppt/slides/slide\d+\.xml|xl/(?:sharedStrings|worksheets/sheet\d+)\.xml",name):
                        continue
                    remaining -= z.getinfo(name).file_size
                    if remaining < 0:
                        report("office_limit","XML exceeds 16 MiB")
                        break
                    root = ET.fromstring(z.read(name))
                    for i, node in enumerate(root.iter(),1):
                        if node.tag.split("}")[-1] in ("p","si","row"):
                            add(f"{name}:element{i}"," ".join(node.itertext()))
                info["text_status"] = "office_text_only"
                if ext=="xlsx":
                    report("sheet_raw_xml","string indexes are not resolved cell values")
        elif ext in TEXT or not ext:
            with p.open("rb") as f:
                raw = f.read(LIMIT+1)
            if len(raw)>LIMIT:
                report("text_size_limit", "first 8 MiB")
                raw = raw[:LIMIT]
            text, encoding = decode(raw)
            info.update(encoding=encoding, text_status="extracted")
            if "inferred" in encoding:
                report("encoding_inferred",encoding)
            if ext in ("csv","tsv"):
                reader = csv.DictReader(io.StringIO(text, newline=""),delimiter="," if ext=="csv" else "\t")
                head = reader.fieldnames or []
                info["columns"] = head[:80]
                if len(head)!=len(set(head)):
                    report("duplicate_column","check table")
                else:
                    add_rows((f"record{i}",row) for i,row in enumerate(reader,1))
                    if any(None in row or None in row.values() for _,row in records):
                        report("uneven_table","row length differs from header")
            elif ext in ("json","jsonl","ndjson"):
                if ext=="json":
                    add_rows(json_rows(json.loads(text)))
                else:
                    for i,line in enumerate(text.splitlines(),1):
                        if line.strip():
                            add_rows(json_rows(json.loads(line), f"L{i}"))
                        if len(records)>=MAX_ROWS:
                            break
            if ext in ("md","markdown","rmd","txt"):
                add_rows(markdown_rows(text.splitlines(),report))
            if ext in ("html","htm"):
                html = Visible()
                html.feed(text)
                for i,t in enumerate(html.text,1):
                    add(f"text{i}",t)
            else:
                header = text.startswith("---\n") or text.startswith("---\r\n")
                for i,line in enumerate(text.splitlines(),1):
                    loc = f"L{i}"
                    add(loc,line)
                    if i>1 and line.strip() in {"---","..."}:
                        header=False
                    if ext in ("md","markdown","txt","rst","tex","bib","ris","org","yaml","yml","rmd"):
                        if line.startswith("# ") and not any(k=="title" for k,_,_ in facts):
                            facts.append(("title",line[2:].strip(),loc))
                        m=re.fullmatch(r"\s*([\w .-]{1,48})\s*[:：]\s*(.{1,500})",line)
                        if m and (header or i<=60) and not re.search("->|→|=>",line):
                            facts.append((m[1].strip(),m[2].strip().strip("\"'"),loc))
                        if ext in ("md","markdown","rmd"):
                            for match in LINK.finditer(line):
                                target = next(x for x in match.groups() if x)
                                links.append((loc,target.split(' "')[0]))
                        if ext in ("bib","ris"):
                            m=re.match(r"(?i)^\s*(title|author|year|doi|journal|TI|AU|PY|DO|JO)\s*[-=]\s*[{'\"]?(.+?)[}'\",]*$",line)
                            if m:
                                facts.append(("reference_"+m[1].lower(),m[2],loc))
    except StopIteration:
        pass
    except Exception as exc:
        info["text_status"]="failed"
        report("read_error",type(exc).__name__)
    if info["text_status"] in ("extracted","office_text_only") and not lines:
        info["text_status"]="no_text"
        report("no_text","inspect original")
    mentions = {}
    for loc, line in lines:
        for match in DOI.finditer(line):
            mentions.setdefault(match.group(0).rstrip(".,;)"), loc)
            if len(mentions)>=64:
                break
        if len(mentions)>=64:
            break
    for value, loc in mentions.items():
        facts.append(("doi_mention",value,loc))
    return info, lines, facts, links, records
