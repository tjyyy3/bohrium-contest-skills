"""Find passages in supplied records. Python 3.9+, standard library."""
import argparse
import csv
import json
import re
import sys
from pathlib import Path


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def invalid_number(value):
    raise ValueError(f"invalid JSON number {value}")


def load(path):
    ext = path.suffix.lower()
    with path.open(encoding="utf-8-sig", newline="") as f:
        if ext in (".csv", ".tsv"):
            data = csv.reader(f, delimiter="," if ext == ".csv" else "\t", strict=True)
            names = next(data, [])
            if not all(name.strip() for name in names) or not names or len(names) != len(set(names)):
                raise ValueError("missing or duplicate column name")
            out = []
            for i, values in enumerate(data, 1):
                if len(values) != len(names):
                    raise ValueError(f"wrong column count in data row {i}")
                out.append(dict(zip(names, values)))
            return out
        if ext in (".jsonl", ".ndjson"):
            return [json.loads(line, object_pairs_hook=unique, parse_constant=invalid_number) for line in f]
        return json.load(f, object_pairs_hook=unique, parse_constant=invalid_number)


def pointer(s):
    if (s and not s.startswith("/")) or re.search("~(?![01])", s):
        raise argparse.ArgumentTypeError(f"invalid JSON Pointer {s!r}")
    return s


def get(obj, path):
    for key in path.split("/")[1:]:
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, dict):
            obj = obj.get(key)
        elif isinstance(obj, list) and re.fullmatch("0|[1-9][0-9]*", key) and int(key) < len(obj):
            obj = obj[int(key)]
        else:
            return None
    return obj


def children(obj, path):
    for k, value in (obj.items() if isinstance(obj, dict) else enumerate(obj)):
        yield path + "/" + str(k).replace("~", "~0").replace("/", "~1"), value


def strings(obj, path):
    if isinstance(obj, str) and obj.strip():
        yield path, obj
    if isinstance(obj, (list, dict)):
        for addr, value in children(obj, path):
            yield from strings(value, addr)


def scan(data, args):
    base = args.rows or ""
    rows = get(data, base)
    if not isinstance(rows, (list, dict)):
        raise ValueError("--rows must point to an array or object")
    if isinstance(rows, dict) and args.rows is None:
        records = [("", rows)]
    else:
        records = children(rows, base)
    groups = []
    for terms in args.any or []:
        if any(not term.strip() for term in terms):
            raise ValueError("empty search term")
        groups.append(re.compile("|".join(map(re.escape, terms)), re.IGNORECASE))
    seen = {"id": {}, "work": {}}
    for path, row in records:
        result = {"at": path}
        for field, index in seen.items():
            for sel in getattr(args, field) or []:
                val = get(row, sel)
                if type(val) in (int, str) and str(val).strip():
                    result[field] = val
                    result[field + "_at"] = path + sel
                    if val in index:
                        result["repeat_" + field] = index[val]
                    else:
                        index[val] = path
                    break
            else:
                if getattr(args, field):
                    result.setdefault("unresolved", []).append(field)
        leaves = {}
        for sel in args.text:
            part = dict(strings(get(row, sel), path + sel))
            if not part:
                result.setdefault("no_text_at", []).append(path + sel)
            leaves.update(part)
        # One witness per group per leaf. Merge overlapping excerpt windows.
        found, excerpts = set(), []
        for addr, value in leaves.items():
            windows = []
            for n, group in enumerate(groups):
                m = group.search(value)
                if m:
                    found.add(n)
                    windows.append((max(0, m.start()-32), min(len(value), m.end()+32)))
            if not groups:
                windows.append((0, min(88, len(value))))
            merged = []
            for a, b in sorted(windows):
                if merged and a <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], b)
                else:
                    merged.append([a, b])
            for a, b in merged:
                excerpts.append({"at": addr, "span": [a, b], "text": value[a:b]})
        if not leaves:
            result["state"] = "no_text"
        elif len(found) < len(groups):
            result["state"] = "miss"
        else:
            result["state"] = "hit" if groups else "preview"
            result["excerpts"] = excerpts
        yield result


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("file", type=Path)
    p.add_argument("--rows", type=pointer, help="pointer to records, default root array or single object")
    p.add_argument("--id", type=pointer, nargs="+", help="record ID paths, first available")
    p.add_argument("--work", type=pointer, nargs="+", help="source ID paths, first available")
    p.add_argument("--text", type=pointer, nargs="+", default=[""], help="relative paths to search")
    p.add_argument("--any", nargs="+", action="append", help="OR within group, AND across groups")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    try:
        result = list(scan(load(args.file), args))
        report = {"source": args.file.name, "count": len(result)}
        if args.any:
            report["hit_rows"] = [r.get("id", r["at"]) for r in result if r["state"] == "hit"]
        report["records"] = result
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (OSError, ValueError, csv.Error, RecursionError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
