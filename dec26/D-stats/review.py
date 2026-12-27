"""Check evidence integrity. Scientific interpretation and prose requirements still need review."""
from bisect import bisect_left, bisect_right
import statistics
import json
import math
from pathlib import Path

from tables import digest, read_json


def names(items):
    if isinstance(items,dict):
        return list(items)
    if not isinstance(items,list):
        return []
    result = []
    for obj in items:
        if isinstance(obj,dict):
            obj = obj.get("name",obj.get("field",obj.get("key")))
        if isinstance(obj,str) and obj:
            result.append(obj)
    return result


def contract_keys(contract):
    if isinstance(contract,list):
        return names(contract)
    if not isinstance(contract,dict):
        return []
    keys = []
    for k in ("required","fields","required_fields","properties"):
        keys.extend(names(contract.get(k)))
    if not keys and contract and not set(contract).intersection(
            {"type","schema","description","files","artifacts","format","instructions","result.json"}):
        keys = list(contract)
    return sorted(set(keys))


def schema_checks(data, schema, errors, notes, path="$"):
    if not isinstance(schema,dict):
        return
    supported = {"type","properties","required","items","enum","const","description","title","additionalProperties"}
    other = set(schema)-supported
    if other:
        notes.add(f"{path} manually inspect unverified rules {sorted(other)}")
    types = {"object":type(data)==dict, "array":type(data)==list, "number":type(data) in (float,int),
             "integer":type(data)==int, "boolean":type(data)==bool, "string":type(data)==str,
             "null":data is None}
    typ = schema.get("type")
    if typ and not any(types.get(t,False) for t in (typ if isinstance(typ,list) else [typ])):
        errors.append(f"{path} type mismatch, requested {typ}")
    if ("enum" in schema and data not in schema["enum"]) or ("const" in schema and data!=schema["const"]):
        errors.append(f"{path} value outside declared choices")
    if isinstance(data,dict):
        props = schema.get("properties",{})
        for k in names(schema.get("required",[])):
            if k not in data:
                errors.append(f"{path}.{k} missing")
        for k,x in data.items():
            if k in props:
                schema_checks(x,props[k],errors,notes,f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}.{k} unexpected")
    if isinstance(data,list) and isinstance(schema.get("items"),dict):
        for i,x in enumerate(data):
            schema_checks(x,schema["items"],errors,notes,f"{path}[{i}]")


