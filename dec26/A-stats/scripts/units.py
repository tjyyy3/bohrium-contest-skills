"""Trace row, unit and cluster denominators in original records without inferring independence."""
import argparse
from collections import Counter, defaultdict
import csv
from fractions import Fraction
import json
from pathlib import Path
import sys

from compare import rows, value
from stats import decimal


def shared(mapping):
    return sum(len(s) > 1 for s in mapping.values())


def profile(a):
    keys = [k for k in (a.arm, a.unit, a.cluster, a.time, a.outcome) if k]
    if len(set(keys)) != len(keys):
        raise ValueError("select distinct fields for different roles")
    if a.numeric and not a.outcome:
        raise ValueError("--numeric requires an outcome")
    if a.when and not a.time:
        raise ValueError("--when needs --time")
    table = defaultdict(list)
    arms, batches, membership = (defaultdict(set) for _ in range(3))
    times = set()
    skipped = 0
    for loc, row in rows(a):
        def field(k):
            x = value(row, k, loc)
            if not x:
                raise ValueError(f"{loc}: blank {k} prevents identifying units or strata")
            return x
        t = field(a.time) if a.time else ""
        if a.when and a.when != t:
            skipped += 1
            continue
        times.add(t)
        u = field(a.unit)
        g = field(a.arm) if a.arm else "all"
        b = field(a.cluster) if a.cluster else ""
        arms[u].add(g)
        if a.cluster:
            batches[b].add(g)
            membership[u].add(b)
        obs = value(row, a.outcome, loc) if a.outcome else ""
        if obs in a.missing:
            obs = None
        elif a.numeric:
            try:
                obs = Fraction(decimal(obs))
            except ValueError as exc:
                raise ValueError(f"{loc}: check numeric outcome or missing code") from exc
        table[g].append((u, b, t, obs))
    if not table:
        raise ValueError("no selected records")
    result = {"source": Path(a.source).name, "rows_outside_time": skipped,
              "distinct_units": len(arms), "units_in_multiple_arms": shared(arms),
              "groups": [], "notes": ["ID counts require globally consistent labels; verify allocation and nesting."]}
    if a.cluster:
        result.update(distinct_clusters=len(batches), clusters_in_multiple_arms=shared(batches),
                      units_in_multiple_clusters=shared(membership))
    if a.time:
        result["time_points"] = len(times)
    if a.numeric and len(times) > 1:
        result["notes"].append("multiple time points; choose --when before comparing means")
    for g, entries in table.items():
        counts = Counter(e[0] for e in entries)
        group = {"arm": g, "rows": len(entries), "distinct_units": len(counts),
                 "units_with_repeats": sum(n > 1 for n in counts.values())}
        if a.cluster:
            group["distinct_clusters"] = len({e[1] for e in entries})
        if a.time:
            group["extra_rows_within_unit_time"] = len(entries)-len({(e[0], e[2]) for e in entries})
        if a.outcome:
            values = defaultdict(list)
            for u, b, t, x in entries:
                if x is not None:
                    values[u].append(x)
            n = sum(map(len, values.values()))
            group.update(observed_rows=n, missing_rows=len(entries)-n,
                         units_without_observation=len(counts)-len(values))
            if a.numeric and len(times) == 1 and n:
                group["mean_by_row"] = float(sum(map(sum, values.values()))/n)
                group["mean_by_unit"] = float(sum(sum(v)/len(v) for v in values.values())/len(values))
        result["groups"].append(group)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source")
    ap.add_argument("--path", default="", help="JSON pointer to the original array of records")
    ap.add_argument("--unit", required=True, help="globally consistent unit ID")
    ap.add_argument("--arm")
    ap.add_argument("--cluster")
    ap.add_argument("--time")
    ap.add_argument("--when", help="select one actual time label")
    ap.add_argument("--outcome")
    ap.add_argument("--missing", action="append", default=[""])
    ap.add_argument("--numeric", action="store_true", help="confirm commensurate numeric observations")
    print(json.dumps(profile(ap.parse_args()), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, ArithmeticError, csv.Error, TypeError, KeyError, IndexError) as exc:
        print("Cannot inventory:", exc, file=sys.stderr)
        sys.exit(2)
