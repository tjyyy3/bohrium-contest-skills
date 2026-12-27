"""Local tabular sources. Values stay uncoerced until a rule is applied."""
import csv
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path


class Stop(Exception):
    def __init__(self, kind, message, **details):
        super().__init__(message)
        self.kind, self.details = kind, details


def require(ok, message, **details):
    if not ok:
        raise Stop("review", message, **details)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def read_json(path):
    def distinct(items):
        require(len(items) == len(dict(items)), "Duplicate JSON keys", file=path.name)
        return dict(items)
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct,
                      parse_constant=lambda x: require(False, "Invalid JSON number", token=x))


def write_table(path, records, cols=None):
    if cols is None:
        cols = list(dict.fromkeys(c for row in records for c in row))
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def local(root, rel):
    path = (root / rel).resolve()
    require(not Path(rel).is_absolute() and path.is_relative_to(root.resolve()),
            "Source outside material root", source=rel)
    if not path.is_file():
        raise Stop("missing", "Material missing", source=rel)
    return path


def text(x):
    return "" if x is None else str(x)


def blank(x):
    return not text(x).strip()


def number(x):
    s = text(x).strip()
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+)?", s):
        return None
    try:
        z = float(s)
    except (ValueError, OverflowError):
        return None
    return z if math.isfinite(z) else None


def distinct_headers(names):
    require(names and all(isinstance(c, str) and c.strip() for c in names)
            and len({c.strip() for c in names}) == len(names),
            "Blank, duplicate or missing column headers", headers=names)


