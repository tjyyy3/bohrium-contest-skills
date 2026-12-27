"""Compile small, source-local annotations into an evidence graph."""
from collections import defaultdict
from itertools import combinations
from corpus import cite, spans, RISK, END

STRENGTH = {"direct": "direct", "author": "interpretation", "cited": "indirect",
            "review": "indirect", "hypothesis": "speculative"}
POLARITY = {"+": "affirmed", "-": "negated", "?": "uncertain"}


def require(test, message):
    if not test:
        raise ValueError(message)


def phrase(value):
    require(isinstance(value, str) and value.strip(), "expected nonempty text")
    return value


def folded(term):
    return " ".join(term.casefold().split())


def entities(c, notes):
    local, owners, decisions = {}, {}, []
    for key, spec in notes.get("nodes", {}).items():
        try:
            typ, ref, name, *other = spec
            row = c.get(ref)
            anchor = other.pop()["anchor"] if other and isinstance(other[-1], dict) else None
            names = list(dict.fromkeys([phrase(t) for t in [name, *other]]))
            cue = anchor or next((t for t in names if len(spans(row["text"], t)) == 1), name)
            ev, _ = cite(row, cue, [[n] for n in names])
            local[phrase(key)] = dict(type=phrase(typ), names=names, ev=dict(ev, local_id=key, forms=names))
            owners[key] = key
        except (ValueError, TypeError, KeyError) as e:
            c.warn("rejected_node", [key, str(e)])
    for ix, spec in enumerate(notes.get("align", []), 1):
        try:
            left, right, action, reason = spec
            require(left != right and action in ("merge", "distinct", "uncertain"), "check IDs/action")
            a, b = owners[left], owners[right]
            record = dict(left=left, right=right, action=action, reason=phrase(reason),
                          evidence=[local[x]["ev"] for x in (left, right)])
            if action == "merge":
                require(local[left]["type"] == local[right]["type"], "different types")
                require(not any(d["action"] != "merge" and {owners[d["left"]], owners[d["right"]]} == {a, b}
                                for d in decisions), "conflicting earlier separation")
                owners = {k: a if v == b else v for k, v in owners.items()}
            else:
                require(a != b, "already merged, resolve inconsistency")
            decisions.append(record)
        except (ValueError, KeyError, TypeError) as e:
            c.warn("rejected_alignment", [ix, str(e)])
    nodes, labels = {}, defaultdict(set)
    for key, item in local.items():
        root = owners[key]
        n = nodes.setdefault(root, dict(id=root, type=item["type"], label=local[root]["names"][0],
                                         aliases=[], evidence=[]))
        n["evidence"].append(item["ev"])
        for name in item["names"]:
            labels[folded(name)].add(root)
            if name not in n["aliases"]:
                n["aliases"].append(name)
    checked = {frozenset((owners[d["left"]], owners[d["right"]])) for d in decisions}
    for term, keys in labels.items():
        for a, b in combinations(sorted(keys), 2):
            if frozenset((a, b)) not in checked:
                c.warn("unresolved_alias", [term, a, b])
    return local, owners, list(nodes.values()), decisions


def edge(c, local, owners, key, spec):
    ref, left, rel, right, cue, label, *tail = spec
    require(len(tail) <= 1 and (not tail or isinstance(tail[0], dict)), "expected one qualifier object")
    require(label[:-1] in STRENGTH and label[-1:] in POLARITY, "check evidence kind and polarity")
    kind, polarity = label[:-1], POLARITY[label[-1]]
    row = c.get(ref)
    attr = dict(tail[0]) if tail else {}
    reason = attr.pop("note", "")
    extra = attr.pop("also", [])
    groups = []
    for side, k in (("subject", left), ("object", right)):
        require(local[k]["ev"]["source_id"] == row["source_id"], f"use a local ID, check {k}")
        proxy = attr.pop(side + "_text", "")
        if proxy:
            phrase(reason)
        groups.append([proxy] if proxy else local[k]["names"])
    for value in attr.values():
        for literal in value if isinstance(value, list) else [value]:
            groups.append([phrase(literal)])
    ev, names = cite(row, cue, groups)
    support = [ev]
    for origin, anchor in extra:
        context, _ = cite(c.get(origin), anchor)
        require(ev["source_id"] == context["source_id"], "context from another paper")
        support.append(context)
    require(owners[left] != owners[right] or reason, "self-loop after merge, check endpoints")
    if END.search(ev["quote"][:-1]) and not reason:
        c.warn("check_cross_sentence_link", key)
    if label == "direct+" and RISK.search(ev["quote"]) and not reason:
        c.warn("review_direct_positive", key)
    return dict(id=phrase(key), subject=owners[left], predicate=phrase(rel), object=owners[right],
                subject_form=names[0], object_form=names[1], local_ids=[left, right],
                cue=cue, kind=kind, strength=STRENGTH[kind], polarity=polarity,
                qualifiers=attr, note=reason, evidence=support)


