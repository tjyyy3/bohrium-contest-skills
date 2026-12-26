"""Conservative bookkeeping over reviewer decisions. No semantic classification."""
from collections import Counter, defaultdict
import re
from sources import anchor, clean, digest


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(x):
    return isinstance(x, str) and bool(x.strip())


def parts(x, n, prompt):
    require(isinstance(x, list) and len(x) == n, prompt)
    return x


def validate(plan):
    for key in ("version", "reviewer", "question", "scope"):
        require(text(plan.get(key)), "Missing protocol text: " + key)
    require(plan.get("basis") in ("full", "supplied"), "basis must be full or supplied")
    for key in ("rules", "domains", "strata", "claims"):
        obj = plan.get(key)
        require(isinstance(obj, dict) and obj and all(text(k) for k in obj), "Check " + key)
        if key != "claims":
            require(all(text(v) for v in obj.values()), "Define " + key)
    require("ALL" not in plan["rules"], "ALL is reserved for pass")
    for value in plan["claims"].values():
        ask, target = parts(value, 2, "claim needs [proposition, target stratum]")
        require(text(ask) and target in plan["strata"], "Undefined claim or target")


def identifiers(row):
    meta = row["meta"]
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "",
                 meta.get("doi", "").strip().lower())
    if re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        yield "doi:" + doi
    report = clean(meta.get("report", ""))
    if report.casefold() not in {"", "-", "n/a", "na", "none", "unknown", "null"}:
        yield "report:" + report
    if row["blocks"]:
        yield "text:" + digest(row["blocks"])


def candidates(db):
    groups = defaultdict(list)
    for rid, row in db.items():
        for key in identifiers(row):
            groups[key].append(rid)
        if row["meta"].get("title"):
            groups["title:" + clean(row["meta"]["title"]).casefold()].append(rid)
    return {k:v for k, v in groups.items() if len(v) > 1}


def decision(item, row, plan, stage):
    def parse(ballot, reviewer):
        require(text(reviewer), "missing reviewer")
        require(isinstance(ballot, list) and len(ballot) in [3, 4],
                stage + ": [in/out/wait, rule, why, quote]")
        action, rule, why = ballot[:3]
        require(action in ("in", "out", "wait") and text(why), "Invalid action/reason")
        require((action == "in" and rule == "ALL") or
                (action != "in" and rule in plan["rules"]), "Invalid rule for " + action)
        result = dict(action=action, rule=rule, why=why, by=reviewer)
        if len(ballot) == 4:
            result.update(anchor(row, ballot[3], stage))
        else:
            require(action == "wait", "Quote required unless waiting")
        return result

    if not isinstance(item, dict):
        return parse(item, plan["reviewer"])
    if "by_rule" in item:
        # Optional explicit checklist. Preserve every basis, including secondary failures.
        entries = item["by_rule"]
        require(set(item) == {"by_rule"} and isinstance(entries, dict)
                and set(entries) == set(plan["rules"]), "by_rule must cover exactly the rules")
        judgments = {}
        for code in plan["rules"]:
            item_for_rule = entries[code]
            require(isinstance(item_for_rule, list) and len(item_for_rule) in (2, 3),
                    "by_rule entries need [in/out/wait, why, quote]")
            label, *rest = item_for_rule
            ballot = [label, "ALL" if label == "in" else code, *rest]
            judgments[code] = parse(ballot, plan["reviewer"])
        chosen = next((x for x in judgments.values() if x["action"] == "out"), None)
        if chosen is None:
            chosen = next((x for x in judgments.values() if x["action"] == "wait"), None)
        if chosen is None:
            chosen = dict(action="in", rule="ALL", why="all listed rules passed",
                          by=plan["reviewer"])
        return dict(chosen, by_rule=judgments)
    votes = item.get("votes")
    require(isinstance(votes, dict) and len(votes) >= 2, "Supply named independent votes")
    parsed = [parse(v, name) for name, v in votes.items()]
    if "resolve" in item:
        who, ballot, reason = parts(item["resolve"], 3, "resolve: [by, ballot, why]")
        require(text(reason), "Record why the disagreement was resolved")
        return dict(parse(ballot, who), votes=parsed, resolution=reason)
    if len({(p["action"], p["rule"]) for p in parsed}) > 1:
        return dict(action="wait", why="reviewers disagree", votes=parsed)
    return dict(parsed[0], votes=parsed)


