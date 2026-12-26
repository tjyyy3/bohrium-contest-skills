"""Local, copy-only research shelf. Python 3.10+."""
import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import unicodedata as ud
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

VERSION = "1.0"
META = ("title", "author", "year", "venue", "doi")
FIELDS = {
    "title": "title|题名|标题|篇名",
    "author": "authors?|creator|作者|责任者",
    "year": "year|publication year|published|出版年|年份|发表时间",
    "venue": "journal|booktitle|venue|期刊|刊名|会议名",
    "doi": "doi|digital object identifier",
    "parent_doi": "parent doi|related doi|主文doi|关联doi",
    "type": "type|document type|文献类型|类型|类别",
    "version": "version|edition|版本|版次",
    "tags": "keywords?|tags?|关键词|关键字|标签",
}
LABEL = {k: re.compile(r"^(?:" + v + r")\s*[:：=]\s*(.+)", re.I) for k, v in FIELDS.items()}
KINDS = {
    "supplement": r"\bsupplement(?:al|ary)?\b|supporting information|补充材料|增补材料|附录",
    "correction": r"\berratum\b|\bcorrigendum\b|^correction\b|勘误|更正声明",
    "preprint": r"\bpre[- ]?print\b|预印本",
    "protocol": r"^(study |experimental )?protocol$|实验方案",
    "conference": r"conference|proceedings|会议论文",
    "thesis": r"thesis|dissertation|学位论文|博士论文|硕士论文",
    "dataset": r"\bdata ?set\b|数据集",
    "article": r"^article$|journal article|journal paper|research article|version of record|期刊论文|正式发表版",
    "report": r"technical report|技术报告",
    "note": r"^notes?$|备忘录|笔记",
}
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)


def digest(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def compact(s):
    return " ".join(ud.normalize("NFKC", s).casefold().split())


def ptr(s):
    return str(s).replace("~", "~0").replace("/", "~1")


def leaves(obj, loc="#"):
    if isinstance(obj, (list, dict)):
        for k, v in (enumerate(obj) if isinstance(obj, list) else obj.items()):
            yield from leaves(v, loc + "/" + ptr(k))
    else:
        yield loc, obj


def pdf_pages(path):
    try:
        import pymupdf
    except ImportError:
        try:
            from pypdf import PdfReader
        except ImportError:
            if not shutil.which("pdftotext"):
                raise ValueError("no_pdf_reader")
            proc = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                                  capture_output=True, timeout=40)
            if proc.returncode:
                raise ValueError("encrypted" if b"pass" in proc.stderr.lower() else "pdf_error")
            yield from proc.stdout.decode("utf-8").rstrip("\f").split("\f")
        else:
            doc = PdfReader(path)
            if doc.is_encrypted:
                raise ValueError("encrypted")
            for page in doc.pages:
                yield page.extract_text() or ""
    else:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise ValueError("encrypted")
            for page in doc:
                yield page.get_text()


def read_lines(path):
    """Return source format and addressable text. Never run embedded content."""
    ext = path.suffix.lower().lstrip(".")
    with path.open("rb") as f:
        start = f.read(1024)
    if b"%PDF-" in start or ext == "pdf":
        if b"%PDF-" not in start:
            raise ValueError("bad_pdf_header")
        lines = [(f"p{p}:L{i}", s) for p, page in enumerate(pdf_pages(path), 1)
                 for i, s in enumerate(page.splitlines(), 1) if s.strip()]
        if not lines:
            raise ValueError("no_pdf_text")
        return "pdf", lines
    if ext == "docx":
        with zipfile.ZipFile(path) as z:
            doc = ET.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return ext, [(f"para{i}", "".join(t.text or "" for t in p.iter(ns + "t")))
                     for i, p in enumerate(doc.iter(ns + "p"), 1)]
    if ext not in ("txt", "md", "markdown", "csv", "tsv", "rst", "tex", "bib", "ris",
                   "json", "jsonl", "yaml", "yml", "text", ""):
        raise ValueError("unsupported")
    if path.stat().st_size > 16_000_000:
        raise ValueError("large_text")
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    if "\0" in text or "\ufffd" in text:
        raise ValueError("check_encoding")
    if ext == "json":
        return ext, [(loc, loc.rsplit("/", 1)[-1] + ": " + str(s))
                     for loc, s in leaves(json.loads(text)) if s is not None]
    return ext or "text", [(f"L{i}", s) for i, s in enumerate(text.splitlines(), 1) if s.strip()]


