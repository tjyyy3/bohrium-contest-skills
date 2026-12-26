"""Local material inventory. All relative locators refer to the supplied root."""
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path


def unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def finite(value):
    raise ValueError(f"non-finite number {value}")


def parse(text):
    data = json.loads(text, object_pairs_hook=unique_pairs, parse_constant=finite)
    json.dumps(data, allow_nan=False)
    return data


def read(path):
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".part")
    temp.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def norm(text):
    return unicodedata.normalize("NFKC", str(text)).casefold().strip()


def key(text):
    return re.sub(r"[\W_]+", "", norm(text))


ALIASES = {
    "id": "record_id study_id paper_id document_id source_id doc_id uid id key 文献编号 编号 序号",
    "title": "title work_title paper_title display_name article_title 题目 标题 题名 篇名",
    "doi": "doi doi_url",
    "abstract": "abstract description snippet excerpt text findings summary content 摘要 结论",
    "print": "print_year year_print published_print print_date print published-print 见刊年 纸刊年",
    "online": "online_year online_first year_online published_online online_date epub_date online 在线年 网络首发年",
    "preprint": "preprint_year year_preprint preprint_date preprint 预印本年",
    "listed": "year publication_year publication_date published_year year_published date issued published pub_year record_year posted_date posted 年份 年度 出版年 发表年份",
}
BASES = ("print", "online", "preprint", "listed")


def year_of(value):
    if isinstance(value, dict):
        value = value.get("date-parts") or value.get("year")
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if isinstance(value, list) and 1 <= len(value) <= 3 and all(type(x) is int for x in value):
        try:
            return date(*(value + [1, 1])[:3]).year if value[0] >= 1000 else None
        except ValueError:
            return None
    text = norm(value)
    match = re.fullmatch(r"([1-9]\d{3})(?:[-/.年](\d{1,2})(?:[-/.月](\d{1,2})日?)?|年)?(?:t\d\d:\d\d.*)?", text)
    if match:
        try:
            y, m, d = match.groups()
            return date(int(y), int(m or 1), int(d or 1)).year
        except ValueError:
            pass


def pointer(part):
    return str(part).replace("~", "~0").replace("/", "~1")


def scalar_fields(value, at=""):
    if isinstance(value, (list, dict)):
        for k, v in (value.items() if isinstance(value, dict) else enumerate(value)):
            yield from scalar_fields(v, at + "/" + pointer(k))
    elif isinstance(value, (str, int, float)) and str(value).strip():
        yield at or "/", str(value)


def aliases(mapping):
    table = {key(alias): name for name, items in ALIASES.items() for alias in items.split()}
    for name, items in mapping.items():
        if name not in ALIASES or not isinstance(items, (str, list)):
            raise ValueError(f"bad mapping for {name}")
        for alias in ([items] if isinstance(items, str) else items):
            table[key(alias)] = name
    return table


def metadata(row, table):
    fields = defaultdict(list)
    for k, v in row.items():
        name = table.get(key(k))
        if name and v is not None and str(v).strip():
            fields[name].append((k, v))
    if not (("title" in fields and (len(fields) > 1 or len(row) <= 3))
            or (("id" in fields or "doi" in fields) and
                ("abstract" in fields or set(BASES).intersection(fields)))):
        return None

    def first(name):
        if name in fields:
            x = fields[name][0][1]
            if isinstance(x, list) and x:
                x = x[0]
            if isinstance(x, (int, str)):
                return str(x).strip()
        return ""

    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", norm(first("doi")))
    years, flags, raw = {}, [], {}
    for name in BASES:
        if name not in fields:
            continue
        raw[name] = dict(fields[name])
        values = {year_of(v) for _, v in fields[name]}
        if None in values or len(values) != 1:
            flags.append("review_date:" + name)
        else:
            years[name] = values.pop()
    return dict(original_id=first("id"), title=first("title"), doi=doi, years=years,
                date_input=raw, flags=flags)


def pages(path):
    if shutil.which("pdftotext"):
        p = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                           timeout=45, capture_output=True, check=True)
        return p.stdout.decode("utf-8").rstrip("\f").split("\f"), "pdftotext"
    from pypdf import PdfReader
    return [p.extract_text() or "" for p in PdfReader(str(path)).pages], "pypdf"


