"""Expand selected evidence and check explicit statements against a fresh replay."""
import re
from fractions import Fraction

from library import keys, require, string, strings
from quantities import ambiguous, compatible, identifiers, paired_parts, quantities, part_values, values
from search import CUE, fold, rules
from readers import deref


def occurrences(s, sub):
    """For Latin identifiers and numbers do not accept token fragments."""
    start = r"(?<![A-Za-z0-9])" if re.match("[A-Za-z0-9]", sub[0]) else ""
    end = r"(?![A-Za-z0-9])" if re.match("[A-Za-z0-9]", sub[-1]) else ""
    return list(re.finditer(start+re.escape(sub)+end, s))


def select(idx, raw):
    spec = {"ref": raw} if isinstance(raw, str) else raw
    keys(spec, "ref take quote pair", ["ref"])
    ref = string(spec["ref"], "reference")
    require(ref in idx["blocks"], "unknown reference "+ref)
    block = idx["blocks"][ref].copy()
    parts = block["parts"]
    if "pair" in spec:
        pair = spec["pair"]
        require("quote" not in spec and isinstance(pair, list) and len(pair) == 2 and
                all(type(k) is int and 1 <= k <= len(parts) for k in pair),
                "use pair:[number_part,unit_part] on an intact record")
        parts = paired_parts(parts, pair)
    if "take" in spec:
        take = spec["take"]
        require(isinstance(take, list) and take and
                all(type(k) is int and 1 <= k <= len(parts) for k in take)
                and len(set(take)) == len(take), ref+": take needs unique part numbers from show")
        require("pair" not in spec or set(spec["pair"]) <= set(take), "take must include both paired fields")
        parts = [parts[i-1] for i in take]
    if "quote" in spec:
        quote = string(spec["quote"], "quote")
        spots = [(p, m) for p in parts for m in occurrences(p["text"], quote)]
        require(len(spots) == 1, ref+": quote must have one exact location; narrow take or quote more")
        orig, m = spots[0]
        cut = dict(orig, text=quote, chars=[m.start()+1, m.end()])
        for a in part_values(cut):
            require(any(compatible(a, b) for b in part_values(orig)),
                    ref+": quote alters a number, bound or unit: "+a[0])
        before, after = orig["text"][:m.start()], orig["text"][m.end():]
        if quote[0].isdecimal():
            require(not re.search(r"(?:\d[.,eE]?|[≤≥<>≈~+−±=\-])\s*$", before),
                    ref+": include the sign, relation or leading digits")
        if quote[-1].isdecimal():
            require(not re.match(r"(?:\d|[.,]\d|[eE][+\-]?\d)", after),
                    ref+": incomplete numeric quote")
        parts = [cut]
    block["parts"] = parts
    doc = idx["files"][int(ref.split(".")[0][1:])-1]
    return dict(ref=ref, path=doc["path"], sha256=doc["sha256"],
                version=doc.get("version") or "sha256:"+doc["sha256"],
                source_id=doc.get("id", doc["path"]), source_status=doc["status"], **block)


def anchor(items, key, ref=None):
    eligible = [(v, name, at) for v, name, at in items
                if (ref is None or name == ref) and compatible(v, key)]
    require(eligible, "unsupported value, unit or qualifier "+key[0]+(" in "+ref if ref else ""))
    v, name, at = eligible[0]
    return {"value": key[0], "source_value": v[0], "dimension": v[1], "base": v[2],
            "qualifier": v[3], "ref": name, "at": at}


def check_condition(rule, say, cites, vocab):
    spec = {"as": rule, "quote": rule} if isinstance(rule, str) else rule
    keys(spec, "as quote ref", ["as", "quote"])
    label = string(spec["as"], "as")
    literal = string(spec["quote"], "condition quote")
    require(occurrences(say, label), f"condition missing in statement: {label}")
    require(label == literal or any(fold(label) in g and fold(literal) in g for g in vocab),
            "condition translation needs a documented term group: "+literal+" / "+label)
    found = []
    for cite in cites:
        if cite["ref"] != spec.get("ref", cite["ref"]):
            continue
        for p in cite["parts"] + cite["context"]:
            for key, loc in [("text", "at"), ("key", "head")]:
                if key in p and occurrences(p[key], literal):
                    if any(not any(compatible(v, x) for x in quantities(p[key])) for v in quantities(literal)):
                        continue
                    found.append({"ref": cite["ref"], "at": p[loc], "field": key})
    require(found, "condition needs a literal source anchor: " + literal)
    return {"as": label, "quote": literal, "locations": found, "scoped": "ref" in spec}


