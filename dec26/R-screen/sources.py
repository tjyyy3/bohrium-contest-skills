"""Read only selected input records and their referenced materials. Python 3.10+."""
import csv
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated JSON key. Use separate record identifiers.")
    return obj


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=False,
                                     allow_nan=False).encode()).hexdigest()


def clean(value):
    return " ".join(str(value).split())


def get(obj, key, default=None):
    if not key:
        return default
    for part in key.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return default
    return obj


ALIASES = {
    "id": "record_id recordId rid id citation_id doc_id paper_id uid pmid 编号",
    "title": "title article_title name 题名 标题",
    "abstract": "abstract summary description 摘要",
    "year": "year publication_year date 年份",
    "language": "language lang 语言",
    "doi": "doi DOI",
    "report": "report_id publication_id",
    "segment": "segment segment_id record_locator",
    "author": "authors author creator",
    "venue": "venue journal publisher",
    "url": "url link",
    "file": "file_path path pdf_path file filename text_path artifact_path local_path source_path",
    "full": "full_text fulltext fullText 全文",
    "excerpt": "excerpts excerpt passages snippets text content evidence source_text 原文 摘录",
}
LIST_NAMES = "records citations references articles papers documents studies literature sources materials 文献 题录".split()


def select(item, name, mapping):
    keys = [mapping[name]] if name in mapping else ALIASES[name].split()
    lower = {k.casefold(): k for k in item if isinstance(k, str)}
    for key in keys:
        if not key:
            continue
        if key == "$" and name in {"excerpt", "full"}:
            return key, item
        key = lower.get(key.casefold(), key)
        value = get(item, key)
        if value is not None and clean(value):
            return key, value
    return "", ""


def path_in(root, name):
    path = (root / str(name)).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Material path outside input directory")
    return path


def lines(text, key="L"):
    return {key + str(i): line for i, line in enumerate(text.splitlines(), 1)
            if line.strip()}


def snippets(val, loc="F"):
    if isinstance(val, dict):
        for k, v in val.items():
            yield from snippets(v, loc + "/" + k.replace("~", "~0").replace("/", "~1"))
    elif isinstance(val, list):
        for i, v in enumerate(val):
            yield from snippets(v, loc + "/" + str(i))
    elif val is not None and clean(val):
        yield from lines(str(val), loc + ":L").items()


def extract(path):
    ext = path.suffix.lower()
    if ext == ".pdf":
        if shutil.which("pdftotext"):
            run = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                 timeout=35, capture_output=True, check=True)
            pages = run.stdout.decode("utf8").split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            tool = "pdftotext"
        else:
            from pypdf import PdfReader
            pages = [p.extract_text() or "" for p in PdfReader(path).pages]
            tool = "pypdf"
        return {f"p{i}": t for i, t in enumerate(pages, 1) if clean(t)}, tool, [
            i for i, t in enumerate(pages, 1) if not clean(t)]
    if ext in {".txt", ".md", ".csv", ".tsv", ".jsonl", ".ris", ".bib"}:
        return lines(path.read_text(encoding="utf-8-sig")), "text", []
    if ext == ".json":
        return dict(snippets(read(path), "$")), "json", []
    raise ValueError("convert unsupported format first")


def find_lists(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"schema", "output_contract"}:
                continue
            if k in LIST_NAMES and isinstance(v, (list, dict)):
                yield prefix + k
            elif isinstance(v, dict):
                yield from find_lists(v, prefix + k + ".")


def unpack(rows):
    if isinstance(rows, list):
        return list(enumerate(rows))
    if isinstance(rows, dict):
        return list(rows.items())
    raise ValueError("No record list found. Set rows in --map or supply [] for an empty set.")


def load_rows(case, root, m):
    if "table" in m:
        p = path_in(root, m["table"])
        if p.suffix.lower() in {".csv", ".tsv"}:
            with p.open(encoding="utf-8-sig", newline="") as f:
                return str(m["table"]), list(csv.DictReader(f, delimiter="\t" if
                                                           p.suffix.lower() == ".tsv" else ","))
        if p.suffix.lower() == ".jsonl":
            return str(m["table"]), [json.loads(x) for x in p.read_text(
                encoding="utf-8-sig").splitlines() if x.strip()]
        data = read(p)
        key = m.get("rows")
        return m["table"] + ("#" + key if key else ""), get(data, key) if key else data
    key = m.get("rows")
    if not key and "records" in case and "sources" in case:
        key = "records"
    if not key:
        keys = list(find_lists(case))
        if len(keys) != 1:
            raise ValueError(f"Choose rows path with --map. Candidate lists: {keys}")
        key = keys[0]
    return "case.json#" + key, get(case, key)


