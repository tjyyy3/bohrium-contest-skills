"""Explicit, conditional numerical checks; no automatic manuscript verdicts."""
import argparse
import csv
from pathlib import Path
from decimal import Decimal as D
import json
import math
import re
import sys


def decimal(text):
    text = text.strip().replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d{1,3})?", text):
        raise ValueError("use finite decimal values, preserving printed precision")
    return D(text)


def half(x):
    return D("0.5").scaleb(x.as_tuple().exponent)


def probability(s):
    x = decimal(s)
    if not 0 <= x <= 1:
        raise ValueError("probability outside [0,1]")
    return x


def p_side(raw, alpha):
    raw = raw.strip().replace("≤", "<=").replace("≥", ">=")
    raw = re.sub(r"^[pP]\s*(?=[<=>])", "", raw)
    op = re.match(r"(?:[<>]=?|=)?", raw).group()
    x = probability(raw[len(op):].strip())
    if (op == "<" and x == 0) or (op == ">" and x == 1):
        raise ValueError("empty p-value range")
    if op in ("<", "<="):
        if x < alpha or (x == alpha and op == "<"):
            return "below"
    elif op in (">", ">="):
        if x >= alpha:
            return "not_below"
    elif x + half(x) < alpha:
        return "below"
    elif x - half(x) >= alpha:
        return "not_below"
    return "uncertain"


def interval(a):
    x, lo, hi = map(decimal, (a.estimate, a.lo, a.hi))
    level = probability(a.level)
    if not 0 < level < 1 or lo > hi:
        raise ValueError("check confidence level and endpoint order")
    if a.scale == "ratio" and min(x, lo, hi) < 0:
        raise ValueError("ratio input is negative; check coding or log scale")
    null = D(1 if a.scale == "ratio" else 0)
    ci = "boundary"
    if lo - half(lo) > null or hi + half(hi) < null:
        ci = "excludes"
    elif lo + half(lo) < null < hi - half(hi):
        ci = "includes"
    alpha = 1 - level
    result = {"null": str(null), "alpha": str(alpha), "CI_vs_null": ci,
              "estimate_outside_printed_interval": not lo <= x <= hi,
              "comparison": "not_checked", "assumption": "rounded to nearest printed digit"}
    if a.p is not None:
        side = p_side(a.p, alpha)
        result["p_vs_alpha"] = side
        if not a.dual:
            result["comparison"] = "unmatched_or_unconfirmed"
        elif ci == "boundary" or side == "uncertain":
            result["comparison"] = "rounding_or_bound_ambiguous"
        elif (side == "below") != (ci == "excludes"):
            result["comparison"] = "conditional_discrepancy"
        else:
            result["comparison"] = "compatible_at_threshold"
    return result


def reported(a):
    """Use original labels and retain printed decimals, including in JSON arrays."""
    from compare import rows, value
    keys = [a.estimate, a.lo, a.hi] + ([a.p] if a.p else [])
    if len(set(keys)) != len(keys):
        raise ValueError("estimate, endpoints and p must have distinct columns")
    records = []
    seen = set()
    for loc, row in rows(a, printed=True):
        if a.at and loc not in a.at:
            continue
        seen.add(loc)
        item = {"location": loc}
        try:
            if a.label:
                item["label"] = value(row, a.label, loc)
            raw = item["printed"] = {k: value(row, k, loc) for k in keys}
            absent = [k for k in (a.estimate, a.lo, a.hi) if not raw[k]]
            if absent:
                raise ValueError("missing " + ", ".join(absent))
            p = raw[a.p] if a.p else None
            spec = argparse.Namespace(estimate=raw[a.estimate], lo=raw[a.lo],
                                      hi=raw[a.hi], p=p or None, level=a.level,
                                      scale=a.scale, dual=a.dual)
            item.update(interval(spec))
            if a.p and not p:
                item["reason"] = "p not reported"
        except (ValueError, ArithmeticError) as exc:
            item.update(comparison="unavailable", reason=str(exc))
        records.append(item)
    absent = sorted(set(a.at)-seen)
    if absent:
        raise ValueError("selected rows absent: " + ", ".join(absent))
    if not records:
        raise ValueError("no rows")
    return {"source": Path(a.source).name, "scale": a.scale, "level": a.level,
            "duality_confirmed_by_caller": a.dual, "rows": records,
            "limit": "check row labels, scale, model and printed rounding at the source"}