def quality(row, note, plan):
    marks = note.get("qa", {})
    require(isinstance(marks, dict) and set(marks) == set(plan["domains"]),
            "qa must cover exactly the protocol domains")
    checked = {}
    for key, value in marks.items():
        grade, why, quote = parts(value, 3, "qa: [ok/risk/?, why, quote]")
        require(grade in ("ok", "risk", "?") and text(why), "Invalid qa mark")
        checked[key] = dict(grade=grade, why=why, **anchor(row, quote))
    grades = {m["grade"] for m in checked.values()}
    level = "risk" if "risk" in grades else "unclear" if "?" in grades else "ok"
    return checked, level


def evaluate(db, plan, notes, missed):
    require(isinstance(notes, dict), "Notes must be keyed by record id")
    unknown = set(notes) - set(db)
    require(not unknown, f"Unknown note ids: {sorted(unknown)}")
    matrix, issues, facts = [], [], []
    hints = candidates(db)
    unresolved = set()
    for k, ids in hints.items():
        if k.startswith("title:"):
            continue
        live = [r for r in ids if not (isinstance(notes.get(r), dict)
                                      and notes[r].get("duplicate"))]
        if len(live) > 1:
            for rid in live:
                if not (isinstance(notes.get(rid), dict) and text(notes[rid].get("distinct"))):
                    unresolved.add(rid)
    missed = set(missed)
    for rid, row in db.items():
        note = notes.get(rid, {})
        entry = dict(id=rid, **{k:v for k, v in row.items() if k != "blocks"},
                     hit=rid not in missed, state="title_pending", reviewer=plan["reviewer"])
        matrix.append(entry)
        if row["issue"]:
            issues.append([rid, row["issue"]])
        phase = "title"
        try:
            require(isinstance(note, dict), "Note must be an object")
            if "duplicate" in note:
                target, why = parts(note["duplicate"], 2, "duplicate: [target, why]")
                require(target in db and target != rid and text(why) and
                        isinstance(notes.get(target, {}), dict) and
                        "duplicate" not in notes.get(target, {}), "Invalid duplicate target")
                shared = sorted(set(identifiers(row)) & set(identifiers(db[target])))
                require(shared and len(note) == 1, "Need shared DOI/report/text and no other votes")
                entry.update(state="duplicate", duplicate=target, why=why, shared=shared)
                continue
            if "distinct" in note:
                entry["distinct"] = note["distinct"]
            if rid in unresolved:
                issues.append([rid, "check duplicate: confirm duplicate or explain distinct"])
            if "t" not in note:
                issues.append([rid, "missing title decision"])
                continue
            t = entry["title_screen"] = decision(note["t"], row, plan, "title")
            if t["action"] != "in":
                if t["action"] == "out":
                    entry["state"] = "title_out"
                else:
                    issues.append([rid, t["why"]])
                if set(note) & {"f", "facts", "qa", "study"}:
                    issues.append([rid, "later entries ignored after title stop"])
                continue
            phase = "full"
            entry["state"] = "full_pending"
            if "f" not in note:
                issues.append([rid, "missing material decision"])
                continue
            f = entry["material_screen"] = decision(note["f"], row, plan, "body")
            if f["action"] == "wait":
                issues.append([rid, f["why"]])
                continue
            require(row["blocks"] and (plan["basis"] == "supplied" or row["level"] == "full"),
                    "Need verified full text or prospectively scoped supplied evidence")
            if f["action"] == "out":
                entry["state"] = "full_out"
                if set(note) & {"facts", "qa", "study"}:
                    issues.append([rid, "evidence ignored after exclusion"])
                continue
            entry["state"] = "included"
            phase = "attribution"
            role = note.get("role", "primary")
            require(role in ("primary", "context"), "role must be primary or context")
            entry["role"] = role
            if role == "context":
                unit = ""
            else:
                unit, link = parts(note.get("study"), 2, "study: [independent unit, anchor]")
                require(text(unit) and unit.strip().casefold() not in {"?", "unknown", "n/a", "未知", "待定"},
                        "unresolved study identity")
                meta_link = isinstance(link, list) and link and str(link[0]).startswith("M.")
                entry.update(study=unit.strip(), study_basis=anchor(
                    row, link, "title" if meta_link else "body"))
                unit = entry["study"]
            phase = "quality"
            entry["qa"], entry["grade"] = quality(row, note, plan)
            phase = "extraction"
            items = note.get("facts", [])
            require(isinstance(items, list) and items, "No linked facts")
            linked = []
            for j, item in enumerate(items, 1):
                claim, stratum, sign, observation, quote = parts(
                    item, 5, "fact: [claim, stratum, +/-/?/context, observation, quote]")
                require(claim in plan["claims"] and stratum in plan["strata"], "Unknown claim/stratum")
                require(sign in ("+", "-", "?", "context") and (unit or sign == "context"),
                        "Context cannot establish direct effects")
                require(text(observation) or isinstance(observation, dict) and observation,
                        "Explain the extracted comparison")
                linked.append(dict(ref=f"{rid}#{j}", id=rid, source=row["source"], study=unit,
                                   claim=claim, stratum=stratum, direction=sign, value=observation,
                                   grade=entry["grade"], **anchor(row, quote)))
            entry["facts"] = linked
            if rid not in unresolved:
                facts.extend(linked)
                entry["usable"] = True
            else:
                entry["usable"] = False
        except (ValueError, TypeError, KeyError) as exc:
            issues.append([rid, phase + ": " + str(exc)])
            entry["usable"] = False
    # Same cited cohort label with different assigned IDs is an unresolved count,
    # not grounds for silently merging two studies.
    by_label = defaultdict(list)
    for e in matrix:
        if e.get("usable") and e.get("study"):
            by_label[e["study_basis"]["quote"].casefold()].append(e)
    withheld = set()
    for records in by_label.values():
        if len({r["study"] for r in records}) > 1:
            for r in records:
                if not text(r.get("distinct")):
                    r["usable"] = False
                    withheld.add(r["id"])
                    issues.append([r["id"], "same study anchor, different IDs; inspect linkage"])
    facts = [f for f in facts if f["id"] not in withheld]
    counts = Counter(r["state"] for r in matrix)
    flow = {k:counts[k] for k in ("duplicate", "title_out", "title_pending",
                                 "full_out", "full_pending", "included")}
    assert sum(flow.values()) == len(db)
    flow.update(records=len(db), title_queue=len(db)-counts["duplicate"],
                material_queue=counts["full_out"]+counts["full_pending"]+counts["included"],
                readable_locations=len({r["source"] for r in db.values() if r["blocks"]}),
                usable_reports=sum(bool(e.get("usable")) for e in matrix),
                linked_primary_studies=len({f["study"] for f in facts if f["study"]}),
                included_hits=sum(e["hit"] and e["state"] == "included" for e in matrix),
                missed_included=[e["id"] for e in matrix if not e["hit"] and e["state"] == "included"])
    if not db:
        issues.append(["*", "empty corpus"])
    if db and len(missed) == len(db):
        issues.append(["*", "no local search hits; check synonyms and field map"])
    return matrix, flow, issues, facts