def extract(path, row):
    fmt, lines = read_lines(path)
    row["format"] = fmt
    if not any(s.strip() for _, s in lines):
        raise ValueError("no_text")
    evidence = row["evidence"]
    meta = row["meta"]
    flags = row["issues"]
    def add(field, loc, value):
        if value and not any(value == x[1] for x in evidence[field]):
            evidence[field].append([loc, value])

    if fmt in ("bib", "ris"):
        entries = [loc for loc, line in lines if re.match(r"^\s*(?:@\w+\s*[({]|TY\s+-)", line)]
        if entries:
            add("kind", entries[0], "bibliography")
            row["entry_markers"] = len(entries)
    if fmt in ("csv", "tsv"):
        sep = "," if fmt == "csv" else "\t"
        widths = [len(next(csv.reader([s], delimiter=sep))) for _, s in lines[:5]]
        if len(widths) >= 2 and min(widths) > 1 and len(set(widths)) == 1:
            add("kind", lines[0][0], "table")
            add("header", lines[0][0], lines[0][1][:180])
        else:
            flags.append("check_table")
    for i, (loc, raw) in enumerate(lines[:50]):
        if (fmt == "pdf" and not loc.startswith("p1:")) or fmt in ("csv", "tsv") or row.get("entry_markers", 0) > 1:
            break
        if fmt == "json":
            key = re.sub(r"^#/(?:metadata/)?", "", loc, flags=re.I)
            if "/" in key:
                if re.fullmatch(r"(?:authors?|作者)/\d+", key, re.I):
                    add("author_item", loc, raw.split(": ", 1)[1])
                    continue
                if not re.fullmatch(r"(?:keywords?|tags?|关键词|标签)/\d+", key, re.I):
                    continue
                raw = key.split("/")[0] + ": " + raw.split(": ", 1)[1]
        s = raw.strip().strip("*").replace("**", "").strip()
        if re.match(r"^(?:#{1,6}\s*)?(?:\d+[.、]?\s*)?(references|bibliography|参考文献)\b", s, re.I):
            break
        for field, pattern in LABEL.items():
            m = pattern.match(s)
            if not m:
                continue
            value = m[1].strip(" \t,{}\"")
            if compact(value) in {"", "n/a", "na", "none", "null", "unknown", "未知", "未提供", "-", "?"}:
                flags.append("missing:" + field)
            elif field in ("type", "version") and re.search(
                    r"[?？]|\b(no|not|possibly|possible|unclear|unverified|maybe|unknown|draft of|isn't)\b|"
                    r"可能|疑似|待核|尚未|不是|并非|^非|未确认|无法判断", value, re.I):
                flags.append("check_" + field)
                add("raw_" + field, loc, value)
            elif field == "tags":
                for tag in re.split(r"[;,，；、|]", value):
                    add(field, loc, tag.strip())
            elif field in {"doi", "parent_doi"}:
                match = DOI.fullmatch(re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I))
                if match:
                    add(field, loc, match[0].lower())
                else:
                    flags.append("check_" + field)
                    add("raw_" + field, loc, value)
            elif field == "year" and not re.fullmatch(r"(?:1[5-9]|20)\d\d", value):
                flags.append("check_year")
                add("raw_year", loc, value)
            else:
                add(field, loc, value)
            break
        else:
            if re.match(r"^#\s+\S", s) and i < 3 and fmt in ("md", "markdown"):
                add("title", loc, s[2:].strip())
            elif i < 6 and re.fullmatch(r"https?://(?:dx\.)?doi\.org/\S+", s, re.I) and DOI.search(s):
                add("doi", loc, DOI.search(s)[0].lower())
            elif i < 5 and re.fullmatch(r"(preprint|version of record|accepted manuscript|"
                                        r"supplementary (information|material[s]?)|预印本|补充材料)", s, re.I):
                add("version", loc, s)
    if evidence.get("author_item"):
        people = evidence["author_item"]
        add("author", people[0][0].rsplit("/", 1)[0], " / ".join(v for _, v in people))
    for field in ("type", "version"):
        for loc, value in evidence.get(field, []):
            for k, pat in KINDS.items():
                if re.search(pat, value, re.I):
                    add("kind", loc, k)
    for field in (*META, "kind", "version", "parent_doi", "type"):
        values = evidence.get(field, [])
        if len(values) == 1:
            meta[field] = values[0][1]
        if len(values) > 1:
            flags.append("conflict:" + field)
    meta["tags"] = [v for _, v in evidence.get("tags", [])]
    row["sample"] = [[loc, s.strip()[:145]] for loc, s in lines[:3]]
    row["text"] = "ok"


