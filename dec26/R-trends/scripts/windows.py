"""Finite-corpus comparisons. Bounds below are arithmetic, not confidence intervals."""
from collections import Counter, defaultdict


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_windows(plan):
    windows = plan.get("windows", [])
    require(isinstance(windows, list), "set windows as [[first year,last year,name],...]")
    if not windows:
        require(not plan.get("partial") and not plan.get("scope_breaks"), "date flags need windows")
        return
    end = None
    names = set()
    for a, b, label in windows:
        require(type(a) is int and type(b) is int and 1000 <= a <= b <= 9999,
                "window endpoints must be integer years")
        require(isinstance(label, str) and label.strip() and label not in names, "use unique window names")
        require(end is None or a == end+1, "use contiguous non-overlapping windows")
        end = b
        names.add(label)
    start = windows[0][0]
    require(end-start < 500, "limit span to 500 years per scan")
    require(plan.get("coverage", "unknown") in ("complete", "unknown"), "coverage complete or unknown")
    for k in ("partial", "scope_breaks"):
        require(all(type(y) is int and start <= y <= end for y in plan.get(k, [])), k + " outside windows")
    cap = plan.get("max_reps", 4)
    require(type(cap) is int and 1 <= cap <= 50, "max_reps must be 1..50")


def families(tags):
    return set(tags) | {t.split("/")[0] for t in tags}


def assign(records, order):
    return {i: {"year": r["years"][k], "basis": k, "via": r["via"][k]}
            for i, r in records.items() for k in [next((b for b in order if b in r["years"]), "")]
            if k}


def members(records, ids, topic):
    yes, unknown = [], []
    for i in ids:
        r = records[i]
        if topic in r["codes"]:
            yes.append(i)
        elif r["coding"] == "partial":
            unknown.append(i)
    return yes, unknown


def share(records, ids, topic):
    yes, unknown = members(records, ids, topic)
    d = dict(hits=len(yes), ids=yes, unresolved=unknown)
    if ids:
        d.update(low=len(yes)/len(ids), high=(len(yes)+len(unknown))/len(ids))
    return d


def rate(left, right):
    # Compare mean observed counts per calendar year, even with unequal windows.
    delta = right["mean"] - left["mean"]
    d = {"mean_difference": delta}
    if left["n"]:
        d["relative_change"] = delta / left["mean"]
    else:
        d["undefined"] = "zero base"
    return d


def period(records, by_year, a, b, name, plan, topics):
    ids = [i for y in range(a, b+1) for i in by_year[y]]
    caveats = []
    if plan.get("coverage") != "complete":
        caveats.append("unknown_coverage")
    if any(a <= y <= b for y in plan.get("partial", [])):
        caveats.append("partial_year")
    if any(a < y <= b for y in plan.get("scope_breaks", [])):
        caveats.append("scope_change")
    return dict(name=name, start=a, end=b, n=len(ids), ids=ids, mean=len(ids)/(b-a+1),
                caveats=caveats, topics={t: share(records, ids, t) for t in topics})


def delete_groups(records, left, right, topic):
    def counts(ids):
        hits, undecided = members(records, ids, topic)
        return (len(hits), Counter(records[i]["cluster"] for i in hits),
                len(ids), Counter(records[i]["cluster"] for i in ids),
                len(undecided), Counter(records[i]["cluster"] for i in undecided))

    x, xc, n, nc, u, uc = counts(left["ids"])
    y, yc, m, mc, v, vc = counts(right["ids"])
    values, undefined, bounds = [], [], []
    for group in sorted(nc.keys() | mc.keys()):
        if m == mc[group] or n == nc[group]:
            undefined.append(group)
        else:
            new_y = (y-yc[group])/(m-mc[group])
            new_x = (x-xc[group])/(n-nc[group])
            values.append((new_y - new_x, group))
            bounds.append((new_y - (x+u-xc[group]-uc[group])/(n-nc[group]),
                           (y+v-yc[group]-vc[group])/(m-mc[group]) - new_x, group))
    result = {"groups":len(values)+len(undefined), "undefined_after_removing":undefined}
    if values:
        lo, hi = min(values), max(values)
        result.update(low=lo[0], low_without=lo[1], high=hi[0], high_without=hi[1])
        lower = min(bounds)
        upper = max(bounds, key=lambda x:x[1])
        result["coding_bounds"] = dict(low=lower[0], low_without=lower[2],
                                        high=upper[1], high_without=upper[2])
    return result


def diff(records, left, right, plan):
    flags = sorted(set(left["caveats"] + right["caveats"]))
    if any(left["start"] < y <= right["end"] for y in plan.get("scope_breaks", [])):
        flags = sorted(set(flags) | {"scope_change"})
    out = dict(left=left["name"], right=right["name"], caveats=flags,
               observed_volume=rate(left, right), topics={})
    if min(left["n"], right["n"]) == 0:
        out["caveats"].append("empty_window")
        return out
    for t, a in left["topics"].items():
        b = right["topics"][t]
        out["topics"][t] = dict(delta=b["low"]-a["low"],
             low=b["low"]-a["high"], high=b["high"]-a["low"],
             leave_one_cluster_out=delete_groups(records, left, right, t))
    return out