def collect(root, case, m):
    origin, rows = load_rows(case, root, m)
    if "sources" not in m and origin == "case.json#records" and case.get("sources"):
        if any(isinstance(v, dict) and "source_id" in v for _,v in unpack(rows)):
            m = dict(m, sources="sources")
    lookup = {}
    if m.get("sources"):
        src_table = m.get("source_table", "case.json")
        docs = case if src_table == "case.json" else read(path_in(root, src_table))
        docs = get(docs, m["sources"]) if m["sources"] != "$" else docs
        for idx, doc in unpack(docs):
            key = str(get(doc, m.get("key", "source_id" if isinstance(doc,dict) and "source_id" in doc else "id"),
                          idx if isinstance(docs, dict) else ""))
            if not key or key in lookup or not isinstance(doc, dict):
                raise ValueError(f"Ambiguous sources key {key!r}")
            lookup[key] = (idx, doc)
    library, cache = {}, {}
    for i, (idx, row) in enumerate(unpack(rows), 1):
        if isinstance(row, str):
            row = {"file": row}
        if not isinstance(row, dict):
            raise ValueError(f"Malformed row {idx}")
        identity_field, identity = select(row, "id", m)
        if m.get("id") and not identity_field:
            raise ValueError(f"Mapped ID field absent at row {idx}: {m['id']}")
        if not identity_field and isinstance(rows, dict):
            identity = idx
        elif not identity_field and "id" not in m and "source_id" in row and not m.get("sources"):
            identity = row["source_id"]
        elif not identity_field:
            identity = f"R{i}"
        rid = str(identity)
        if type(identity) not in (str,int) or not rid.strip() or rid in library:
            raise ValueError(f"Blank/reused id {rid!r}. Map a unique id or set id to empty string.")
        src = origin + "/" + str(idx).replace("~", "~0").replace("/", "~1")
        link = get(row, m.get("link", "source_id"), "")
        if not isinstance(link,(str,int)):
            raise ValueError(f"One source identifier expected for {rid}")
        ref = src
        original = row
        issue = None
        if m.get("sources"):
            if str(link) not in lookup:
                issue = "unresolved_source_link"
            else:
                key, doc = lookup[str(link)]
                ref = src_table + "#" + m["sources"] + "/" + str(key).replace("~", "~0").replace("/", "~1")
                row = {**doc, **row}
        def origin_for(key):
            return src if key.partition(".")[0] in original else ref

        meta, origins = {}, {}
        for k in ALIASES:
            if k in {"id", "file", "full", "excerpt"}:
                continue
            col, v = select(row, k, m)
            if v != "":
                meta[k] = clean(v)
                origins["M."+k] = origin_for(col) + "/" + col
        for k, col in m.get("extra", {}).items():
            if k in ALIASES or k == "body":
                raise ValueError(f"Reserved field {k}")
            val = get(row, col)
            if val is not None:
                meta[k] = clean(val)
                origins["M."+k] = origin_for(col) + "/" + col
        _, file = select(row, "file", m)
        field, body = select(row, "full", m)
        level = "full"
        if not body:
            field, body = select(row, "excerpt", m)
            level = "excerpt"
        blocks, via, blanks = {}, "none", []
        source = ref
        if file:
            source = str(file)
            p = path_in(root, file)
            try:
                if p not in cache:
                    cache[p] = extract(p)
                blocks, via, blanks = cache[p]
                level = get(row, m.get("level_field"), m.get("file_level", "file"))
                if blanks:
                    issue = issue or ("blank_pages_check" if blocks else "no_extractable_text")
            except FileNotFoundError:
                issue = issue or "file_missing"
            except PermissionError:
                issue = issue or "access_denied"
            except subprocess.TimeoutExpired:
                issue = issue or "timeout"
            except Exception as exc:
                issue = issue or ("read_failed:" + type(exc).__name__)
        if not blocks and body:
            blocks = dict(snippets(original if field == "$" else body))
            source = src if field == "$" else origin_for(field) + "/" + field
            via = "embedded"
            level = "full" if field == select(row, "full", m)[0] else "excerpt"
        if not blocks:
            level = "absent"
            issue = issue or ("no_extractable_text" if file or body else "material_missing")
        if level not in {"full", "file", "excerpt", "absent"}:
            raise ValueError("file_level must be full, file or excerpt")
        column = m.get("adjunct")
        if column is None and ref != src and (file or level=="full"):
            column = select(original,"excerpt",m)[0]
        if column and column!="$":
            # Keep the row-specific extract separate from the joined material.
            val = get(original, column)
            if val is not None:
                notes = dict(snippets(val,"R"))
                blocks = {**blocks, **notes}
                for address in notes:
                    origins[address] = src+"/"+column
                if level == "absent" and notes:
                    level = "excerpt"
                    if issue == "material_missing":
                        issue = None
        library[rid] = dict(record=src, record_id=identity, source_id=link, source=source,
                            source_record=ref, via=via, level=level,
                            issue=issue or "", blank_pages=blanks, meta=meta, origins=origins, blocks=blocks)
    return library


