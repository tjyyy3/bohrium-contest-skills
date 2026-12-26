"""Descriptive binary contrasts on original CSV, TSV or JSON rows. No IID inference."""
import argparse
import csv
from fractions import Fraction
import json
from pathlib import Path
import re
import sys

from evidence import read_json


def rows(args, *, printed=False):
    path = Path(args.source)
    if path.suffix.lower() == ".json":
        data = read_json(path, printed=printed)
        if args.path:
            if not args.path.startswith("/"):
                raise ValueError("--path must be a JSON pointer beginning with /")
            for key in args.path[1:].split("/"):
                key = key.replace("~1", "/").replace("~0", "~")
                data = data[int(key)] if isinstance(data, list) else data[key]
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValueError("select an array of records with --path")
        for i, row in enumerate(data):
            yield f"{args.path}/{i}", row
        return
    if args.path:
        raise ValueError("--path is for JSON only")
    with path.open(encoding="utf-8-sig", newline="") as f:
        data = csv.DictReader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ",",
                              strict=True)
        if not data.fieldnames or len(set(data.fieldnames)) != len(data.fieldnames):
            raise ValueError("missing or duplicate headers")
        for row in data:
            if None in row or None in row.values():
                raise ValueError(f"uneven row at L{data.line_num}")
            yield f"L{data.line_num}", row


def value(row, key, loc):
    if key not in row:
        raise ValueError(f"{loc}: no field {key!r}")
    raw = row[key]
    if isinstance(raw, (dict, list)):
        raise ValueError(f"{loc}: expected scalar for {key}")
    if raw is None:
        return ""
    if isinstance(raw, bool):
        return str(raw).lower()
    return str(raw).strip()


def count(row, key, loc):
    s = value(row, key, loc)
    if not re.fullmatch(r"[0-9]+", s):
        raise ValueError(f"{loc}: {key} requires nonnegative integer counts")
    return int(s)


def add(cell, delta):
    for j, x in enumerate(delta):
        cell[j] += x


def prop(cell):
    yes, n, _ = cell
    return Fraction(yes, n) if n else None


def difference(cells):
    a, b = map(prop, cells)
    return None if a is None or b is None else a - b


def number(x):
    return None if x is None else float(x)


def summarize(cells, args):
    result = {"groups": [], "difference": number(difference(cells))}
    for label, cell in zip([args.a, args.b], cells):
        y, n, m = cell
        row = {"arm": label, "events": y, "observed": n, "rate": number(prop(cell))}
        if args.outcome or args.lost:
            row["missing_in_records"] = m
        result["groups"].append(row)
    return result


def bounds(cell):
    y, n, m = cell
    if n + m == 0:
        raise ValueError("empty arm")
    return Fraction(y, n+m), Fraction(y+m, n+m)


