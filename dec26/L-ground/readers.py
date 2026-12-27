"""Deterministic source views. A part always carries its own native locator."""
import csv
import io
import json
import re
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key " + repr(key)[:100])
        obj[key] = value
    return obj


def invalid(token):
    raise ValueError("invalid JSON constant " + token)


class RawNumber(str):
    """Retain the JSON number lexeme including exponent spelling and trailing zeros."""


def loads(text, raw=False):
    args = {"parse_float": RawNumber, "parse_int": RawNumber} if raw else {}
    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid, **args)


def field(at, text, key="", head=""):
    item = {"at": at, "text": text}
    if key:
        item.update(key=key, head=head)
    return item


def unit(kind, parts, context=()):
    return {"kind": kind, "parts": parts, "context": list(context)}


def col(n):
    s = ""
    while n:
        n, i = divmod(n - 1, 26)
        s = chr(65 + i) + s
    return s


def table(rows, issues):
    """Input pairs hold a row locator and ordered (cell locator, literal) pairs."""
    header = None
    for label, row in rows:
        if not any(value.strip() for _, value in row):
            continue
        if header is None:
            header = row
            yield unit("first-row", [field(at, value) for at, value in row])
            continue
        if len(header) != len(row):
            issues.append(f"{label}: column count differs, inspect alignment")
        cells = []
        for i, (at, value) in enumerate(row):
            ha, h = header[i] if len(row) == len(header) else ("", "")
            cells.append(field(at, value, h, ha))
        yield unit("row", cells)


def delimited(text, delim):
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True)
    start = 1
    for values in reader:
        at = f"L{start}" + (f"-L{reader.line_num}" if start < reader.line_num else "")
        yield at, [(f"{at}/{col(i)}", value) for i, value in enumerate(values, 1)]
        start = reader.line_num + 1


def pipes(line):
    body = line.strip().removeprefix("|")
    if not body.endswith("\\|"):
        body = body.removesuffix("|")
    return [v.strip() for v in re.split(r"(?<!\\)\|", body)]


def prose(text, issues, prefix="", markdown=False):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    headings = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        pos = f"{prefix}L{i+1}"
        title = re.match(r"^(#{1,6})\s+\S", line)
        if title:
            level = len(title[1])
            headings = [(l, p) for l, p in headings if l < level]
            part = field(pos, line)
            yield unit("heading", [part], [p for _, p in headings])
            headings.append((level, part))
            i += 1
            continue
        scope = [p for _, p in headings]
        if (markdown and "|" in line and i+1 < len(lines) and "|" in lines[i+1]
                and all(re.fullmatch(r":?-+:?", v) for v in pipes(lines[i+1]))):
            rows = []
            j = i
            while j < len(lines) and "|" in lines[j]:
                if j != i+1:
                    label = f"{prefix}L{j+1}"
                    rows.append((label, [(label + "/" + col(k), v)
                                        for k, v in enumerate(pipes(lines[j]), 1)]))
                j += 1
            for block in table(rows, issues):
                block["context"] = scope
                yield block
            i = j
            continue
        if len(line) > 1200:
            # Ranges are inclusive Unicode character offsets, counted from 1.
            start = 0
            while start < len(line):
                stop = min(len(line), start+1000)
                if stop < len(line):
                    cuts = list(re.finditer(r"[。！？；]|\.\s", line[start+500:stop]))
                    if cuts:
                        stop = start + 500 + cuts[-1].end()
                yield unit("passage", [field(f"{pos}:c{start+1}-{stop}", line[start:stop])], scope)
                start = stop
            i += 1
            continue
        j = i+1
        length = len(line)
        while j < len(lines) and lines[j].strip() and length+len(lines[j])+1 <= 1000:
            if re.match(r"^(?:#{1,6}|[-*+]|\d+[.)])\s", lines[j]) or (markdown and "|" in lines[j]):
                break
            length += len(lines[j])+1
            j += 1
        at = pos + (f"-L{j}" if j > i+1 else "")
        yield unit("passage", [field(at, "\n".join(lines[i:j]))], scope)
        i = j