def relative(s):
    p = PurePosixPath(s.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or ":" in str(p):
        raise ValueError(f"unsafe relative path {s!r}")
    return p.as_posix()


def inventory(root, scopes):
    rows, dirs = {}, {}
    def visit(path):
        name = path.relative_to(root).as_posix()
        if name in rows or name in dirs or name in ("case.json", "task.md"):
            return
        info = {"source": name}
        try:
            if path.is_symlink():
                info["problem"] = "symlink_skipped"
            else:
                st = path.stat()
                info["mode"] = oct(st.st_mode & 0o777)
                if path.is_dir():
                    dirs[name] = info
                    for child in sorted(path.iterdir()):
                        visit(child)
                    return
                if path.is_file():
                    info["bytes"] = st.st_size
                    info["sha256"] = digest(path)
                    info["read"] = True
                else:
                    info["problem"] = "not_regular"
        except OSError as e:
            info["problem"] = type(e).__name__
            if name in dirs:
                return
        info.setdefault("read", False)
        info["extension"] = path.suffix.lower()
        rows[name] = info

    for scope in scopes:
        path = root / relative(scope)
        if any(p.is_symlink() for p in path.parents if p.is_relative_to(root)):
            raise ValueError("scope traverses a symlink")
        visit(path)
    return [rows[k] for k in sorted(rows)], list(dirs.values())


def references(order, rows, root):
    paths = {r["source"]: r for r in rows}
    names = defaultdict(list)
    for p in paths:
        names[compact(Path(p).name)].append(p)
    refs = []
    def walk(obj, loc="#", key="", context=None):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k not in ("output_contract", "outputs", "deliverables"):
                    key_name = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", k).replace("-", "_").lower()
                    walk(v, loc + "/" + ptr(k), key_name, (loc, obj))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{loc}/{i}", key, context)
        elif isinstance(obj, str) and re.search(
                r"(^|_)(files?|file_?name|paths?|filepath|attachments?|documents?|materials?|source|附件|路径|文件名|文件)$", key):
            if re.search(r"(?:attachments?|documents?|materials?|source)$", key) and not Path(obj).suffix:
                return
            if key.startswith(("output", "target", "dest", "new_", "save_", "result")):
                return
            path = obj.replace("\\", "/").removeprefix(root.as_posix() + "/").removeprefix("/input/")
            if path.startswith("./"):
                path = path[2:]
            ref = {"at": "case.json"+loc, "value": obj}
            if path in paths:
                ref["match"] = "exact"
                row = paths[path]
                at, parent = context
                ids = {k: v for k, v in parent.items()
                       if k.endswith("Id") or re.search(r"(^|_)id$|alias|version|revision|edition|别名|编号|标识|版本|管理标记", k, re.I)}
                row.setdefault("order", []).append({"at": ref["at"], "fields": dict(leaves(ids, "case.json" + at))})
                ref["source"] = path
            else:
                candidates = names[compact(PurePosixPath(path).name)]
                ref["match"] = "possible_name" if candidates else "not_in_inventory"
                if candidates:
                    ref["candidates"] = candidates
            refs.append(ref)
    walk(order)
    return refs


def describe(root, r, edit):
    r.update(meta={}, evidence=defaultdict(list), issues=[], text="skipped")
    if "problem" in r:
        r["issues"].append(r["problem"])
        return
    try:
        extract(root / r["source"], r)
    except Exception as e:  # Isolate reader failures to a single document.
        r["text"] = (str(e) if type(e) is ValueError and re.fullmatch("[a-z_]+", str(e))
                     else type(e).__name__)
        r["issues"].append("text:" + r["text"])
    m = r["meta"]
    if not m.get("kind"):
        r["issues"].append("unclassified")
    if edit:
        if not all(isinstance(edit.get(k), str) and edit[k].strip() for k in ("cite", "why")):
            raise ValueError("fix requires cite and why for " + r["source"])
        changes = edit.get("set", {})
        if not isinstance(changes, dict) or set(edit) - {"set", "cite", "why", "to", "resolve"}:
            raise ValueError("invalid fix for " + r["source"])
        r["repair"] = {"before": dict(m), **edit}
        m.update(changes)
        if not isinstance(m.get("tags", []), list) or not all(isinstance(t, str) for t in m.get("tags", [])):
            raise ValueError("tags must be a list of strings")
        for issue in edit.get("resolve", []):
            if issue.startswith("text:") or issue not in r["issues"] or (issue == "unclassified" and not m.get("kind")):
                raise ValueError("cannot resolve " + issue)
            r["issues"].remove(issue)
    r["missing"] = [k for k in META if not m.get(k)]


def compare(rows):
    buckets = defaultdict(list)
    for r in rows:
        m = r["meta"]
        name = Path(r["source"]).name
        for kind, val in (("bytes", r.get("sha256")), ("name", name), ("title", m.get("title")),
                          ("doi", m.get("doi")), ("doi", m.get("parent_doi"))):
            if val:
                key = (kind, compact(str(val)))
                if not buckets[key] or buckets[key][-1] is not r:
                    buckets[key].append(r)
    groups = []
    for (kind, value), group in buckets.items():
        if len(group) < 2:
            continue
        sources = [r["source"] for r in group]
        if kind == "bytes":
            for other in group[1:]:
                other["copy_of"] = sources[0]
        elif len({r.get("sha256") for r in group}) == 1:
            continue
        flags = []
        if kind == "name":
            flags.append("name_collision")
        if kind in ("title", "doi"):
            for field in ("kind", "version", "author", "year", "doi", "title"):
                if len({compact(str(r["meta"][field])) for r in group if r["meta"].get(field)}) > 1:
                    flags.append("different_" + field)
            if kind == "doi" and any(r["meta"].get("parent_doi") for r in group):
                flags.append("includes_parent_reference")
        groups.append({"by": kind, "key": value, "members": sources, "signals": flags})
    return groups


def part(s):
    s = re.sub(r'[^\w.\-]+', "-", ud.normalize("NFC", str(s))).strip(" .-")
    return s[:42].rstrip(".") or "_"


def propose(r):
    p, m = Path(r["source"]), r["meta"]
    short = hashlib.sha256(r["source"].encode()).hexdigest()[:10]
    kind = part(m.get("kind", "unclassified"))
    dest = "_copies" if "copy_of" in r else "_review" if r["issues"] else kind
    stem = "-".join(part(m[k]) for k in ("author", "year", "title") if m.get(k))
    ext = "." + part(p.suffix[1:]) if p.suffix else ""
    return f"{dest}/{part(m.get('year', 'undated'))}/{stem or part(p.stem)}--{short}{ext}"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    if path.is_symlink():
        raise ValueError("refusing link: " + path.name)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def slots(contract):
    if isinstance(contract, dict):
        for k in ("required", "required_fields", "required_result_fields", "result_fields", "fields",
                  "properties", "result.json", "result_json"):
            if isinstance(contract.get(k), (list, dict)):
                return slots(contract[k])
        return list(contract)
    if isinstance(contract, list):
        keys = [x if isinstance(x, str) else x.get("name", x.get("field")) if isinstance(x, dict)
                else None for x in contract]
        return [k for k in keys if isinstance(k, str) and k.strip()]
    return []


def inside(root, name):
    path = root / relative(name)
    if path == root or any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)):
        raise ValueError("invalid or linked path: " + name)
    return path


