"""Source boundaries. Stable row IDs refer to data records, not physical lines."""
import csv
import hashlib
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path


def digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      parse_constant=lambda x: fail(f"Non-finite JSON: {x}"))


def fail(msg):
    raise ValueError(msg)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8", newline="\n")


def write_csv(path, rows, keys=None):
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys or list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def check_keys(obj, allowed, label):
    if not isinstance(obj, dict):
        fail(f"{label}: expected object")
    unknown = sorted(set(obj) - set(allowed.split()))
    if unknown:
        fail(f"{label}: unknown options {unknown}")


def rows_from(path, table=None, delim=None, encoding="utf-8-sig"):
    path = Path(path)
    with path.open("rb") as fh:
        db = fh.read(16) == b"SQLite format 3\x00"
    if db:
        if Path(str(path) + "-wal").exists():
            fail("Use a consistent SQLite snapshot with WAL changes checkpointed.")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            if not table and len(names) == 1:
                table = names[0]
            if table not in names:
                fail(f"Choose one table from {names}")
            q = '"' + table.replace('"','""') + '"'
            info = list(con.execute(f"PRAGMA table_info({q})"))
            pk = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
            order = next((k for k in ["rowid","_rowid_","oid"] if k not in {r[1].lower() for r in info}), None)
            sql = "SELECT * FROM " + q
            try:
                if not order:
                    raise sqlite3.OperationalError("rowid shadowed")
                cur = con.execute(sql + " ORDER BY " + order)
            except sqlite3.OperationalError:
                if not pk:
                    fail("Need an unambiguous primary key or rowid.")
                order = ",".join('"' + k.replace('"','""') + '"' for k in pk)
                cur = con.execute(sql + " ORDER BY " + order)
            cols = [x[0] for x in cur.description]
            values = [list(r) for r in cur]
            if any(isinstance(x,bytes) for r in values for x in r):
                fail("Binary cell. Select documented scalar fields in a separate query.")
            origin = {"table":table, "sql":sql+" ORDER BY "+order, "tables":names}
    else:
        if table is not None:
            fail("table only applies to SQLite")
        delim = delim or ("\t" if path.suffix.lower()==".tsv" else ",")
        with path.open(encoding=encoding, newline="") as f:
            rd = csv.reader(f, delimiter=delim, strict=True)
            cols = next(rd, [])
            values = list(rd)
        origin = {"delimiter":delim,"encoding":encoding}
    if not cols or len(set(cols)) != len(cols) or any(not k.strip() for k in cols):
        fail("Missing, empty or duplicate field names. Check delimiter and header.")
    if not values:
        fail("No data records")
    for i,r in enumerate(values,1):
        if len(r)!=len(cols):
            fail(f"Record {i} has {len(r)} cells, header has {len(cols)}")
    info = dict(origin, file=path.name, sha256=digest(path), records=len(values), columns=cols,
                locator="1-based data record in snapshot order, header excluded")
    return info, {i:dict(zip(cols,r)) for i,r in enumerate(values,1)}


def text(x):
    return "" if x is None else str(x).strip()


def inspect(path, table=None, delim=None, encoding="utf-8-sig"):
    info, rows = rows_from(path, table, delim, encoding)
    info["full_row_repeats"] = len(rows)-len(set(tuple(r.values()) for r in rows.values()))
    info["profile"] = {}
    for k in info["columns"]:
        v = [text(r[k]) for r in rows.values()]
        nums = []
        for a in v:
            try:
                if math.isfinite(float(a)):
                    nums.append(float(a))
            except ValueError:
                pass
        desc = dict(distinct=len(set(v)), empty=v.count(""), finite=len(nums), examples=v[:3])
        if nums:
            desc.update(min=min(nums), max=max(nums))
        info["profile"][k] = desc
    return info


def mirror_check(a, b, keys, numeric):
    """A repeated record counts twice. Never coerce identifiers implicitly."""
    if not set(numeric).issubset(keys):
        fail("numeric must be a subset of compared columns")
    def norm(row):
        return tuple(float(row[k]) if k in numeric and text(row[k]) else text(row[k]) for k in keys)
    ca, cb = (Counter(map(norm,t.values())) for t in (a,b))
    return dict(equal=ca==cb, only_left=sum((ca-cb).values()), only_right=sum((cb-ca).values()),
                fields=keys, numeric=numeric, rule="trim text, null as empty, named numeric fields only, retain multiplicity")


class Data:
    def __init__(self, path, p):
        self.info, self.raw = rows_from(path,p.get("table"),p.get("delimiter"),p.get("encoding","utf-8-sig"))
        self.fields = p.get("fields",{})
        self.plan = p
        self.issues, self.rows = [], {}
        self.require([*self.fields, *p.get("key",[]), *([p["id"]] if "id" in p else [])])
        for col,f in self.fields.items():
            check_keys(f,"label unit factor offset range missing map",col)
            if not math.isfinite(float(f.get("factor",1))) or not f.get("factor",1):
                fail(f"{col}: invalid conversion")
            if "range" in f and not f["range"][0] < f["range"][1]:
                fail(f"{col}: range must increase")
        policy = p.get("duplicates","keep")
        if policy not in ("keep","error","drop_exact"):
            fail("duplicates: keep, error or drop_exact")
        seen, index = {}, {}
        for i,row in self.raw.items():
            vals=tuple(row.values())
            if vals in seen:
                self.note("source",i,"exact_repeat",f"same as record {seen[vals]} / {policy}")
                if policy=="error":
                    fail(f"Exact repeat at record {i}")
                if policy=="drop_exact":
                    continue
            seen[vals]=i
            if p.get("key"):
                key=tuple(self.cell(row,k) for k in p["key"])
                if "" in key or key in index:
                    fail(f"Missing or colliding key at record {i}, check grain, key or exact duplicates")
                index[key]=i
            self.rows[i]=row
        self.info["retained_after_duplicate_rule"]=len(self.rows)

    def require(self, cols):
        absent = set(cols)-set(self.info["columns"])
        if absent:
            fail(f"Unknown field(s): {sorted(absent)}. Inspect the actual header.")

    def note(self, fig, i, code, detail):
        self.issues.append(dict(figure=fig,record=i,issue=code,action=detail))

    def cell(self, row, k):
        a = text(row[k])
        missing = [*self.plan.get("missing",[]), *self.fields.get(k,{}).get("missing",[])]
        return "" if a in map(text,missing) else a

    def label(self,k):
        f=self.fields.get(k,{})
        return f.get("label",k)+(f' ({f["unit"]})' if f.get("unit") else "")

    def category(self,row,k):
        v=self.cell(row,k)
        return self.fields.get(k,{}).get("map",{}).get(v,v) if v else ""

    def number(self,row,k,i,fig):
        value=self.cell(row,k)
        if not value:
            self.note(fig,i,"missing",k+" unavailable")
            return None
        f=self.fields.get(k,{})
        try:
            v=float(value)*f.get("factor",1)+f.get("offset",0)
            if not math.isfinite(v):
                raise ValueError
        except (ValueError,OverflowError):
            self.note(fig,i,"invalid",k+" nonnumeric or nonfinite, omitted")
            return None
        if "range" in f and not f["range"][0]<=v<=f["range"][1]:
            self.note(fig,i,"range",k+" outside declared range after conversion, retained for review")
        return v