def pointer(s):
    return str(s).replace("~", "~0").replace("/", "~1")


def literal(value):
    return str(value) if isinstance(value, str) else json.dumps(value)


def structured(obj, stem="", parents=()):
    """Keep scalars with their containing record, never merge sibling objects."""
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from structured(v, f"{stem}/{i}", parents)
    elif isinstance(obj, dict):
        parts = []
        nested = []
        for key, value in obj.items():
            loc = stem + "/" + pointer(key)
            if isinstance(value, (dict, list)):
                nested.append((loc, value))
            else:
                part = field(loc, literal(value), key, loc)
                part["type"] = ("number" if isinstance(value, RawNumber) else "string" if isinstance(value, str) else "null" if value is None
                                else "boolean" if isinstance(value, bool) else "number")
                parts.append(part)
        if parts:
            yield unit("record", parts, parents)
        inherited = list(parents) + [p for p in parts if len(p["text"]) <= 160]
        for loc, item in nested:
            yield from structured(item, loc, inherited[-12:])
    else:
        yield unit("scalar", [dict(field(stem, literal(obj)), type="number" if isinstance(obj, RawNumber) else type(obj).__name__)], parents)


def deref(root, path):
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("use a JSON Pointer starting with /")
    for component in path[1:].split("/"):
        if re.search(r"~(?![01])", component):
            raise ValueError("invalid JSON Pointer escape")
        token = component.replace("~1", "/").replace("~0", "~")
        if isinstance(root, list):
            if not re.fullmatch("0|[1-9][0-9]*", token) or int(token) >= len(root):
                raise ValueError("bad array index "+token)
            root = root[int(token)]
        elif isinstance(root, dict) and token in root:
            root = root[token]
        else:
            raise ValueError("missing component "+token)
    return root


def records(text, lines, issues, focus=""):
    if not lines:
        doc = loads(text, True)
        yield from structured(deref(doc, focus) if focus else doc, focus)
        return
    for i, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            yield from structured(loads(line, True), f"L{i}#")
        except (ValueError, RecursionError) as err:
            issues.append(f"L{i}: {err}")


class WebText(HTMLParser):
    def __init__(self, issues):
        super().__init__()
        self.issues = issues
        self.spans = False
        self.hidden = 0
        self.blocks = []
        self.buf = []
        self.row = None
        self.header = None
        self.start = None

    def flush(self):
        if not self.buf:
            return
        value = "".join(self.buf).strip()
        label = f"L{self.start}/node{len(self.blocks)+1}"
        if self.row is not None:
            self.row.append((label + "/" + col(len(self.row)+1), value))
        elif value:
            self.blocks.append(unit("html", [field(label, value)]))
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden += 1
        if self.hidden:
            return
        if tag == "tr":
            if self.row is not None:
                self.issues.append("nested or unclosed HTML row, inspect grid")
            self.flush()
            self.row = []
        if tag == "table":
            self.header = None
            self.spans = False
        if tag in {"td", "th"} and any(k in ("rowspan", "colspan") and v != "1" for k,v in attrs):
            if not self.spans:
                self.issues.append("merged HTML cells, inspect source before using headers")
            self.spans = True
        if tag in {"td", "th"}:
            self.flush()
            self.start = self.getpos()[0]
            self.buf = [""]
        if tag in {"br", "p", "li", "div", "h1", "h2", "h3", "h4", "section", "article"}:
            if self.row is None:
                self.flush()
            else:
                self.buf.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden = max(0, self.hidden-1)
        if self.hidden:
            return
        if tag in {"td", "th", "tr"} or (self.row is None and tag in
                {"p", "li", "div", "h1", "h2", "h3", "h4", "section", "article", "title"}):
            self.flush()
        if tag == "tr" and self.row is not None:
            cells = self.row
            if self.header is None:
                self.header = cells
                self.blocks.append(unit("first-row", [field(a, v) for a, v in cells]))
            elif cells and (self.spans or len(cells) != len(self.header)):
                if not self.spans:
                    self.issues.append("HTML column count differs, inspect alignment")
                self.blocks.append(unit("row", [field(a, v) for a, v in cells]))
            elif cells:
                self.blocks.append(unit("row", [field(a, v, *self.header[i][::-1])
                    if i < len(self.header) else field(a, v) for i, (a, v) in enumerate(cells)]))
            self.row = None

    def handle_data(self, data):
        if self.hidden or (self.row is not None and not self.buf and not data.strip()):
            return
        if not self.buf:
            self.start = self.getpos()[0]
        self.buf.append(data)


