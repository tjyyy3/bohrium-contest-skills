#!/usr/bin/env python3
"""Independent 15-invariant validator for SciKB-Trace result.json deliverables."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    extract_case_contract,
    load_json,
    load_kb_schema,
    load_result_schema,
    scan_hygiene,
    utcnow_iso,
    verify_quote_in_text,
    write_json,
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_result(
    result: Dict[str, Any],
    kb_index: Dict[str, Any],
    case_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run 15 independent invariants and return structured validation report."""
    kb_schema = load_kb_schema()
    res_schema = load_result_schema()
    abstention_set = set(kb_schema["abstention_statuses"])

    doc_by_id = {d["doc_id"]: d for d in kb_index.get("documents", [])}
    chunk_by_key = {(ch["doc_id"], ch["locator"]): ch for ch in kb_index.get("chunks", [])}

    checks: List[Dict[str, Any]] = []

    def add_check(name: str, passed: bool, errors: List[str]) -> None:
        checks.append({"check": name, "passed": passed, "errors": errors})

    # 1. schema_required_fields
    missing_top = [k for k in res_schema["required"] if k not in result]
    add_check("schema_required_fields", not missing_top, [f"Missing top-level field: {k}" for k in missing_top])

    # 2. dynamic_output_contract
    dyn_errs: List[str] = []
    if case_data is not None:
        cinfo = extract_case_contract(case_data)
        if result.get("case_id") != cinfo["case_id"]:
            dyn_errs.append(f"case_id mismatch: {result.get('case_id')} != {cinfo['case_id']}")
        contract = cinfo["output_contract"]
        req_fields = contract.get("required_fields") if isinstance(contract.get("required_fields"), list) else list(contract.keys())
        for rf in req_fields:
            if rf not in result or result[rf] is None:
                dyn_errs.append(f"Missing or null output_contract field: {rf}")
    add_check("dynamic_output_contract", not dyn_errs, dyn_errs)

    # 3. six_inventory_dimensions
    inv = result.get("library_inventory", {})
    missing_dims = [d for d in kb_schema["inventory_dimensions"] if d not in inv]
    add_check(
        "six_inventory_dimensions",
        not missing_dims,
        [f"Missing inventory dimension: {d}" for d in missing_dims],
    )

    # 4. hashes_and_reproducibility
    hash_errs: List[str] = []
    file_hashes = result.get("operation_evidence", {}).get("file_hashes", {})
    for p in inv.get("permissions_and_provenance", []):
        if p.get("readable"):
            sha = str(p.get("sha256") or "")
            if not SHA256_RE.match(sha):
                hash_errs.append(f"Invalid/missing SHA-256 on readable doc {p.get('doc_id')}")
            elif file_hashes.get(p.get("rel_path")) != sha:
                hash_errs.append(f"Hash mismatch in operation_evidence for {p.get('rel_path')}")
    add_check("hashes_and_reproducibility", not hash_errs, hash_errs)

    # 5. duplicate_deduplication_integrity
    dup_errs: List[str] = []
    for cl in result.get("duplicate_clusters", []):
        if len(cl.get("all_paths", [])) < 2:
            dup_errs.append(f"Duplicate cluster {cl.get('cluster_id')} has < 2 paths")
        if not SHA256_RE.match(str(cl.get("sha256") or "")):
            dup_errs.append(f"Duplicate cluster {cl.get('cluster_id')} invalid sha256")
        if cl.get("canonical_doc_id") not in doc_by_id:
            dup_errs.append(f"Duplicate cluster {cl.get('cluster_id')} unknown canonical_doc_id")
    add_check("duplicate_deduplication_integrity", not dup_errs, dup_errs)

    # 6. version_chain_consistency
    ver_errs: List[str] = []
    vg = result.get("version_graph", {})
    active_set = set(vg.get("active_doc_ids", []))
    sup_set = set(vg.get("superseded_doc_ids", []))
    if active_set & sup_set:
        ver_errs.append(f"Overlap between active_doc_ids and superseded_doc_ids: {sorted(active_set & sup_set)}")
    adj: Dict[str, List[str]] = {}
    for edge in vg.get("edges", []):
        u = edge.get("from_doc_id", "")
        v = edge.get("to_doc_id", "")
        if u not in doc_by_id or v not in doc_by_id:
            ver_errs.append(f"Version edge references unknown doc_id: {u} -> {v}")
        elif u == v:
            ver_errs.append(f"Self-loop version edge: {u}")
        else:
            adj.setdefault(u, []).append(v)
    # Cycle detection (DFS)
    visiting: set[str] = set()
    visited: set[str] = set()

    def has_cycle(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for nxt in adj.get(node, []):
            if has_cycle(nxt):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    if any(has_cycle(n) for n in list(adj.keys())):
        ver_errs.append("Cycle detected in version_graph.edges")
    add_check("version_chain_consistency", not ver_errs, ver_errs)

    # 7. permission_and_failure_honesty
    perm_errs: List[str] = []
    fr = result.get("failure_and_recovery", {})
    recorded_failures = {
        x.get("rel_path")
        for bucket in ("permission_restricted", "unreadable_or_corrupted", "skipped_files")
        for x in fr.get(bucket, [])
    }
    for p in inv.get("permissions_and_provenance", []):
        if not p.get("readable") and p.get("rel_path") not in recorded_failures:
            perm_errs.append(f"Non-readable file omitted from failure_and_recovery: {p.get('rel_path')}")
    add_check("permission_and_failure_honesty", not perm_errs, perm_errs)

    # Collect all citations for invariants 8-13
    quote_errs: List[str] = []
    pdf_errs: List[str] = []
    comp_errs: List[str] = []
    dep_errs: List[str] = []
    hop_errs: List[str] = []
    conf_errs: List[str] = []
    abs_errs: List[str] = []

    def check_cit(cit: Dict[str, Any], ctx: str) -> Optional[Dict[str, Any]]:
        doc_id = str(cit.get("doc_id") or "")
        locator = str(cit.get("locator") or "")
        locator_type = str(cit.get("locator_type") or "")
        quote = str(cit.get("quote") or "")
        doc = doc_by_id.get(doc_id)
        if not doc or not doc.get("readable"):
            quote_errs.append(f"{ctx}: unknown or unreadable doc_id={doc_id}")
            return None
        if locator_type == "pdf_page" and not doc.get("pdf_page_available", False):
            pdf_errs.append(f"{ctx}: fabricated pdf_page locator on non-PDF doc {doc_id}")
        ch = chunk_by_key.get((doc_id, locator))
        if ch is None:
            quote_errs.append(f"{ctx}: missing chunk for ({doc_id}, {locator})")
            return None
        ok, _ = verify_quote_in_text(quote, ch["text"])
        if not ok:
            quote_errs.append(f"{ctx}: quote not found verbatim in ({doc_id}, {locator})")
        return doc

    for qa in result.get("qa_results", []):
        qid = qa.get("question_id", "Q?")
        astat = qa.get("answer_status", "")
        qscope = str(qa.get("query_scope") or "active_current").lower()
        claims = qa.get("claims", [])
        hops = qa.get("multi_hop_chain", [])
        confs = qa.get("conflicts", [])

        if astat in {"answered", "answered_with_conflict", "answered_with_caveats"} and not claims:
            comp_errs.append(f"{qid}: answer_status={astat} has 0 verified claims")

        for cl in claims:
            cid = cl.get("claim_id", "C?")
            cits = cl.get("citations", [])
            if not cits:
                comp_errs.append(f"{qid}.{cid}: claim has 0 citations")
            for cit in cits:
                doc = check_cit(cit, f"{qid}.{cid}")
                if (
                    doc is not None
                    and qscope != "historical"
                    and astat == "answered"
                    and doc.get("version_status") in {"superseded", "deprecated", "archived"}
                ):
                    dep_errs.append(
                        f"{qid}.{cid}: active_current 'answered' claim cites {doc.get('version_status')} doc {doc['doc_id']}"
                    )

        if hops:
            if len(hops) < 2:
                hop_errs.append(f"{qid}: multi_hop_chain has < 2 hops ({len(hops)})")
            prev_idx = 0
            for hop in hops:
                hidx = int(hop.get("hop_index") or 0)
                if hidx <= prev_idx:
                    hop_errs.append(f"{qid}: multi_hop_chain hop_index not strictly increasing ({hidx})")
                prev_idx = hidx
                check_cit(hop, f"{qid}.hop{hidx}")

        for conf in confs:
            sides = conf.get("sides", [])
            if len(sides) < 2:
                conf_errs.append(f"{qid}: conflict entry has < 2 sides")
            side_docs = set()
            for sidx, side in enumerate(sides, start=1):
                d = check_cit(side, f"{qid}.conflict_side{sidx}")
                if d:
                    side_docs.add((d["doc_id"], side.get("locator")))
            if conf.get("resolution_status", "unresolved") == "unresolved" and astat == "answered":
                conf_errs.append(f"{qid}: unresolved conflict cannot have answer_status='answered'")

        if astat in abstention_set:
            if not str(qa.get("abstention_reason") or "").strip():
                abs_errs.append(f"{qid}: abstention status '{astat}' missing abstention_reason")
            if not qa.get("what_is_missing"):
                abs_errs.append(f"{qid}: abstention status '{astat}' missing what_is_missing list")

    add_check("verbatim_quote_grounding", not quote_errs, quote_errs)
    add_check("no_fabricated_pdf_page", not pdf_errs, pdf_errs)
    add_check("claim_citation_completeness", not comp_errs, comp_errs)
    add_check("deprecated_version_guard", not dep_errs, dep_errs)
    add_check("multi_hop_chain_validity", not hop_errs, hop_errs)
    add_check("conflict_preservation", not conf_errs, conf_errs)
    add_check("strict_abstention_enforcement", not abs_errs, abs_errs)

    # 15. value_hygiene_and_no_placeholders
    hyg_issues = scan_hygiene(result)
    add_check(
        "value_hygiene_and_no_placeholders",
        not hyg_issues,
        [f"{x['path']}: {x['issue']}" for x in hyg_issues],
    )

    total_errors = sum(len(c["errors"]) for c in checks)
    passed_count = sum(1 for c in checks if c["passed"])
    return {
        "validated_at_utc": utcnow_iso(),
        "case_id": result.get("case_id", "unknown_case"),
        "passed": total_errors == 0,
        "checks_passed": passed_count,
        "checks_total": len(checks),
        "error_count": total_errors,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate SciKB-Trace result.json against 15 invariants.")
    parser.add_argument("--result", required=True, help="Path to result.json.")
    parser.add_argument("--index", required=True, help="Path to kb_index.json.")
    parser.add_argument("--case-json", help="Optional path to /input/case.json.")
    parser.add_argument("--output", required=True, help="Path to write validation_report.json.")
    args = parser.parse_args()

    result = load_json(Path(args.result))
    kb_index = load_json(Path(args.index))
    case_data = load_json(Path(args.case_json)) if args.case_json else None

    report = validate_result(result, kb_index, case_data)
    write_json(Path(args.output), report)
    print(
        json.dumps(
            {
                "passed": report["passed"],
                "checks_passed": report["checks_passed"],
                "checks_total": report["checks_total"],
                "error_count": report["error_count"],
                "report_path": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