def term_pattern(terms):
    if not isinstance(terms,list) or not terms or not all(
            isinstance(s,str) and clean(s) for s in terms):
        raise ValueError("Each AND group must contain at least one literal alternative")
    def term(s):
        s=clean(s).casefold()
        return (r"(?<![a-z0-9])" if s[0].isascii() and s[0].isalnum() else "") + \
               re.escape(s) + (r"(?![a-z0-9])" if s[-1].isascii() and s[-1].isalnum() else "")
    return re.compile("|".join(map(term,terms)))


def search(library, groups, extra=()):
    if not isinstance(groups, dict) or not groups:
        raise ValueError("search requires {field|field: [[synonym, ...], ...]}")
    known = set(ALIASES) - {"id","file","full","excerpt"} | {"body"}
    known.update(extra)
    known.update(k for row in library.values() for k in row["meta"])
    tests = []
    for key, clauses in groups.items():
        fields = key.split("|")
        if not set(fields) <= known or not isinstance(clauses, list) or not clauses:
            raise ValueError(f"Check fields / groups for {key}")
        for terms in clauses:
            tests.append((fields,term_pattern(terms)))
    hits = {}
    for rid, row in library.items():
        matched = []
        for fields, pat in tests:
            for k in fields:
                pairs = row["blocks"].items() if k == "body" else [("M."+k,row["meta"].get(k, ""))]
                match = next(((at, m.group()) for at, text in pairs
                              if (m := pat.search(clean(text).casefold()))), None)
                if match:
                    matched.append(match)
                    break
            else:
                break
        else:
            hits[rid] = matched
    return {"database":"supplied records only", "query":groups, "hits":hits,
            "n_input":len(library), "n_hits":len(hits),
            "misses":[k for k in library if k not in hits]}


def span(row, ref, title=False):
    """A block address or [address, literal excerpt]. Keep the original field or page."""
    if isinstance(ref, list) and len(ref) == 2:
        key, quote = ref
    else:
        key, quote = ref, None
    pool = {"M."+k:v for k,v in row["meta"].items()} if title else row["blocks"]
    if key == "*" and len(pool) == 1:
        key = next(iter(pool))
    if not isinstance(key,str) or key not in pool:
        raise ValueError(f"Unknown address {key!r} in {'metadata' if title else 'material'}")
    block = clean(pool[key])
    if quote is None:
        if len(block) > 320:
            raise ValueError(f"{key}: long block. Use [address, unique literal excerpt]")
        quote = block
    if not isinstance(quote,str) or not clean(quote) or block.count(clean(quote)) != 1:
        raise ValueError(f"{key}: missing or ambiguous literal excerpt")
    quote = clean(quote)
    return dict(source=row["origins"].get(key,row["source"]), at=key,
                offset=block.index(quote), quote=quote)


def inventory(db):
    """The same material is displayed once. All original record IDs stay visible."""
    first = {}
    for rid, r in db.items():
        yield f"\n[{rid}] {r['record']} -> {r['source_id']} | {r['source']} ({r['level']}) {r['issue']}"
        for k,v in r["meta"].items():
            yield f" M.{k}  {v}"
        token = r["source"], digest(r["blocks"])
        if token in first:
            yield "  Same blocks as " + first[token]
        else:
            first[token] = rid
            for at,x in r["blocks"].items():
                yield f" {at}  {clean(x)}"
