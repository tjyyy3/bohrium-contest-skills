#!/usr/bin/env python3
"""Step 4: Executable graph query engine with subgraph extraction, provenance chains,
and explicit undetermined/missing-evidence reporting.

Supported query_type values:
1. entity_neighborhood       - Retrieve 1..k hop subgraph around an entity/alias
2. path_search               - Shortest evidence-backed path between two entities
3. cross_paper_comparison    - Compare sources on shared concepts, study instances, non-merges, conflicts
4. evidence_attribution_audit - Filter claims by attribution (author_direct vs cited_prior_work vs speculation)
5. conflict_and_boundary_query - Inspect documented conflicts, non-merges, and unreported boundaries
6. condition_filtered_claims - Filter relations by entity/relation/condition and expose unspecified conditions
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    dedupe_preserve_order,
    normalize_term,
    read_json,
    utc_now_iso,
    write_json,
)


def _match_nodes(kg: Dict[str, Any], query_term: str) -> List[Dict[str, Any]]:
    if not query_term:
        return []
    norm_q = normalize_term(query_term)
    exact_id = [n for n in kg["nodes"] if n["node_id"] == query_term]
    if exact_id:
        return exact_id
    exact_name = [
        n
        for n in kg["nodes"]
        if normalize_term(n["canonical_name"]) == norm_q
        or any(normalize_term(a) == norm_q for a in n.get("aliases", []))
    ]
    if exact_name:
        return exact_name
    substring = [
        n
        for n in kg["nodes"]
        if norm_q in normalize_term(n["canonical_name"])
        or any(norm_q in normalize_term(a) for a in n.get("aliases", []))
    ]
    return substring


def _collect_evidence(nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for item_kind, items in (("edge", edges), ("node", nodes)):
        id_key = "edge_id" if item_kind == "edge" else "node_id"
        for it in items:
            for ev in it.get("evidence", []):
                k = (item_kind, it[id_key], ev["source_id"], ev["paragraph_id"], ev["quote"])
                if k not in seen:
                    seen.add(k)
                    out.append(
                        {
                            "ref_kind": item_kind,
                            "ref_id": it[id_key],
                            "source_id": ev["source_id"],
                            "paragraph_id": ev["paragraph_id"],
                            "locator_type": ev["locator_type"],
                            "attribution": ev.get("attribution", ""),
                            "quote": ev["quote"],
                        }
                    )
    return out


def _compact_subgraph(nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "nodes": [
            {
                "node_id": n["node_id"],
                "canonical_name": n["canonical_name"],
                "entity_type": n["entity_type"],
                "entity_scope": n["entity_scope"],
                "study_source_id": n.get("study_source_id"),
                "source_ids": n["source_ids"],
                "cross_paper_verified": n.get("cross_paper_verified", False),
            }
            for n in nodes
        ],
        "edges": [
            {
                "edge_id": e["edge_id"],
                "subject_id": e["subject_id"],
                "relation_type": e["relation_type"],
                "object_id": e["object_id"],
                "directed": e["directed"],
                "conditions": e.get("conditions", []),
                "quantitative_value": e.get("quantitative_value"),
                "attribution": e["attribution"],
                "evidence_strength": e["evidence_strength"],
                "source_ids": e["source_ids"],
            }
            for e in edges
        ],
    }


def execute_single_query(kg: Dict[str, Any], qspec: Dict[str, Any]) -> Dict[str, Any]:
    qid = str(qspec.get("query_id") or "Q1")
    qtype = str(qspec.get("query_type") or "entity_neighborhood")
    question = str(qspec.get("question") or "")
    params = qspec.get("parameters") if isinstance(qspec.get("parameters"), dict) else {}

    nodes_by_id = {n["node_id"]: n for n in kg.get("nodes", [])}
    all_edges = kg.get("edges", [])
    undetermined: List[str] = []

    if qtype == "entity_neighborhood":
        target = str(params.get("entity") or "")
        max_hops = int(params.get("max_hops") or 1)
        direct_only = bool(params.get("direct_evidence_only", False))
        seeds = _match_nodes(kg, target)
        if not seeds:
            return {
                "query_id": qid,
                "query_type": qtype,
                "question": question,
                "parameters": params,
                "status": "undetermined",
                "answer_summary": f"No entity matching '{target}' exists in the evidence-grounded knowledge graph.",
                "result_subgraph": {"nodes": [], "edges": []},
                "supporting_evidence": [],
                "undetermined_or_missing": [
                    f"Entity '{target}' was not found in any ingested source paragraph; no relation can be asserted."
                ],
            }

        visited_nids: Set[str] = {n["node_id"] for n in seeds}
        matched_edges: List[Dict[str, Any]] = []
        seen_eids: Set[str] = set()
        frontier = set(visited_nids)
        for _ in range(max(1, min(max_hops, 3))):
            next_frontier: Set[str] = set()
            for e in all_edges:
                if direct_only and e["attribution"] in {"cited_prior_work", "background_review", "speculation_or_hypothesis"}:
                    continue
                if e["subject_id"] in frontier or e["object_id"] in frontier:
                    if e["edge_id"] not in seen_eids:
                        seen_eids.add(e["edge_id"])
                        matched_edges.append(e)
                    for end_id in (e["subject_id"], e["object_id"]):
                        if end_id not in visited_nids:
                            visited_nids.add(end_id)
                            next_frontier.add(end_id)
            frontier = next_frontier

        matched_nodes = [nodes_by_id[nid] for nid in visited_nids if nid in nodes_by_id]
        for e in matched_edges:
            if not e.get("conditions"):
                undetermined.append(
                    f"Edge {e['edge_id']} ({e['relation_type']}) has no explicitly reported experimental conditions in source."
                )
        if not matched_edges:
            undetermined.append(f"Entity '{target}' exists as a node, but no edges matched the query constraints.")

        sids = dedupe_preserve_order(s for n in matched_nodes for s in n["source_ids"])
        return {
            "query_id": qid,
            "query_type": qtype,
            "question": question,
            "parameters": params,
            "status": "answered" if matched_edges else "partial",
            "answer_summary": (
                f"Matched {len(seeds)} seed node(s) for '{target}' and retrieved {len(matched_nodes)} node(s), "
                f"{len(matched_edges)} edge(s) across source(s): {', '.join(sids)}."
            ),
            "result_subgraph": _compact_subgraph(matched_nodes, matched_edges),
            "supporting_evidence": _collect_evidence(matched_nodes, matched_edges),
            "undetermined_or_missing": dedupe_preserve_order(undetermined),
        }

    if qtype == "path_search":
        src_term = str(params.get("source_entity") or "")
        dst_term = str(params.get("target_entity") or "")
        direct_only = bool(params.get("direct_evidence_only", False))
        src_nodes = _match_nodes(kg, src_term)
        dst_nodes = _match_nodes(kg, dst_term)
        if not src_nodes or not dst_nodes:
            missing_desc = []
            if not src_nodes:
                missing_desc.append(f"Source entity '{src_term}' is absent from the verified corpus graph.")
            if not dst_nodes:
                missing_desc.append(f"Target entity '{dst_term}' is absent from the verified corpus graph.")
            return {
                "query_id": qid,
                "query_type": qtype,
                "question": question,
                "parameters": params,
                "status": "undetermined",
                "answer_summary": f"Cannot determine an evidence-backed path between '{src_term}' and '{dst_term}'.",
                "result_subgraph": {"nodes": [], "edges": []},
                "supporting_evidence": [],
                "undetermined_or_missing": missing_desc,
            }

        adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
        for e in all_edges:
            if direct_only and e["attribution"] in {"cited_prior_work", "background_review", "speculation_or_hypothesis"}:
                continue
            adj[e["subject_id"]].append((e["object_id"], e))
            adj[e["object_id"]].append((e["subject_id"], e))

        dst_ids = {n["node_id"] for n in dst_nodes}
        queue = deque((n["node_id"], [n["node_id"]], []) for n in src_nodes)
        seen_nids = {n["node_id"] for n in src_nodes}
        found_path: Optional[Tuple[List[str], List[Dict[str, Any]]]] = None
        while queue:
            cur, npath, epath = queue.popleft()
            if cur in dst_ids and epath:
                found_path = (npath, epath)
                break
            if len(epath) >= 4:
                continue
            for nxt, edge in adj.get(cur, []):
                if nxt not in seen_nids:
                    seen_nids.add(nxt)
                    queue.append((nxt, npath + [nxt], epath + [edge]))

        if not found_path:
            return {
                "query_id": qid,
                "query_type": qtype,
                "question": question,
                "parameters": params,
                "status": "undetermined",
                "answer_summary": (
                    f"Both '{src_term}' and '{dst_term}' exist in the graph, but NO evidence-supported path "
                    f"connects them (direct_evidence_only={direct_only})."
                ),
                "result_subgraph": _compact_subgraph(src_nodes + dst_nodes, []),
                "supporting_evidence": _collect_evidence(src_nodes + dst_nodes, []),
                "undetermined_or_missing": [
                    f"No verified evidence links '{src_term}' and '{dst_term}' within 4 hops; relation is undetermined."
                ],
            }

        npath, epath = found_path
        pnodes = [nodes_by_id[nid] for nid in npath if nid in nodes_by_id]
        if any(e["attribution"] in {"cited_prior_work", "background_review", "speculation_or_hypothesis"} for e in epath):
            undetermined.append("Path includes at least one indirect/cited or speculative edge; interpret with caution.")
        chain_str = " -> ".join(nodes_by_id[nid]["canonical_name"] for nid in npath)
        return {
            "query_id": qid,
            "query_type": qtype,
            "question": question,
            "parameters": params,
            "status": "answered",
            "answer_summary": f"Found {len(epath)}-hop evidence-backed path: {chain_str}.",
            "result_subgraph": _compact_subgraph(pnodes, epath),
            "supporting_evidence": _collect_evidence(pnodes, epath),
            "undetermined_or_missing": undetermined,
        }

    if qtype == "cross_paper_comparison":
        focus = str(params.get("concept") or "")
        if focus:
            seed_nodes = _match_nodes(kg, focus)
            seed_ids = {n["node_id"] for n in seed_nodes}
            rel_edges = [e for e in all_edges if e["subject_id"] in seed_ids or e["object_id"] in seed_ids]
            involved_ids = set(seed_ids)
            for e in rel_edges:
                involved_ids.add(e["subject_id"])
                involved_ids.add(e["object_id"])
            matched_nodes = [nodes_by_id[nid] for nid in involved_ids if nid in nodes_by_id]
        else:
            matched_nodes = list(nodes_by_id.values())
            rel_edges = list(all_edges)

        shared_concepts = [n for n in matched_nodes if n.get("cross_paper_verified")]
        study_instances = [n for n in matched_nodes if n["entity_scope"] == "study_instance"]
        rel_not_merged = kg.get("alignment_decisions", {}).get("not_merged", [])
        rel_conflicts = kg.get("conflicts", [])

        if len(kg.get("distinct_source_ids", [])) < 2:
            undetermined.append("Corpus contains fewer than 2 distinct papers; cross-paper comparison cannot be established.")
        if not shared_concepts:
            undetermined.append("No shared canonical_concept nodes verified across multiple papers for this focus.")
        for nm in rel_not_merged:
            undetermined.append(f"Non-merge boundary ({nm.get('decision')}): {nm.get('term_a')} vs {nm.get('term_b')} — {nm.get('rationale')}")

        return {
            "query_id": qid,
            "query_type": qtype,
            "question": question,
            "parameters": params,
            "status": "answered" if len(kg.get("distinct_source_ids", [])) >= 2 else "partial",
            "answer_summary": (
                f"Cross-paper comparison across {len(kg.get('distinct_source_ids', []))} source(s): "
                f"{len(shared_concepts)} cross-paper canonical concept(s), {len(study_instances)} paper-scoped "
                f"study instance(s), {len(rel_not_merged)} documented non-merge boundary(ies), and {len(rel_conflicts)} conflict(s)."
            ),
            "result_subgraph": _compact_subgraph(matched_nodes, rel_edges),
            "supporting_evidence": _collect_evidence(matched_nodes, rel_edges),
            "undetermined_or_missing": dedupe_preserve_order(undetermined),
        }

    if qtype == "evidence_attribution_audit":
        target_attrs = set(params.get("attributions") or ["cited_prior_work", "background_review", "speculation_or_hypothesis"])
        matched_edges = [e for e in all_edges if e["attribution"] in target_attrs]
        involved_ids = {nid for e in matched_edges for nid in (e["subject_id"], e["object_id"])}
        matched_nodes = [nodes_by_id[nid] for nid in involved_ids if nid in nodes_by_id]
        if not matched_edges:
            undetermined.append(f"No edges found with attribution in {sorted(target_attrs)}.")
        return {
            "query_id": qid,
            "query_type": qtype,
            "question": question,
            "parameters": params,
            "status": "answered",
            "answer_summary": (
                f"Identified {len(matched_edges)} edge(s) with attribution in {sorted(target_attrs)} "
                f"(out of {len(all_edges)} total edges), keeping indirect/speculative claims strictly separated from direct findings."
            ),
            "result_subgraph": _compact_subgraph(matched_nodes, matched_edges),
            "supporting_evidence": _collect_evidence(matched_nodes, matched_edges),
            "undetermined_or_missing": undetermined,
        }

    if qtype == "conflict_and_boundary_query":
        conflicts = kg.get("conflicts", [])
        not_merged = kg.get("alignment_decisions", {}).get("not_merged", [])
        unreported = kg.get("unreported_or_unverifiable", [])
        involved_eids = {eid for c in conflicts for eid in c.get("involved_edge_ids", [])}
        involved_nids = {nid for c in conflicts for nid in c.get("involved_node_ids", [])}
        for nm in not_merged:
            involved_nids.update(nm.get("node_ids", []))
        matched_edges = [e for e in all_edges if e["edge_id"] in involved_eids]
        for e in matched_edges:
            involved_nids.add(e["subject_id"])
            involved_nids.add(e["object_id"])
        matched_nodes = [nodes_by_id[nid] for nid in involved_nids if nid in nodes_by_id]

        for c in conflicts:
            undetermined.append(f"Unresolved conflict [{c.get('conflict_type')}]: {c.get('description')}")
        for u in unreported:
            undetermined.append(f"Unreported/unverifiable: {u.get('description', str(u))}")

        return {
            "query_id": qid,
            "query_type": qtype,
            "question": question,
            "parameters": params,
            "status": "answered",
            "answer_summary": (
                f"Documented {len(conflicts)} conflict(s), {len(not_merged)} explicit non-merge decision(s), "
                f"and {len(unreported)} unreported/unverifiable boundary item(s)."
            ),
            "result_subgraph": _compact_subgraph(matched_nodes, matched_edges),
            "supporting_evidence": _collect_evidence(matched_nodes, matched_edges),
            "undetermined_or_missing": dedupe_preserve_order(undetermined),
        }

    if qtype == "condition_filtered_claims":
        rel_filter = str(params.get("relation_type") or "")
        cond_keyword = normalize_term(str(params.get("condition_keyword") or ""))
        ent_filter = str(params.get("entity") or "")
        allowed_nids = {n["node_id"] for n in _match_nodes(kg, ent_filter)} if ent_filter else None

        matched_edges = []
        missing_cond_edges = []
        for e in all_edges:
            if rel_filter and e["relation_type"] != rel_filter:
                continue
            if allowed_nids is not None and e["subject_id"] not in allowed_nids and e["object_id"] not in allowed_nids:
                continue
            if cond_keyword:
                if any(cond_keyword in normalize_term(c) for c in e.get("conditions", [])):
                    matched_edges.append(e)
                elif not e.get("conditions"):
                    missing_cond_edges.append(e)
            else:
                matched_edges.append(e)
                if not e.get("conditions"):
                    missing_cond_edges.append(e)

        involved_nids = {nid for e in matched_edges for nid in (e["subject_id"], e["object_id"])}
        matched_nodes = [nodes_by_id[nid] for nid in involved_nids if nid in nodes_by_id]
        for me in missing_cond_edges:
            undetermined.append(
                f"Edge {me['edge_id']} ({me['relation_type']}) lacked explicit condition reporting and could not be matched to '{cond_keyword}'."
            )
        if not matched_edges:
            undetermined.append("No verified edges satisfied all condition filters.")

        return {
            "query_id": qid,
            "query_type": qtype,
            "question": question,
            "parameters": params,
            "status": "answered" if matched_edges else "undetermined",
            "answer_summary": f"Matched {len(matched_edges)} condition-verified edge(s); {len(missing_cond_edges)} edge(s) had unspecified conditions.",
            "result_subgraph": _compact_subgraph(matched_nodes, matched_edges),
            "supporting_evidence": _collect_evidence(matched_nodes, matched_edges),
            "undetermined_or_missing": dedupe_preserve_order(undetermined),
        }

    return {
        "query_id": qid,
        "query_type": qtype,
        "question": question,
        "parameters": params,
        "status": "failed",
        "answer_summary": f"Unsupported query_type: {qtype!r}",
        "result_subgraph": {"nodes": [], "edges": []},
        "supporting_evidence": [],
        "undetermined_or_missing": [f"Unknown query_type '{qtype}'."],
    }


def generate_default_queries(kg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build 4 informative default queries directly from the constructed graph."""
    queries: List[Dict[str, Any]] = []
    # Q1: Neighborhood of top connected canonical concept or node
    deg: Dict[str, int] = defaultdict(int)
    for e in kg.get("edges", []):
        deg[e["subject_id"]] += 1
        deg[e["object_id"]] += 1
    ranked = sorted(kg.get("nodes", []), key=lambda n: (-int(n.get("cross_paper_verified", False)), -deg[n["node_id"]]))
    if ranked:
        top = ranked[0]
        queries.append(
            {
                "query_id": "Q1",
                "query_type": "entity_neighborhood",
                "question": f"What evidence-backed relations, conditions, and sources connect to '{top['canonical_name']}'?",
                "parameters": {"entity": top["canonical_name"], "max_hops": 1},
            }
        )
    queries.append(
        {
            "query_id": "Q2",
            "query_type": "cross_paper_comparison",
            "question": "Which canonical concepts align across papers, and which paper-scoped instances or homonyms must NOT be merged?",
            "parameters": {},
        }
    )
    queries.append(
        {
            "query_id": "Q3",
            "query_type": "evidence_attribution_audit",
            "question": "Which extracted relations come from cited prior work or speculation rather than direct author findings?",
            "parameters": {"attributions": ["cited_prior_work", "background_review", "speculation_or_hypothesis"]},
        }
    )
    queries.append(
        {
            "query_id": "Q4",
            "query_type": "conflict_and_boundary_query",
            "question": "What conflicts, do-not-merge boundaries, and unreported/unverifiable limits exist in the corpus?",
            "parameters": {},
        }
    )
    return queries


def run_queries(graph_path: Path, output_path: Path, queries_path: Optional[Path] = None) -> Dict[str, Any]:
    kg = read_json(graph_path)
    if queries_path and queries_path.exists():
        raw_q = read_json(queries_path)
        qlist = raw_q.get("queries", raw_q) if isinstance(raw_q, dict) else raw_q
    else:
        qlist = generate_default_queries(kg)

    results = [execute_single_query(kg, q) for q in qlist]
    payload = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "case_id": kg.get("case_id", "unknown"),
        "query_count": len(results),
        "queries": results,
    }
    write_json(output_path, payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute evidence-traced queries over knowledge_graph.json.")
    parser.add_argument("--graph", required=True, help="Path to knowledge_graph.json.")
    parser.add_argument("--queries", default=None, help="Optional JSON file specifying queries.")
    parser.add_argument("--output", required=True, help="Path to write query_results.json.")
    args = parser.parse_args()

    res = run_queries(
        graph_path=Path(args.graph),
        output_path=Path(args.output),
        queries_path=Path(args.queries) if args.queries else None,
    )
    print(json.dumps({"case_id": res["case_id"], "query_count": res["query_count"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
