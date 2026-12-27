"""Explicit mapping from exported records to measured units."""
from collections import Counter, defaultdict
from datetime import datetime
import json
import math
import re

from methods import summarize
from tables import Stop

NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
ALLOWED = set("case_id source table fields value group x levels design method record_id unit_id "
              "duplicates replicates independence rationale alpha max_loss practical_limit "
              "assumption_note pairwise provenance".split())
KINDS = {"number", "category", "id", "date"}
UNKNOWN = {"", "?", "unknown", "n/a", "na", "none", "null", "tbd", "未知", "不明", "待确认"}


def known(v):
    return isinstance(v, str) and v.strip().lower() not in UNKNOWN


def clear_unit(unit):
    if not known(unit):
        return False
    ambiguous = ("?", "？", "未知", "不明", "不详", "未提供", "待核", "待定", "未确定",
                 "未说明", "未指定", "待确认", "或", "混合", "不确定", "unknown", "unclear",
                 "mixed", "unspecified", "not provided", " or ", " / ", "|", "、")
    return unit.strip() not in {"-", "—"} and not any(s in unit.lower() for s in ambiguous)


def validate(plan, columns):
    extra = sorted(set(plan) - ALLOWED)
    if extra:
        raise Stop(f"Unknown plan keys {extra}. Check spellings.")
    fields = plan.get("fields")
    if not isinstance(fields, dict) or not fields or set(fields) - set(columns):
        raise Stop(f"Map fields to exact source headers. Present {columns}")
    for k, spec in fields.items():
        if k == "@row":
            raise Stop("Reserved field @row. Preserve and rename it in a documented copy.")
        if not isinstance(spec, dict) or spec.get("kind") not in KINDS:
            raise Stop(f"Specify kind for {k}: number, category, id or date.")
        allowed = {"kind", "missing", "meaning"} | {
            "number":{"unit", "min", "max"}, "category":{"allowed"}, "id":set(), "date":{"format"}
        }[spec["kind"]]
        if set(spec) - allowed:
            raise Stop(f"Check field options for {k}: {sorted(set(spec)-allowed)}")
        for key in ("missing", "allowed"):
            z = spec.get(key, [])
            if not isinstance(z, list) or not all(isinstance(v, str) for v in z):
                raise Stop(f"{k}.{key} must be a list of exact strings.")
        if set(spec.get("missing", [])) & set(spec.get("allowed", [])):
            raise Stop(f"{k} has a code marked both valid and missing.")
        for key in ["min", "max"]:
            if key in spec and (type(spec[key]) not in (int, float) or not math.isfinite(spec[key])):
                raise Stop(f"{k}.{key} must be finite.")
        if spec.get("min", -math.inf) > spec.get("max", math.inf):
            raise Stop(f"Reversed bounds for {k}")
    for entry in ("provenance","independence","rationale","assumption_note"):
        if entry in plan and not isinstance(plan[entry],str):
            raise Stop(f"{entry} needs a text explanation.")
    for key in ["record_id", "unit_id"]:
        v = plan.get(key, [])
        if (not isinstance(v, list) or not all(isinstance(k,str) for k in v) or len(v)!=len(set(v))
                or any(k not in fields for k in v) and not (key == "unit_id" and v == ["@row"])):
            raise Stop(f"{key} must be an array of distinct mapped fields.")
    for key in ["group", "x", "value"]:
        if key in plan:
            name = plan[key]
            if name not in fields:
                raise Stop(f"Map {key} in fields.")
            kind = fields[name]["kind"]
            if (key == "group") == (kind == "number"):
                raise Stop(f"Use a categorical grouping field and numeric measurements. Check {name}.")
    lvl = plan.get("levels", [])
    if (not isinstance(lvl, list) or not all(isinstance(v, str) and v for v in lvl)
            or len(lvl) != len(set(lvl))):
        raise Stop("levels must be a list of distinct nonempty strings in reference-first order.")
    if plan.get("duplicates", "review") not in {"keep", "drop_exact", "review"}:
        raise Stop("duplicates must be keep, drop_exact or review.")
    if plan.get("replicates", "reject") not in {"reject", "mean"}:
        raise Stop("replicates must be reject or mean.")
    for key, default in [("alpha", .05), ("max_loss", 0)]:
        v = plan.get(key, default)
        if type(v) not in (int, float) or not 0 <= v < 1 or (key == "alpha" and not .0001 <= v <= .2):
            raise Stop(f"Check {key}. alpha in [0.0001, 0.2], max_loss in [0, 1).")
    if type(plan.get("pairwise", False)) is not bool:
        raise Stop("pairwise must be true or false.")
    if "practical_limit" in plan:
        limit = plan["practical_limit"]
        if type(limit) not in (int, float) or not math.isfinite(limit) or limit <= 0:
            raise Stop("practical_limit must be a positive, finite magnitude in effect units.")