def one_value(text):
    found = quantities(string(text, "quantity"))
    require(len(found) == 1 and not found[0][3], "need one unqualified operand")
    return found[0]


def calculation(spec, items, asserted):
    anchors = []
    for arg in spec["args"]:
        anchors.append(anchor(items, one_value(arg[1]), string(arg[0], "operand ref")))
    x, y = (Fraction(a["base"]) for a in anchors)
    dim = anchors[0]["dimension"]
    require(dim == anchors[1]["dimension"] and dim != "temperature" and not dim.startswith("literal:"),
            "calculation needs comparable units, review temperature or unknown units separately")
    op = spec["op"]
    expected = one_value(spec["result"])
    require(any(compatible(v, expected) for v in asserted), "computed result absent in statement")
    if op == "ratio":
        require(y and expected[1] in ("number", "fold", "share") and Fraction(expected[2])*y == x,
                "ratio failed, use an exact result with unitless, fold or percent scale")
    else:
        require(op in ("sum", "difference", "mean"), "unknown arithmetic operation")
        result = {"sum": x+y, "difference": x-y, "mean": (x+y)/2}[op]
        require(expected[1] == dim and Fraction(expected[2]) == result,
                "calculated value or unit differs")
    return dict(op=op, operands=anchors, result=expected[0]), expected


def anchored_values(cite, conditions, requested):
    """Select the cited column; do not borrow values from another group in one paragraph."""
    ref = cite["ref"]
    headers = set()
    explicit = []
    for condition in conditions:
        for loc in condition["locations"]:
            if loc["ref"] != ref:
                continue
            if loc["field"] == "key":
                headers.add(loc["at"])
            else:
                explicit.append((loc["at"], quantities(condition["quote"])))
    source = [(v, p["at"], p.get("head")) for p in cite["parts"] for v in part_values(p)]
    for p in cite["context"]:
        for value in part_values(p):
            if any(at == p["at"] and any(compatible(value, n) for n in nums) for at, nums in explicit):
                source.append((value, p["at"], p.get("head")))
    for dim, relation in dict.fromkeys((q[1], q[3]) for q in requested):
        group = [(v, at, h) for v, at, h in source if v[1] == dim and v[3] == relation]
        matched = [row for row in group if row[2] in headers]
        eligible = matched or group
        if len({v[2] for v, _, _ in eligible}) > 1:
            relevant = {v[2] for v, _, _ in eligible if any(compatible(v, q) for q in requested)}
            if relevant and len(relevant) < len({v[2] for v, _, _ in eligible}):
                raise ValueError(f"{ref}: multiple {dim} values; narrow quote or take, or name the column in when")
        for v, at, _ in eligible:
            yield v, ref, at