def tail(a):
    x = float(decimal(a.stat))
    if not math.isfinite(x):
        raise ValueError("statistic out of range")
    df = [float(decimal(s)) for s in a.df]
    if len(df) != {"z": 0, "t": 1, "chi2": 1, "F": 2}[a.family] or any(
            not math.isfinite(t) or t <= 0 for t in df):
        raise ValueError("supply actual positive degrees of freedom: z 0, t or chi2 1, F 2")
    if a.family in ("chi2", "F") and (x < 0 or a.tail != "right"):
        raise ValueError("only nonnegative upper-tail F and chi2 tests supported")
    if a.family == "z":
        p = math.erfc((abs(x) if a.tail == "two" else x if a.tail == "right" else -x)
                      / math.sqrt(2)) / (1 if a.tail == "two" else 2)
    else:
        from scipy import stats
        law = getattr(stats, a.family.lower())(*df)
        p = float(2 * law.sf(abs(x)) if a.tail == "two" else
                  law.sf(x) if a.tail == "right" else law.cdf(x))
    if not math.isfinite(p) or p <= 0 or p > 1:
        raise ValueError("numerical range exceeded; do not report exact zero")
    return {"family": a.family, "tail": a.tail, "df": df, "p_from_printed_stat": p,
            "limit": "conditional on reference law, df and tail; printed statistic may be rounded"}


def adjust(a):
    values = [probability(s) for s in a.p]
    m = len(values)
    if m != a.size:
        raise ValueError("incomplete or mismatched family")
    order = sorted(range(m), key=values.__getitem__)
    holm = [None]*m
    bh = [None]*m
    prev = D(0)
    for rank, i in enumerate(order):
        prev = min(D(1), max(prev, values[i]*(m-rank)))
        holm[i] = float(prev)
    prev = D(1)
    for rank in range(m, 0, -1):
        i = order[rank-1]
        prev = min(prev, values[i]*m/rank)
        bh[i] = float(prev)
    return {"m": m, "Holm": holm, "BH": bh,
            "limit": "input order, numeric raw p only; justify family and target before use"}


def paired(a):
    u, v = a.gains, a.losses
    n = u + v
    if min(u, v) < 0 or n == 0:
        raise ValueError("nonnegative discordances and at least one discordant pair required")
    if n <= 1000:
        p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(u, v)+1)) / 2**n)
    else:
        from scipy.stats import binom
        p = min(1.0, 2 * float(binom.cdf(min(u, v), n, .5)))
    if p == 0:
        raise ValueError("precision exceeded; do not report p=0")
    return {"discordant_pairs": n, "two_sided_conditional_p": p,
            "limit": "independent pairs; requires joint transition counts"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    subs = ap.add_subparsers(required=True)
    ci = subs.add_parser("interval", help="printed two-sided CI: retain trailing zeros")
    ci.add_argument("estimate")
    ci.add_argument("lo")
    ci.add_argument("hi")
    ci.add_argument("--scale", choices=["diff", "ratio"], required=True)
    ci.add_argument("--level", required=True, help="confidence as proportion")
    ci.add_argument("--p")
    ci.add_argument("--dual", action="store_true",
                    help="confirm same estimand, sample, adjustment and inverted two-sided test")
    ci.set_defaults(run=interval)
    table = subs.add_parser("reported", help="read printed intervals from original table rows")
    table.add_argument("source")
    table.add_argument("--path", default="", help="JSON pointer to an array of records")
    table.add_argument("--at", action="append", default=[], help="select L2 or JSON pointer, repeatable")
    table.add_argument("--label", help="outcome column")
    table.add_argument("--estimate", required=True)
    table.add_argument("--lo", required=True)
    table.add_argument("--hi", required=True)
    table.add_argument("--p", help="p-value column")
    table.add_argument("--scale", choices=["diff", "ratio"], required=True)
    table.add_argument("--level", required=True)
    table.add_argument("--dual", action="store_true", help="same inverted test verified for selected rows")
    table.set_defaults(run=reported)
    test = subs.add_parser("test", help="p from a reported reference statistic")
    test.add_argument("family", choices=["t", "z", "F", "chi2"])
    test.add_argument("stat")
    test.add_argument("--tail", choices=["two", "left", "right"], required=True)
    test.add_argument("--df", nargs="+", default=[])
    test.set_defaults(run=tail)
    adj = subs.add_parser("adjust", help="complete raw numeric p family only")
    adj.add_argument("--size", required=True, type=int)
    adj.add_argument("p", nargs="+")
    adj.set_defaults(run=adjust)
    pair = subs.add_parser("paired", help="exact conditional McNemar, binary matched data")
    pair.add_argument("--gains", type=int, required=True)
    pair.add_argument("--losses", type=int, required=True)
    pair.set_defaults(run=paired)
    args = ap.parse_args()
    print(json.dumps(args.run(args), ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, ImportError, ArithmeticError, OSError, csv.Error, IndexError, KeyError, TypeError) as exc:
        print("Cannot calculate:", exc, file=sys.stderr)
        sys.exit(2)
