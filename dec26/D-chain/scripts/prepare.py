"""A record is a source ordinal. A unit is the denominator of the analysis."""
import json
import math
from collections import Counter, defaultdict
from statistics import fmean, median, stdev
from tables import (Stop, blank, columns, dump, key_of, link, load, mirror_check, number,
                    profile, require, text, write_table)


def quantile(xs, p):
    vals = sorted(xs)
    pos = p * (len(vals)-1)
    j = int(pos)
    return vals[j] + (pos-j) * (vals[min(j+1, len(vals)-1)]-vals[j])


def describe(xs):
    if not xs:
        return {"n": 0}
    out = dict(n=len(xs), total=math.fsum(xs), mean=fmean(xs), median=median(xs),
               q1=quantile(xs,.25), q3=quantile(xs,.75), min=min(xs), max=max(xs))
    if len(xs) > 1:
        out["sd"] = stdev(xs)
    return out


def rules_for(plan, rows, ids):
    rules = plan.get("numbers", {})
    require(isinstance(rules, dict), "numbers must map source fields to rules")
    columns(rows, list(rules))
    outputs = {}
    for c, spec in rules.items():
        require(isinstance(spec, dict) and not set(spec)-{
            "unit", "as", "missing", "min", "max", "scale", "offset", "units_from", "conversions"
        }, "Unknown numeric rule", field=c, rule=spec)
        target = spec.get("as", c)
        require(c not in ids and target not in outputs and target not in {"id","group","index"} and isinstance(target,str) and target.strip()
                and not target.startswith("__dc_") and (target == c or target not in rows[0]),
                "Field role or rename collision", field=c, target=target)
        require(isinstance(spec.get("missing", []), list) and
                all(isinstance(v,str) for v in spec.get("missing",[])),
                "missing must be an array of exact text tokens", field=c)
        if "units_from" in spec:
            columns(rows, [spec["units_from"]])
            require(spec.get("conversions") and "scale" not in spec and "offset" not in spec
                    and spec.get("unit"), "Give per-unit [scale, offset] and target unit", field=c)
            pairs = list(spec["conversions"].values())
        else:
            require("conversions" not in spec, "Missing units_from", field=c)
            pairs = [[spec.get("scale", 1), spec.get("offset", 0)]]
        for pair in pairs:
            require(isinstance(pair, list) and len(pair)==2 and
                    all(type(n) in (int, float) and math.isfinite(n) for n in pair) and pair[0] != 0,
                    "Invalid affine conversion", field=c)
        for bound in ("min", "max"):
            if bound in spec:
                require(type(spec[bound]) in (int, float) and math.isfinite(spec[bound]),
                        "Invalid numeric bound", field=c)
        require(spec.get("min", -math.inf) <= spec.get("max", math.inf), "Reversed bounds", field=c)
        outputs[target] = dict(spec, source=c)
    return outputs


def convert(raw, r, rule):
    if blank(raw) or text(raw).strip() in rule.get("missing", []):
        return None, "missing"
    n = number(raw)
    if n is None:
        return None, "invalid_type"
    if "units_from" in rule:
        u = text(r[rule["units_from"]])
        if u not in rule["conversions"]:
            return None, "unknown_unit"
        a, b = rule["conversions"][u]
    else:
        a, b = rule.get("scale",1), rule.get("offset",0)
    n = n*a + b
    if not math.isfinite(n):
        return None, "nonfinite"
    if n < rule.get("min", -math.inf) or n > rule.get("max", math.inf):
        return None, "outside_bounds"
    return n, "converted" if a != 1 or b != 0 else "parsed"


def alignment(original,plan,rules,identifiers,out):
    join=plan.get("join",{})
    model=plan.get("model",{})
    converted={v["source"]:k for k,v in rules.items()}
    rows=[]
    for c in list(original)+list(join.get("add",{})):
        target=converted.get(c,c)
        role=[]
        if c in plan.get("key",[]):
            role.append("record_key")
        if c in identifiers:
            role.append("unit")
        if c==plan.get("group"):
            role.append("group")
        if c in join.get("on",{}):
            role.append("lookup_key")
        if c in converted:
            role.append("numeric")
        if any(x.get("units_from")==c for x in rules.values()):
            role.append("unit_label")
        if target==model.get("target"):
            role.append("requested_response")
        if target in model.get("features",[]):
            role.append("requested_feature")
        if target in model.get("exclude",[]):
            role.append("excluded")
        spec=rules.get(target,{})
        rows.append(dict(table=plan["source"] if c in original else join["source"],
                         column=join.get("add",{}).get(c,c),output=target,
                         role="+".join(role) or "preserved_only",lookup_key=join.get("on",{}).get(c,""),
                         mirror=plan["mirror"].get("map",{}).get(c,c) if "mirror" in plan and c in original else "",
                         unit=spec.get("unit",""),
                         missing=json.dumps(spec.get("missing",[]),ensure_ascii=False) if spec else "",
                         scale=spec.get("scale",1) if spec and "units_from" not in spec else "",
                         offset=spec.get("offset",0) if spec and "units_from" not in spec else "",
                         units_from=spec.get("units_from",""),
                         conversions=json.dumps(spec["conversions"],ensure_ascii=False) if "conversions" in spec else "",
                         lower=spec.get("min",""),upper=spec.get("max",""),
                         before_outcome=model.get("available",{}).get(target,"")))
    write_table(out/"fields.csv",rows)


