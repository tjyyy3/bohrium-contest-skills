#!/usr/bin/env python3
"""Step 5: Strict independent schema, provenance, anti-hallucination, and contract validator.

Verifies 14 hard invariants:
1. Required top-level & nested schema fields
2. Finite values only (no NaN/Inf/placeholder strings)
3. 100% verbatim quote grounding in corpus_index (source_id + paragraph_id)
4. Zero fabricated PDF page numbers when source pdf_page_available is False
5. Zero root DOI/title leakage from primary paper onto secondary paper
6. Zero single-paper multi-format inflation counted as cross-paper evidence
7. Controlled ontology compliance (entity_type, entity_scope, relation_type, attribution, strength, locator_type)
8. Strict study_instance isolation (study_instance nodes never span >=2 papers)
9. Generic-term merge safety (no generic guard merged as a single study_instance)
10. Edge endpoint integrity (all subject_id/object_id exist in nodes)
11. Attribution vs evidence_strength consistency (cited/background never marked direct_*)
12. Query coverage & traceability (>=3 executed queries when graph is non-empty)
13. Incremental update node_id preservation (when --base-graph is given)
14. Dynamic /input/case.json output_contract compliance (when --case-json is given)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    detect_non_finite,
    find_quote_in_text,
    load_ontology,
    normalize_term,
    read_json,
    utc_now_iso,
    write_json,
)

FAKE_PAGE_RE = re.compile(r"\b(?:pdf\s*page\s*\d+|page\s*\d+|p\.\s*\d+)\b", re.IGNORECASE)


def validate_deliverable(
    target_path: Path,
    corpus_index_path: Path,
    base_graph_path: Optional[Path] = None,
    case_json_path: Optional[Path] = None,
    report_output_path: Optional[Path] = None,
) -> Dict[str, Any]:
    ontology = load_ontology()
    corpus = read_json(corpus_index_path)
    target = read_json(target_path)

    is_full_result = "knowledge_graph" in target
    kg = target["knowledge_graph"] if is_full_result else target
    sources = target.get("sources") if is_full_result else corpus.get("sources", [])

    para_map = {(str(p["source_id"]), str(p["paragraph_id"])): p for p in corpus.get("paragraphs", [])}
    src_map = {str(s["source_id"]): s for s in corpus.get("sources", [])}

    checks: List[Dict[str, Any]] = []

    def add_check(name: str, passed: bool, severity: str, details: List[str]) -> None:
        checks.append(
            {
                "check": name,
                "passed": passed,
                "severity": "ok" if passed else severity,
                "issue_count": 0 if passed else len(details),
                "details": details[:20],
            }
        )

    # 1. Required fields
    req_issues: List[str] = []
    if is_full_result:
        for k in ["case_id", "status", "status_reason", "sources", "knowledge_graph", "queries", "uncertainty", "change_records"]:
            if k not in target:
                req_issues.append(f"Missing top-level required key: {k}")
        if target.get("status") not in {"success", "partial", "unverifiable", "refused", "failed"}:
            req_issues.append(f"Invalid status value: {target.get('status')!r}")
    for k in ["nodes", "edges", "alignment_decisions", "conflicts", "unreported_or_unverifiable"]:
        if k not in kg:
            req_issues.append(f"Missing knowledge_graph key: {k}")
    add_check("schema_required_fields", not req_issues, "error", req_issues)

    # 2. Finite & clean values
    fin_issues = detect_non_finite(target)
    add_check("finite_and_clean_values", not fin_issues, "error", fin_issues)

    # 3. 100% verbatim quote grounding
    grounding_issues: List[str] = []
    for n in kg.get("nodes", []):
        evs = n.get("evidence", [])
        if not evs:
            grounding_issues.append(f"Node {n.get('node_id')} has no evidence items.")
        for ev in evs:
            key = (str(ev.get("source_id")), str(ev.get("paragraph_id")))
            para = para_map.get(key)
            if not para:
                grounding_issues.append(f"Node {n.get('node_id')} references missing locator {key}.")
            else:
                ok, _, _, _ = find_quote_in_text(str(ev.get("quote", "")), para.get("text", ""))
                if not ok:
                    grounding_issues.append(f"Node {n.get('node_id')} quote not found in {key}: {str(ev.get('quote',''))[:80]!r}")
    for e in kg.get("edges", []):
        evs = e.get("evidence", [])
        if not evs:
            grounding_issues.append(f"Edge {e.get('edge_id')} has no evidence items.")
        for ev in evs:
            key = (str(ev.get("source_id")), str(ev.get("paragraph_id")))
            para = para_map.get(key)
            if not para:
                grounding_issues.append(f"Edge {e.get('edge_id')} references missing locator {key}.")
            else:
                ok, _, _, _ = find_quote_in_text(str(ev.get("quote", "")), para.get("text", ""))
                if not ok:
                    grounding_issues.append(f"Edge {e.get('edge_id')} quote not found in {key}: {str(ev.get('quote',''))[:80]!r}")
    add_check("quote_grounding_100pct", not grounding_issues, "error", grounding_issues)

    # 4. Zero fabricated PDF page numbers
    pdf_issues: List[str] = []
    for kind, items in (("node", kg.get("nodes", [])), ("edge", kg.get("edges", []))):
        id_k = "node_id" if kind == "node" else "edge_id"
        for it in items:
            for ev in it.get("evidence", []):
                sid = str(ev.get("source_id", ""))
                smeta = src_map.get(sid, {})
                if not smeta.get("pdf_page_available", False):
                    if ev.get("locator_type") == "pdf_page":
                        pdf_issues.append(f"{kind} {it.get(id_k)} claims locator_type='pdf_page' for non-PDF source {sid!r}.")
                    pid = str(ev.get("paragraph_id", ""))
                    if FAKE_PAGE_RE.search(pid):
                        pdf_issues.append(f"{kind} {it.get(id_k)} uses fabricated page locator {pid!r} for non-PDF source {sid!r}.")
    add_check("no_fabricated_pdf_pages", not pdf_issues, "error", pdf_issues)

    # 5. Zero root DOI/title leakage across papers
    meta_issues: List[str] = []
    if len(sources) >= 2:
        seen_dois: Dict[str, str] = {}
        seen_titles: Dict[str, str] = {}
        for s in sources:
            sid = str(s.get("source_id"))
            doi = normalize_term(str(s.get("doi") or ""))
            title = normalize_term(str(s.get("title") or ""))
            if doi:
                if doi in seen_dois and seen_dois[doi] != sid:
                    meta_issues.append(f"Duplicate DOI {s.get('doi')!r} shared between sources {seen_dois[doi]!r} and {sid!r} (possible root metadata leakage).")
                seen_dois[doi] = sid
            if title:
                if title in seen_titles and seen_titles[title] != sid:
                    meta_issues.append(f"Duplicate title shared between sources {seen_titles[title]!r} and {sid!r} (possible root metadata leakage).")
                seen_titles[title] = sid
    add_check("no_root_metadata_leakage", not meta_issues, "error", meta_issues)

    # 6. Zero single-paper multi-format inflation
    valid_sids = {str(s["source_id"]) for s in corpus.get("sources", [])}
    inflation_issues: List[str] = []
    for n in kg.get("nodes", []):
        node_sids = [s for s in n.get("source_ids", []) if s in valid_sids]
        if n.get("cross_paper_verified") and len(set(node_sids)) < 2:
            inflation_issues.append(f"Node {n.get('node_id')} marked cross_paper_verified=True but has <2 distinct valid source_ids: {node_sids}.")
    add_check("no_same_paper_format_inflation", not inflation_issues, "error", inflation_issues)

    # 7. Controlled ontology compliance
    ont_issues: List[str] = []
    valid_etypes = set(ontology["entity_types"].keys())
    valid_rtypes = set(ontology["relation_types"].keys())
    valid_attrs = set(ontology["attribution_types"])
    valid_strengths = set(ontology["evidence_strength_levels"])
    valid_locs = set(ontology["locator_types"])
    for n in kg.get("nodes", []):
        if n.get("entity_type") not in valid_etypes:
            ont_issues.append(f"Node {n.get('node_id')} has invalid entity_type {n.get('entity_type')!r}.")
        if n.get("entity_scope") not in {"canonical_concept", "study_instance"}:
            ont_issues.append(f"Node {n.get('node_id')} has invalid entity_scope {n.get('entity_scope')!r}.")
        for ev in n.get("evidence", []):
            if ev.get("locator_type") not in valid_locs:
                ont_issues.append(f"Node {n.get('node_id')} has invalid locator_type {ev.get('locator_type')!r}.")
    for e in kg.get("edges", []):
        if e.get("relation_type") not in valid_rtypes:
            ont_issues.append(f"Edge {e.get('edge_id')} has invalid relation_type {e.get('relation_type')!r}.")
        if e.get("attribution") not in valid_attrs:
            ont_issues.append(f"Edge {e.get('edge_id')} has invalid attribution {e.get('attribution')!r}.")
        if e.get("evidence_strength") not in valid_strengths:
            ont_issues.append(f"Edge {e.get('edge_id')} has invalid evidence_strength {e.get('evidence_strength')!r}.")
    add_check("ontology_compliance", not ont_issues, "error", ont_issues)

    # 8. Strict study_instance isolation
    iso_issues: List[str] = []
    for n in kg.get("nodes", []):
        if n.get("entity_scope") == "study_instance":
            sids = set(n.get("source_ids", []))
            if len(sids) != 1:
                iso_issues.append(f"study_instance node {n.get('node_id')} spans {len(sids)} sources ({sorted(sids)}); MUST be isolated to 1 paper.")
            if not n.get("study_source_id") or n.get("study_source_id") not in sids:
                iso_issues.append(f"study_instance node {n.get('node_id')} has missing/mismatched study_source_id={n.get('study_source_id')!r}.")
    add_check("study_instance_isolation", not iso_issues, "error", iso_issues)

    # 9. Generic-term merge safety
    gen_issues: List[str] = []
    nodes_by_id = {n["node_id"]: n for n in kg.get("nodes", [])}
    for m in kg.get("alignment_decisions", {}).get("merged", []):
        tid = m.get("target_node_id")
        if tid in nodes_by_id and nodes_by_id[tid].get("entity_scope") == "study_instance" and len(set(nodes_by_id[tid].get("source_ids", []))) > 1:
            gen_issues.append(f"Merged record targets study_instance {tid} across multiple papers.")
    add_check("generic_term_merge_safety", not gen_issues, "error", gen_issues)

    # 10. Edge endpoint integrity
    ep_issues: List[str] = []
    for e in kg.get("edges", []):
        if e.get("subject_id") not in nodes_by_id:
            ep_issues.append(f"Edge {e.get('edge_id')} missing subject_id {e.get('subject_id')!r}.")
        if e.get("object_id") not in nodes_by_id:
            ep_issues.append(f"Edge {e.get('edge_id')} missing object_id {e.get('object_id')!r}.")
    add_check("edge_endpoint_integrity", not ep_issues, "error", ep_issues)

    # 11. Attribution vs strength consistency
    attr_issues: List[str] = []
    for e in kg.get("edges", []):
        if e.get("attribution") in {"cited_prior_work", "background_review"} and str(e.get("evidence_strength", "")).startswith("direct_"):
            attr_issues.append(f"Edge {e.get('edge_id')} is {e.get('attribution')} but marked {e.get('evidence_strength')}.")
    add_check("cited_vs_direct_consistency", not attr_issues, "error", attr_issues)

    # 12. Query coverage & traceability
    q_issues: List[str] = []
    if is_full_result:
        queries = target.get("queries", [])
        if kg.get("nodes") and len(queries) < 3:
            q_issues.append(f"Expected >= 3 executed queries for non-empty KG, found {len(queries)}.")
        for q in queries:
            for qk in ["query_id", "query_type", "question", "status", "answer_summary", "result_subgraph", "supporting_evidence", "undetermined_or_missing"]:
                if qk not in q:
                    q_issues.append(f"Query {q.get('query_id')} missing field {qk}.")
    add_check("query_coverage_and_traceability", not q_issues, "error", q_issues)

    # 13. Incremental ID preservation
    inc_issues: List[str] = []
    if base_graph_path and base_graph_path.exists():
        base = read_json(base_graph_path)
        for bn in base.get("nodes", []):
            if bn["node_id"] not in nodes_by_id:
                inc_issues.append(f"Base node_id {bn['node_id']!r} was lost or renumbered during incremental update.")
    add_check("incremental_id_preservation", not inc_issues, "error", inc_issues)

    # 14. Dynamic output_contract compliance
    contract_issues: List[str] = []
    if is_full_result:
        oc = {}
        if case_json_path and case_json_path.exists():
            cdata = read_json(case_json_path)
            if isinstance(cdata, dict) and isinstance(cdata.get("output_contract"), dict):
                oc = cdata["output_contract"]
        elif isinstance(corpus.get("output_contract"), dict):
            oc = corpus["output_contract"]
        req_keys = []
        if isinstance(oc.get("required_fields"), list):
            req_keys.extend(str(x) for x in oc["required_fields"])
        if isinstance(oc.get("required"), list):
            req_keys.extend(str(x) for x in oc["required"])
        if isinstance(oc.get("fields"), dict):
            req_keys.extend(str(k) for k in oc["fields"].keys())
        for rk in req_keys:
            if rk not in target:
                contract_issues.append(f"output_contract requires key {rk!r} which is missing from result.json.")
    add_check("case_output_contract_compliance", not contract_issues, "error", contract_issues)

    error_count = sum(1 for c in checks if not c["passed"] and c["severity"] == "error")
    warning_count = sum(1 for c in checks if not c["passed"] and c["severity"] == "warning")
    report = {
        "validated_at": utc_now_iso(),
        "target_file": str(target_path),
        "passed": error_count == 0,
        "error_count": error_count,
        "warning_count": warning_count,
        "total_checks": len(checks),
        "checks": checks,
    }
    if report_output_path:
        write_json(report_output_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate LitKG-Trace knowledge graph or final result.json.")
    parser.add_argument("--target", required=True, help="Path to result.json or knowledge_graph.json.")
    parser.add_argument("--corpus-index", required=True, help="Path to corpus_index.json.")
    parser.add_argument("--base-graph", default=None, help="Optional base knowledge_graph.json to check ID preservation.")
    parser.add_argument("--case-json", default=None, help="Optional case.json to check dynamic output_contract.")
    parser.add_argument("--report-out", default=None, help="Optional path to write validation_report.json.")
    args = parser.parse_args()

    rep = validate_deliverable(
        target_path=Path(args.target),
        corpus_index_path=Path(args.corpus_index),
        base_graph_path=Path(args.base_graph) if args.base_graph else None,
        case_json_path=Path(args.case_json) if args.case_json else None,
        report_output_path=Path(args.report_out) if args.report_out else None,
    )
    print(
        json.dumps(
            {
                "passed": rep["passed"],
                "error_count": rep["error_count"],
                "warning_count": rep["warning_count"],
                "total_checks": rep["total_checks"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
