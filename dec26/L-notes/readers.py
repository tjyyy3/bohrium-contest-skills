"""Transient text units, native marks and coverage gaps. No network or OCR."""
import csv
import io
import json
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

from contract import parse


def text(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    return str(value)


def clean(data):
    return {k: v for k, v in data.items() if v is not None and v != "" and v != [] and v != {}}


class Reading:
    def __init__(self):
        self.units = []
        self.marks = []
        self.gaps = []
        self.meta = {}

    def unit(self, at, body):
        if body.strip():
            self.units.append((at, body))

    def mark(self, at, kind, **fields):
        self.marks.append(clean(dict(at=at, kind=kind, **fields)))

    def gap(self, reason, action, **where):
        self.gaps.append(dict(reason=reason, action=action, **where))


def plain(out, body):
    number = 1
    line = 0
    for block in body.split("\f"):
        for local, value in enumerate(block.splitlines(), 1):
            line += 1
            at = {"page": number, "line": local} if "\f" in body else {"line": line}
            out.unit(at, value)
            for m in re.finditer(r"==(.+?)==", value):
                out.mark(dict(at, column=m.start(1)+1), "highlight", quote=m[1], embedded=True)
            match = re.match(r"^\s*(>|(?:[-*] )?\[ \]|批注[:：]|[Nn]ote:|疑问[:：])\s*(.+)", value)
            if match:
                if match[1] == ">":
                    out.mark(at, "blockquote", quote=match[2])
                else:
                    out.mark(at, "note", comment=match[2])
        number += 1


FIELDS = {
    "id": "annotation_id|mark_id|note_id|id|批注id|编号",
    "source": "source|source_file|file_path|document_id|doc_id|document|file|path|ref|url|来源|文件|文献",
    "quote": "quote|verbatim_quote|excerpt|selection|selected_text|highlighted_text|original|原文|选文|摘录|引文",
    "comment": "comment|commentary|reader_commentary|annotation|note|memo|thought|批注|评论|备注|笔记",
    "kind": "annotation_type|type|kind|mark_type|类型",
    "color": "color|colour|highlight_color|颜色",
    "tags": "tags|tag|labels|keywords|标签",
    "page": "page|page_no|page_number|页|页码",
    "paragraph": "paragraph|para|段落",
    "line": "line|line_no|行号",
    "box": "bbox|rect|coordinates|position|坐标",
    "date": "date|created_at|timestamp|created|time|日期|时间",
    "author": "author|user|creator|作者",
    "version": "version|revision|版本",
    "confidence": "confidence|ocr_confidence|置信度",
    "entity": "entity|entities|实体",
    "topic": "topic|subject|主题",
    "locator": "locator|anchor|section|location|定位",
    "unclassified": "text|body|内容",
}


def key(label):
    return re.sub(r"[\s_-]+", "", label).casefold()


def pick(obj, path):
    if path in obj:
        return obj[path]
    for part in path.strip("/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def structured(out, body, suffix, mapping):
    headers = set()
    used = set()
    if not isinstance(mapping, dict) or not all(isinstance(v, str) and v for v in mapping.values()):
        raise ValueError("expected field mapping from target to source key")
    unknown = set(mapping) - set(FIELDS)
    if unknown:
        raise ValueError("unknown target fields " + ", ".join(sorted(unknown)))

    def row(at, record):
        headers.update(record)
        if len(set(map(key, record))) != len(record) and not mapping:
            out.gap("ambiguous normalized keys", "map exact keys with fields", at=at)
            return
        if mapping and not any(pick(record, v) is not None for v in mapping.values()):
            return
        raw = {key(k): k for k in record if k not in mapping.values()}
        values = {}
        for name, labels in FIELDS.items():
            keys = ([mapping[name]] if name in mapping else
                    [raw[key(x)] for x in labels.split("|") if key(x) in raw])
            if len(keys) > 1 and len({text(record[k]) for k in keys if record[k]}) > 1:
                out.gap("multiple columns for " + name, "choose one with fields", at=at, columns=keys)
                continue
            for k in keys:
                val = pick(record, k)
                if val is not None:
                    used.add(name)
                if isinstance(val, list) and name not in {"box", "tags", "entity"}:
                    continue
                if val is not None and val != "" and not isinstance(val, dict):
                    values[name] = val if name in {"box", "tags", "entity"} else text(val)
                    break
        kind = values.pop("kind", "annotation")
        if "unclassified" in values:
            if not (kind.casefold() in {"highlight", "ink", "note", "comment", "sticky_note", "underline",
                                         "margin", "handwritten", "批注", "手写", "高亮"}
                    or mapping or "comment" in values or "quote" in values):
                return
            out.gap("text role unknown", "map original text as quote or comment only with evidence", at=at)
        if not ("comment" in values or "quote" in values or "unclassified" in values or
                ("source" in values and kind.casefold() in {"highlight", "ink", "underline", "手写", "高亮"})):
            if mapping:
                out.gap("no quote or comment", "inspect row, add field mapping if needed", at=at)
            return
        if "tags" in values and isinstance(values["tags"], str):
            values["tags"] = [s.strip() for s in re.split("[|,;，；]", values["tags"]) if s.strip()]
        out.mark(at, kind, **values)

    def walk(data, path, origin):
        if isinstance(data, dict):
            at = dict(origin, pointer=path)
            row(at, data)
            pairs = data.items()
        elif isinstance(data, list):
            pairs = enumerate(data)
        else:
            out.unit(dict(origin, pointer=path), text(data))
            return
        for k, v in pairs:
            walk(v, path + "/" + str(k).replace("~", "~0").replace("/", "~1"), origin)

    if suffix in {".csv", ".tsv"}:
        table = csv.reader(io.StringIO(body, newline=""), delimiter="\t" if suffix == ".tsv" else ",", strict=True)
        header = next(table, [])
        if len(set(map(key, header))) != len(header):
            out.gap("duplicate column name", "disambiguate by column number before using rows")
            return
        for n, record in enumerate(table, 1):
            at = {"row": n, "end_line": table.line_num}
            if len(record) != len(header):
                out.gap("column count", "inspect delimiters", at=at)
                continue
            values = dict(zip(header, record))
            row(at, values)
            for k, val in values.items():
                out.unit(dict(at, field=k), val)
    elif suffix == ".json":
        walk(parse(body), "", {})
    else:
        for i, value in enumerate(body.splitlines(), 1):
            if not value.strip():
                continue
            try:
                walk(parse(value), "", {"line": i})
            except ValueError:
                out.gap("invalid JSON line", "repair a copy of this line", line=i)
    out.meta["fields"] = sorted(headers)[:60]
    for name in sorted(set(mapping) - used):
        out.gap("unseen field: " + mapping[name], "check original keys and nesting")


class Clip(HTMLParser):
    blocks = {"p", "li", "blockquote", "td", "tr", "div", "br", "section",
              "article", "h1", "h2", "h3", "h4", "h5", "h6", "pre"}

    def __init__(self, out):
        super().__init__(convert_charrefs=True)
        self.out = out
        self.hide = 0
        self.in_title = False
        self.active = []
        self.buf = []
        self.start = 1
        self.n = 0

    def flush(self):
        content = "".join(self.buf)
        if content.strip():
            self.n += 1
            self.out.unit({"paragraph": self.n, "html_line": self.start}, content)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "template"}:
            self.hide += 1
        if self.hide:
            return
        a = dict(attrs)
        if tag in self.blocks:
            self.flush()
        if tag == "title":
            self.in_title = True
            self.out.meta["title"] = ""
        if tag == "link" and a.get("rel") == "canonical":
            self.out.meta["declared_url"] = a.get("href", "")
        if tag in {"mark", "u", "ins", "del"} or a.get("data-note") or a.get("data-annotation"):
            y, x = self.getpos()
            where = clean({"html_line": y, "column": x+1, "element_id": a.get("id")})
            self.active.append((tag, where, a, []))

    def handle_data(self, data):
        if self.hide:
            return
        if self.in_title:
            self.out.meta["title"] += data.strip()
            return
        if not self.buf:
            self.start = self.getpos()[0]
        self.buf.append(data)
        for _, _, _, buf in self.active:
            buf.append(data)

    def handle_endtag(self, tag):
        if tag in {"style", "script", "template"}:
            self.hide = max(0, self.hide - 1)
            return
        if self.hide:
            return
        if tag == "title":
            self.in_title = False
        if tag in self.blocks or tag == "title":
            self.flush()
        for i in reversed(range(len(self.active))):
            if self.active[i][0] == tag:
                _, where, a, buf = self.active.pop(i)
                color = re.search(r"background(?:-color)?\s*:\s*([^;]+)", a.get("style") or "", re.I)
                self.out.mark(where, {"mark": "highlight", "u": "underline"}.get(tag, tag),
                              quote="".join(buf), embedded=True, comment=a.get("data-note") or a.get("data-annotation"),
                              color=a.get("data-color") or (color[1] if color else ""))
                break

    def close(self):
        super().close()
        self.flush()
        for _, where, _, _ in self.active:
            self.out.gap("unclosed mark", "inspect HTML", at=where)


def word(out, path):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read("word/document.xml"))
        comments = {}
        if "word/comments.xml" in z.namelist():
            for c in ET.fromstring(z.read("word/comments.xml")).iter(ns+"comment"):
                comments[c.get(ns+"id")] = clean({
                    "author": c.get(ns+"author"), "date": c.get(ns+"date"),
                    "comment": "\n".join("".join(t.text or "" for t in p.iter(ns+"t"))
                                         for p in c.iter(ns+"p"))})
        if "docProps/core.xml" in z.namelist():
            for elem in ET.fromstring(z.read("docProps/core.xml")):
                if elem.text:
                    out.meta[elem.tag.split("}")[-1]] = elem.text
        if any(k.startswith(("word/footnotes", "word/header", "word/endnotes", "word/footer")) for k in z.namelist()):
            out.gap("outside document body", "check notes, headers and footers separately")
    open_ranges = {}
    seen = set()
    for i, paragraph in enumerate(doc.iter(ns+"p"), 1):
        value = ""
        for elem in paragraph.iter():
            cid = elem.get(ns+"id")
            at = {"paragraph": i, "column": len(value)+1}
            if elem.tag == ns+"commentRangeStart":
                open_ranges[cid] = (at, [])
            elif elem.tag == ns+"commentRangeEnd":
                if cid in open_ranges:
                    start, parts = open_ranges.pop(cid)
                    start.update(end_paragraph=i, end_column_exclusive=len(value)+1)
                    out.mark(start, "word_comment", id=cid, quote="".join(parts), embedded=True,
                             **comments.get(cid, {}))
                    seen.add(cid)
                    if cid not in comments:
                        out.gap("missing comment body", "inspect comments.xml", id=cid)
                else:
                    out.gap("unpaired range end", "inspect document.xml", id=cid)
            elif elem.tag == ns+"r":
                run = "".join((item.text or "") if item.tag == ns+"t" else
                              "\t" if item.tag == ns+"tab" else "\n" if item.tag == ns+"br" else ""
                              for item in elem)
                if not run:
                    continue
                for prop, kind in [("highlight", "highlight"), ("u", "underline")]:
                    node = elem.find(ns+"rPr/"+ns+prop)
                    if node is not None and node.get(ns+"val") not in ("none", "0", "false"):
                        color = node.get(ns+"val" if prop == "highlight" else ns+"color")
                        out.mark(at.copy(), kind, quote=run, color=color, embedded=True)
                value += run
                for _, parts in open_ranges.values():
                    parts.append(run)
        out.unit({"paragraph": i}, value)
        for _, parts in open_ranges.values():
            parts.append("\n")
    for cid in sorted(set(comments)-seen):
        out.mark({"comment_id": cid}, "unanchored_comment", id=cid, **comments[cid])
        out.gap("unresolved Word range", "inspect reference in document.xml", id=cid)
    if open_ranges or any(e.tag in {ns+"del", ns+"ins", ns+"txbxContent"} for e in doc.iter()):
        out.gap("open range, tracked edit or textbox", "verify Word layout and revision view")


