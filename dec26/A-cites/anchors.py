"""Lossless locators for explicit local inputs. Standard library, PDF readers optional."""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

KEYS = {"id", "key", "ref_id", "source_id", "reference_id", "citation_id", "year", "version", "status",
        "state", "publication_status", "section", "page", "doi", "author", "title", "label", "name", "type",
        "date", "编号", "作者", "年份", "版本", "状态", "标题", "章节", "页码", "出处", "文献编号"}
BREAK = re.compile(r"""[。！？!?]+[”’"')）\]]*|[.][”’"')）\]]*(?=\s|$)|\n+""")
ABBR = re.compile(r"\b(?:figs?|eqs?|refs?|e\.g|i\.e|al|dr|mr|vs|no|p|pp|tab|supp|vol|st|ct)\.$", re.I)

TABLE = re.compile(r"(?i)\b(?:table|figure|fig|supplement|appendix|eq|scheme)\s+[A-Z]?\d+[a-z]?\.$")
BIB = re.compile(r"(?:references?|sources?|bibliography|refs?|citations?|studies|evidence|文献|参考文献|引文|来源)", re.I)
IDENT = ("ref_id", "source_id", "reference_id", "citation_id", "key", "id", "编号", "文献编号")


def sentences(text, pdf=False):
    start = 0
    for m in BREAK.finditer(text):
        if m[0] == "." and (ABBR.search(text[max(0, m.start() - 10):m.end()]) or TABLE.search(text[max(0, m.start() - 28):m.end()])):
            continue
        if pdf and m[0] == "\n" and text[start:m.start()].strip():
            continue
        end = m.end()
        a = start + len(text[start:end]) - len(text[start:end].lstrip())
        b = a + len(text[a:end].rstrip())
        if b > a:
            yield a, b
        start = end
    tail = text[start:]
    a = start + len(tail) - len(tail.lstrip())
    b = a + len(tail.lstrip().rstrip())
    if b > a:
        yield a, b


def unique(items):
    obj = {}
    for k, v in items:
        if k in obj:
            raise ValueError("duplicate JSON key: " + k)
        obj[k] = v
    return obj


def invalid_constant(token):
    raise ValueError("nonfinite JSON number: " + token)


def literal_json(text):
    # Preserve significant zeros, exponent notation and negative zero in source fields.
    return json.loads(text, parse_int=str, parse_float=str, object_pairs_hook=unique,
                      parse_constant=invalid_constant)


def pointer(k):
    return str(k).replace("~", "~0").replace("/", "~1")


def fields(obj, path="", info="", key="", container=False):
    if isinstance(obj, dict):
        tags = []
        if key and not container:
            for name in IDENT:
                if isinstance(obj.get(name), (str, int)):
                    key = str(obj[name])
                    break
        for k, v in obj.items():
            if k.lower() in KEYS and isinstance(v, (str, int, float)) and len(str(v)) <= 90:
                tags.append(f"{k}={v}")
        ctx = " | ".join(filter(None, [info, *tags]))
        for k, v in obj.items():
            if not path and k in ("case_id", "output_contract"):
                continue
            is_bib = bool(BIB.fullmatch(k))
            child = k if container else ("?" if is_bib else key)
            yield from fields(v, path + "/" + pointer(k), ctx, child, is_bib)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from fields(v, path + f"/{i}", info, key)
    elif obj is not None:
        yield path, obj if isinstance(obj, str) else json.dumps(obj), info, key