def prepare(root, plan, out, event, result):
    def fetch(ref, role):
        info, records = load(root, ref, plan.get("read"))
        result["tables"][role] = info
        require(not any(c.startswith("__dc_") for c in info["columns"]), "Reserved __dc_ name")
        event("read."+role, source=ref, rows=len(records), columns=info["columns"])
        return records
    raw = fetch(plan["source"], "observations")
    orig = list(raw[0])
    write_table(out/"raw.csv", raw)
    dump(out/"profile.json", profile(raw, orig))
    qc = result["quality"]
    qc["input_rows"] = len(raw)
    qc["repeated_values"] = len(raw)-len({tuple(r.values()) for r in raw})
    if "expect" in plan:
        expected = plan["expect"]
        require(not set(expected)-{"rows", "columns"}, "Unknown source constraint")
        require(expected.get("rows",len(raw)) == len(raw), "Unexpected source row count",
                expected=expected.get("rows"), observed=len(raw))
        columns(raw, expected.get("columns", []))
    mirror = plan.get("mirror")
    if mirror is not None:
        require(not set(mirror)-{"source","map"} and mirror["source"]!=plan["source"], "Invalid mirror")
        alternate = fetch(mirror["source"], "mirror")
        qc["mirror"] = mirror_check(raw,alternate,mirror,plan.get("numbers",{}))
        event("reconcile", **qc["mirror"])
    key = plan.get("key",[])
    columns(raw,key)
    policy = plan.get("duplicates","reject" if key else "keep")
    require(policy in ({"reject","exact"} if key else {"keep"}),
            "With key use reject/exact. Without identity keep all records.")
    edits, seen, rows, refs = [], {}, [], []
    for i, row in enumerate(raw,1):
        if key:
            k = key_of(row,key,i)
            if k in seen:
                j = seen[k]
                require(raw[j-1]==row and policy=="exact", "Repeated or conflicting observation key",
                        key=k, source_records=[j,i], changed=[c for c in orig if row[c]!=raw[j-1][c]])
                edits.append(dict(record=i, action="collapse_exact", retained=j))
                continue
            seen[k] = i
        rows.append(row.copy())
        refs.append(i)
    qc.update(retained_rows=len(rows), collapsed=len(raw)-len(rows), key=key, policy=policy)
    event("identity", before=len(raw), after=len(rows), policy=policy, key=key)
    lookups = [""]*len(rows)
    if "join" in plan:
        cfg = plan["join"]
        require(not set(cfg)-{"source","on","add"}, "Unknown join option")
        require(not any(c.startswith("__dc_") for c in cfg.get("add",{})), "Reserved join alias")
        right = fetch(cfg["source"],"lookup")
        write_table(out/"lookup.csv",right)
        lookups, qc["join"] = link(rows,right,cfg,refs)
        event("join", **qc["join"])
    unit = plan["unit"]
    require(unit == "row" or (isinstance(unit,list) and unit), "Specify unit as row or nonempty key list")
    ids = [] if unit=="row" else unit
    columns(rows, ids)
    group = plan.get("group")
    paired = plan.get("paired", False)
    require(type(paired) is bool and (not paired or ids and group), "Pairing needs unit keys and group")
    if group is not None:
        columns(rows, [group])
        require(group not in ids, "Group must not be part of unit identity")
    require("levels" not in plan or group, "Levels need group")
    levels = plan.get("levels")
    if levels is not None:
        require(isinstance(levels,list) and levels and len(levels)==len(set(levels)) and
                all(isinstance(x,str) and x.strip() for x in levels), "Specify ordered text levels")
    group_names = []
    members, groups_by_id = defaultdict(list), defaultdict(set)
    for i,r in zip(refs,rows):
        k = key_of(r,ids,i) if ids else (str(i),)
        g = text(r[group]) if group else "all"
        require(not blank(g) and (levels is None or g in levels), "Missing or unexpected group",
                record=i, group=g, levels=levels)
        if g not in group_names:
            group_names.append(g)
        groups_by_id[k].add(g)
        require(paired or len(groups_by_id[k])==1, "Same analysis unit appears in multiple groups",
                unit=k, groups=sorted(groups_by_id[k]), record=i)
        members[(k,g)].append(i)
    levels = levels or group_names
    require(not paired or len(levels)==2, "Pairing requires two conditions")
    rules = rules_for(plan,rows,set(key+ids+[group]))
    require(rules or not any(plan.get(s) for s in ("compare","correlate","model","paired")),
            "No numeric fields for analysis")
    result["field_map"] = rules
    alignment(orig,plan,rules,ids,out)
    result["evidence"]["roles"]="fields.csv"
    counts = {c:Counter() for c in rules}
    clean = {}
    for i, r, j in zip(refs, rows, lookups):
        dest = {c:x for c,x in r.items() if c not in plan.get("numbers",{})}
        dest.update(__dc_record=i, __dc_lookup=j)
        for c,spec in rules.items():
            src = spec["source"]
            n, action = convert(r[src], r, spec)
            dest[c] = n
            counts[c][action] += 1
            if action != "parsed":
                edits.append(dict(record=i, source=src, field=c, action=action, raw=r[src],
                                  clean=n, from_unit=r.get(spec.get("units_from"),"")))
        clean[i] = dest
    qc["cells"] = {}
    for c,spec in rules.items():
        src = spec["source"]
        values = [r[c] for r in clean.values() if r[c] is not None]
        step = dict(actions=dict(counts[c]), valid=len(values), excluded=len(rows)-len(values),
                    before_source_unit=describe([n for r in raw if src in r and (n:=number(r[src])) is not None]),
                    after_output_unit=describe(values))
        if len(values)>=4:
            q1,q3 = quantile(values,.25),quantile(values,.75)
            lo,hi = q1-1.5*(q3-q1), q3+1.5*(q3-q1)
            flagged = [i for i,r in clean.items() if r[c] is not None and not lo<=r[c]<=hi]
            step["tukey"] = dict(lower=lo,upper=hi,flagged=len(flagged),removed=0)
            for i in flagged:
                edits.append(dict(record=i, field=c, action="flag_only", clean=clean[i][c]))
        qc["cells"][c] = step
        if any(counts[c][s] for s in ["invalid_type","unknown_unit","nonfinite"]):
            result["issues"].append(dict(kind="review", message=c+": invalid type, nonfinite or unknown unit", counts=dict(counts[c])))
        if not values:
            result["issues"].append(dict(kind="insufficient", message=c+": no eligible measurements"))
    write_table(out/"clean.csv",list(clean.values()))
    write_table(out/"changes.csv",edits,["record","source","field","raw","from_unit","clean","action","retained"])
    result["changes"] = {"file":"changes.csv","entries":len(edits),"rules":"repro/plan.json"}
    event("clean", cells={c:dict(n) for c,n in counts.items()}, entries=len(edits), rules=rules)
    units, lineage = [], []
    for (k,g), positions in members.items():
        ix = len(units)+1
        u = dict(id=k, group=g, index=ix)
        for c in rules:
            valid = [i for i in positions if clean[i][c] is not None]
            vs = [clean[i][c] for i in valid]
            u[c] = fmean(vs) if vs else None
            lineage.append(dict(unit_row=ix, field=c, source_n=len(positions), valid_n=len(vs),
                                total=math.fsum(vs), mean=u[c], records=" ".join(map(str,positions)),
                                used=" ".join(map(str,valid))))
        units.append(u)
    write_table(out/"units.csv", [
        dict(__dc_unit=u["index"], __dc_key=json_key(u["id"]), __dc_group=u["group"],
             **{c:u[c] for c in rules}) for u in units])
    write_table(out/"lineage.csv",lineage,
                ["unit_row","field","source_n","valid_n","total","mean","records","used"])
    qc.update(unit=unit, distinct_units=len(groups_by_id), unit_group_rows=len(units),
              group=group or "(none)", levels=levels, paired=paired)
    if set(levels) != set(group_names):
        result["issues"].append(dict(kind="insufficient",message="Declared groups absent",
                                     absent=sorted(set(levels)-set(group_names))))
    event("aggregate", unit=unit, ids=len(groups_by_id), levels=levels, unit_group_rows=len(units))
    return dict(raw=raw, records=list(clean.values()), units=units, levels=levels,
                rules=rules, plan=plan, root=root, out=out)


def json_key(key):
    return json.dumps(key,ensure_ascii=False,separators=(",",":"))