def profile(items):
    units = defaultdict(set)
    for f in items:
        if f["study"] and f["direction"] != "context":
            units[f["study"]].add(f["direction"])
    out = {"support":[], "counter":[], "unclear":[], "mixed":[]}
    for unit, signs in sorted(units.items()):
        bucket = {frozenset("+"):"support", frozenset("-"):"counter",
                  frozenset("?"):"unclear"}.get(frozenset(signs), "mixed")
        out[bucket].append(unit)
    return out


def summarize(plan, facts):
    groups = defaultdict(list)
    for f in facts:
        groups[(f["claim"], f["stratum"])].append(f)
    result = {}
    for code, (ask, target) in plan["claims"].items():
        tables = {}
        for key in plan["strata"]:
            items = groups[code, key]
            if not items and key != target:
                continue
            main = profile(items)
            restricted = profile([f for f in items if f["grade"] == "ok"])
            signs = {s: [f["ref"] for f in items if f["direction"] == s]
                     for s in ("+", "-", "?", "context")}
            n = sum(map(len, main.values()))
            flags = []
            if not n:
                flags.append("no direct evidence")
            if signs["+"] and signs["-"]:
                flags.append("opposing observations")
            if main["mixed"]:
                flags.append("within-study variation")
            if signs["?"]:
                flags.append("indeterminate result")
            if n and n < 2:
                flags.append("single independent unit")
            if main != restricted or any(f["grade"] != "ok" for f in items):
                flags.append("inspect quality restriction")
            tables[key] = dict(scope=plan["strata"][key], n_studies=n, links=signs,
                               by_study=main, only_ok=restricted, flags=flags)
        result[code] = dict(proposition=ask, target=target, strata=tables,
                            non_target=[k for k in tables if k != target])
    return result
