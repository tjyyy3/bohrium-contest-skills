"""Read a bounded local table, describe storage and compare mapped projections."""
import csv
import hashlib
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

LIMIT = 100000
DB = {".sqlite", ".sqlite3", ".db", ".db3"}


class Stop(ValueError):
    def __init__(self, message, status="undetermined"):
        super().__init__(message)
        self.status = status


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(131072), b""):
            h.update(chunk)
    return h.hexdigest()


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def lines(path, records):
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for obj in records:
            f.write(json.dumps(obj, ensure_ascii=False, allow_nan=False) + "\n")


def read_json(path):
    def unique(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            raise Stop("Duplicate JSON key. Check the original file.")
        return d

    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=lambda x: (_ for _ in ()).throw(Stop(f"Invalid JSON number {x}")))


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def check_header(names):
    if not names or any(not x.strip() for x in names) or len(names) != len(set(names)):
        raise Stop("Empty or duplicate header. Resolve names in a derived copy first.")


def read_source(path, table=None, inventory=False):
    path = Path(path)
    if not path.is_file():
        raise Stop(f"Missing table file {path.name}", "missing_material")
    ext = path.suffix.lower()
    info = {"file": path.name, "sha256": digest(path), "locator": "1-based data record in saved snapshot"}
    rows = []
    if ext in DB or table is not None:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            items = db.execute("SELECT name FROM sqlite_master WHERE type='table' "
                               "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
            options = [r[0] for r in items]
            info["tables"] = options
            if inventory and table is None:
                info["schema"] = {t: db.execute("PRAGMA table_info(" + quote(t) + ")").fetchall()
                                  for t in options}
                return info, []
            if table not in options:
                raise Stop(f"Choose an existing table explicitly. Available {options}")
            q = quote(table)
            info["table"] = table
            info["schema"] = db.execute("PRAGMA table_info(" + q + ")").fetchall()
            pk = [r[1] for r in sorted(info["schema"], key=lambda r: r[5]) if r[5]]
            sql = "SELECT * FROM " + q
            if pk:
                sql += " ORDER BY " + ", ".join(map(quote, pk))
            info.update(sql=sql, primary_key=pk, ordered_by_key=bool(pk))
            cur = db.execute(sql)
            names = [c[0] for c in cur.description]
            check_header(names)
            for i, record in enumerate(cur, 1):
                if i > LIMIT:
                    raise Stop("Table too large. Make an explicit bounded extract and log its coverage.")
                if any(isinstance(x, bytes) or isinstance(x, float) and not math.isfinite(x) for x in record):
                    raise Stop(f"BLOB or infinite value in SQLite data record {i}. Inspect and project explicitly.")
                rows.append(dict(zip(names, record)))
            info["storage_counts"] = {k: dict(Counter(
                {str:"TEXT", float:"REAL", int:"INTEGER", type(None):"NULL"}[type(r[k])] for r in rows))
                for k in names}
    elif ext in {".csv", ".tsv"}:
        sep = "\t" if ext == ".tsv" else ","
        info.update(delimiter=sep, encoding="utf-8-sig")
        with path.open(encoding="utf-8-sig", newline="") as f:
            rd = csv.reader(f, delimiter=sep, strict=True)
            names = next(rd, [])
            check_header(names)
            for i, record in enumerate(rd, 1):
                if len(record) != len(names):
                    raise Stop(f"Ragged record {i} near physical line {rd.line_num}. No rows skipped.")
                if i > LIMIT:
                    raise Stop("Table too large. Make an explicit bounded extract and log its coverage.")
                rows.append(dict(zip(names, record)))
    else:
        raise Stop("Use UTF-8 CSV/TSV or a local SQLite table. Convert other formats with a logged script.")
    if info["sha256"] != digest(path):
        raise Stop("Source changed during the read. Reopen an immutable snapshot.", "run_failed")
    info.update(columns=names, rows=len(rows))
    return info, rows


def preview(path, table):
    info, rows = read_source(path, table, inventory=True)
    if rows:
        info["first"] = rows[:3]
        info["profile"] = {k: {"blank_or_null": sum(r[k] in (None, "") for r in rows),
                               "distinct_raw": len({r[k] for r in rows})} for k in rows[0]}
    return info


def compare(left, right, table, mapping):
    """Compare multisets, never assume row alignment or silently discard repeated records."""
    a, x = read_source(left)
    b, y = read_source(right, table)
    if not mapping or not isinstance(mapping, dict):
        raise Stop('Map each left column to [right column, "number" or "text"].')
    for k, spec in mapping.items():
        if (k not in a["columns"] or not isinstance(spec, list) or len(spec) != 2
                or spec[0] not in b["columns"] or spec[1] not in ["number", "text"]):
            raise Stop(f"Check column names and comparison type for {k}")

    def token(v, mode):
        if v is None:
            return ("null", "")
        if mode == "text":
            return ("text", str(v))
        try:
            d = Decimal(str(v))
        except InvalidOperation as e:
            raise Stop(f"Non-numeric projection {v!r}. Compare raw text or resolve missing codes.") from e
        if not d.is_finite():
            raise Stop("Nonfinite value in numeric projection.")
        return ("number", d)

    def project(rows, side):
        return Counter(tuple(token(r[spec[0] if side else k], spec[1]) for k, spec in mapping.items())
                       for r in rows)

    akeys, bkeys = project(x, 0), project(y, 1)
    differences = {}
    for label, counter in [("left_only", akeys - bkeys), ("right_only", bkeys - akeys)]:
        differences[label] = {"records": sum(counter.values()),
                              "examples": [{"values": [[t, str(v)] for t, v in key], "count": n}
                                           for key, n in counter.most_common(4)]}
    return {"left": a, "right": b, "mapping": mapping, "equal_projection": akeys == bkeys,
            "differences": differences, "rule": "multiset, exact decimal or text, SQL NULL distinct from empty"}
