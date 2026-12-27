"""Build the report by reconciling persisted records with the original bytes."""
from collections import Counter, defaultdict
from fractions import Fraction

from cells import decimal_string, fraction, require
from tables import load, read_csv, records, save


def tally():
    return {"count": 0, "sum": Fraction()}


def add(total, num):
    total["count"] += 1
    total["sum"] += num


def finish(total):
    return {"count": total["count"], "sum": decimal_string(total["sum"]) if total["count"] else ""}


def summarize(counter, denom):
    n = counter["present"]
    counts = {k: counter[k] for k in ("present", "raw_blank", "ok", "missing", "censored", "invalid",
                                       "outlier", "changed", "conversions", "empty_output")}
    return {**counts, "absent_column": denom - n, "missing_fraction":
            f"{counter['missing']}/{n}" if n else "undefined"}


def check_row(meta, source, table, i, start, end, groups):
    require(meta and (meta["source"], meta["file"], meta["record"], meta["line_start"], meta["line_end"]) ==
            (source, table["file"], str(i), str(start), str(end)), f"{source}: source address mismatch")
    require(meta["group"] == groups.get(source, ""), f"{source}: duplicate link mismatch")
    require(meta["disposition"] in ("keep", "exclude_duplicate", "exclude_range"),
            f"{source}: invalid disposition")


def audit(out, base, config, layout):
    duplicates = load(out / "groups.json")
    group_by_id = {s: g["group"] for g in duplicates["groups"] for s in g["members"]}
    columns = list(dict.fromkeys(f for t in layout for f in t["fields"]))
    by_field = {f: {"input": Counter(), "kept": Counter()} for f in columns}
    causes = defaultdict(Counter)
    before, retained, numeric_ok = defaultdict(tally), defaultdict(tally), defaultdict(tally)
    source_values = defaultdict(tally)
    states, metrics = Counter(), defaultdict(Counter)
    totals, actions = Counter(), Counter()
    kept_ids, all_ids = set(), set()
    meta_rows = read_csv(out / "rows.csv")
    ledger = read_csv(out / "ledger.csv")
    results = {True: read_csv(out / "cleaned.csv"), False: read_csv(out / "excluded.csv")}
    for n, table in enumerate(config["tables"], 1):
        raw_rows = records(base, table)
        header, fields = next(raw_rows)
        absent = set(columns) - set(fields)
        for i, start, end, raw in raw_rows:
            source = f"s{n}:{i}"
            all_ids.add(source)
            meta = next(meta_rows, None)
            check_row(meta, source, table, i, start, end, group_by_id)
            keep = meta["disposition"] == "keep"
            if keep:
                kept_ids.add(source)
            actions[meta["disposition"]] += 1
            if "key_unresolved" in meta["issues"].split(" | "):
                totals["unresolved_keys"] += 1
            result = next(results[keep], None)
            require(result and result["__source"] == source and result["__issues"] == meta["issues"],
                    f"{source}: row partition mismatch")
            require(all(result[f] == "" for f in absent), f"{source}: value in absent column")
            for j, field in enumerate(fields, 1):
                c = next(ledger, None)
                loc = f"{source}/{field}"
                require(c and all(c[k] == meta[k] for k in ("source", "file", "record", "line_start",
                        "line_end", "disposition", "group")), f"{loc}: ledger address mismatch")
                require((c["column"], c["raw_field"], c["raw"], c["field"], c["clean"]) ==
                        (str(j), header[j-1], raw[j-1], field, result[field]), f"{loc}: value mismatch")
                changed = int(c["raw"] != result[field])
                require(c["changed"] == str(changed), f"{loc}: change flag mismatch")
                totals["cells"] += 1
                totals["changed"] += changed
                converted = int(c["conversion"] == "yes")
                totals["conversions"] += converted
                state = c["state"]
                states[state] += 1
                if state != "ok":
                    causes[field][state + ":" + c["reason"]] += 1
                for scope in (("input", "kept") if keep else ("input",)):
                    acc = by_field[field][scope]
                    acc["present"] += 1
                    acc["raw_blank"] += int(not c["raw"].strip())
                    acc[state] += 1
                    acc["changed"] += changed
                    acc["conversions"] += converted
                    acc["empty_output"] += int(not result[field])
                if field not in config.get("measures", {}):
                    continue
                label = state + (":" + c["reason"] if c["reason"] else "")
                require((result[field + "__qc"], result[field + "__target"]) == (label, c["target"]),
                        f"{loc}: QC or unit label mismatch")
                key = field, c["metric"], c["target"]
                metrics[key][state] += 1
                if c["exact"]:
                    original = fraction(c["token"])
                    exact = original * fraction(c["factor"]) + fraction(c["offset"])
                    require(exact == Fraction(c["exact"]), f"{loc}: affine conversion mismatch")
                if result[field]:
                    require(c["exact"] and state in ("ok", "outlier"), f"{loc}: undocumented number")
                    val = fraction(result[field])
                    require(val == exact or "round_half_even" in c["rule"], f"{loc}: silent rounding")
                    add(source_values[key + (c["unit_in"],)], original)
                    add(before[key], val)
                    if keep:
                        add(retained[key], val)
                        if state == "ok":
                            add(numeric_ok[key], val)
    for stream in (meta_rows, ledger, *results.values()):
        require(next(stream, None) is None, "extra persisted records")
    require(set(group_by_id) <= all_ids, "nonexistent duplicate source")
    for group in duplicates["groups"]:
        require(group["kept"] == [s for s in group["members"] if s in kept_ids],
                f"{group['group']}: retained links differ")
    count = len(all_ids)
    require(sum(t["rows"] for t in layout) == count, "source count differs")
    fields = {f: {"input": summarize(d["input"], count),
                  "kept": summarize(d["kept"], len(kept_ids)), "causes": causes[f]}
              for f, d in by_field.items()}
    checksums = [{"field": k[0], "metric": k[1], "target": k[2], "states": v,
                  "standardized_before": finish(before[k]), "kept_numeric": finish(retained[k]),
                  "kept_qc_ok": finish(numeric_ok[k])} for k, v in metrics.items()]
    raw_groups = [{"field": k[0], "metric": k[1], "target": k[2], "source_unit": k[3], **finish(v)}
                  for k, v in source_values.items()]
    report = {
        "rows": {"input": count, "kept": len(kept_ids), "excluded": count - len(kept_ids),
                 "by_action": actions, "unresolved_keys": totals["unresolved_keys"]},
        "cells": {"input": totals["cells"], "changed": totals["changed"],
                  "conversions": totals["conversions"],
                  "states": Counter({s: states[s] for s in ("ok", "missing", "censored", "outlier", "invalid")})},
        "duplicate_groups": Counter(g["kind"] for g in duplicates["groups"]),
        "near_groups": len(duplicates["near_review_only"]),
        "groups_with_multiple_kept": sum(len(g["kept"]) > 1 for g in duplicates["groups"]),
        "tables": layout, "fields": fields, "checksums": checksums, "source_tokens": raw_groups,
        "scope": "Record checksums only. Source tokens cover numbers rendered before row exclusions. "
                 "Kept numeric includes flags. QC-ok filters the measurement only, not key conflicts. "
                 "Causes and states count input cells. Missing excludes censored and invalid."
    }
    save(out / "report.json", report)
    return report