def read_lines(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def evidence_checks(root, errors, case):
    manifest = read_json(root/"manifest.json")
    if case and manifest.get("case_sha256") and digest(Path(case)) != manifest["case_sha256"]:
        errors.append("case source changed")
    for key,h in manifest["files"].items():
        path = root/key
        if not path.is_file() or digest(path)!=h:
            errors.append(f"Missing or changed evidence: {key}")
    if errors:
        return
    if not (root/"analysis.json").exists():
        errors.append("No analysis available. See result.json for the recorded failure.")
        return
    a = read_json(root/"analysis.json")
    q = read_json(root/"quality.json")
    if sum(1 for _ in read_lines(root/"raw.jsonl")) != q["read"]:
        errors.append("Raw count mismatch")
    retained = {r["row"] for r in read_lines(root/"clean.jsonl") if r["retained"]}
    if len(retained)!=q["retained"] or q["read"]-q["retained"]!=q["removed_exact"]:
        errors.append("Cleaning count mismatch")
    if a["flow"]:
        count = total = 0
        for r in read_lines(root/"units.jsonl"):
            count += int(r["included"])
            total += 1
            if any(i not in retained for c in r["cells"].values() for i in c["rows"]):
                errors.append("Unit derived from unretained row")
        if count!=a["flow"]["included"] or total!=a["flow"]["identified"]:
            errors.append("Unit count mismatch")
    if a["summary"] not in (root/"report.md").read_text(encoding="utf-8"):
        errors.append("Report summary mismatch")
    e = a.get("estimate")
    if e:
        if not 0<=e["p"]<=1 or not math.isfinite(e["estimate"]):
            errors.append("Invalid estimate or p")
        if "ci" in e and not e["ci"][0]<=e["ci"][1]:
            errors.append("Reversed interval")
    return a


def ranks(values):
    ordered = sorted(values)
    return [(bisect_left(ordered,x)+bisect_right(ordered,x)+1)/2 for x in values]


def recompute(root, analysis, errors):
    """Independent arithmetic after checking which observations supplied each estimate."""
    e = analysis.get("estimate")
    if not e:
        return {}
    plan = read_json(root/"plan.json")
    method = plan["method"]
    assoc = plan["design"] == "association"
    value = plan["value"]
    order = [plan["x"],value] if assoc else plan["levels"]
    fields = order if assoc else [value]
    numbers = {}
    for rec in read_lines(root/"raw.jsonl"):
        nums = {}
        for name in fields:
            v = rec["raw"][name]
            if v is not None and str(v)!="" and str(v) not in plan["fields"][name].get("missing",[]):
                nums[name] = float(v)
        numbers[rec["row"]] = nums
    columns = {k:[] for k in order}
    ids = set()
    for r in read_lines(root/"units.jsonl"):
        if not r["included"]:
            continue
        key = tuple(r["unit"])
        if key in ids:
            errors.append("A unit was counted twice.")
        ids.add(key)
        for level,c in r["cells"].items():
            col = level if assoc else value
            xs = [numbers[i][col] for i in c["rows"] if col in numbers[i]]
            if not xs or len(xs)!=c["n_valid"]:
                errors.append("Valid replicate count mismatch.")
                return {}
            z = statistics.mean(xs)
            if not math.isclose(z,c["estimate"],rel_tol=1e-11,abs_tol=1e-12):
                errors.append("Unit estimate differs from raw rows.")
                return {}
            columns[level].append(z)
    groups = list(columns.values())
    if method in ("paired_t","sign"):
        delta = [b-a for a,b in zip(*groups)]
        result = statistics.median(delta) if method=="sign" else statistics.mean(delta)
    elif method in ("welch","student"):
        result = statistics.mean(groups[1])-statistics.mean(groups[0])
    elif method=="mann_whitney":
        first = sorted(groups[0])
        result = statistics.mean((bisect_left(first,x)+bisect_right(first,x))/(2*len(first))
                                 for x in groups[1])
    elif assoc:
        x,y = [ranks(v) for v in groups] if method=="spearman" else groups
        result = statistics.correlation(x,y)
    else:
        pool = [x for group in groups for x in group]
        if method=="kruskal":
            pool = ranks(pool)
            it = iter(pool)
            groups = [[next(it) for x in g] for g in groups]
        center = statistics.mean(pool)
        between = math.fsum(len(g)*(statistics.mean(g)-center)**2 for g in groups)
        total = statistics.variance(pool)*(len(pool)-1)
        result = between/total
        if method=="kruskal":
            result = (result*(len(pool)-1)-len(groups)+1)/(len(pool)-len(groups))
    if not math.isclose(result,e["estimate"],rel_tol=1e-9,abs_tol=1e-10):
        errors.append("Primary estimate differs from the raw-value reconstruction.")
    if method in ("student","welch","paired_t") and abs(e["p"]-e["alpha"])>1e-10:
        if bool(e["ci"][0]<=0<=e["ci"][1]) != bool(e["p"]>e["alpha"]):
            errors.append("Two-sided t interval and p disagree.")
    return {"units":len(ids),"recomputed_effect":result,"unit":e["unit"],
            "absolute_difference":abs(result-e["estimate"]),
            "basis":"raw field values and recorded row memberships, Python standard library"}


def audit(root, case=None, schema=None):
    data = read_json(root/"result.json")
    if not isinstance(data,dict):
        return {"errors":["Expected a result object."]}
    errors, notes = [], {"Review prose, units, the meaning of fields, required files and scientific claims manually."}
    keys, arithmetic = [], {}
    if not (root/"manifest.json").exists():
        notes.add("No local manifest here. Check individual analyses separately.")
        if not case and not schema:
            errors.append("Missing local evidence manifest.")
    else:
        a = evidence_checks(root,errors,case)
        if a:
            if not errors:
                arithmetic = recompute(root,a,errors)
            if a["case_id"] != data.get("case_id"):
                errors.append("Inconsistent case_id across analysis and result")
            for k in ["estimate","summary","changes","sources","variables"]:
                if k in data and k in a and data[k]!=a[k] and not case:
                    errors.append(f"Result differs from analysis: {k}")
            if a["status"]!="ok":
                notes.add("Analysis is partial. Keep its limitations visible.")
    if data.get("case_id") in (None,""):
        errors.append("Missing case_id")
    if data.get("contract_review"):
        errors.append("Pending review. Finish the actual case requirements before removing contract_review.")
    if case:
        raw = read_json(case)
        if raw.get("case_id") != data.get("case_id"):
            errors.append("Original case_id mismatch")
        contract = raw.get("output_contract")
        keys = contract_keys(contract)
        if not keys:
            notes.add("No recognizable field list. Read output_contract and task text in full.")
        for k in keys:
            if k not in data:
                errors.append(f"Check uncovered original field {k}")
            elif data[k] is None or isinstance(data[k],str) and not data[k].strip():
                if data.get("status") in ("partial","missing_material","undetermined","run_failed"):
                    notes.add(f"Verify an explicit reason for unavailable field {k}.")
                else:
                    errors.append(f"Empty field {k}. Supply evidence or report its unavailability and status.")
            elif isinstance(data[k],(dict,list)) and not data[k]:
                notes.add(f"Verify that an empty collection for {k} is justified.")
        if not data.get("status"):
            notes.add("Locate the original run status field and verify that limitations are explicit.")
        if isinstance(contract,dict) and isinstance(contract.get("properties"),dict):
            schema_checks(data,contract,errors,notes)
    elif not all(k in data for k in ["status","sources","uncertainty","changes"]):
        errors.append("Missing local status or evidence fields")
    if schema:
        schema_checks(data,read_json(schema),errors,notes)
    return {"errors":errors, "arithmetic":arithmetic, "original_keys_checked":keys, "status_in_file":data.get("status"),
            "manual_review":sorted(notes)}
