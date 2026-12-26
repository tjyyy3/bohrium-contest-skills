"""Replay only the 3+4 paired-error design in examples/demo.json."""
import argparse
import csv
import json
import sys
from fractions import Fraction
from pathlib import Path
from statistics import mean, median

from locate import children, get, load, pointer


def samples(row, field, n, path):
    values = get(row, field)
    if not isinstance(values, list) or len(values) != n or any(
        type(v) not in (float, int) for v in values
    ):
        raise ValueError(f"{path + field} needs {n} numbers in time order")
    return [Fraction(str(v)) for v in values]


def replay(data, args):
    if args.expect < 1:
        raise ValueError("--expect must be positive")
    rows = get(data, args.rows)
    if not isinstance(rows, (list, dict)) or not rows:
        raise ValueError("missing or empty series")
    results, ids, control, method = [], set(), [], []
    for path, row in children(rows, args.rows):
        label = get(row, args.id)
        if type(label) not in (int, str) or not str(label).strip() or label in ids:
            raise ValueError(f"missing or repeated unit at {path + args.id}")
        ids.add(label)
        warm = samples(row, args.start, 3, path)
        base, fitted = warm[-1], median(warm)
        future = samples(row, args.test, 4, path)
        a = mean(abs(x - base) for x in future)
        b = mean(abs(x - fitted) for x in future)
        control.append(a)
        method.append(b)
        results.append({"id": label, "at": path, "last_mae": float(a),
                        "median_mae": float(b), "worse": b > a})
    if len(results) != args.expect:
        return {"units": results, "decision": "undetermined", "expected_units": args.expect,
                "observed_units": len(results), "coverage_issue": "check the intended units"}
    a, b = mean(control), mean(method)
    harmed = any(x["worse"] for x in results)
    summary = {"units": results, "mean_last": float(a), "mean_median": float(b),
               "no_worse": not harmed}
    if a:
        gain = 1 - b/a
        summary["reduction"] = float(gain)
        summary["decision"] = "stop" if harmed or gain < Fraction(1, 5) else "consider_expansion"
    else:
        summary["reduction_issue"] = "zero baseline"
        summary["decision"] = "stop" if harmed else "undetermined"
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("file", type=Path, nargs="?", default=Path(__file__).parent / "examples/demo.json")
    p.add_argument("--rows", type=pointer, default="/回放/棚")
    p.add_argument("--id", type=pointer, default="/编号")
    p.add_argument("--start", type=pointer, default="/启动")
    p.add_argument("--test", type=pointer, default="/留出")
    p.add_argument("--expect", type=int, default=2, help="planned unit count, default 2")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        result = replay(load(args.file), args)
        result["source"] = args.file.name
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, csv.Error, OverflowError, RecursionError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