def publish(root, out, row, previous):
    dest = inside(out, row["target"])
    if dest.exists():
        if not dest.is_file() or digest(dest) != row["sha256"]:
            return "blocked:occupied"
        if previous and previous.get("target") == row["target"] and previous.get("action") in ("copied", "kept"):
            return "kept"
        return "external_same"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with (root / row["source"]).open("rb") as source, dest.open("xb") as target:
        shutil.copyfileobj(source, target)
    return "copied" if digest(dest) == row["sha256"] else "blocked:hash_changed"


def controls(root):
    return {name: digest(inside(root, name)) for name in ("case.json", "task.md")
            if (root / name).is_file()}


def table(data):
    def cell(value):
        s = " ".join(str(value).split())
        return "'" + s if s.startswith(("=", "+", "-", "@")) else s
    fields = ("kind", *META, "version", "parent_doi")
    lines = [["source", "order_hints", *fields, "tags", "copy_of", "issues", "missing",
              "action", "destination", "sha256"]]
    for r in data["records"]:
        m = r["meta"]
        hints = [re.sub(r"/[0-9]+$", "", loc).rsplit("/", 1)[-1] + "=" + str(v)
                 for o in r.get("order", []) for loc, v in o["fields"].items()]
        lines.append([r["source"], " | ".join(hints), *(m.get(k, "") for k in fields),
                      " | ".join(m.get("tags", [])), r.get("copy_of", ""), ", ".join(r["issues"]),
                      ", ".join(r.get("missing", [])), r["action"], r.get("restored_to", r.get("target", "")),
                      r.get("sha256", "")])
    return "".join("\t".join(map(cell, line)) + "\n" for line in lines)


