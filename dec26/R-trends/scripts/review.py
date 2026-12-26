"""Human/agent coding is explicit. No semantic labels inferred from keywords."""
from collections import Counter, defaultdict

from sources import BASES, anchor, norm
from windows import families, require, sensitivity, timeline, validate_windows


def needed(obj, fields, label):
    for k in fields.split():
        require(isinstance(obj.get(k), str) and obj[k].strip(), f"{label}: supply {k}")


def linked_anchor(texts, original, x):
    ref = x.get("ref", original)
    proof = anchor(texts, ref, x)
    if ref != original:
        match = x.get("match")
        if isinstance(match,str) and len(match.strip()) >= 4 and all(
                any(match in v for v in texts[r].values()) for r in (original,ref)):
            proof["join"] = match
        else:
            needed(x,"link",ref + " differs from record " + original)
            proof["join"] = x["link"]
            proof["flags"].append("manual_source_link")
    return proof


def prepare(meta, texts, plan):
    rows, items = plan["rows"], dict(meta["items"])
    require(isinstance(rows, dict), "rows must be an ID-keyed object")
    for i, r in rows.items():
        if i not in items:
            require(r.get("source") in texts, f"{i}: manual row needs indexed source")
            needed(r, "title", i)
            items[i] = dict(ref=r["source"], title=r["title"], original_id=i, doi="",
                            years={}, date_input={}, flags=["manual"])
    matrix, limits = {}, set()
    if meta["issues"]:
        limits.add("input_issues")
    if not items:
        limits.add("no_records")
    for i in sorted(items):
        orig = items[i]
        note = rows.get(i, {"decision":"pending", "why":"unreviewed"})
        needed(note, "why decision", i)
        decision = note["decision"]
        require(decision in ("include", "exclude", "duplicate", "pending"), i + ": bad decision")
        data = {**orig, "id":i, "decision":decision, "why":note["why"], "anchors":[],
                "years":dict(orig["years"]), "via":{k:i for k in orig["years"]},
                "flags":list(orig["flags"])}
        matrix[i] = data
        if decision == "pending":
            limits.add("pending_screen")
            continue
        if decision == "include" or note.get("quote"):
            for x in [note] + note.get("extra", []):
                data["anchors"].append(linked_anchor(texts, orig["ref"], x))
            if any(a["flags"] for a in data["anchors"]):
                limits.add("quote_context_review")
        if decision == "exclude":
            continue
        if decision == "duplicate":
            needed(note, "of", i)
            data["of"] = note["of"]
            continue
        needed(note, "context finding role", i)
        tags = note.get("tags", {})
        require(isinstance(tags, dict), i + ": tags should map code to literal term")
        for t, alias in tags.items():
            require(t in plan["topics"] and isinstance(alias, str) and alias.strip(), i + ": unknown topic/alias")
            require(any(alias in a["quote"] for a in data["anchors"]), i + ": term absent from quote: " + alias)
        coding = note.get("coding", "complete" if tags else "partial")
        require(coding in ("partial","complete") and (tags or coding=="partial"), i + ": invalid coding")
        cluster = note.get("cluster", i)
        require(isinstance(cluster,str) and cluster.strip(), i + ": empty cluster")
        data.update(context=note["context"], finding=note["finding"], role=note["role"],
                    tags=tags, codes=sorted(families(tags)), coding=coding, cluster=cluster)
        if "comparison" in note:
            data["comparison"] = note["comparison"]

    included = {i:r for i,r in matrix.items() if r["decision"] == "include"}
    if not included:
        limits.add("empty_inclusion")
    for group in meta["duplicates_to_check"]:
        overlap = [i for i in group["ids"] if i in included]
        if len(overlap) > 1:
            for i in overlap:
                if not rows[i].get("distinct"):
                    included[i]["flags"].append("possible_duplicate:" + group["by"])
                    limits.add("unresolved_duplicates")
                else:
                    included[i]["distinct"] = rows[i]["distinct"]
    variants = defaultdict(list)
    for i,r in matrix.items():
        if r["decision"] == "duplicate":
            require(r["of"] in included, i + ": link duplicate directly to included record")
            variants[r["of"]].append(i)
    for i,r in included.items():
        r["versions"] = variants[i]
        corrections = rows[i].get("dates", {})
        for name in corrections:
            require(name in BASES, i + ": invalid date basis")
        for name in BASES:
            group = [matrix[j] for j in [i] + variants[i]]
            candidates = {v["years"][name]:v["id"] for v in reversed(group) if name in v["years"]}
            problem = any("review_date:" + name in v["flags"] for v in group)
            if name in corrections:
                edit = corrections[name]
                needed(edit,"why quote",i)
                proof = linked_anchor(texts, r["ref"], edit)
                if "manual_source_link" in proof["flags"]:
                    limits.add("manual_source_link")
                y = edit.get("value")
                require(type(y) is int and 1000 <= y <= 9999 and str(y) in proof["quote"],
                        i + ": unsupported year correction")
                r.setdefault("corrections", {})[name] = dict(value=y, proof=proof, why=edit["why"])
                r["years"][name], r["via"][name] = y, proof["ref"]
            elif len(candidates) > 1 or problem:
                r["flags"].append("unresolved_date:" + name)
                r["years"].pop(name, None)
                r["via"].pop(name, None)
                limits.add("date_conflict")
            elif candidates:
                r["years"][name], r["via"][name] = next(iter(candidates.items()))
    return matrix, included, sorted(limits)