def inventory(root):
    files = {}
    for p in sorted(root.rglob("*") if root.is_dir() else [root]):
        if p.is_dir() and not p.is_symlink():
            continue
        name = p.relative_to(root).as_posix() if root.is_dir() else p.name
        if p.is_symlink():
            files[name] = {"error": "symlink"}
            continue
        try:
            size = p.stat().st_size
            if size > 50_000_000:
                files[name] = {"error": "file above 50 MB", "bytes": size}
            else:
                files[name] = {"bytes": size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        except OSError as exc:
            files[name] = {"error": type(exc).__name__}
    return files


def scan(root, dest, mapping=None, limit=20000):
    root, dest = Path(root).resolve(), Path(dest).resolve()
    if not root.exists() or root == dest or root in dest.parents:
        raise ValueError("use an existing input and a separate work directory outside it")
    if not 1 <= limit <= 100000:
        raise ValueError("limit must be 1..100000")
    dest.mkdir(parents=True, exist_ok=True)
    table = aliases(mapping or {})
    items, files, issues, counts, readers = {}, inventory(root), [], {}, {}
    meta = {"files": files, "issues": issues, "items": items, "segments": counts,
            "readers": readers, "mapping": mapping or {}, "limit": limit}
    groups = defaultdict(list)
    refs = set()
    budget = 0

    class LimitReached(Exception):
        pass

    def put(ref, fields, item=None):
        nonlocal budget
        fields = dict(fields)
        if not fields and not item:
            return
        if ref in refs:
            raise ValueError("ambiguous file locator " + ref)
        size = sum(len(k) + len(v) for k, v in fields.items())
        if (item and len(items) >= limit) or len(refs) >= 100000 or budget + size > 50_000_000:
            raise LimitReached
        refs.add(ref)
        budget += size
        counts[name] += 1
        stream.write(encode({"ref": ref, "fields": fields}) + "\n")
        if item:
            original = item["original_id"]
            i = original or f"R{len(items)+1:04}"
            while i in items:
                i += "~"
            items[i] = dict(item, ref=ref)
            # A version suffix suggests a pair for review, never an automatic merge.
            stem = re.sub(r"\s*[(\[]\s*(?:preprint|v\d+|early version|早期稿|预印本|修订稿)\s*[\])]\s*$",
                          "", norm(item["title"]))
            for label, v in (("id", original), ("doi", item["doi"]), ("title", key(stem))):
                if v:
                    groups[(label, v)].append(i)

    def walk(value, prefix, at="", envelope=False):
        if isinstance(value, dict):
            item = None if envelope else metadata(value, table)
            # Containers may have a title of their own; prefer the individual records.
            if item and not any(isinstance(v, list) and v and isinstance(v[0], dict)
                                and metadata(v[0], table) for v in value.values()):
                put(prefix + (at or "/"), scalar_fields(value), item)
                return
            leaves = {}
            for k, v in value.items():
                if envelope and k in ("output_contract", "instructions", "task", "question"):
                    continue
                path = at + "/" + pointer(k)
                if isinstance(v, (dict, list)):
                    walk(v, prefix, path)
                elif isinstance(v, str) and v.strip() and (not envelope or k not in ("case_id","title","notice")):
                    leaves["/" + pointer(k)] = v
            if leaves:
                put(prefix + (at or "/"), leaves)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, prefix, at + "/" + str(i))
        elif isinstance(value, str):
            put(prefix + (at or "/"), {"/": value})

    temp = dest / "segments.part"
    with temp.open("w", encoding="utf-8", newline="\n") as stream:
        for name, fingerprint in files.items():
            counts[name] = 0
            path = root / name if root.is_dir() else root
            ext = path.suffix.lower()
            if "error" in fingerprint:
                issues.append([name, fingerprint["error"]])
                continue
            try:
                if ext == ".pdf":
                    texts, readers[name] = pages(path)
                    for num, t in enumerate(texts, 1):
                        if t.strip():
                            put(name + f"#p{num}", {"text": t})
                        else:
                            issues.append([name, f"no PDF text on page {num}"])
                    if not texts:
                        issues.append([name, "empty PDF"])
                    continue
                if ext not in (".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".md", ".txt", ".ris", ".bib"):
                    issues.append([name, "unsupported format"])
                    continue
                text = path.read_text(encoding="utf-8-sig")
                if not text.strip():
                    issues.append([name, "empty file"])
                    continue
                if ext == ".json":
                    data = parse(text)
                    case = isinstance(data, dict) and (path.name == "case.json" or "output_contract" in data)
                    if case:
                        if "case_file" in meta:
                            raise ValueError("multiple case envelopes; separate inputs first")
                        meta.update(case_file=name, case_id=data.get("case_id"),
                                    output_contract=data.get("output_contract", {}))
                    walk(data, name + "#", envelope=case)
                elif ext in (".jsonl", ".ndjson"):
                    for n, line in enumerate(text.splitlines(), 1):
                        if line.strip():
                            walk(parse(line), name + f"#L{n}")
                elif ext in (".csv", ".tsv"):
                    reader = csv.DictReader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t", strict=True)
                    header = reader.fieldnames or []
                    if not header or len(set(header)) != len(header) or any(not x for x in header):
                        raise ValueError("absent/duplicate column name")
                    for n, row in enumerate(reader, 1):
                        if None in row or None in row.values():
                            issues.append([name, f"malformed data row {n}"])
                        else:
                            put(name + f"#row{n}", scalar_fields(row), metadata(row, table))
                else:
                    put(name + "#text", {"text": text})
            except LimitReached:
                issues.append([name, "incomplete index: limit reached; partition and reconcile"])
                break
            except Exception as exc:  # One unreadable source must not erase other files.
                issues.append([name, type(exc).__name__, str(exc).replace(str(root), "<input>")[:160]])
    temp.replace(dest / "segments.jsonl")
    meta["duplicates_to_check"] = [{"by": field, "ids": v} for (field, _), v in groups.items() if len(v)>1]
    save(dest / "index.json", meta)
    save(dest / "seed.json", {"case_id": meta.get("case_id"), "question": "", "scope": "",
         "search": "", "include": "", "exclude": "", "windows": [], "coverage": "unknown",
         "partition": "", "basis": ["print","online","listed","preprint"], "alternate": ["preprint", "online", "print", "listed"],
         "topics": {}, "rows": {i: {"decision": "pending", "why": "unreviewed"} for i in items},
         "checks": []})
    return meta


def segments(work):
    with (Path(work) / "segments.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            yield parse(line)


def search(work, terms, cap):
    total = shown = 0
    for segment in segments(work):
        for field, text in segment["fields"].items():
            haystack = norm(text)
            positions = [haystack.find(norm(t)) for t in terms if norm(t) in haystack]
            if positions:
                total += 1
                if shown < cap:
                    pos = min(positions)
                    print(encode([segment["ref"], field, text[max(0,pos-55):pos+120]]))
                    shown += 1
    print(f"matched fields={total}, shown={shown}; literal OR, NFKC+casefold, indexed material only")


def anchor(texts, ref, entry):
    quote = entry.get("quote")
    if not isinstance(quote, str) or not quote.strip() or ref not in texts:
        raise ValueError(f"{ref}: no indexed source or empty quote")
    matches = [(k, v) for k, v in texts[ref].items()
               if ("field" not in entry or k == entry["field"]) and quote in v]
    if len(matches) != 1:
        raise ValueError(f"{ref}: quote has {len(matches)} matching fields; correct quote or set field")
    field, text = matches[0]
    if text.find(quote, text.index(quote)+1) >= 0:
        raise ValueError(f"{ref}: repeated quote; extend context")
    start = text.index(quote)
    stop = start+len(quote)
    left, right = text[max(0,start-55):start], text[stop:stop+55]
    flags = []
    if re.search(r"(?i)(?:未|无|不|没有|并非|不能|无法|\bno|\bnot|\bnever|\bwithout)\s*$", left):
        flags.append("possible_removed_negation")
    if len(quote.strip()) < 8:
        flags.append("short_quote")
    return dict(ref=ref, field=field, quote=quote, start=start, end=stop,
                line=1+text.count("\n", 0, start), left=left, right=right, flags=flags)