def parse(v, spec):
    s = "" if v is None else str(v)
    if s == "" or s in spec.get("missing", []):
        return None, "missing"
    kind = spec["kind"]
    if kind == "number":
        if not NUMBER.fullmatch(s.strip()):
            return None, "not_numeric"
        n = float(s)
        if not math.isfinite(n):
            return None, "not_finite"
        if n < spec.get("min", -math.inf) or n > spec.get("max", math.inf):
            return None, "outside_declared_range"
        return n, None
    if kind == "date":
        try:
            return datetime.strptime(s, spec.get("format", "%Y-%m-%d")).date().isoformat(), None
        except ValueError:
            return None, "invalid_date"
    if not s.strip():
        return None, "whitespace_only"
    if "allowed" in spec and s not in spec["allowed"]:
        return None, "unknown_category"
    return s, None


def profile(records, fields):
    out = {}
    for key, spec in fields.items():
        x = [r["data"][key] for r in records if r["data"][key] is not None]
        issues = Counter(r["issues"][key] for r in records if key in r["issues"])
        obj = {"kind":spec["kind"], "rows":len(records), "n":len(x), "missing":issues["missing"],
               "invalid":len(records)-len(x)-issues["missing"], "issues":dict(issues),
               "distinct":len(set(x))}
        if spec["kind"] == "number":
            obj.update(unit=spec.get("unit"), **summarize(x))
        elif spec["kind"] == "category":
            obj["counts"] = dict(Counter(x))
        elif spec["kind"] == "date" and x:
            obj.update(first=min(x), last=max(x))
        out[key] = obj
    return out


def clean(plan, rows):
    fields = plan["fields"]
    key = plan.get("record_id", [])
    policy = plan.get("duplicates", "review")
    seen, ids, repeats, conflicts = {}, {}, [], []
    records, kept, blockers, notes = [], [], [], []
    for i, row in enumerate(rows, 1):
        data, issues = {}, {}
        for k, spec in fields.items():
            data[k], problem = parse(row[k], spec)
            if problem:
                issues[k] = problem
        rec = {"row":i, "data":data, "issues":issues, "retained":True}
        records.append(rec)
        token = json.dumps(row, ensure_ascii=False, allow_nan=False)
        if token in seen:
            repeats.append([seen[token], i])
            rec["copy_of"] = seen[token]
            if policy == "drop_exact":
                rec["retained"] = False
                continue
        else:
            seen[token] = i
        if key:
            identifier = tuple(data[k] for k in key)
            if None in identifier:
                conflicts.append([i, "missing_record_key"])
            elif identifier in ids:
                conflicts.append([ids[identifier], i, "repeated_record_key"])
            else:
                ids[identifier] = i
        kept.append(rec)
    if conflicts:
        blockers.append("Missing or colliding record key. Resolve provenance before using independent units.")
    if repeats and policy == "review":
        blockers.append("Exact copies retained for review. Confirm export duplication or distinct observations.")
    if repeats and policy == "keep":
        notes.append("已按计划保留全字段相同的记录。请复核事件身份及其对复测均值权重的影响。")
        if not known(plan.get("provenance")):
            blockers.append("Document why identical rows denote distinct records in provenance.")
    if repeats and policy == "drop_exact" and not known(plan.get("provenance")):
        blockers.append("Document why exact copies are redundant exports in provenance.")
    if not key:
        notes.append("缺少记录主键，字段相同不足以证明重复导出。")
    if not kept:
        blockers.append("No usable rows in source.")
    p = profile(kept, fields)
    if any(z["invalid"] for z in p.values()):
        notes.append("Invalid values are unavailable, with reasons in clean.jsonl. Resolve against the dictionary.")
    for k, spec in fields.items():
        if spec["kind"] == "number" and not clear_unit(spec.get("unit")):
            blockers.append(f"Unknown unit or ambiguous expression for {k}. Confirm one unit. Write ratios as mg/L, dimensionless as '1'.")
    groups = defaultdict(list)
    if plan.get("group"):
        for r in kept:
            groups[r["data"][plan["group"]]].append(r)
    if len(groups) > 100:
        raise Stop("Over 100 strata. Verify the grouping column before profiling.")
    strata = [{"level":g, "fields":profile(rs,fields)} for g,rs in groups.items()]
    flags = []
    for g, rs in (groups.items() if groups else [(None, kept)]):
        for k, spec in fields.items():
            if spec["kind"] != "number":
                continue
            valid = [r for r in rs if r["data"][k] is not None]
            fences = summarize([r["data"][k] for r in valid]).get("fences")
            if fences:
                flags.extend({"row":r["row"], "field":k, "level":g, "value":r["data"][k], "fences":fences}
                             for r in valid if not fences[0] <= r["data"][k] <= fences[1])
    qc = {"read":len(rows), "retained":len(kept), "removed_exact":len(rows)-len(kept),
          "copies":repeats, "key_conflicts":conflicts, "as_read":profile(records,fields),
          "retained_fields":p, "by_level":strata, "record_flags":flags}
    return records, kept, qc, blockers, notes