def audit_checks(checks, records, limits):
    result = []
    for c in checks:
        needed(c, "target test next", "countercheck")
        axes = c.get("criteria", [])
        require(isinstance(axes,list) and all(isinstance(x,str) and x.strip() for x in axes)
                and len(set(axes))==len(axes), "criteria need distinct condition names")
        votes = c["verdicts"]
        require(isinstance(votes,dict) and set(votes).issubset(records), "check only included IDs")
        by = defaultdict(list)
        for i, v in votes.items():
            require(isinstance(v,list) and len(v)==(3 if axes else 2) and isinstance(v[1],str) and v[1].strip(),
                    i+": verdict=[label,reason,condition string] when criteria given")
            if axes:
                marks = v[2]
                require(isinstance(marks,str) and len(marks)==len(axes) and set(marks)<=set("+-?"),
                        i+": mark each criterion with +, - or ?")
                if v[0] in ("support","oppose","direct"):
                    require(set(marks)=={"+"},i+": evidence not matched on all criteria")
                elif v[0] in ("limit","near","other"):
                    require("-" in marks, i+": exclusion needs an explicit failed condition")
                elif v[0]=="unclear":
                    require("?" in marks, i+": indicate which condition is unclear")
            require(v[0] in ("support","oppose","direct","limit","near","other","unclear"), i+": bad verdict")
            by[v[0]].append(i)
        unseen = sorted((records.keys() - votes.keys()) | set(by["unclear"]))
        pros, cons = [{records[i]["cluster"] for i in by[k]} for k in ("support","oppose")]
        anchors = by["support"] + by["oppose"] + by["direct"]
        barriers = set(limits) - {"date_conflict"}
        if unseen:
            barriers.add("unreviewed_or_unclear")
        if pros and cons:
            status = "conflict" if len(pros|cons)>1 else "within_cluster_disagreement"
        elif anchors:
            status = "addressed"
        elif barriers:
            status = "incomplete"
        elif by["limit"]:
            status = "bounded_limit" if axes else "candidate_only"
        else:
            status = "insufficient"
        result.append(dict(target=c["target"], test=c["test"], next=c["next"], criteria=axes, verdicts=votes,
              status=status, direct_ids=sorted(anchors), explicit_limits=by["limit"],
              limit_clusters=len({records[i]["cluster"] for i in by["limit"]}),
              unassessed=unseen, barriers=sorted(barriers), near_misses=by["near"]))
    return result


def lexicon(records, plan, main):
    sightings = defaultdict(lambda: defaultdict(list))
    aliases = defaultdict(set)
    for i, r in records.items():
        for code, word in r["tags"].items():
            sightings[code][word].append(i)
            aliases[norm(word)].add(code)
    out = {}
    for code, definition in plan["topics"].items():
        found = {i for ids in sightings[code].values() for i in ids}
        dated = [(main["assigned"][i]["year"],i) for i in found
                 if i in main["assigned"] and i not in main["outside"]]
        years = sorted({y for y, _ in dated})
        out[code] = dict(definition=definition, aliases=dict(sightings[code]), observed_years=years)
        if years:
            out[code].update(first_ids=sorted(i for y,i in dated if y == years[0]),
                             last_ids=sorted(i for y,i in dated if y == years[-1]))
    return {"topics":out,"polysemy_to_review":{w:sorted(v) for w,v in aliases.items() if len(v)>1}}


def lexical_counterexamples(records, series, sides, shared):
    """Look beyond the two chosen examples, only within the same reviewed sense."""
    dates = series["assigned"]
    pool = dates.keys() - set(series["outside"])
    out = []
    for topic in sorted(shared):
        old, new = [{norm(records[i]["tags"][topic]) for i in ids if topic in records[i]["tags"]}
                    for ids in sides]
        before = [dates[i]["year"] for i in sides[0] if i in pool and topic in records[i]["tags"]]
        after = [dates[i]["year"] for i in sides[1] if i in pool and topic in records[i]["tags"]]
        if not before or not after or not series["stages"]:
            out.append(dict(topic=topic,status="not_located"))
            continue
        later, earlier, unplaced = [], [], []
        for i,r in records.items():
            if topic not in r["tags"]:
                continue
            word = norm(r["tags"][topic])
            if i not in pool:
                if word in old | new:
                    unplaced.append(i)
            elif word in old-new and dates[i]["year"] >= min(after):
                later.append(i)
            elif word in new-old and dates[i]["year"] <= max(before):
                earlier.append(i)
        out.append(dict(topic=topic, status="overlap" if later or earlier or old & new else "no_overlap_observed",
                        old_at_or_after=later, new_at_or_before=earlier, unplaced=unplaced))
    return out