def db_open(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


DB = {".sqlite", ".sqlite3", ".db", ".db3"}
TEXT = {".csv", ".tsv", ".txt", ".tab", ".data", ".dat", ".psv"}
JSON = {".json", ".jsonl", ".ndjson"}


def dbtables(db):
    return [r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def quote(c):
    return '"' + c.replace('"', '""') + '"'


def load(root, ref, settings=None):
    require(isinstance(ref, str) and ref, "Supply a specific source")
    name, _, table = ref.partition("::")
    path = local(root, name)
    ext = path.suffix.lower()
    cfg = (settings or {}).get(ref, {})
    require(not set(cfg) - {"encoding", "delimiter", "header"}, "Unknown read option", source=ref)
    info = {"source": ref, "file_sha256": digest(path)}
    if ext in DB:
        with closing(db_open(path)) as db:
            available = dbtables(db)
            require(table in available, "Choose exact database table", source=ref, choices=available)
            quoted = quote(table)
            schema = db.execute("PRAGMA table_info(" + quoted + ")").fetchall()
            info["schema"] = [dict(name=r[1], type=r[2], pk_order=r[5], required=r[3]) for r in schema]
            info["sql"] = "SELECT * FROM " + quoted
            cursor = db.execute(info["sql"])
            names = [r[0] for r in cursor.description]
            distinct_headers(names)
            rows = [dict(zip(names, row)) for row in cursor]
    elif ext in TEXT:
        require(not table, "Text source has no table suffix")
        enc = cfg.get("encoding", "utf-8-sig")
        with path.open(encoding=enc, newline="") as f:
            sample = f.read(8192)
            f.seek(0)
            sep = cfg.get("delimiter")
            if not sep:
                try:
                    sep = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
                except csv.Error:
                    sep = "\t" if ext in {".tab", ".tsv"} else ","
            reader = csv.reader(f, delimiter=sep, strict=True)
            names = cfg.get("header") or next(reader, [])
            distinct_headers(names)
            rows = []
            for i, row in enumerate(reader, 1):
                require(len(row) == len(names), "Ragged delimited record", source=ref, record=i,
                        expected=len(names), observed=len(row))
                rows.append(dict(zip(names, row)))
            info.update(encoding=enc, delimiter=sep, supplied_header=bool(cfg.get("header")))
    elif ext in JSON:
        if ext == ".json":
            rows = read_json(path)
            if table and isinstance(rows, dict):
                rows = rows.get(table)
        else:
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        require(isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows),
                "Expected a nonempty JSON record array", source=ref)
        names = list(dict.fromkeys(c for r in rows for c in r))
        distinct_headers(names)
        rows = [{c: row.get(c) for c in names} for row in rows]
    else:
        raise Stop("review", "Unsupported table type. Convert explicitly with a saved reader.", source=ref)
    require(rows, "Empty input table", source=ref)
    for i, row in enumerate(rows, 1):
        for c, v in row.items():
            require(v is None or isinstance(v, (str, int, float)) and
                    not (isinstance(v, float) and not math.isfinite(v)),
                    "Non-scalar or nonfinite value", source=ref, record=i, field=c)
    info.update(rows=len(rows), columns=names)
    return info, rows


def profile(rows, cols):
    out = {}
    for c in cols:
        vals = [text(r[c]) for r in rows if not blank(r[c])]
        nums = [n for n in map(number, vals) if n is not None]
        out[c] = dict(blank=len(rows)-len(vals), distinct=len(set(vals)), numeric=len(nums),
                      examples=[v[:70] for v in list(dict.fromkeys(vals))[:3]])
        if nums:
            out[c].update(low=min(nums), high=max(nums))
    return out


def inspect(root, settings=None):
    files, candidates, issues = [], [], []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink() or any(x.startswith(".") for x in p.relative_to(root).parts):
            continue
        name, ext = p.relative_to(root).as_posix(), p.suffix.lower()
        try:
            files.append(dict(file=name, bytes=p.stat().st_size, sha256=digest(p)))
            if ext in DB:
                with closing(db_open(p)) as db:
                    refs = [name+"::"+t for t in dbtables(db)]
                require(refs, "No user tables")
            elif ext in TEXT | JSON and name != "case.json":
                if ext == ".json":
                    obj = read_json(p)
                    refs = [name] if isinstance(obj, list) else [
                        name+"::"+c for c, x in obj.items()
                        if isinstance(x, list) and x and isinstance(x[0], dict)] if isinstance(obj, dict) else []
                else:
                    refs = [name]
            else:
                refs = []
            for ref in refs:
                try:
                    meta, rows = load(root, ref, settings)
                    meta["profile"] = profile(rows, meta["columns"])
                    meta["repeated_rows"] = len(rows)-len({tuple(text(v) for v in r.values()) for r in rows})
                    candidates.append(meta)
                except Exception as e:
                    issues.append(dict(source=ref, error=str(e), details=getattr(e, "details", {})))
        except Exception as e:
            issues.append(dict(source=name, error=str(e), details=getattr(e, "details", {})))
    return dict(files=files, tables=candidates, issues=issues)


def mirror_check(rows, other, cfg, numeric):
    mapping = cfg.get("map", {c: c for c in rows[0]})
    require(set(mapping) == set(rows[0]) and set(mapping.values()) == set(other[0])
            and len(mapping) == len(other[0]), "Mirror requires one-to-one full column mapping")
    def norm(c, v):
        if c in numeric and number(v) is not None:
            return ("number", Decimal(text(v).strip()))
        return ("text", text(v))
    left = Counter(tuple(norm(c, row[c]) for c in mapping) for row in rows)
    right = Counter(tuple(norm(c, row[d]) for c, d in mapping.items()) for row in other)
    diff = {"only_source": sum((left-right).values()), "only_mirror": sum((right-left).values())}
    if left != right:
        def examples(part):
            return [dict(zip(mapping, [str(v) for _, v in row])) for row in list(part)[:3]]
        raise Stop("review", "Source copies disagree. Check version, row multiplicity and types.",
                   **diff, source_sample=examples(left-right), mirror_sample=examples(right-left))
    return dict(**diff, mapping=mapping, method="unordered multiset; numeric fields decimal, others exact text; null = empty")


def columns(rows, cols):
    require(isinstance(cols, list) and all(isinstance(c, str) for c in cols)
            and len(cols) == len(set(cols)), "Expected unique field list", fields=cols)
    missing = [c for c in cols if c not in rows[0]]
    require(not missing, "Missing columns", missing=missing, available=list(rows[0]))


def key_of(r, cols, i):
    require(not any(blank(r[c]) for c in cols), "Incomplete key", record=i, columns=cols)
    return tuple(text(r[c]) for c in cols)


def link(rows, right, cfg, refs):
    on, add = cfg.get("on"), cfg.get("add")
    require(on and add and len(set(on.values())) == len(on), "Specify left→right keys and new→right fields")
    columns(rows, list(on))
    columns(right, list(on.values()))
    columns(right, list(add.values()))
    require(not set(add).intersection(rows[0]), "Join would overwrite input", add=add)
    index = {}
    for i, r in enumerate(right, 1):
        k = key_of(r, list(on.values()), i)
        require(k not in index, "Nonunique lookup key: join would multiply records", key=k,
                records=[index[k][0], i] if k in index else [])
        index[k] = i, r
    keys = [key_of(r, list(on), i) for i, r in zip(refs, rows)]
    missing = [i for i, k in zip(refs, keys) if k not in index]
    unused = sorted(set(index)-set(keys))
    require(not missing, "Unmatched observation keys; no implicit inner join", count=len(missing),
            source_records=missing[:20], unused_keys=unused[:10])
    for r, k in zip(rows, keys):
        r.update({a:index[k][1][b] for a,b in add.items()})
    return [index[k][0] for k in keys], dict(on=on, add=add, matched=len(keys),
        distinct_matched=len(set(keys)), unused_lookup=len(unused), unused_keys=unused[:10],
        cardinality="many-to-one", before=len(keys), after=len(rows))

def query(root, out, item, index):
    """Run a reviewed task-specific query against a frozen copy, never live data."""
    require(not set(item)-{"source","purpose","sql","params"}, "Unknown query option")
    ref,sql=item["source"],item["sql"]
    require(item.get("purpose") and re.match(r"(?is)^\s*(select|with)\b",sql),
            "Document purpose and use one SELECT statement")
    path=local(root,ref)
    require(path.suffix.lower() in DB,"Choose a SQLite file")
    with closing(db_open(path)) as db:
        allow={sqlite3.SQLITE_READ,sqlite3.SQLITE_SELECT,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_RECURSIVE}
        def authorize(op,arg1,arg2,name,origin):
            if op not in allow or op==sqlite3.SQLITE_FUNCTION and (arg2 or "").lower()=="load_extension":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorize)
        budget=2000
        def step():
            nonlocal budget
            budget-=1
            return int(budget<=0)
        db.set_progress_handler(step,10000)
        cur=db.execute(sql,item.get("params",[]))
        names=[c[0] for c in cur.description]
        distinct_headers(names)
        fetched=cur.fetchmany(50001)
        require(len(fetched)<=50000,"Query too large; refine scope or aggregate")
        records=[dict(zip(names,row)) for row in fetched]
        require(all(not isinstance(v,bytes) and (not isinstance(v,float) or math.isfinite(v))
                    for row in fetched for v in row),"Result has binary or nonfinite values")
        filename=f"query-{index:02}.csv"
        write_table(out/filename,records,names)
        nulls={k:sum(r[k] is None for r in records) for k in names}
        return dict(file=filename,rows=len(records),columns=names,nulls=nulls,sample=records[:5],
                    status="empty" if not records else "review" if any(nulls.values()) else "ok")

def candidates(info,plan):
    """Necessary checks only. A schema match cannot establish version or meaning."""
    join=plan.get("join",{})
    expect=plan.get("expect",{})
    needs=set(plan.get("numbers",{}))|set(plan.get("key",[]))|set(expect.get("columns",[]))
    needs.update(join.get("on",{}))
    if isinstance(plan.get("unit"),list):
        needs.update(plan["unit"])
    if plan.get("group"):
        needs.add(plan["group"])
    for rule in plan.get("numbers",{}).values():
        if "units_from" in rule:
            needs.add(rule["units_from"])
    needs.difference_update(join.get("add",{}))
    mirror=plan.get("mirror",{}).get("source")
    mirror_count=next((t["rows"] for t in info["tables"] if t["source"]==mirror),None)
    checks=[]
    for table in info["tables"]:
        names=table["columns"]
        missing=sorted(needs-set(names))
        row_match=(table["rows"]==expect.get("rows",table["rows"])
                   and (mirror_count is None or table["rows"]==mirror_count))
        checks.append(dict(source=table["source"],selected=table["source"]==plan["source"],
                           missing=missing,rows=table["rows"],mirror_rows=mirror_count,row_count_matches=row_match,
                           compatible=not missing and row_match))
    return checks
