"""Evidence graph CLI. Run with Python 3.9+ and -B."""
import argparse
import json
import sys
import re
from pathlib import Path
from corpus import Corpus, RISK, read, first
from graph import build, query, require

ALIASES = {"entities": "nodes", "relations": "edges", "alignment_decisions": "alignment",
           "query_results": "queries", "knowledge_graph": "graph", "answer_summary": "answer",
           "limitations": "uncertainty", "changes": "change_records"}


def show(data):
    print(json.dumps(data, ensure_ascii=False, allow_nan=False))


def save(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def fields(contract):
    if not contract:
        return []
    if isinstance(contract, dict):
        if isinstance(contract.get("result.json"), (dict, list)):
            return fields(contract["result.json"])
        names = first(contract, "required_fields", "required", "fields", "properties", "keys")
        if not names:
            names = {k: v for k, v in contract.items() if k not in
                     ("type", "schema", "format", "instructions", "description", "example", "additionalProperties")}
            if not names and "schema" in contract:
                return fields(contract["schema"])
        if isinstance(names, dict):
            return list(names)
    else:
        names = contract
    if isinstance(names, list):
        return [n for it in names if (n := it if isinstance(it, str) else
                first(it, "name", "field", "key", "field_name") if isinstance(it, dict) else "") and isinstance(n, str)]
    return []


def scan(c, args):
    show(dict(case_id=c.case.get("case_id"), fields=fields(c.case.get("output_contract")),
              sources=list(c.sources.values()), issues=c.problems, duplicate_rows=c.redundant))
    words = [x.casefold() for x in args.terms]
    if args.pairs:
        hints = {}
        for (s, p), row in c.rows.items():
            for m in re.finditer(r"[(（]([A-Za-z][A-Za-z0-9./-]{1,15})[)）]", row["text"]):
                label = m[1]
                hints.setdefault(label.casefold(), {}).setdefault(s, (p, row["text"][max(0, m.start()-55):m.end()]))
        for term, located in hints.items():
            if len(located) >= 2 and (not words or term in words):
                print(term, "  ".join(f"{s}:{p} …{t}" for s, (p,t) in located.items()), sep="\t")
        return
    total = 0
    for (s, p), row in c.rows.items():
        text = row["text"]
        offsets = [text.casefold().find(w) for w in words]
        if words and max(offsets) < 0 and not set(words).intersection((p.casefold(), (s+":"+p).casefold())):
            continue
        total += 1
        if args.skip < total <= args.skip + args.limit:
            i = max(0, min((j for j in offsets if j >= 0), default=0) - 75)
            sample = text if args.full else ("…" if i else "") + text[i:i+220] + ("…" if len(text) > i+220 else "")
            print(f'{s}:{p}\t{row["section"]}\t{"!" if RISK.search(text) else " "}\t{sample}')
    print("Matching paragraphs:", total, "| --skip N --limit N --full")


def projections(g):
    result = {**g, "graph": {k: g[k] for k in ("nodes", "edges", "alignment", "conflicts")},
              "evidence": {v["id"]: v["evidence"] for v in [*g["nodes"], *g["edges"]]}}
    result.update({k: result[v] for k, v in ALIASES.items() if v in result})
    return result


def render(value, pool):
    if isinstance(value, str) and value.startswith("$") and value[1:].isidentifier():
        require(value[1:] in pool, f"unknown reference {value}")
        return pool[value[1:]]
    if isinstance(value, dict):
        return {k: render(v, pool) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, pool) for v in value]
    return value