def save_catalog(out, data):
    save(out / "catalog.json", data)
    inside(out, "index.tsv").write_text(table(data), encoding="utf-8", newline="\n")


def build(a, order):
    out = a.out
    rows, dirs = inventory(a.root, a.scope or ["."])
    refs = references(order, rows, a.root)
    fixes = load(a.fix) if a.fix else {}
    unknown = set(fixes) - {r["source"] for r in rows if r.get("read")}
    if unknown:
        raise ValueError("fix source unavailable: " + str(sorted(unknown)))
    for r in rows:
        describe(a.root, r, fixes.get(r["source"]))
    groups = compare(rows)
    targets = set()
    for r in rows:
        if not r.get("read"):
            r["action"] = "skipped"
            continue
        dest = relative(r.get("repair", {}).get("to", propose(r)))
        if compact(dest) in targets or dest == ".":
            raise ValueError("duplicate or invalid target " + dest)
        targets.add(compact(dest))
        r["target"] = "shelf/" + dest
        r["action"] = "planned"
    catalog = out / "catalog.json"
    prev = {}
    if not catalog.exists() and (out / "index.tsv").exists():
        raise ValueError("index.tsv already exists; use a fresh directory")
    if catalog.exists():
        old = load(catalog)
        if old.get("generator") != "shelf" or old.get("case_id") != order.get("case_id"):
            raise ValueError("use a fresh output directory")
        prev = {r["source"]: r for r in old["records"]}
        if old["applied"]:
            plan = lambda rs: [(r["source"], r.get("sha256"), r.get("target")) for r in rs]
            if not a.apply or plan(old["records"]) != plan(rows):
                raise ValueError("applied plan changed: use a fresh output or undo first")
    out.mkdir(exist_ok=True, parents=True)
    if a.apply:
        for r in rows:
            if r["action"] == "planned":
                try:
                    r["action"] = publish(a.root, out, r, prev.get(r["source"]))
                except (OSError, ValueError) as e:
                    r["action"] = "blocked:" + type(e).__name__
    summary = {"files": len(rows), "actions": Counter(r["action"] for r in rows),
               "issues": Counter(i for r in rows for i in r["issues"]),
               "refs": Counter(t["match"] for t in refs),
               "groups": Counter(g["by"] for g in groups),
               "directory_errors": sum("problem" in d for d in dirs)}
    data = {"generator": "shelf", "version": VERSION, "case_id": order.get("case_id"),
            "applied": a.apply, "scope": a.scope or ["."], "summary": summary, "directories": dirs,
            "controls": controls(a.root), "references": refs, "groups": groups, "records": rows}
    save_catalog(out, data)
    result = out / "result.json"
    keys = slots(order.get("output_contract"))
    if not result.exists():
        draft = dict.fromkeys(keys)
        draft["case_id"] = order.get("case_id")
        if not keys:
            draft.update(status="partial", index="catalog.json", summary=summary,
                         uncertainty="Review the work order and evidence before delivery.")
        save(result, draft)
    print(json.dumps({"case_id": data["case_id"], **summary, "draft_fields": keys},
                     ensure_ascii=False))
    print("Review case.json and task.md. Complete result.json; builds preserve existing drafts.")


