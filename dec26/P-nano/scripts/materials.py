"""Material indexing for the local JSON profile. Never download a source."""
import csv
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

VERSION = "1.0.0"
SUPPORTED = {".pdf", ".txt", ".md", ".json", ".csv", ".tsv"}
BIB = ("title", "authors", "year", "version", "doi", "journal", "publisher",
       "url", "pmid", "arxiv", "dataset", "source_id", "license", "date")
INLINE = ("paper", "papers", "document", "documents", "article", "articles", "materials",
          "material", "source_text", "passages", "paragraphs", "abstract", "sections",
          "full_text", "text", "excerpts", "sources", "tables", "figures")


def unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate JSON key {k!r}")
        obj[k] = v
    return obj


def invalid(value):
    raise ValueError("invalid JSON number " + value)


def read(path, lexical=False):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                      parse_float=str if lexical else float, parse_constant=invalid)


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8")


def digest(data):
    if not isinstance(data, bytes):
        data = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                          separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def escape(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def follow(obj, pointer):
    if pointer and not pointer.startswith("/"):
        raise ValueError("expected /path")
    for key in pointer.split("/")[1:]:
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, list):
            if not re.fullmatch(r"0|[1-9]\d*", key):
                raise ValueError("bad array index")
            obj = obj[int(key)]
        elif isinstance(obj, dict):
            obj = obj[key]
        else:
            raise ValueError("not a container")
    return obj


def problem(code, where, reason, action):
    return dict(kind=code, location=where, reason=reason, action=action)


def pdf_pages(path):
    try:
        import fitz
    except ImportError:
        if not shutil.which("pdftotext"):
            raise ValueError("No PDF text reader available")
        proc = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                              capture_output=True, timeout=75)
        if proc.returncode:
            raise ValueError("pdftotext could not read this PDF")
        pages = proc.stdout.decode().split("\f")
        if pages and not pages[-1].strip():
            pages.pop()
        for i, text in enumerate(pages, 1):
            yield i, text, "pdftotext -layout"
    else:
        with fitz.open(str(path)) as doc:
            if doc.needs_pass:
                raise PermissionError("Locked PDF")
            for page in doc:
                yield page.number + 1, page.get_text("text", sort=True), "PyMuPDF/" + fitz.VersionBind


def segments(text, at):
    """Contiguous, unnormalised spans. Work on decoded text, with universal newlines."""
    for m in re.finditer(r"(?m)^[^\n]*\S[^\n]*(?:\n(?![ \t]*(?:\n|$))[^\n]+)*", text):
        start, end = m.span()
        while start < end:
            stop = min(start + 1450, end)
            if stop < end:
                breaks = [text.rfind(s, start + 600, stop) for s in ("\n", "。", ". ", "；", "! ")]
                if max(breaks) >= 0:
                    stop = max(breaks) + 1
            if text[start:stop].strip():
                yield text[start:stop], dict(at, offset=start, line=text.count("\n", 0, start) + 1)
            start = stop


def scalars(data, ptr, context=None):
    if isinstance(data, dict):
        labels = {k: v for k, v in data.items() if k in (
            "page", "section", "paragraph_id", "figure", "table", "panel", "row", "column",
            "page_number", "id", "heading") and isinstance(v, (int, str)) and len(str(v)) <= 160}
        for k, v in data.items():
            yield from scalars(v, ptr + "/" + escape(k), {**(context or {}), **labels})
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from scalars(v, ptr + "/" + str(i), context)
    elif isinstance(data, (str, int)) and not isinstance(data, bool) and str(data).strip():
        at = {"pointer": ptr}
        if context:
            at["labels"] = context
        yield from segments(str(data), at)