OPTIONS = {"paired": {"paired_t", "sign"},
           "independent": {"student", "welch", "anova", "welch_anova", "kruskal", "mann_whitney"},
           "association": {"pearson", "spearman"}}


def assemble(plan, rows, blockers, notes):
    method = plan.get("method", "describe")
    design = plan.get("design", "records")
    if method == "describe" and "practical_limit" in plan:
        notes.append("当前仅作描述，未使用 practical_limit 判断总体效应。")
    if design == "records" and method == "describe":
        if any(k in plan for k in ("unit_id","x","levels")):
            blockers.append("Specify design to analyze units. Only retained record profiles computed.")
        return [], {}, {}
    if design not in OPTIONS or method != "describe" and method not in OPTIONS[design]:
        blockers.append("Incompatible design and method. Specify paired, independent or association.")
        return [], {}, {}
    ident = plan.get("unit_id", [])
    value, group, x = (plan.get(k) for k in ["value", "group", "x"])
    levels = plan.get("levels", [])
    assoc = design == "association"
    paired = design == "paired"
    if not ident or not value or (assoc and (not x or x == value or group or levels)):
        blockers.append("Confirm unit_id and value. For association use two distinct fields x and value, no groups.")
        return [], {}, {}
    if not assoc and (not group or len(levels) < 2 or x):
        blockers.append("Provide group and ordered levels. Subsetting requires a documented extract.")
        return [], {}, {}
    if group in ident or value in ident or x in ident or (paired and ident == ["@row"]):
        blockers.append("Check experimental IDs. Group, measured values and row order cannot define pairs.")
        return [], {}, {}
    if paired and len(levels) != 2 or method in {"welch","student","mann_whitney"} and len(levels) != 2:
        blockers.append("The selected comparison requires exactly two levels.")
        return [], {}, {}
    if plan.get("pairwise") and (method not in {"anova", "welch_anova", "kruskal"} or len(levels) > 12):
        blockers.append("Pairwise family needs an omnibus method and at most 12 levels.")
        return [], {}, {}
    if method != "describe":
        if not known(plan.get("independence")) or not known(plan.get("rationale")):
            blockers.append("State evidence for independent units and why this estimand and method fit.")
        if ident == ["@row"]:
            notes.append("逐行独立是外加假设，行号不能验证独立性。")
    keys = [value, x] if assoc else levels
    cells = defaultdict(lambda:defaultdict(list))
    bad = []
    for r in rows:
        data = r["data"]
        u = tuple(data[k] for k in ident) if ident != ["@row"] else (r["row"],)
        if None in u or not assoc and data[group] not in levels:
            bad.append(r["row"])
            continue
        for k in (keys if assoc else [data[group]]):
            cells[u][k].append((r["row"], data[k if assoc else value]))
    if bad:
        blockers.append("Missing unit, missing group or undeclared level. See unmapped_rows. Check all levels.")
    if not cells:
        blockers.append("No units with valid identifiers and group mapping.")
    observations, repeated, overlap = [], [], []
    denom, valid = Counter(), Counter()
    series = {k:[] for k in keys}
    for u, cell in cells.items():
        sides = keys if paired or assoc else list(cell)
        if not (paired or assoc) and len(sides) > 1:
            overlap.append(list(u))
        parts, reasons = {}, []
        for k in sides:
            denom[k] += 1
            pairs = cell[k]
            nums = [v for _,v in pairs if v is not None]
            parts[k] = {"rows":[i for i,_ in pairs], "n_valid":len(nums),
                        "invalid_or_missing":[i for i,v in pairs if v is None]}
            if len(pairs) > 1:
                repeated.append({"unit":list(u), "cell":k, "n":len(pairs)})
                if plan.get("replicates") != "mean" or assoc:
                    reasons.append(f"{k}:unresolved_replicates")
                    continue
            if not nums:
                reasons.append(f"{k}:no_valid_value" if pairs else f"{k}:absent")
                continue
            parts[k]["estimate"] = math.fsum(nums)/len(nums)
            valid[k] += 1
        if not (paired or assoc) and len(sides) > 1:
            reasons.append("cross_group_unit")
        obs = {"unit":list(u), "cells":parts, "included":not reasons, "reasons":reasons}
        if not reasons:
            for k in sides:
                series[k].append(parts[k]["estimate"])
            if paired:
                obs["delta"] = parts[keys[1]]["estimate"] - parts[keys[0]]["estimate"]
        observations.append(obs)
    if overlap:
        blockers.append("Same unit observed in multiple independent groups. Verify design or cluster structure.")
    if repeated:
        if plan.get("replicates") != "mean" or assoc:
            blockers.append("Repeated unit cells. Resolve timepoints or explicitly justify technical means.")
        else:
            if not known(plan.get("provenance")):
                blockers.append("Document technical replicates before averaging within units.")
            notes.append("同一单位同一条件的有效技术复测先求均值，再让各单位等权。")
            partial = sum(bool(c["invalid_or_missing"]) and c["n_valid"]>0
                          for u in observations for c in u["cells"].values())
            if partial:
                notes.append(f"{partial} 个单位条件组合存在部分复测缺失，复测次数不齐可能影响精度。")
    n = len(observations)
    used = sum(r["included"] for r in observations)
    loss = (n-used)/n if n else 1.
    by_cell = {k:{"eligible":denom[k], "available":valid[k], "analyzed":len(series[k]),
                  "unavailable_fraction":(denom[k]-valid[k])/denom[k] if denom[k] else 1.}
               for k in keys}
    if any(not series[k] for k in keys):
        blockers.append("Empty requested level or no complete units. Check labels and missingness.")
    if method != "describe" and (loss > plan.get("max_loss",0) or
                                any(s["unavailable_fraction"] > plan.get("max_loss",0) for s in by_cell.values())):
        blockers.append("Overall or within-cell loss exceeds max_loss. Investigate selection before inference.")
    if loss:
        notes.append("仅纳入可用的完整单位，缺测造成的选择偏差可能改变估计。")
    required = {value, x, group, *ident}
    invalid = [r["row"] for r in rows if any(k in required and v != "missing" for k,v in r["issues"].items())]
    if invalid:
        blockers.append("Invalid analysis values. Verify invalid_rows before inference.")
    flow = {"identified":n, "included":used, "unavailable_fraction":loss, "by_cell":by_cell,
            "unmapped_rows":bad, "invalid_rows":invalid, "cross_group_units":overlap,
            "repeated_cells":repeated, "analysis_summary":{k:summarize(v) for k,v in series.items()}}
    if paired:
        flow["delta_summary"] = summarize([r["delta"] for r in observations if r["included"]])
    return observations, series, flow