def select(records, ids, cap):
    # Stage-specific candidates, sorted by date then ID. Novel role breaks topic ties.
    pool = [i for i in ids if records[i]["tags"]]
    tags = {t for i in pool for t in records[i]["tags"]}
    roles = {records[i]["role"] for i in pool}
    result = []
    while pool and len(result) < cap and (tags or roles):
        best = max(pool, key=lambda i: (len(tags.intersection(records[i]["tags"])),
                                       records[i]["role"] in roles))
        r = records[best]
        result.append({"id":best, "adds_topics":sorted(tags.intersection(r["tags"])),
                       "role":r["role"], "adds_role":r["role"] in roles})
        tags.difference_update(r["tags"])
        roles.discard(r["role"])
        pool.remove(best)
    return {"selected":result, "uncovered_topics":sorted(tags), "uncovered_roles":sorted(roles),
            "uncoded_candidates":[i for i in ids if not records[i]["tags"]]}


def full_year_subset(stages, by_year, records, plan, topics):
    partial = set(plan.get("partial", []))
    rows = []
    for p in stages:
        years = [y for y in range(p["start"], p["end"]+1) if y not in partial]
        ids = [i for y in years for i in by_year[y]]
        item = dict(name=p["name"], kept_years=years, n=len(ids), ids=ids,
                    topics={t:share(records,ids,t) for t in topics})
        if years:
            item["mean"] = len(ids)/len(years)
        rows.append(item)
    return rows


def timeline(records, plan, order, topics):
    dates = assign(records, order)
    windows = plan["windows"]
    if not windows:
        return dict(order=order, assigned=dates, undated=sorted(records.keys()-dates.keys()),
                    outside=[], unsliced=sorted(dates), annual=[], stages=[], comparisons=[], nonpartial=[])
    a, b = windows[0][0], windows[-1][1]
    by_year = defaultdict(list)
    outside = []
    for i in sorted(dates):
        y = dates[i]["year"]
        if a <= y <= b:
            by_year[y].append(i)
        else:
            outside.append(i)
    annual = []
    for year in range(a, b+1):
        p = period(records, by_year, year, year, str(year), plan, topics)
        if annual:
            flags = set(p["caveats"] + annual[-1]["caveats"])
            if year in plan.get("scope_breaks", []):
                flags.add("scope_change")
            p["observed_yoy"] = {**rate(annual[-1], p), "caveats":sorted(flags)}
        annual.append(p)
    stages = [period(records, by_year, x, y, label, plan, topics) for x, y, label in windows]
    for p in stages:
        p["representatives"] = select(records, p["ids"], plan.get("max_reps", 4))
    pairs = list(zip(stages, stages[1:]))
    if len(stages)>2:
        pairs.append((stages[0], stages[-1]))
    return dict(order=order, assigned=dates, undated=sorted(records.keys()-dates.keys()),
                outside=outside, annual=annual, stages=stages,
                nonpartial=full_year_subset(stages,by_year,records,plan,topics) if plan.get("partial") else [],
                comparisons=[diff(records, l, r, plan) for l,r in pairs])


def sign(lo, hi):
    if lo > 0:
        return "up"
    if hi < 0:
        return "down"
    return "zero_possible"


def envelope(primary, alternative):
    # Each scenario uses one date policy throughout. A cluster can span both windows.
    scenarios = []
    undefined = False
    for basis, data in (("primary",primary),("alternative",alternative)):
        if not data:
            undefined = True
            continue
        scenarios.append((data["low"],data["high"],{"basis":basis},{"basis":basis}))
        loo = data["leave_one_cluster_out"]
        if loo["undefined_after_removing"]:
            undefined = True
        if "coding_bounds" in loo:
            x = loo["coding_bounds"]
            scenarios.append((x["low"],x["high"],{"basis":basis,"without":x["low_without"]},
                              {"basis":basis,"without":x["high_without"]}))
    a, b = min(scenarios,key=lambda x:x[0]), max(scenarios,key=lambda x:x[1])
    return dict(low=a[0], high=b[1], low_scenario=a[2], high_scenario=b[3], any_undefined=undefined)


def sensitivity(main, alt, global_limits):
    result = []
    for m, a in zip(main["comparisons"], alt["comparisons"]):
        entry = {"left":m["left"], "right":m["right"], "topics":{}}
        flags = set(m["caveats"] + a["caveats"] + global_limits)
        stage_names = {m["left"],m["right"]}
        ids = {i for st in main["stages"] if st["name"] in stage_names for i in st["ids"]}
        if not any(main["assigned"][i]["basis"] != alt["assigned"][i]["basis"]
                   for i in ids if i in alt["assigned"]):
            flags.add("no_distinct_basis_in_pair")
        if main["undated"] or alt["undated"]:
            flags.add("undated")
        for t, d in m["topics"].items():
            other = a["topics"].get(t)
            problems = set(flags)
            direction = sign(d["low"], d["high"])
            if direction == "zero_possible":
                problems.add("coding_or_zero")
            if not other or sign(other["low"], other["high"]) != direction:
                problems.add("date_sensitive_or_unavailable")
            for comparison in (d, other):
                if not comparison:
                    continue
                test = comparison["leave_one_cluster_out"]
                if (test["undefined_after_removing"] or "low" not in test or
                        sign(test["low"], test["high"]) != direction):
                    problems.add("cluster_sensitive_or_undefined")
            joint = envelope(d, other)
            if joint["any_undefined"] or sign(joint["low"],joint["high"])=="zero_possible":
                problems.add("joint_unstable_or_undefined")
            entry["topics"][t] = dict(observed=direction, cautions=sorted(problems), joint=joint,
                    description="qualified_only" if problems else "stable_in_tested_scenarios")
        entry["caveats"] = sorted(flags)
        result.append(entry)
    return result