def claim(idx, spec):
    keys(spec, "say refs when calc", ["say", "refs", "when"])
    text = string(spec["say"], "say").strip()
    require(not ambiguous(text), "use unambiguous decimal points in the statement")
    require(not re.search(r"[。！？!?]\s*\S|\n|\.\s+[A-Z]", text), "split into one statement per claim")
    require(isinstance(spec["refs"], list) and spec["refs"], "a claim needs source references")
    cites = [select(idx, ref) for ref in spec["refs"]]
    require(len({c["ref"] for c in cites}) == len(cites), "combine repeated refs in a claim")
    require(isinstance(spec["when"], list), "enumerate literal conditions in when, [] if none")
    vocab = rules(idx.get("plan", {}).get("terms", []))
    conditions = [check_condition(x, text, cites, vocab) for x in spec["when"]]
    codes = dict.fromkeys(m[0] for m in identifiers(text))
    for code in codes:
        if not any(c["as"] == code for c in conditions):
            conditions.append(check_condition(code, text, cites, vocab))
    scope = {c["ref"] for c in cites}
    for condition in conditions:
        if not condition["scoped"]:
            scope &= {p["ref"] for p in condition["locations"]}
    require(scope, "conditions from disjoint records: split claims or explicitly scope an external premise")
    asserted = quantities(text)
    wanted = list(asserted)
    if "calc" in spec:
        keys(spec["calc"], "op args result", ["op", "args", "result"])
        args = spec["calc"]["args"]
        require(isinstance(args, list) and len(args) == 2 and
                all(isinstance(arg, list) and len(arg) == 2 for arg in args), "need two [ref, quantity] operands")
        wanted.extend(one_value(arg[1]) for arg in args)
    items = [item for c in cites if c["ref"] in scope for item in anchored_values(c, conditions, wanted)]
    computed = None
    record = {"say": text, "citations": cites, "conditions": conditions}
    if "calc" in spec:
        record["calculation"], computed = calculation(spec["calc"], items, asserted)
    record["numbers"] = [anchor(items, v) for v in asserted
                         if computed is None or not compatible(v, computed)]
    notes = []
    if not conditions:
        notes.append("no explicit conditions supplied; check applicability")
    if any(c["scoped"] for c in conditions):
        notes.append("verify explicitly scoped condition against its separate premise")
    if len(cites) > 1:
        notes.append("check cross-source join and evidence roles")
    if CUE.search(text) and not any(CUE.search(p["text"]) for c in cites for p in c["parts"]):
        notes.append("check the asserted exception or polarity against the original wording")
    for c in cites:
        source_text = "\n".join(p["text"] for p in c["parts"] + c["context"])
        cue = CUE.search(source_text)
        if cue:
            notes.append(c["ref"] + " inspect negation, exception or revision: " + cue[0])
        if any("unit_at" in p for p in c["parts"]):
            notes.append(c["ref"] + " verify field pairing from the original schema")
        if c["source_status"] != "ok":
            notes.append(c["ref"] + " partial source, inspect file issues")
    if any(v[1].startswith("literal:") for c in cites for v, _ in values(c)):
        notes.append("unrecognized units or identifiers: compare verbatim")
    record["review"] = notes
    return record


STATES = {"supported", "partial", "conflict", "missing", "insufficient",
          "ambiguous", "blocked", "failed", "search"}


def answer(idx, qid, spec):
    if isinstance(spec, list):
        spec = {"state": "supported", "claims": spec}
    keys(spec, "state claims gap next also review pointer selected", ["state"])
    state = string(spec["state"], "state")
    require(state in STATES, "unknown state, choose "+str(sorted(STATES)))
    also = strings(spec.get("also", []), "also")
    require(qid not in also and len(also) == len(set(also)), "duplicate search reference")
    scope = {}
    for q in [qid] + also:
        require(q in idx["queries"], "no such query "+q)
        result = idx["queries"][q]
        scope[q] = {k: v for k, v in result.items() if k != "ranked"}
    claims = spec.get("claims", [])
    require(isinstance(claims, list), "claims must be an array")
    if state in {"supported", "partial", "conflict"}:
        require(claims, state+" requires a sourced claim")
    if state in {"missing", "insufficient", "blocked", "failed", "search"}:
        require(not claims, "use partial for some supported facts")
    rec = {"state": state, "search": scope, "claims": []}
    if state not in {"supported", "search"}:
        for k in ("gap", "next"):
            rec[k] = string(spec.get(k), k)
    else:
        require("gap" not in spec and "next" not in spec, "use partial for unresolved gaps")
    if "review" in spec:
        rec["review"] = string(spec["review"], "review")
    if "pointer" in spec:
        rec["pointer"] = string(spec["pointer"], "pointer")
    if state == "search":
        refs = strings(spec.get("selected"), "selected")
        eligible = {entry["ref"] for q in scope for entry in idx["queries"][q]["ranked"]}
        require(len(set(refs)) == len(refs) and set(refs) <= eligible, "selected must be unique actual hits")
        rec["selected"] = [select(idx, ref) for ref in refs]
        rec["review"] = string(spec.get("review"), "record filters, exclusions or zero hits")
    else:
        require("selected" not in spec, "selected only applies to search")
    errors = []
    for n, raw in enumerate(claims, 1):
        try:
            rec["claims"].append(claim(idx, raw))
        except ValueError as err:
            errors.append(f"claim {n}: {err}")
    require(not errors, " | ".join(errors))
    for c in rec["claims"]:
        for cite in c["citations"]:
            doc = cite["ref"].split(".")[0]
            require(any(result["considered"].get(doc) != "filtered" for result in scope.values()),
                    cite["ref"]+": outside the question filters; check scope or cite the supplemental search")
    if state == "conflict":
        distinct = {(c["sha256"], c["ref"].split(".")[1])
                    for item in rec["claims"] for c in item["citations"]}
        require(len(rec["claims"]) >= 2 and len(distinct) >= 2
                and len({item["say"] for item in rec["claims"]}) >= 2,
                "conflict needs two distinct statements and source locations; duplicates do not count")
    return rec