def build(c, notes):
    require(isinstance(notes, dict), "notes must be a JSON object")
    if "case_id" in notes:
        require(notes["case_id"] == c.case.get("case_id"), "case_id mismatch")
    local, owners, nodes, decisions = entities(c, notes)
    edges, by_triple, conflicts, limits = {}, defaultdict(list), [], []
    for key, spec in notes.get("edges", {}).items():
        try:
            e = edge(c, local, owners, key, spec)
            edges[key] = e
            by_triple[e["subject"], e["predicate"], e["object"]].append(e)
        except (ValueError, TypeError, KeyError, IndexError) as err:
            c.warn("rejected_edge", [key, str(err)])
    for ix, item in enumerate(notes.get("compare", []), 1):
        try:
            a, b, kind, why = item
            require(a != b and kind in ("conflict", "different_scope", "uncertain", "consistent"), "check pair and kind")
            if kind == "consistent" and all(edges[a][k] == edges[b][k] for k in ("subject", "predicate", "object")):
                require({edges[a]["polarity"], edges[b]["polarity"]} != {"affirmed", "negated"},
                        "opposite polarities, check scope")
            conflicts.append(dict(edge_ids=[a, b], kind=kind, reason=phrase(why),
                                  evidence=[edges[k]["evidence"][0] for k in (a, b)]))
        except (ValueError, KeyError, TypeError) as err:
            c.warn("rejected_comparison", [ix, str(err)])
    reviewed = {frozenset(d["edge_ids"]) for d in conflicts}
    for group in by_triple.values():
        for a, b in combinations(group, 2):
            ids = [a["id"], b["id"]]
            if set((a["polarity"], b["polarity"])) == {"affirmed", "negated"} and frozenset(ids) not in reviewed:
                c.warn("check_conditions_for_opposite_claims", ids)
                conflicts.append(dict(edge_ids=ids, kind="uncertain", reason="Check conditions and scope.",
                                      evidence=[e["evidence"][0] for e in (a, b)]))
    for ix, item in enumerate(notes.get("limits", []), 1):
        try:
            kind, detail, *refs = item
            limits.append(dict(kind=phrase(kind), detail=phrase(detail),
                               evidence=[cite(c.get(ref), cue)[0] for ref, cue in refs]))
        except (ValueError, KeyError, TypeError) as err:
            c.warn("rejected_limit", [ix, str(err)])
    return dict(case_id=c.case.get("case_id"), scope=notes.get("scope", ""), sources=list(c.sources.values()),
                nodes=nodes, edges=list(edges.values()), alignment=decisions, conflicts=conflicts,
                uncertainty=limits, redundant_copies=c.redundant)


def query(g, spec):
    """Select directed triples. A term proposes candidates, never resolves a homonym."""
    filters = {"subject", "object", "predicate", "kind", "polarity", "id"}
    allowed = filters | {"question", "term", "node", "source", "cross", "contains"}
    require(isinstance(spec, dict) and not set(spec).difference(allowed), "unknown query field")
    require(spec.keys() - {"question"}, "add a graph filter")
    for key, value in spec.items():
        if key != "cross":
            phrase(value)
        else:
            require(isinstance(value, bool), "cross expects boolean")
    source = spec.get("source")
    term = folded(spec.get("term", ""))
    bindings = [dict(node_id=n["id"], evidence=ev) for n in g["nodes"] for ev in n["evidence"]
                if term and (not source or str(ev["source_id"]) == source) and term in map(folded, ev["forms"])]
    candidate = list(dict.fromkeys(b["node_id"] for b in bindings))
    local = {b["evidence"]["local_id"] for b in bindings}
    shared = {n["id"] for n in g["nodes"] if len({ev["source_id"] for ev in n["evidence"]}) > 1}
    hits, ids = [], set()
    for e in g["edges"]:
        ends = {e["subject"], e["object"]}
        if "node" in spec and spec["node"] not in ends:
            continue
        if term and local.isdisjoint(e["local_ids"]):
            continue
        if source and source != str(e["evidence"][0]["source_id"]):
            continue
        if any(spec[k] != e[k] for k in filters & spec.keys()):
            continue
        if "cross" in spec and bool(ends & shared) != spec["cross"]:
            continue
        if "contains" in spec and folded(spec["contains"]) not in folded(e["evidence"][0]["quote"]):
            continue
        hits.append(e)
        ids.update(ends)
    keys = [e["id"] for e in hits]
    pairs = [d for d in g["conflicts"] if not set(d["edge_ids"]).isdisjoint(keys)]
    warnings = []
    if len(candidate) > 1:
        warnings.append("Ambiguous label. Read candidates separately, specify node or source.")
    if not hits:
        warnings.append("No matching edge in the selected graph. This does not establish absence.")
    if pairs:
        warnings.append("Inspect compared edges and conditions before drawing conclusions.")
    if any(e["kind"] != "direct" or e["polarity"] != "affirmed" for e in hits):
        warnings.append("Includes non-direct, negated or uncertain statements. Read each polarity and kind.")
    return dict(query=spec, candidates=candidate, bindings=bindings, node_ids=sorted(ids | set(candidate)), edge_ids=keys,
                sources=sorted({str(e["evidence"][0]["source_id"]) for e in hits}),
                matches=[{k: v for k, v in e.items() if k not in ("local_ids", "subject_form", "object_form")} for e in hits],
                comparisons=[{k: v for k, v in x.items() if k != "evidence"} for x in pairs],
                uncertainty=warnings)
