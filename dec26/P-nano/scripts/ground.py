"""Conservative checks. A successful match is not proof of entailment."""
import re
from itertools import combinations
from pathlib import Path

from materials import digest, locate, read

VOCAB = read(Path(__file__).resolve().parents[1] / "references" / "relations.json")
NEG = re.compile(r"\b(?:no|never|not|without|neither|failed to|non[- ]?significant)\b|未能|没有|并未|未检出|未增加|未降低|无显著|不显著|未见|未达显著|不支持|不导致", re.I)
HEDGE = re.compile(r"\b(?:could|may|might|possibly|suggests?|hypothesi[sz]\w*|speculat\w*)\b|可能|推测|提示|或许|假设", re.I)
CITED = re.compile(r"et al\.?|previous (?:stud(?:y|ies)|work)|prior work|earlier reports?|\[\d+(?:[-,–]\d+)*\]|据报道|既往研究|此前研究|等人报道", re.I)
NUMBER = re.compile(r"(?<![A-Za-z0-9_.])(?:[<>≤≥≈]=?\s*)?[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?(?:%|‰)?(?![0-9])")
COMPOUND = re.compile(r"(?:\band\b|\bbut\b|[;；]|且|同时|并且|但是|而)[^.;；。]{0,60}(?:increas|decreas|reduc|rais|was |were |提高|降低|升高|下降|增加|减少|导致|为|检测到)", re.I)
POSITIVE = {"increases", "decreases", "causes", "detects", "higher_than", "lower_than",
            "associated_with", "positive_association", "negative_association", "predicts"}
REQUIRED = ("id", "subject", "predicate", "object", "statement", "mode", "confidence", "basis")
MODES = ("direct", "table", "cited", "inference", "hypothesis")


def filled(x):
    return isinstance(x, str) and bool(x.strip())


def exact_term(term, text):
    # Protect case-sensitive names, numbers, unit prefixes and adjoining identifiers.
    start = r"(?<![A-Za-z0-9_])" if re.match("[A-Za-z0-9_]", term) else ""
    end = r"(?![A-Za-z0-9_])" if re.search("[A-Za-z0-9_]$", term) else ""
    return re.search(start + re.escape(term) + end, text)


def numbers(text):
    return {re.sub(r"\s+", "", m.group()) for m in NUMBER.finditer(text)}


UNIT = re.compile(r"\s*(?:%|‰|°[CF]|[µμmknpMGT]?(?:V|A|W|Pa|Hz|mol|M|L|g|s|m|K|J|F|N|C|Bq)\b|小时|秒|分钟|克|毫升|米)")


def measured_pairs(text):
    pairs = set()
    for m in NUMBER.finditer(text):
        u = UNIT.match(text,m.end())
        if u:
            pairs.add((m[0].strip(),u[0].strip()))
    return pairs


def check_quantity(q, path, spans, statement, links, errors):
    if not isinstance(q, dict) or not filled(q.get("kind")) or not filled(q.get("value")):
        errors.append("quantity needs kind and value as strings")
        return
    value, unit = q["value"], q.get("unit", "")
    if not isinstance(unit, str) or not numbers(value):
        errors.append(f"invalid quantity {value}")
        return
    if bool(unit.strip()) + (q.get("unitless") is True) + (q.get("unit_unknown") is True) != 1:
        errors.append(f"need one of unit, unitless or unit_unknown for {value}")
        return
    prefix = r"(?<![0-9.eE+−<>≤≥≈-])"
    pattern = prefix + re.escape(value) + r"(?!\d|\.\d)"
    tail = r"(?![%‰A-Za-z0-9µμ°/²³⁻])"
    full = pattern + r"\s*" + re.escape(unit) + tail if unit else pattern + tail
    # In "from X to Y unit" only, allow the explicit terminal unit to qualify X as well.
    second = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?"
    shared = r"(?:\b[Ff]rom\s+|[从由]\s*)" + pattern + r"\s*(?:to\s+|升至|降至|变为|至)" + second + r"\s*" + re.escape(unit) + tail
    values, units = [], []
    shared_unit = False
    for i,e in enumerate(spans):
        if e["role"] != "supports":
            continue
        s, loc = e["quote"], e["locator"]
        match = re.search(full, s)
        if match and not re.search(r"[<>≤≥≈]=?\s*$", s[:match.start()]):
            if unit or not UNIT.match(s[match.end():]):
                values.append(i)
                if unit:
                    units.append(i)
                continue
        if unit and re.search(shared,s):
            values.append(i)
            units.append(i)
            shared_unit = True
            continue
        if unit and re.fullmatch(r"\s*" + pattern + r"\s*", s):
            for j,h in enumerate(spans):
                if h["role"] not in ("header","caption") or h["source_id"] != e["source_id"]:
                    continue
                if "column" in loc and h["locator"].get("column") != loc["column"]:
                    continue
                if exact_term(unit,h["quote"]):
                    values.append(i)
                    units.append(j)
    if not values:
        errors.append(f"value/unit not bound together or to header: {value} {unit}")
    else:
        links[path+".value"] = {"term":value, "evidence":sorted(set(values))}
        if units:
            links[path+".unit"] = {"term":unit, "evidence":sorted(set(units))}
            if shared_unit:
                links[path+".unit"]["method"] = "shared_endpoint_unit"
    if unit and re.search(pattern,statement) and not (re.search(full,statement) or re.search(shared,statement)):
        errors.append(f"check statement unit: {value} {unit}")