def audit(idx, replies):
    require(isinstance(replies, dict), "expected a dictionary of answers")
    audited = {}
    errors = []
    covered = set()
    for qid, spec in replies.items():
        try:
            audited[qid] = answer(idx, qid, spec)
            covered.update(audited[qid]["search"])
        except ValueError as exc:
            errors.append(f"{qid}: {exc}")
    missing = set(idx["queries"])-covered-set(replies)
    if missing:
        errors.append("missing answers or unlinked searches: "+str(sorted(missing)))
    require(not errors, "\n".join(errors))
    return dict(check="source replay, explicit conditions and recognized quantities only",
                material_state=idx["material_state"],
                coverage={"queries":len(covered), "responses":len(audited),
                          "claims":sum(len(a["claims"]) for a in audited.values()),
                          "citations":sum(len(c["citations"]) for a in audited.values() for c in a["claims"]),
                          "numeric_anchors":sum(len(c["numbers"]) for a in audited.values() for c in a["claims"])},
                answers=audited, limitations={f["path"]: f["issues"] for f in idx["files"] if f["issues"]},
                folders=idx["folders"], duplicates=idx["duplicates"], links=idx["links"],
                files=idx["files"], aliases=idx["aliases"])


def leaves(obj):
    if isinstance(obj, (dict, list)):
        for v in (obj.values() if isinstance(obj, dict) else obj):
            yield from leaves(v)
    elif isinstance(obj, str):
        yield obj


def bind(report, case, result):
    require(isinstance(result, dict) and isinstance(case, dict), "case/result must be JSON objects")
    require("case_id" in case and "case_id" in result and
            type(case["case_id"]) is type(result["case_id"]) and case["case_id"] == result["case_id"],
            "check original case_id")
    contract = case.get("output_contract")
    names = []
    if (isinstance(contract, dict) and isinstance(contract.get("required"), list)
            and all(isinstance(k, str) for k in contract["required"])):
        names = strings(contract["required"], "output_contract.required")
    elif isinstance(contract, list) and all(isinstance(k, str) for k in contract):
        names = contract
    missing = set(names)-result.keys()
    require(not missing, "missing top-level field(s) "+str(sorted(missing)))
    for qid, record in report["answers"].items():
        pointer = string(record.get("pointer"), qid+": add pointer when binding final result")
        node = deref(result, pointer)
        if isinstance(node, dict) and set(record) <= set(node):
            require(all(node[k] == v for k, v in record.items()), qid+": copied audit record was edited")
        rendered = [s.strip() for s in leaves(node)]
        required = [claim["say"] for claim in record["claims"]]
        required.extend(record[k] for k in ("gap", "next") if k in record)
        if record["state"] == "search":
            required.append(record["review"])
        if any(sep.join(required) in rendered for sep in ("", " ", "\n")):
            continue
        for sentence in required:
            require(sentence.strip() in rendered,
                    f"{qid}: checked text not found at {pointer}: {sentence}")
    report["binding"] = {"case_id": result["case_id"], "checked_required_names": names,
                         "scope": "id, explicit top-level required names and checked text at supplied pointers"}