def pages(path):
    errors = []
    if shutil.which("pdftotext"):
        try:
            d = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path.resolve()), "-"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=75)
            parts = d.stdout.decode("utf-8").split("\f")
            if parts and not parts[-1].strip():
                parts.pop()
            if any(t.strip() for t in parts):
                return "pdftotext", parts, errors
            errors.append("pdftotext: empty")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            errors.append("pdftotext: " + type(exc).__name__)
    try:
        import fitz
        with fitz.open(str(path)) as doc:
            if doc.needs_pass:
                raise ValueError("locked")
            return "PyMuPDF", [page.get_text("text") for page in doc], errors
    except ModuleNotFoundError as exc:
        if exc.name != "fitz":
            errors.append("PyMuPDF: missing dependency")
    except Exception as exc:
        errors.append("PyMuPDF: " + type(exc).__name__)
    try:
        from pypdf import PdfReader
        return "pypdf", [page.extract_text() or "" for page in PdfReader(path).pages], errors
    except Exception as exc:
        errors.append("pypdf: " + type(exc).__name__)
    raise ValueError("PDF unavailable / encrypted / damaged. " + " | ".join(errors))


def read_one(path, doc, rows):
    raw = path.read_bytes()
    doc["sha256"] = hashlib.sha256(raw).hexdigest()
    def emit(at, body, info="", key="", pdf=False):
        line = 1
        prev = 0
        for a, b in sentences(body, pdf):
            line += body.count("\n", prev, a)
            prev = a
            rows.append(dict(id=len(rows) + 1, file=doc["file"], at=at, line=line,
                             start=a, end=b, text=body[a:b], info=info, key=key))
    if path.suffix.lower() == ".pdf" or raw.startswith(b"%PDF"):
        doc["via"], parts, notes = pages(path)
        doc["notes"].extend(notes)
        for i, t in enumerate(parts, 1):
            if len(t.strip()) < 12 or "\ufffd" in t:
                doc["notes"].append(f"p{i}: little or corrupt text, inspect image")
            emit(f"p{i}", t, pdf=True)
    else:
        text = raw.decode("utf-8-sig")
        if "\0" in text:
            raise ValueError("binary input")
        if path.suffix.lower() == ".json":
            doc["via"] = "json"
            obj = literal_json(text)
            if isinstance(obj, dict) and ("case_id" in obj or "output_contract" in obj):
                # Only the case metadata is interpreted with its declared JSON types.
                header = json.loads(text)
                for k in ("case_id", "output_contract"):
                    if k in header:
                        doc[k] = header[k]
                del header
            for at, body, ctx, key in fields(obj):
                emit(at, body, ctx, key)
        elif path.suffix.lower() in (".jsonl", ".ndjson"):
            doc["via"] = "jsonl"
            for i, line in enumerate(text.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    for at, body, ctx, key in fields(literal_json(line)):
                        emit(f"L{i}#{at}", body, ctx, key)
                except ValueError as exc:
                    doc["notes"].append(f"L{i}: skipped JSON line, {str(exc)[:120]}")
        else:
            doc["via"] = "utf8"
            emit("", text)
    if not rows:
        doc["notes"].append("no text rows")


def build(paths):
    data = {"files": [], "rows": []}
    for path in map(Path, paths):
        doc = {"file": f"F{len(data['files'])+1}", "name": path.name, "notes": []}
        data["files"].append(doc)
        rows = []
        try:
            read_one(path, doc, rows)
        except (OSError, ValueError, RecursionError) as exc:
            doc["error"] = type(exc).__name__ + ": " + str(exc)[:240]
            continue
        for r in rows:
            r["id"] = len(data["rows"]) + 1
            data["rows"].append(r)
        doc["count"] = len(rows)
    return data


def locate(row):
    return f"{row['file']}#{row['at']} L{row['line']}@{row['start']}:{row['end']}"


def pick(data, n):
    if not 1 <= n <= len(data["rows"]):
        raise ValueError(f"unknown row {n}")
    return data["rows"][n - 1]


def excerpt(data, n, a=0, b=None):
    """Get a location and verbatim slice, without copying text by hand."""
    row = pick(data, n)
    if b is None:
        b = len(row["text"])
    if not 0 <= a < b <= len(row["text"]):
        raise ValueError("slice outside row")
    part = row["text"][a:b]
    at = dict(row, start=row["start"] + a, end=row["start"] + b, line=row["line"] + row["text"][:a].count("\n"))
    return locate(at), part