def compare(args):
    if not args.a or not args.b or args.a == args.b:
        raise ValueError("two distinct nonempty labels required")
    if args.outcome:
        if args.total or args.lost:
            raise ValueError("--total/--lost require --events")
        if (not args.positive or not args.negative or args.positive == args.negative
                or {args.positive, args.negative}.intersection(args.missing)):
            raise ValueError("set distinct --positive and --negative outside missing codes")
    elif not args.total or args.unit or args.positive or args.negative or len(args.missing) > 1:
        raise ValueError("aggregate mode needs --events and --total; --lost is optional")
    keys = [k for k in [args.arm, args.stratum, args.unit, args.outcome,
                        args.events, args.total, args.lost] if k]
    if len(keys) != len(set(keys)):
        raise ValueError("do not assign a field to multiple roles")
    groups = [args.a, args.b]
    table, units, used, ignored = {}, set(), 0, 0
    for loc, row in rows(args):
        group = value(row, args.arm, loc)
        if group not in groups:
            if group and args.skip_other:
                ignored += 1
                continue
            raise ValueError(f"{loc}: missing or unselected arm (specify --skip-other for extra arms)")
        idx = groups.index(group)
        stratum = value(row, args.stratum, loc) if args.stratum else "all"
        if not stratum:
            raise ValueError(f"{loc}: stratum missing; define its handling first")
        cells = table.setdefault(stratum, [[0, 0, 0], [0, 0, 0]])
        if args.outcome:
            if args.unit:
                unit = value(row, args.unit, loc)
                if not unit or unit in units:
                    raise ValueError(f"{loc}: blank or repeated unit; examine pairing, time and clusters")
                units.add(unit)
            y = value(row, args.outcome, loc)
            if y in args.missing:
                delta = (0, 0, 1)
            elif y in (args.positive, args.negative):
                delta = (int(y == args.positive), 1, 0)
            else:
                raise ValueError(f"{loc}: undeclared outcome code")
        else:
            events, n = count(row, args.events, loc), count(row, args.total, loc)
            lost = count(row, args.lost, loc) if args.lost else 0
            if events > n:
                raise ValueError(f"{loc}: events exceed observed total")
            if (stratum, idx) in units and not args.disjoint:
                raise ValueError(f"{loc}: repeated aggregate cell; confirm disjoint rows before --disjoint")
            units.add((stratum, idx))
            delta = (events, n, lost)
        add(cells[idx], delta)
        used += 1
    total = [[0, 0, 0], [0, 0, 0]]
    for cells in table.values():
        for acc, cell in zip(total, cells):
            add(acc, cell)
    if not all(n + m for _, n, m in total):
        raise ValueError("no eligible records for one or both arms")
    report = {"source": Path(args.source).name, "rows_used": used, "other_rows_skipped": ignored,
              "contrast": "observed event proportion A minus B (first minus second), not causal",
              "unit_check": ("unique selected IDs" if args.unit else "not verifiable"),
              "crude": summarize(total, args), "warnings": []}
    if not args.outcome and not args.lost:
        report["warnings"].append("missing count not supplied; denominators must be observed units")
    if any(c[2] for c in total):
        a, b = map(bounds, total)
        report["crude_missing_bounds"] = [float(a[0]-b[1]), float(a[1]-b[0])]
        report["warnings"].append("bounds use all missing as 0/1 opposites; not a confidence interval")
    if difference(total) is None:
        report["warnings"].append("observed contrast unavailable: an arm has zero observed units")
    if not args.stratum:
        return report
    strata = report["strata"] = []
    missing = []
    for name, cells in table.items():
        strata.append({"stratum": name, **summarize(cells, args)})
        if difference(cells) is None:
            missing.append(name)
    if missing:
        report["no_overlap"] = missing
        report["warnings"].append("no common standardization: missing comparison within stratum")
        return report
    report["reference"] = args.reference
    def weight(cells):
        a, b = (c[1] for c in cells)
        return {"pooled": a+b, "equal": 1, "first": a, "second": b}[args.reference]
    norm = sum(map(weight, table.values()))
    std = Fraction(0)
    for row, cells in zip(strata, table.values()):
        share = Fraction(weight(cells), norm)
        row["weight"] = float(share)
        std += share * difference(cells)
    report["standardized_difference"] = float(std)
    report["opposite_directions"] = difference(total) * std < 0
    report["warnings"].append("compare targets and selection before interpreting direction")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source")
    ap.add_argument("--path", default="", help="JSON pointer to original array")
    ap.add_argument("--arm", required=True)
    ap.add_argument("--a", required=True, help="first arm label")
    ap.add_argument("--b", required=True, help="second arm label")
    ap.add_argument("--stratum")
    ap.add_argument("--reference", choices=["pooled", "equal", "first", "second"], default="pooled")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--events")
    mode.add_argument("--outcome")
    ap.add_argument("--total", help="observed count, excluding missing")
    ap.add_argument("--lost", help="additional missing outcomes")
    ap.add_argument("--disjoint", action="store_true", help="allow disjoint aggregate rows per cell")
    ap.add_argument("--unit", help="unique ID for individual rows")
    ap.add_argument("--positive")
    ap.add_argument("--negative")
    ap.add_argument("--missing", action="append", default=[""])
    ap.add_argument("--skip-other", action="store_true")
    result = compare(ap.parse_args())
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, IndexError, KeyError, TypeError, csv.Error, OverflowError) as exc:
        print("Cannot estimate:", exc, file=sys.stderr)
        sys.exit(2)