def find(a, data):
    counts = Counter()
    errors = Counter()
    distinct = defaultdict(set)
    body = Counter()
    terms = list(dict.fromkeys(a.terms))
    for r in data["records"]:
        path = r["source"]
        if not r.get("read"):
            errors[r.get("problem", "skipped")] += 1
            continue
        try:
            p = inside(a.root, path)
            if digest(p) != r["sha256"]:
                raise ValueError("source_changed")
            _, lines = read_lines(p)
        except Exception as e:
            errors[str(e) if type(e) is ValueError else type(e).__name__] += 1
            lines = []
        ids = [(k, str(v)) for item in r.get("order", []) for k, v in item["fields"].items()]
        for loc, s in [("path", path)] + ids + lines:
            layer = "path" if loc == "path" else "order" if loc.startswith("case.json#") else "material"
            for term in terms:
                pos = s.casefold().find(term.casefold())
                if pos >= 0:
                    if layer == "material":
                        body[term] += 1
                        distinct[term].add(r["sha256"])
                    counts[term] += 1
                    if counts[term] <= a.limit:
                        hit = {"query": term, "source": path, "layer": layer, "at": loc,
                               "excerpt": s[max(0, pos-60):pos+len(term)+90]}
                        if r.get("copy_of"):
                            hit["copy_of"] = r["copy_of"]
                        print(json.dumps(hit, ensure_ascii=False))
    print(json.dumps({"hits": {q: counts[q] for q in terms},
                      "material_lines": {q: body[q] for q in terms},
                      "distinct_bytes": {q: len(distinct[q]) for q in terms},
                      "unsearched_text": errors}, ensure_ascii=False))