def bibliography(data, ptr):
    """Keep supplied values, including multiple versions. Do not parse reference lists."""
    if not isinstance(data, dict):
        return {}
    fields = {}
    for sub in ("", "metadata", "bibliography"):
        obj = data.get(sub) if sub else data
        if not isinstance(obj, dict):
            continue
        for key in BIB:
            value = obj.get(key)
            if not (isinstance(value, (str, int)) and not isinstance(value, bool)
                    or key == "authors" and isinstance(value, list)):
                continue
            if not value or str(value).strip().casefold() in ("n/a", "unknown", "not_reported", "null"):
                continue
            pointer = ptr + ("/" + sub if sub else "") + "/" + key
            fields.setdefault(key, []).append({"value": value, "pointer": pointer})
    return fields


def default_picks(root, case):
    picks = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.name in ("task.md", "case.json"):
            continue
        if any(p.startswith(".") for p in path.relative_to(root).parts):
            continue
        picks.append(path.relative_to(root).as_posix())
    def material_path(item):
        if isinstance(item,str):
            path = item
        elif isinstance(item,dict) and set(item).issubset({"id","file","path","name","type","format","title","description","mime_type"}):
            path = item.get("file",item.get("path"))
        else:
            return
        if isinstance(path,str) and len(path)<380 and "\n" not in path and path.lower().endswith(tuple(SUPPORTED)):
            return path.removeprefix("/input/")
    for key in (*INLINE,"attachments","files"):
        v = case.get(key)
        items = v if isinstance(v,list) else [v]
        paths = [material_path(x) for x in items]
        for path in paths:
            if path and path not in picks:
                picks.append(path)
        if key in ("attachments","files") or all(paths):
            continue
        if isinstance(v, str) and (v in picks or v.removeprefix("/input/") in picks):
            continue
        if isinstance(v, list) and v and all(isinstance(o, dict) for o in v) and key in (
                "documents", "papers", "articles", "materials", "sources"):
            picks += [f"case.json#/{key}/{i}" for i in range(len(v)) if not paths[i]]
        elif isinstance(v, (str, list, dict)) and v:
            picks.append("case.json#/" + key)
    return picks