def marker(m, unit, idx):
    a, b = m["locator"]["span"]
    start = max((unit.rfind(c, 0, a) for c in (". ", "。", ";", "；", "\n", ", ", "，")), default=-1)
    left = unit[max(a-54, start+1):a]
    if (NEG.search(left) or HEDGE.search(left) or CITED.search(left)) and not any(
            e["locator"]["unit"] == m["locator"]["unit"] and e["locator"]["span"][0] < a
            and (NEG.search(e["quote"]) or HEDGE.search(e["quote"]) or CITED.search(e["quote"])) for e in idx):
        return "check omitted negation, attribution or hedge before quote"
    before = unit[max(0,a-100):a]
    if re.search(r"(?:et al\.?|prior work|previous stud(?:y|ies)|据报道|等人报道)[^。;；\n]{0,60}$",before,re.I):
        if not any(CITED.search(e["quote"]) for e in idx):
            return "check omitted prior-work attribution"
    if a > 0 and re.match(r"\d", unit[a:]) and unit[a-1] in "0123456789.−-+<>≤≥≈":
        return "quote starts inside a number"
    if b < len(unit) and unit[b-1].isdigit() and re.match(r"\d|\.\d|[%‰]", unit[b:]):
        return "quote ends inside a number"


def inspect_claim(c, idx):
    errors, flags, spans = [], [], []
    for k in REQUIRED:
        if not filled(c.get(k)):
            errors.append("missing string " + k)
    extras = set(c).difference(REQUIRED, {"conditions","anchors","quantities","evidence","join","mapping"})
    if extras:
        errors.append("unmapped claim fields, use fields projection or metadata: " + ", ".join(sorted(extras)))
    ev = c.get("evidence")
    if not isinstance(ev, list) or not ev:
        errors.append("no evidence supplied")
        ev = []
    for i, ref in enumerate(ev):
        try:
            span = locate(ref, idx)
            if span["role"] == "metadata":
                raise ValueError("metadata is not claim evidence")
            spans.append(span)
        except ValueError as exc:
            errors.append(f"evidence[{i}] {exc}")
    if errors:
        return errors, flags, spans, {}
    pred, mode, conf = c["predicate"], c["mode"], c["confidence"]
    if pred not in VOCAB:
        errors.append("unknown predicate")
    if mode not in MODES or conf not in ("high", "medium", "low"):
        errors.append("unknown mode or confidence")
    if mode in ("inference", "hypothesis", "cited") and conf == "high":
        errors.append("confidence too high for indirect attribution")
    supports = [e for e in spans if e["role"] == "supports"]
    if not supports:
        errors.append("no positive support for this proposition")
    positive = [e for e in spans if e["role"] != "opposes"]
    primary = [e["quote"] for e in supports]
    findings = "\n".join(primary)
    alltext = "\n".join(e["quote"] for e in positive)
    headings = [e["quote"] for e in positive if e["role"] in ("header", "caption")]
    if mode == "table" and not headings:
        errors.append("bind header, legend or caption separately")
    if not supports or errors:
        return errors, flags, spans, {}
    if any(len(e["quote"]) > 450 for e in spans):
        flags.append("long span: try removing clauses")
    if len(set(digest(e) for e in spans)) != len(spans):
        errors.append("duplicate evidence span")
    if len({e["source_id"] for e in positive}) > 1 and not filled(c.get("join")):
        errors.append("justify the cross-source join or split claims")
    for e in supports:
        loc = e["locator"]
        if "pointer" in loc:
            meta = idx["sources"][e["source_id"]]["metadata"]
            path = loc["pointer"] + "/"
            if any(path.startswith(item["pointer"] + "/") for items in meta.values() for item in items):
                errors.append("bibliography is not a primary finding: bind body evidence")
        unit = idx["units"][loc["unit"]]["text"]
        reason = marker(e, unit, positive)
        if reason:
            errors.append(reason)
    stmt = c["statement"]
    if COMPOUND.search(stmt) or re.search(r"[。！？]\s*\S|[.!?]\s+[A-Z]", stmt):
        flags.append("test whether statement has two truth conditions")
    def negative(text):
        intro = re.match(r"(?i)^(without [^,\n]{1,45}),\s*",text)
        conds = c.get("conditions")
        if intro and isinstance(conds,dict) and intro[1] in conds.values():
            text = text[intro.end():]
        return NEG.search(text)
    if negative(findings) and pred in POSITIVE:
        errors.append("negation in finding: narrow, split or correct predicate")
    if pred in POSITIVE and negative(stmt):
        errors.append("negative statement vs affirmative predicate")
    if pred in ("does_not_increase", "does_not_decrease", "no_significant_difference", "not_detected"):
        if not NEG.search(findings) or not NEG.search(stmt):
            errors.append("negation missing from finding or statement")
    if re.search(VOCAB["no_significant_difference"]["cue"],findings,re.I) and re.search(r"\b(?:identical|equivalent|no effect)\b|等效|完全相同|无效应",stmt,re.I):
        errors.append("non-significance does not imply equivalence")
    if HEDGE.search(alltext):
        if mode not in ("inference", "hypothesis", "cited") or not HEDGE.search(stmt):
            errors.append("restore hedge and indirect mode")
    if CITED.search(alltext) and mode != "cited":
        errors.append("check prior-work attribution")
    if mode == "cited" and not (CITED.search(stmt) or re.search("reported|据|转述|报道",stmt,re.I)):
        errors.append("keep attribution in statement")
    if mode in ("hypothesis","inference") and not (HEDGE.search(stmt) or re.search("inferred|推断",stmt,re.I)):
        errors.append("label interpretation in statement")
    if pred != "causes" and re.search(VOCAB["causes"]["cue"], stmt,re.I) and not re.search(VOCAB["causes"]["cue"],findings,re.I):
        errors.append("unsupported causal rewrite")
    absolute = r"\b(?:always|necessarily|guarantees?|proves?|definitively|universally)\b|必然|必定|完全证明|无条件|一律|始终"
    if re.search(absolute,stmt,re.I) and not re.search(absolute,alltext,re.I):
        errors.append("unsupported certainty or scope")
    if pred == "causes" and re.search("correlat|associat|相关|关联",findings,re.I):
        errors.append("separate association from causal claim")
    if mode != "table" and VOCAB[pred].get("opposes"):
        opp = VOCAB[pred]["opposes"]
        if pred not in ("not_detected","does_not_increase","does_not_decrease"):
            for phrase in (findings, stmt):
                if re.search(VOCAB[opp]["cue"], phrase, re.I):
                    errors.append("opposite predicate in finding or statement")
                    break
    missing = numbers(stmt) - numbers(alltext)
    if missing:
        errors.append("unbound number(s) in statement: " + ", ".join(sorted(missing)))
    cond = c.get("conditions", {})
    anchors = c.get("anchors", {})
    qs = c.get("quantities", [])
    if not isinstance(cond, dict) or not isinstance(anchors, dict) or not isinstance(qs, list):
        return errors + ["invalid conditions, anchors or quantities"], flags, spans, {}
    if not cond:
        flags.append("scope not specified: check context")
    if pred == "has_value" and not qs:
        errors.append("has_value needs quantities")
    linked = {}
    declared = set()
    for key,value in cond.items():
        if filled(value):
            declared.update(numbers(value))
    for j,q in enumerate(qs):
        check_quantity(q,f"quantities.{j}",spans,stmt,linked,errors)
        if isinstance(q,dict) and filled(q.get("value")):
            declared.update(numbers(q["value"] + str(q.get("unit",""))))
        if isinstance(q, dict) and q.get("unit_unknown"):
            flags.append("unit not stated")
    if any(COMPOUND.search(s) and numbers(s)-declared for s in primary):
        errors.append("multiple outcomes and unassigned numbers: isolate this finding")
    if numbers(stmt)-declared:
        flags.append("check unstructured number or missing scope: " + ", ".join(sorted(numbers(stmt)-declared)))
    if re.search(r"\b(?:versus|vs\.?|compared (?:with|to))\b|相比|相较",alltext,re.I) and not any(
            key.casefold() in ("comparator","comparison","control","baseline","对照","比较组","基线") for key in cond):
        flags.append("record comparator explicitly")
    for lo,hi in ((r"\bbelow\b|低于|小于",r"\babove\b|高于|大于"), (r"\bbefore\b|之前",r"\bafter\b|之后")):
        if any(re.search(a,alltext,re.I) and re.search(b,stmt,re.I) and not re.search(b,alltext,re.I)
               for a,b in ((lo,hi),(hi,lo))):
            errors.append("reversed threshold or time qualifier")
    terms = {k:c[k] for k in ("subject", "object")}
    terms.update({"conditions." + k:v for k,v in cond.items()})
    unknown = set(anchors).difference(terms,{"predicate"})
    if unknown:
        errors.append("unknown anchor keys: " + ", ".join(sorted(unknown)))
    for k, t in terms.items():
        term = anchors.get(k, t)
        if not filled(t) or not filled(term):
            errors.append("need text for " + k)
            continue
        if k in ("subject","object") and not exact_term(t,stmt) and not filled(c.get("mapping")):
            errors.append("name the " + k + " in statement or explain mapping")
        matches = [i for i, e in enumerate(spans) if e["role"] != "opposes" and exact_term(term, e["quote"])]
        if not matches:
            errors.append("unbound " + k + ": " + term)
        else:
            linked[k] = {"term":term, "evidence":matches}
        if k.startswith("conditions.") and numbers(t) & numbers(stmt) and t not in stmt and not filled(c.get("mapping")):
            errors.append("verify numeric condition and its unit in statement: "+t)
        if k.startswith("conditions.") and numbers(t) - numbers(alltext):
            errors.append("unverified numeric scope " + k)
    cue = anchors.get("predicate", "")
    if (anchors or pred == "other") and not filled(c.get("mapping")):
        errors.append("explain the original-to-claim mapping")
    if mode == "table" and pred != "has_value" and not filled(c.get("mapping")):
        errors.append("explain the table comparison")
    if pred == "other" and not filled(cue):
        errors.append("other needs a literal relation cue")
    if not isinstance(cue,str):
        errors.append("predicate anchor must be a string")
        cue = ""
    for i, e in enumerate(spans):
        if e["role"] != "supports":
            continue
        match = exact_term(cue,e["quote"]) if cue else re.search(VOCAB[pred]["cue"], e["quote"], re.I)
        if match:
            linked["predicate"] = {"term":match.group(), "evidence":[i]}
            break
    if "predicate" not in linked:
        if mode == "table" and pred != "other":
            linked["predicate"] = {"method":"table_reading","evidence":[i for i,e in enumerate(spans)
                                    if e["role"] in ("header","caption","supports")]}
        else:
            errors.append("missing predicate cue in finding")
    if mode != "table" and pred in POSITIVE:
        s = anchors.get("subject", c["subject"])
        o = anchors.get("object", c["object"])
        if any(filled(a) and filled(b) and a in text and b in text and text.find(a) > text.find(b)
               for a,b,text in [(s,o,findings),(c["subject"],c["object"],stmt)]):
            if not filled(c.get("mapping")):
                errors.append("check role reversal or explain passive voice")
    # Retain a table's column heading and sample row from their actual coordinates.
    for f in supports:
        loc = f["locator"]
        if "column" not in loc or mode != "table":
            continue
        same = [e["locator"] for e in positive if e["source_id"] == f["source_id"]]
        for e in positive:
            at = e["locator"]
            if e["source_id"] != f["source_id"]:
                continue
            if e["role"] == "header" and at["row"] >= loc["row"]:
                errors.append("CSV header not above data")
            if e["role"] == "context" and at["row"] != loc["row"] and len(supports)==1:
                errors.append("CSV context belongs to a different row")
        if not any(e["role"] == "header" and e["source_id"] == f["source_id"]
                   and e["locator"].get("column") == loc["column"] for e in positive):
            errors.append("CSV header in different column")
        if not any(k.get("row") == loc["row"] and k.get("column") != loc["column"] for k in same):
            errors.append("CSV row key missing")
    return list(dict.fromkeys(errors)), flags, spans, linked


def compare(records):
    conflicts, separate = [], []
    for a,b in combinations(records, 2):
        x, y = a["assertion"], b["assertion"]
        if (x["subject"], x["object"]) != (y["subject"],y["object"]):
            continue
        p, q = x["predicate"],y["predicate"]
        opposite = VOCAB[p].get("opposes") == q or VOCAB[q].get("opposes") == p
        different = p == q and x.get("quantities") and y.get("quantities") and x["quantities"] != y["quantities"]
        if not (opposite or different):
            continue
        pair = {"claims":[a["id"],b["id"]],"trigger":"opposite_relations" if opposite else "different_values"}
        if x.get("conditions",{}) != y.get("conditions",{}):
            separate.append(dict(pair, reason="scope differs; check comparability"))
        else:
            conflicts.append(dict(pair,reason="same recorded scope; verify versions, endpoints and comparability"))
            a["state"] = b["state"] = "contested"
    return conflicts, separate