def export(c, notes, dest):
    dest.mkdir(parents=True, exist_ok=True)
    try:
        g = build(c, notes)
        require(isinstance(notes.get("queries", []), list), "queries must be a list")
    except (ValueError, TypeError, KeyError, AttributeError) as err:
        c.warn("invalid_notes", str(err))
        notes = {}
        g = build(c, notes)
    nodes, edges = g["nodes"], g["edges"]
    if set(n["id"] for n in nodes).intersection(e["id"] for e in edges):
        c.warn("duplicate_node_edge_id", "use separate IDs")
    covered = {str(e["evidence"][0]["source_id"]) for e in edges}
    if not edges or covered != set(c.sources):
        c.warn("incomplete_edge_coverage", sorted(set(c.sources)-covered))
    if not any(d["evidence"][0]["source_id"] != d["evidence"][1]["source_id"] for d in g["alignment"]):
        c.warn("review_cross_paper_alignment", "Supply reasoned decisions for real candidates")
    done, queries = set(), []
    for ix, q in enumerate(notes.get("queries", []), 1):
        try:
            queries.append(query(g, q))
            done.add(tuple(sorted((k, v) for k, v in q.items() if k != "question")))
        except (TypeError, ValueError) as err:
            c.warn("rejected_query", [ix, str(err)])
    if len(done) < 3:
        c.warn("need_three_queries", len(done))
    if not any(q["matches"] for q in queries):
        c.warn("no_query_support", "Inspect IDs, filters and coverage")
    g.update(queries=queries, change_records=[
        dict(action="index", paragraphs=len(c.rows), duplicate_rows=c.redundant),
        dict(action="compile", nodes=len(nodes), edges=len(edges), alignments=len(g["alignment"])),
        dict(action="query", executed=len(queries))])
    if notes.get("changes"):
        g["change_records"].append(dict(action="author_note", detail=notes["changes"]))
    if notes.get("partial"):
        c.warn("manual_review", notes["partial"])
    if notes.get("answer"):
        g["answer"] = notes["answer"]
    required = fields(c.case.get("output_contract"))
    custom = notes.get("fields", {})
    if not isinstance(custom, dict):
        c.warn("invalid_fields", "expected object")
        custom = {}
    mandatory = ("case_id", "status", "status_reason", "sources", "uncertainty", "change_records")
    names = set(g) | set(mandatory) | {"graph", "evidence"}
    for k in list(custom):
        try:
            render(custom[k], dict.fromkeys(names | {a for a, b in ALIASES.items() if b in names}))
        except ValueError as err:
            c.warn("invalid_mapping", [k, str(err)])
            custom.pop(k)
    missing = [k for k in required if ALIASES.get(k, k) not in names and k not in custom]
    if missing:
        c.warn("missing_contract_fields", missing)
    if c.case.get("output_contract") and not required and not custom:
        c.warn("review_contract", "Read output_contract and supply the fields explicitly")
    g["status"] = "unable_to_determine" if not nodes else "partial" if c.problems else "success"
    g["status_reason"] = "; ".join(dict.fromkeys(d["kind"] for d in c.problems)) or "Bound and queried within the stated scope."
    g["uncertainty"] += c.problems
    pool = projections(g)
    result = {k: pool[k] for k in [*mandatory, *(required or list(g))] if k in pool}
    for key, value in custom.items():
        if key not in mandatory:
            result[key] = render(value, pool)
    mapping = notes.get("status_map", {})
    if isinstance(mapping, dict):
        result["status"] = mapping.get(g["status"], g["status"])
    g["projections"] = [k for k in result if k not in custom and k != "status"]
    save(dest/"graph.json", g)
    save(dest/"result.json", result)
    show(dict(case_id=g["case_id"], status=g["status"], nodes=len(nodes), edges=len(edges),
              query_hits=[len(q["matches"]) for q in queries], fields=list(result), issues=c.problems))


def evidence_checks(c, data, trace=False):
    count = 0
    if isinstance(data, list):
        return sum(evidence_checks(c, value, trace) for value in data)
    if isinstance(data, dict):
        if {"source_id", "paragraph_id", "quote"} <= data.keys():
            ref = [data["source_id"], data["paragraph_id"]]
            row = c.get(ref)
            a, b = data["start"], data["end"]
            require(0 <= a < b <= len(row["text"]) and row["text"][a:b] == data["quote"]
                    and data["file"] == row["file"] and data["section"] == row["section"],
                    f"source changed or bad quote at {ref}")
            if trace:
                show(dict(source_id=ref[0], paragraph_id=ref[1], file=row["file"], section=row["section"],
                          start=a, end=b, quote=row["text"][a:b], paragraph=row["text"]))
            count += 1
        count += sum(evidence_checks(c, v, trace) for v in data.values())
    return count