def xml(z, name):
    return ET.fromstring(z.read(name))


def runs(el):
    separators = {"br": "\n", "cr": "\n", "tab": "\t"}
    parts = []
    for item in el.iter():
        tag = item.tag.split("}")[-1]
        if tag == "t":
            parts.append(item.text or "")
        elif tag in separators:
            parts.append(separators[tag])
    return "".join(parts)


def docx(z, issues):
    body = xml(z, "word/document.xml").find("{*}body")
    if body is None:
        raise ValueError("document body missing")
    p = t = 0
    for el in body:
        tag = el.tag.split("}")[-1]
        if tag == "p":
            p += 1
            txt = runs(el)
            if txt.strip():
                yield unit("paragraph", [field(f"P{p}", txt)])
        elif tag == "tbl":
            t += 1
            rows = []
            for r, row in enumerate(el.findall("{*}tr"), 1):
                at = f"T{t}/R{r}"
                cells = [(f"{at}/{col(k)}", "\n".join(runs(e) for e in cell.findall("{*}p")))
                         for k, cell in enumerate(row.findall("{*}tc"), 1)]
                rows.append((at, cells))
            if el.find(".//{*}gridSpan") is not None or el.find(".//{*}vMerge") is not None:
                issues.append(f"T{t}: merged cells, inspect heading and grid")
            yield from table(rows, issues)
    for kind in ("drawing", "del", "ins", "txbxContent", "footnoteReference", "oMath"):
        if body.find(".//{*}"+kind) is not None:
            issues.append(f"inspect {kind} in native document")


def sheets(z, issues):
    strings = []
    if "xl/sharedStrings.xml" in z.namelist():
        strings = [runs(item) for item in xml(z, "xl/sharedStrings.xml")]
    rels = {r.get("Id"): r.get("Target") for r in xml(z, "xl/_rels/workbook.xml.rels")
            if r.get("TargetMode") != "External"}
    for sheet in xml(z, "xl/workbook.xml").iterfind(".//{*}sheet"):
        label = sheet.get("name")
        if sheet.get("state", "visible") != "visible":
            issues.append(label + ": hidden sheet skipped")
            continue
        rid = next(v for k, v in sheet.attrib.items() if k.endswith("}id"))
        target = rels[rid]
        tree = xml(z, target.lstrip("/") if target.startswith("/") else "xl/"+target)
        header = None
        if tree.find(".//{*}mergeCell") is not None:
            issues.append(label + ": check merged cells")
        for row in tree.iterfind(".//{*}row"):
            if row.get("hidden") in ("1", "true"):
                issues.append(f"{label}!{row.get('r')}: hidden row skipped")
                continue
            cells = {}
            for el in row.findall("{*}c"):
                ref = el.attrib["r"]
                key = re.fullmatch(r"([A-Z]+)[0-9]+", ref)[1]
                value = el.findtext("{*}v", "")
                kind = el.get("t", "")
                if kind == "s":
                    value = strings[int(value)]
                elif kind == "inlineStr":
                    value = runs(el)
                if el.find("{*}f") is not None or kind == "e":
                    issues.append(f"{label}!{ref}: formula/error, verify cached value")
                cells[key] = (label+"!"+ref, value)
            if not any(value.strip() for _, value in cells.values()):
                continue
            if header is None:
                header = cells
                yield unit("first-row", [field(at, v) for at, v in cells.values()])
            else:
                yield unit("row", [field(at, v, *header.get(k, ("", ""))[::-1])
                                   for k, (at, v) in cells.items()])