def index(root, picks=None):
    root = root.resolve()
    issues, sources, units = [], {}, {}
    case_path = root / "case.json"
    try:
        if not case_path.resolve().is_relative_to(root):
            raise ValueError("case outside input")
        case = read(case_path)
        if not isinstance(case, dict):
            raise ValueError("case must be an object")
    except (ValueError, OSError) as exc:
        case = {}
        issues.append(problem("missing" if isinstance(exc, OSError) else "parse_error", "case.json",
                              type(exc).__name__, "Provide a valid UTF-8 case manifest."))
    case_id = case.get("case_id", case.get("id"))
    if isinstance(case_id, bool) or not isinstance(case_id, (str, int)) or not str(case_id).strip():
        case_id = ""
        issues.append(problem("missing_id", "case.json", "No case identifier", "Obtain the input identifier."))
    if not (root / "task.md").is_file():
        issues.append(problem("missing", "task.md", "No task file", "Confirm the requested scope from case.json."))
    picks = default_picks(root, case) if picks is None else picks
    if not isinstance(picks, list) or not all(isinstance(v, str) for v in picks):
        raise ValueError("pick must be an array of file or file#/pointer strings")
    cache, fingerprints = {}, {}
    questions = case.get("questions", [])
    question_ids = []
    if isinstance(questions,list):
        for q in questions:
            if not isinstance(q,dict):
                continue
            ident = q.get("question_id", q.get("id"))
            if type(ident) in (int,str) and str(ident).strip():
                question_ids.append(str(ident))
    for control in ("case.json", "task.md"):
        if (root / control).is_file() and (root / control).resolve().is_relative_to(root):
            fingerprints[control] = digest((root / control).read_bytes())
    for n, spec in enumerate(dict.fromkeys(picks), 1):
        name, _, ptr = spec.partition("#")
        rel = Path(name)
        if name.startswith("/input/"):
            rel = Path(name[7:])
        path = (root / rel).resolve()
        sid = f"S{n}"
        if not path.is_relative_to(root) or not path.is_file():
            issues.append(problem("missing", spec, "Not a local input file", "Check the material path."))
            continue
        name = path.relative_to(root).as_posix()
        ext = path.suffix.lower()
        if ext not in SUPPORTED or (ptr and ext != ".json"):
            issues.append(problem("unsupported", spec, "No reader for this selection",
                                  "Read the original manually or supply a labelled text layer."))
            continue
        count = 0
        def add(text, loc):
            nonlocal count
            count += 1
            units[f"{sid}.{count}"] = dict(source_id=sid, locator=loc, text=text)
        try:
            if name not in fingerprints:
                fingerprints[name] = digest(path.read_bytes())
            rec = dict(source_id=sid, file=name, root=ptr, sha256=fingerprints[name], metadata={})
            sources[sid] = rec
            if ext == ".json":
                if name not in cache:
                    cache[name] = read(path, lexical=True)
                data = follow(cache[name], ptr)
                rec["metadata"] = bibliography(data, ptr)
                for text, loc in scalars(data, ptr):
                    add(text, loc)
            elif ext in (".csv", ".tsv"):
                with path.open(encoding="utf-8-sig", newline="") as fp:
                    rows = csv.reader(fp, delimiter="," if ext == ".csv" else "\t", strict=True)
                    for row, cells in enumerate(rows, 1):
                        for col, cell in enumerate(cells, 1):
                            if cell.strip():
                                add(cell, dict(row=row, column=col, line_end=rows.line_num))
            elif ext == ".pdf":
                for page, body, reader in pdf_pages(path):
                    rec["reader"] = reader
                    if not body.strip():
                        issues.append(problem("no_text", f"{name} p.{page}", "Empty PDF text layer",
                                              "Inspect the page image, verify any OCR manually."))
                    for text, loc in segments(body, {"page": page}):
                        add(text, loc)
            else:
                for text, loc in segments(path.read_text(encoding="utf-8-sig"), {}):
                    add(text, loc)
            if count == 0:
                issues.append(problem("no_content", spec, "No readable units", "Check selection and text layer."))
        except PermissionError:
            issues.append(problem("inaccessible", spec, "Locked source or access denied",
                                  "Request an authorised readable copy."))
        except (OSError, ValueError, IndexError, KeyError, csv.Error, RuntimeError,
                subprocess.SubprocessError) as exc:
            issues.append(problem("parse_error", spec, type(exc).__name__ + " while reading source",
                                  "Check the format, pointer and local reader."))
    if not picks:
        issues.append(problem("missing", "input", "No material selected",
                              "Select the paper or a specific case.json#/pointer."))
    snapshot = digest([fingerprints, picks, units])
    return dict(case_id=case_id, case_keys=list(case), question_ids=question_ids, contract=case.get("output_contract", {}),
                pick=picks, snapshot=snapshot, sources=sources, units=units, issues=issues)


def locate(ref, idx):
    if not isinstance(ref, list) or not 2 <= len(ref) <= 4:
        raise ValueError("use [unit, exact quote, optional role, optional start]")
    uid, quote = ref[:2]
    role = ref[2] if len(ref) > 2 else "supports"
    if role not in ("supports", "opposes", "context", "header", "caption", "metadata"):
        raise ValueError("unknown role")
    if not isinstance(uid, str) or uid not in idx["units"]:
        raise ValueError("unknown unit")
    unit = idx["units"][uid]
    text = unit["text"]
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("empty quote")
    if len(ref) == 4:
        start = ref[3]
        if type(start) is not int or start < 0 or not text.startswith(quote, start):
            raise ValueError("offset mismatch")
    else:
        start = text.find(quote)
        if start < 0:
            raise ValueError("quote absent from specified unit")
        if text.find(quote, start + 1) >= 0:
            raise ValueError("ambiguous quote: give 0-based start")
    sid = unit["source_id"]
    loc = dict(unit["locator"], file=idx["sources"][sid]["file"], unit=uid,
               span=[start, start + len(quote)])
    return dict(source_id=sid, quote=quote, role=role, locator=loc)