def check(a, data, order):
    rows, dirs = inventory(a.root, data["scope"])
    index = {r["source"]: r for r in rows}
    records = data["records"]
    errors, review = [], []
    if data["controls"] != controls(a.root):
        errors.append("work_order_changed")
    if dirs != data["directories"]:
        errors.append("directories_changed")
    tsv = inside(a.out, "index.tsv")
    if not tsv.is_file() or tsv.read_text(encoding="utf-8") != table(data):
        errors.append("index_changed")
    shelf = a.out / "shelf"
    listed = {r.get("target") for r in records if r["action"] in ("copied", "kept", "external_same")}
    if shelf.is_symlink():
        errors.append("linked_shelf")
    elif shelf.is_dir():
        for f in shelf.rglob("*"):
            name = f.relative_to(a.out).as_posix()
            if f.is_symlink() or (not f.is_dir() and name not in listed):
                errors.append("untracked:" + name)
    if len(records) != len(index) or set(index) != {r["source"] for r in records}:
        errors.append("inventory_changed")
    for r in records:
        s = r["source"]
        if index.get(s, {}).get("sha256") != r.get("sha256"):
            errors.append("source_changed:" + s)
        if r.get("copy_of") and index.get(r["copy_of"], {}).get("sha256") != r.get("sha256"):
            errors.append("bad_duplicate:" + s)
        if r["action"].startswith("blocked"):
            errors.append("copy_failed:" + s)
        if r["action"] in ("copied", "kept", "external_same", "recovered"):
            p = inside(a.out, r.get("restored_to", r["target"]))
            if not p.is_file() or digest(p) != r["sha256"]:
                errors.append("target_changed:" + s)
    result = load(a.out / "result.json")
    if "case_id" not in result or result["case_id"] != order.get("case_id") or data["case_id"] != result["case_id"]:
        errors.append("case_id")
    for key in slots(order.get("output_contract")):
        if key not in result:
            errors.append("missing_field:" + key)
        elif result[key] is None:
            review.append("review_null:" + key)
    print(json.dumps({"sources": len(index), "applied": data["applied"],
                      "issues": data["summary"]["issues"], "review": review, "verification": errors}, ensure_ascii=False))
    if errors:
        raise SystemExit(1)


def undo(out, data):
    restored, skipped = [], []
    for r in data["records"]:
        if r["action"] not in ("copied", "kept"):
            continue
        try:
            p = inside(out, r["target"])
            dest = inside(out, "recovered/" + relative(r["source"]))
            if not r["target"].startswith("shelf/") or not p.is_file() or digest(p) != r["sha256"] or dest.exists():
                skipped.append(r["source"])
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            p.rename(dest)
            r["restored_to"] = dest.relative_to(out).as_posix()
            r["action"] = "recovered"
            restored.append(r["source"])
        except (OSError, ValueError):
            skipped.append(r["source"])
    if not restored and not skipped:
        print("No managed copies to recover.")
        return
    data["applied"] = bool(skipped)
    data["summary"]["actions"] = Counter(r["action"] for r in data["records"])
    data["rollback"] = {"restored": restored, "skipped": skipped}
    save_catalog(out, data)
    print(json.dumps(data["rollback"], ensure_ascii=False))
    if skipped:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("build", "find", "check", "undo"):
        cmd = commands.add_parser(name)
        if name != "undo":
            cmd.add_argument("root", type=Path, help="input directory containing case.json")
        cmd.add_argument("out", type=Path)
        if name == "build":
            cmd.add_argument("--scope", action="append", help="relative file or directory; repeatable")
            cmd.add_argument("--fix", type=Path)
            cmd.add_argument("--apply", action="store_true", help="also copy to out/shelf")
        if name == "find":
            cmd.add_argument("terms", nargs="+")
            cmd.add_argument("--limit", type=int, default=8, help="hits shown per term")
    a = parser.parse_args()
    a.out = a.out.resolve()
    if a.cmd == "undo":
        data = load(inside(a.out, "catalog.json"))
        if data.get("generator") != "shelf":
            parser.error("not a shelf catalog")
        return undo(a.out, data)
    a.root = a.root.resolve(strict=True)
    if a.out.is_relative_to(a.root) or a.root.is_relative_to(a.out):
        parser.error("input and output directories must be separate")
    case = inside(a.root, "case.json")
    order = load(case) if case.is_file() else {}
    if a.cmd == "build":
        return build(a, order)
    data = load(a.out / "catalog.json")
    if a.cmd == "find":
        return find(a, data)
    check(a, data, order)


if __name__ == "__main__":
    main()