def office(buf, kind, issues):
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        if sum(e.file_size for e in z.infolist()) > 160*1024*1024:
            raise ValueError("large Office package, inspect natively")
        if kind == "docx":
            yield from docx(z, issues)
        elif kind == "xlsx":
            yield from sheets(z, issues)
        else:
            for name in sorted(z.namelist()):
                slide = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
                if slide:
                    for n, p in enumerate(xml(z, name).iterfind(".//{*}p"), 1):
                        value = runs(p)
                        if value.strip():
                            yield unit("slide", [field(f"slide{slide[1]}.xml/P{n}", value)])


def pdf(buf, issues, info):
    try:
        import pypdf
    except ImportError:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        reader = fitz.open(stream=buf, filetype="pdf")
        if reader.needs_pass:
            raise ValueError("encrypted PDF")
        info["reader"] = "PyMuPDF " + fitz.VersionBind
        pages = reader
        extract = lambda page: page.get_text()
    else:
        reader = pypdf.PdfReader(io.BytesIO(buf))
        if reader.is_encrypted:
            raise ValueError("encrypted PDF")
        info["reader"] = "pypdf " + pypdf.__version__
        pages = reader.pages
        extract = lambda page: page.extract_text()
    for i in range(len(pages)):
        try:
            value = extract(pages[i]) or ""
            if not value.strip():
                issues.append(f"p{i+1}: no text, verify page image / authorized OCR")
            elif "\ufffd" in value:
                issues.append(f"p{i+1}: decoding loss, inspect page")
            yield from prose(value, issues, f"p{i+1}:")
        except Exception as exc:
            issues.append(f"p{i+1}: {type(exc).__name__}, inspect page")


PLAIN = set("txt text rst md markdown mdx org tex latex yml yaml xml toml log adoc srt fasta fa sdf".split())


def extract(buf, kind, info):
    issues = info["issues"]
    if not buf:
        issues.append("empty file")
        return
    if kind == "pdf":
        yield from pdf(buf, issues, info)
        return
    if kind in {"docx", "xlsx", "pptx"}:
        yield from office(buf, kind, issues)
        return
    if kind not in PLAIN | {"csv", "tsv", "json", "jsonl", "ndjson", "htm", "html", "bib", "ris"}:
        raise ValueError("unsupported format, inspect with authorized native reader")
    codec = info.get("encoding", "utf-8-sig")
    text = buf.decode(codec)
    if "\0" in text:
        raise ValueError("unexpected NUL, check encoding/file type")
    text.encode("utf-8")
    if kind in {"json", "jsonl", "ndjson"}:
        yield from records(text, kind != "json", issues, info.get("pointer", ""))
    elif kind in {"csv", "tsv"}:
        yield from table(delimited(text, "," if kind == "csv" else "\t"), issues)
    elif kind in {"html", "htm"}:
        parser = WebText(issues)
        parser.feed(text)
        parser.close()
        parser.flush()
        yield from (b for b in parser.blocks if b["parts"])
        if parser.row:
            issues.append("unfinished HTML table, inspect source")
    elif kind in {"bib", "ris"}:
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        starts = [0] + [i for i, v in enumerate(lines) if i and
                        re.match(r"^\s*(?:@\w+\s*[\(\{]|TY\s+- )", v)] + [len(lines)]
        for a, b in zip(starts, starts[1:]):
            if any(s.strip() for s in lines[a:b]):
                yield unit("entry", [field(f"L{a+1}-L{b}", "\n".join(lines[a:b]))])
    else:
        yield from prose(text, issues, markdown=kind in {"md", "markdown", "mdx"})