def coords(points):
    return [round(float(p), 3) for p in points]


def inside(x, y, quad):
    # PDF QuadPoints order after conversion by PyMuPDF: UL, UR, LL, LR.
    loop = [quad[k] for k in (0, 1, 3, 2, 0)]
    sides = [(x-a[0])*(b[1]-a[1]) - (y-a[1])*(b[0]-a[0]) for a, b in zip(loop, loop[1:])]
    return min(sides) >= -0.001 or max(sides) <= 0.001


def pdf(out, path):
    try:
        import fitz
    except ImportError:
        try:
            from pypdf import PdfReader
        except ImportError:
            out.gap("PDF annotations not read", "install PyMuPDF or inspect in viewer")
            if not shutil.which("pdftotext"):
                out.gap("no PDF text reader", "use authorized viewer or exported annotations")
                return
            data = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                  capture_output=True, check=True, timeout=45)
            out.meta["engine"] = "pdftotext"
            for number, value in enumerate(data.stdout.decode("utf8").removesuffix("\f").split("\f"), 1):
                if not value.strip():
                    out.gap("no selectable text", "inspect image or request verified OCR", page=number)
                for line, s in enumerate(value.splitlines(), 1):
                    out.unit({"page": number, "line": line}, s)
            return
        reader = PdfReader(path)
        out.meta["engine"] = "pypdf"
        if reader.is_encrypted:
            out.gap("encrypted", "request an authorized readable copy")
            return
        out.meta["pages"] = len(reader.pages)
        out.gap("pypdf layout unverified", "inspect selection quads and columns before quoting")
        for n, p in enumerate(reader.pages, 1):
            for index, ref in enumerate(p.get("/Annots", []) or [], 1):
                a = ref.get_object()
                kind = text(a.get("/Subtype")).lstrip("/")
                if kind in {"Link", "Widget", "Popup"}:
                    continue
                at = clean({"page": n, "item": index, "xref": getattr(ref, "idnum", None),
                            "box": coords(a.get("/Rect", [])), "quad_points": coords(a.get("/QuadPoints", [])),
                            "units": "raw PDF user space", "rotation": p.rotation})
                out.mark(at, kind or "annotation", color=coords(a.get("/C", [])),
                         comment=text(a.get("/Contents")), author=text(a.get("/T")),
                         date=text(a.get("/M")), id=text(a.get("/NM")))
            try:
                value = p.extract_text()
            except Exception as error:
                out.gap(type(error).__name__, "inspect page content stream", page=n)
                continue
            if not value.strip():
                out.gap("no selectable text", "inspect image or request verified OCR", page=n)
            for line, s in enumerate(value.splitlines(), 1):
                out.unit({"page": n, "line": line}, s)
        return

    with fitz.open(path) as doc:
        out.meta.update(engine="PyMuPDF "+fitz.VersionBind, pages=len(doc))
        if doc.needs_pass:
            out.gap("encrypted", "request an authorized readable copy")
            return
        out.meta.update(clean(doc.metadata or {}))
        if doc.is_repaired:
            out.gap("repaired PDF during open", "check page tree and annotations")
        for p in doc:
            orig = clean(dict(page=p.number+1, label=p.get_label()))
            data = p.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
            lines = []
            for block in data["blocks"]:
                for line in block.get("lines", []):
                    chars = [c for span in line["spans"] for c in span["chars"]]
                    seq = []
                    for c in chars:
                        x, y, a, b = c["bbox"]
                        seq.append(((x+a)*0.5, (y+b)*0.5, c["c"]))
                    lines.append(seq)
                    out.unit(dict(orig, line=len(lines), box=coords(line["bbox"])), "".join(c[2] for c in seq))
            if not any(char[2].strip() for line in lines for char in line):
                out.gap("no selectable text", "inspect image or request verified OCR", **orig)
            for mark in p.annots() or ():
                kind = mark.type[1]
                at = dict(orig, xref=mark.xref, box=coords(mark.rect), rotation=p.rotation,
                          cropbox=coords(p.cropbox), units="unrotated MuPDF points")
                color = mark.colors.get("stroke") or []
                rgb = "#" + "".join(f"{round(255*c):02x}" for c in color) if len(color) == 3 else ""
                info = mark.info
                parts = []
                if kind in {"Highlight", "Underline", "Squiggly", "StrikeOut"}:
                    vertices = mark.vertices or []
                    at["quads"] = []
                    for j in range(0, len(vertices)-3, 4):
                        quad = vertices[j:j+4]
                        at["quads"].append([coords(x) for x in quad])
                        pieces = []
                        for n, seq in enumerate(lines, 1):
                            frag = "".join(c for x, y, c in seq if inside(x, y, quad))
                            if frag.strip():
                                pieces.append({"line": n, "text": frag})
                        parts.append(pieces)
                    if not parts or not all(parts):
                        out.gap("incomplete quad", "inspect original selection", **orig, xref=mark.xref)
                if kind == "Ink":
                    out.gap("ink not transcribed", "verify strokes on source page", **orig, xref=mark.xref)
                out.mark(at, kind, quote="\n".join(v["text"] for part in parts for v in part),
                         embedded=bool(parts) and all(parts), fragments=parts, color=rgb or color,
                         comment=info.get("content"), author=info.get("title"),
                         date=info.get("creationDate"), id=info.get("id"))


def read(path, mapping=None):
    out = Reading()
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            pdf(out, path)
        elif suffix == ".docx":
            word(out, path)
        elif suffix in {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".txt", ".md", ".markdown",
                        ".rst", ".tex", ".html", ".htm", ".yaml", ".yml", ".bib", ".ris"}:
            body = path.read_text(encoding="utf-8-sig")
            if suffix in {".json", ".jsonl", ".ndjson", ".csv", ".tsv"}:
                structured(out, body, suffix, mapping or {})
            elif suffix in {".html", ".htm"}:
                parser = Clip(out)
                parser.feed(body)
                parser.close()
            else:
                plain(out, body)
        else:
            out.gap("inventory only", "use the appropriate local reader")
    except Exception as error:
        reason = type(error).__name__
        if isinstance(error, ValueError) and str(error).startswith(("duplicate JSON key", "non-finite number")):
            reason = "ambiguous or non-finite JSON"
        if isinstance(error, ValueError) and str(error).startswith(("unknown target fields", "expected field mapping")):
            reason = str(error)
        out.gap(reason, "check format, encoding, mapping and read permission; retry on a copy")
    return out