def check(c, dest, key=None):
    g = read(dest/"graph.json")
    values = g["nodes"] + g["edges"]
    require(g["case_id"] == c.case.get("case_id"), "case_id changed")
    old_sources = {str(s["source_id"]): s for s in g["sources"]}
    require(old_sources == c.sources, "paper metadata or paragraph count changed, inspect manifest and rebuild")
    if key:
        item = [v for v in values if v["id"] == key]
        require(len(item) == 1, "missing or ambiguous ID")
        evidence_checks(c, item[0]["evidence"], True)
        return
    result = read(dest/"result.json")
    require(g["case_id"] == result["case_id"], "result case_id changed")
    need = fields(c.case.get("output_contract"))
    require(all(k in result for k in need), f"missing fields {sorted(set(need)-set(result))}")
    ids = {n["id"] for n in g["nodes"]}
    require(len({v["id"] for v in values}) == len(values), "duplicate ID")
    require(all(v["evidence"] for v in values), "missing evidence")
    owner = {ev["local_id"]: (n["id"], ev["source_id"]) for n in g["nodes"] for ev in n["evidence"]}
    for n in g["nodes"]:
        for ev in n["evidence"]:
            require(all(form in ev["quote"] for form in ev["forms"]), f'alias not in quote for {n["id"]}')
    for e in g["edges"]:
        sid = e["evidence"][0]["source_id"]
        require([owner[k] for k in e["local_ids"]] == [(e["subject"], sid), (e["object"], sid)],
                f'wrong direction or source for {e["id"]}')
        require({e["subject"], e["object"]} <= ids, f'dangling edge {e["id"]}')
        require(all(t in e["evidence"][0]["quote"] for t in (e["cue"], e["subject_form"], e["object_form"])),
                f'bad anchor {e["id"]}')
    for q in g["queries"]:
        require(q == query(g, q["query"]), "query result changed")
    pool = projections(g)
    for k in g["projections"]:
        require(result[k] == pool[k], f"graph/result mismatch in {k}")
    n = evidence_checks(c, g)
    m = evidence_checks(c, result)
    show(dict(status=g["status"], graph_citations=n, result_citations=m,
              queries_replayed=len(g["queries"]), fields_checked=need, source_issues=c.problems))
    require(g["status"] == "success" and not c.problems, "review partial output and uncertainties")


def brief(answer):
    for b in answer["bindings"]:
        ev = b["evidence"]
        print(f'{b["node_id"]} [{ev["source_id"]}:{ev["paragraph_id"]}] {ev["quote"]}')
    for e in answer["matches"]:
        ev = e["evidence"][0]
        print(f'{e["id"]} {e["subject"]} --{e["predicate"]}--> {e["object"]} '
              f'({e["kind"]}, {e["polarity"]}) [{ev["source_id"]}:{ev["paragraph_id"]}] {ev["quote"]}')
    for d in answer["comparisons"]:
        print(d["kind"], *d["edge_ids"], d["reason"])
    for message in answer["uncertainty"]:
        print(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "build", "check", "ask", "trace"):
        p = subs.add_parser(name)
        if name != "ask":
            p.add_argument("root", type=Path)
        if name == "build":
            p.add_argument("notes", type=Path)
        if name != "scan":
            p.add_argument("dest", type=Path)
        if name == "scan":
            p.add_argument("terms", nargs="*")
            p.add_argument("--full", action="store_true")
            p.add_argument("--pairs", action="store_true")
            p.add_argument("--skip", type=int, default=0)
            p.add_argument("--limit", type=int, default=40)
        if name == "ask":
            p.add_argument("filters", nargs="+")
            p.add_argument("--brief", action="store_true")
        if name == "trace":
            p.add_argument("key")
    args = parser.parse_args()
    if args.cmd == "ask":
        spec = dict(t.split("=", 1) for t in args.filters)
        if "cross" in spec:
            spec["cross"] = json.loads(spec["cross"])
        answer = query(read(args.dest/"graph.json"), spec)
        (brief if args.brief else show)(answer)
        return
    c = Corpus(args.root)
    if args.cmd == "scan":
        scan(c, args)
    elif args.cmd == "build":
        try:
            notes = read(args.notes)
        except (OSError, ValueError) as err:
            c.warn("notes_failure", [args.notes.name, str(err)])
            notes = {}
        export(c, notes, args.dest)
    else:
        check(c, args.dest, getattr(args, "key", None))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, TypeError) as err:
        sys.exit(f"{type(err).__name__} {err}")