def interpret_events(events, records, main, alt):
    out = []
    for event in events:
        needed(event, "kind why rival", "event")
        sides = [event["before"],event["after"]]
        for ids in sides:
            require(isinstance(ids,list) and ids and all(i in records for i in ids),
                    "event requires included IDs on both sides")
        require(not set(sides[0]).intersection(sides[1]), "use distinct event witnesses")

        def order(series):
            dates = series["assigned"]
            if not series["stages"] or any(i not in dates or i in series["outside"] for ids in sides for i in ids):
                return "not_located"
            a,b = [[dates[i]["year"] for i in ids] for ids in sides]
            return "ordered" if max(a)<min(b) else "overlap_or_reversed"

        kind = event["kind"]
        codes = [{t for i in ids for t in records[i]["tags"]} for ids in sides]
        require(kind in ("rename","split","merge","change","contrast"), "bad event kind")
        if kind == "rename":
            shared = codes[0] & codes[1]
            require(any(records[i]["tags"].get(t) and records[j]["tags"].get(t) and
                        norm(records[i]["tags"][t]) != norm(records[j]["tags"][t])
                        for t in shared for i in sides[0] for j in sides[1]),
                    "rename needs different observed terms for the same code")
        if kind in ("merge","split"):
            require(len(codes[0 if kind=="merge" else 1])>=2, "need two distinct codes for merge/split")
        item = {**event,"primary_time":order(main),"alternative_time":order(alt),
                "interpretation":"reviewed_hypothesis"}
        if kind == "rename":
            item["term_checks"] = {"primary":lexical_counterexamples(records,main,sides,shared),
                                   "alternative":lexical_counterexamples(records,alt,sides,shared)}
        out.append(item)
    return out


def analyze(meta, texts, plan):
    needed(plan, "question scope search include exclude partition", "protocol")
    require(str(plan.get("case_id","")).strip() and plan.get("case_id") is not None,"supply case_id")
    if meta.get("case_id") is not None:
        require(plan["case_id"] == meta["case_id"], "case_id differs from input")
    validate_windows(plan)
    for k in ("basis","alternate"):
        seq = plan[k]
        require(isinstance(seq,list) and seq and len(seq)==len(set(seq)) and set(seq)<=set(BASES),
                "invalid order: " + k)
    vocabulary = plan["topics"]
    require(isinstance(vocabulary,dict), "topics should map code to definition")
    for t, definition in vocabulary.items():
        require(all(x.strip() for x in t.split("/")) and t.count("/")<=1
                and isinstance(definition,str) and definition.strip(), "define each topic as family/leaf or leaf")
    if "focus" in plan:
        require(plan["focus"] in families(vocabulary), "focus needs a defined topic or parent")
    matrix, records, limits = prepare(meta, texts, plan)
    topics = sorted(families(vocabulary))
    main = timeline(records, plan, plan["basis"], topics)
    alt = timeline(records, plan, plan["alternate"], topics)
    moved = sorted(i for i in records if main["assigned"].get(i,{}).get("year") !=
                   alt["assigned"].get(i,{}).get("year"))
    date_audit = {}
    for label, series in (("primary",main),("alternative",alt)):
        date_audit[label] = {
            "used":dict(Counter(d["basis"] for d in series["assigned"].values())),
            "fallback_ids":[i for i,d in series["assigned"].items() if d["basis"] != series["order"][0]]}
    date_audit["paired_basis_ids"] = sorted(i for i,d in main["assigned"].items()
                if i in alt["assigned"] and d["basis"] != alt["assigned"][i]["basis"])
    counts = Counter(r["decision"] for r in matrix.values())
    checks = audit_checks(plan.get("checks", []), records, limits)
    events = interpret_events(plan.get("events", []), records, main, alt)
    warnings = list(limits)
    if main["undated"]:
        warnings.append("undated")
    if not main["stages"]:
        warnings.append("qualitative_only")
    elif not any(x["n"] for x in main["stages"]):
        warnings.append("no_in_range_dates")
    if not any(r["tags"] for r in records.values()):
        warnings.append("no_reviewed_topics")
    if any(r["coding"]=="partial" for r in records.values()):
        warnings.append("topic_ambiguity")
    if any(p["representatives"]["uncovered_topics"] or p["representatives"]["uncovered_roles"]
           for p in main["stages"]):
        warnings.append("representative_gaps")
    if not checks or any(c["unassessed"] for c in checks):
        warnings.append("countercheck_incomplete")
    if plan.get("coverage") != "complete" or plan.get("partial") or plan.get("scope_breaks"):
        warnings.append("coverage_limited")
    return dict(case_id=plan["case_id"], date_audit=date_audit, status="partial" if warnings else "computed",
                protocol={k:v for k,v in plan.items() if k not in ("rows","events","checks")},
                flow=dict(total=len(matrix), **counts), evidence_matrix=matrix,
                material_issues=meta["issues"], uncertainty=warnings, primary=main, alternative=alt,
                reassigned=moved, sensitivity=sensitivity(main,alt,limits),
                evolution=lexicon(records,plan,main), events=events, checks=checks)
