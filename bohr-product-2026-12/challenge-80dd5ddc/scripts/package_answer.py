#!/usr/bin/env python3
"""Citation-verified answer packager, conflict/version auditor, and result.json exporter."""

from __future__ import annotations

import argparse
import json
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
    utcnow_iso,
    verify_quote_in_text,
    write_json,
    write_text,
)


def _build_lookup(kb_index: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Any]], Dict[Tuple[str, str], Dict[str, Any]]]:
    """Create document and (doc_id, locator) chunk lookup maps."""
    doc_by_id = {d["doc_id"]: d for d in kb_index.get("documents", [])}
    chunk_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for ch in kb_index.get("chunks", []):
        chunk_by_key[(ch["doc_id"], ch["locator"])] = ch
    return doc_by_id, chunk_by_key


def _verify_single_citation(
    cit: Dict[str, Any],
    doc_by_id: Dict[str, Dict[str, Any]],
    chunk_by_key: Dict[Tuple[str, str], Dict[str, Any]],
) -> Tuple[bool, Dict[str, Any], str]:
    """Verify one citation object against kb_index.json."""
    doc_id = str(cit.get("doc_id") or "").strip()
    locator_type = str(cit.get("locator_type") or "").strip()
    locator = str(cit.get("locator") or "").strip()
    quote = str(cit.get("quote") or "")

    if doc_id not in doc_by_id:
        return False, cit, f"unknown_doc_id:{doc_id}"
    doc = doc_by_id[doc_id]
    if doc.get("is_duplicate_copy"):
        canon_id = doc.get("canonical_doc_id", doc_id)
        doc_id = canon_id
        doc = doc_by_id.get(canon_id, doc)

    if not doc.get("readable", False):
        return False, cit, f"unreadable_doc:{doc_id} ({doc.get('access_status')})"

    if locator_type == "pdf_page" and not doc.get("pdf_page_available", False):
        return False, cit, f"fabricated_pdf_page:{doc_id}"

    chunk = chunk_by_key.get((doc_id, locator))
    if chunk is None:
        return False, cit, f"locator_not_found:{doc_id}@{locator}"

    if locator_type and chunk.get("locator_type") and locator_type != chunk["locator_type"]:
        return False, cit, f"locator_type_mismatch:{locator_type}!={chunk['locator_type']}"

    ok, match_mode = verify_quote_in_text(quote, chunk["text"])
    if not ok:
        return False, cit, f"quote_not_found_in_chunk:{doc_id}@{locator}"

    verified = {
        "doc_id": doc_id,
        "rel_path": doc["rel_path"],
        "version": doc.get("version", "v1"),
        "version_status": doc.get("version_status", "unknown"),
        "superseded_by": doc.get("superseded_by"),
        "locator_type": chunk["locator_type"],
        "locator": chunk["locator"],
        "section_path": chunk.get("section_path", "root"),
        "quote": quote.strip(),
        "verification_mode": match_mode,
    }
    return True, verified, "ok"


def _render_qa_markdown(result: Dict[str, Any]) -> str:
    """Render concise human-auditable QA and inventory report."""
    lines: List[str] = [
        f"# SciKB-Trace Report — `{result['case_id']}`",
        "",
        f"- **Overall Status**: `{result['status']}`",
        f"- **Indexed Documents**: {len(result['library_inventory']['permissions_and_provenance'])}",
        f"- **Duplicate Clusters**: {len(result['duplicate_clusters'])}",
        f"- **Questions Evaluated**: {len(result['qa_results'])}",
        "",
        "## Question Answering & Evidence Chains",
        "",
    ]
    for qa in result["qa_results"]:
        lines.append(f"### {qa['question_id']}: {qa['question']}")
        lines.append(f"- **Status**: `{qa['answer_status']}`")
        lines.append(f"- **Answer**: {qa['answer']}")
        if qa["claims"]:
            lines.append("- **Verified Claims**:")
            for cl in qa["claims"]:
                cits = ", ".join(
                    f"`{c['doc_id']} ({c['version']}, {c['locator_type']}={c['locator']})`"
                    for c in cl["citations"]
                )
                lines.append(f"  - [{cl['claim_id']}] {cl['statement']} — Sources: {cits}")
        if qa["multi_hop_chain"]:
            lines.append("- **Multi-Hop Evidence Chain**:")
            for hop in qa["multi_hop_chain"]:
                lines.append(
                    f"  - Hop {hop['hop_index']} ({hop['bridge_concept']}): "
                    f"`{hop['doc_id']}@{hop['locator']}` -> {hop['inference_step']}"
                )
        if qa["conflicts"]:
            lines.append("- **Preserved Conflicts**:")
            for conf in qa["conflicts"]:
                lines.append(f"  - [{conf.get('conflict_type', 'conflict')}] {conf.get('description', '')}")
        if qa["abstention_reason"]:
            lines.append(f"- **Abstention Reason**: {qa['abstention_reason']}")
        if qa["what_is_missing"]:
            lines.append(f"- **Missing / Required**: {'; '.join(qa['what_is_missing'])}")
        lines.append("")

    fr = result["failure_and_recovery"]
    lines.extend(
        [
            "## Failures, Restrictions & Recovery",
            f"- Permission Restricted: {len(fr['permission_restricted'])}",
            f"- Unreadable / Corrupted: {len(fr['unreadable_or_corrupted'])}",
            f"- Skipped Files: {len(fr['skipped_files'])}",
            f"- Conflicts Recorded: {len(fr['conflicts'])}",
            "",
        ]
    )
    return "\n".join(lines)


def package_results(
    kb_index: Dict[str, Any],
    qa_draft: Dict[str, Any],
    output_dir: Path,
    retrieval_data: Optional[Dict[str, Any]] = None,
    case_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Verify citations, enforce version/abstention guards, and write result.json."""
    schema = load_kb_schema()
    abstention_set = set(schema["abstention_statuses"])
    doc_by_id, chunk_by_key = _build_lookup(kb_index)

    retrieval_by_qid: Dict[str, Dict[str, Any]] = {}
    if retrieval_data:
        for r in retrieval_data.get("results", []):
            retrieval_by_qid[str(r.get("question_id", ""))] = r

    contract_info = extract_case_contract(case_data)
    case_id = (
        contract_info["case_id"]
        if case_data is not None
        else str(qa_draft.get("case_id") or kb_index.get("case_id") or "unknown_case")
    )
    output_contract = contract_info["output_contract"] or kb_index.get("output_contract", {})

    rejected_items: List[Dict[str, Any]] = []
    change_records: List[Dict[str, Any]] = []
    recorded_conflicts: List[Dict[str, Any]] = list(
        kb_index.get("failure_and_recovery", {}).get("conflicts", [])
    )
    qa_results: List[Dict[str, Any]] = []

    raw_questions = qa_draft.get("questions", [])
    for q_idx, raw_q in enumerate(raw_questions, start=1):
        qid = str(raw_q.get("question_id") or f"Q{q_idx}")
        question_text = str(raw_q.get("question") or "").strip()
        query_scope = str(raw_q.get("query_scope") or "active_current").strip().lower()
        answer_status = str(raw_q.get("answer_status") or "insufficient_evidence").strip()
        answer_text = str(raw_q.get("answer") or "").strip()
        abstention_reason = str(raw_q.get("abstention_reason") or "").strip()
        what_is_missing = [str(x).strip() for x in (raw_q.get("what_is_missing") or []) if str(x).strip()]

        ret_diag = retrieval_by_qid.get(qid, {}).get("diagnostics", {})

        # 1. Verify claims & citations
        verified_claims: List[Dict[str, Any]] = []
        active_citation_count = 0
        deprecated_citation_count = 0

        for c_idx, raw_cl in enumerate(raw_q.get("claims") or [], start=1):
            cid = str(raw_cl.get("claim_id") or f"C{c_idx}")
            stmt = str(raw_cl.get("statement") or "").strip()
            raw_cits = raw_cl.get("citations") or []

            ok_cits: List[Dict[str, Any]] = []
            for raw_cit in raw_cits:
                ok, ver_or_orig, reason = _verify_single_citation(raw_cit, doc_by_id, chunk_by_key)
                if not ok:
                    rejected_items.append(
                        {
                            "question_id": qid,
                            "claim_id": cid,
                            "kind": "ungrounded_citation",
                            "reason": reason,
                            "item": ver_or_orig,
                        }
                    )
                    continue

                vstat = ver_or_orig["version_status"]
                if vstat in {"superseded", "deprecated", "archived"} and query_scope != "historical":
                    if answer_status not in {"deprecated_only", "answered_with_caveats"}:
                        rejected_items.append(
                            {
                                "question_id": qid,
                                "claim_id": cid,
                                "kind": "stale_version_citation",
                                "reason": f"Cited {vstat} document {ver_or_orig['doc_id']} (superseded_by={ver_or_orig.get('superseded_by')}) in active_current query.",
                                "item": ver_or_orig,
                            }
                        )
                        continue
                    deprecated_citation_count += 1
                elif vstat == "active":
                    active_citation_count += 1
                else:
                    # draft or unknown readable
                    active_citation_count += 1

                ok_cits.append(ver_or_orig)

            if ok_cits and stmt:
                verified_claims.append(
                    {
                        "claim_id": cid,
                        "statement": stmt,
                        "citations": ok_cits,
                    }
                )
            elif stmt:
                rejected_items.append(
                    {
                        "question_id": qid,
                        "claim_id": cid,
                        "kind": "claim_without_verified_citations",
                        "reason": "All citations failed verification or version-freshness check.",
                        "statement": stmt,
                    }
                )

        # 2. Verify multi-hop chain
        verified_hops: List[Dict[str, Any]] = []
        for h_idx, raw_hop in enumerate(raw_q.get("multi_hop_chain") or [], start=1):
            ok, ver_cit, reason = _verify_single_citation(raw_hop, doc_by_id, chunk_by_key)
            if not ok:
                rejected_items.append(
                    {
                        "question_id": qid,
                        "hop_index": raw_hop.get("hop_index", h_idx),
                        "kind": "ungrounded_multihop_step",
                        "reason": reason,
                        "item": raw_hop,
                    }
                )
                continue
            verified_hops.append(
                {
                    "hop_index": int(raw_hop.get("hop_index") or h_idx),
                    "bridge_concept": str(raw_hop.get("bridge_concept") or ""),
                    **ver_cit,
                    "inference_step": str(raw_hop.get("inference_step") or ""),
                }
            )
        if raw_q.get("multi_hop_chain") and len(verified_hops) < len(raw_q["multi_hop_chain"]):
            change_records.append(
                {
                    "question_id": qid,
                    "action": "pruned_unverified_multihop_steps",
                    "kept": len(verified_hops),
                    "submitted": len(raw_q["multi_hop_chain"]),
                }
            )

        # 3. Verify conflicts
        verified_conflicts: List[Dict[str, Any]] = []
        for conf in raw_q.get("conflicts") or []:
            verified_sides: List[Dict[str, Any]] = []
            for side in conf.get("sides") or []:
                ok, ver_cit, reason = _verify_single_citation(side, doc_by_id, chunk_by_key)
                if ok:
                    verified_sides.append(
                        {
                            **ver_cit,
                            "stated_value": str(side.get("stated_value") or ""),
                        }
                    )
                else:
                    rejected_items.append(
                        {
                            "question_id": qid,
                            "kind": "ungrounded_conflict_side",
                            "reason": reason,
                            "item": side,
                        }
                    )
            if len(verified_sides) >= 2:
                conf_entry = {
                    "conflict_type": str(conf.get("conflict_type") or "quantitative_mismatch"),
                    "description": str(conf.get("description") or ""),
                    "resolution_status": str(conf.get("resolution_status") or "unresolved"),
                    "sides": verified_sides,
                }
                verified_conflicts.append(conf_entry)
                recorded_conflicts.append({"question_id": qid, **conf_entry})

        # Ensure unresolved conflict cannot be disguised as clean "answered"
        if verified_conflicts and any(c["resolution_status"] == "unresolved" for c in verified_conflicts):
            if answer_status == "answered":
                answer_status = "answered_with_conflict"
                change_records.append(
                    {
                        "question_id": qid,
                        "action": "upgraded_status_for_unresolved_conflict",
                        "new_status": answer_status,
                    }
                )

        # 4. Strict Abstention Enforcement
        if answer_status not in abstention_set and not verified_claims:
            inacc = ret_diag.get("relevant_inaccessible_docs", [])
            if any(x.get("access_status") == "permission_restricted" for x in inacc):
                answer_status = "permission_restricted"
                what_is_missing.extend(
                    f"Access permission for restricted document: {x['rel_path']}"
                    for x in inacc
                    if x.get("access_status") == "permission_restricted"
                )
            elif any(x.get("access_status") in {"scanned_no_text", "unreadable_or_corrupted"} for x in inacc):
                answer_status = "unreadable_or_missing"
                what_is_missing.extend(
                    f"Readable text/OCR layer for {x['rel_path']} ({x['access_status']})"
                    for x in inacc
                )
            elif ret_diag.get("deprecated_only_signal") or deprecated_citation_count > 0:
                answer_status = "deprecated_only"
                what_is_missing.append("Active non-superseded document confirming current protocol or value.")
            else:
                answer_status = "insufficient_evidence"
                what_is_missing.append("Verified active source passage supporting the requested question.")

            abstention_reason = (
                abstention_reason
                or "No verified active citations remained after verbatim quote and version-freshness checks."
            )
            answer_text = (
                f"Abstaining ({answer_status}): {abstention_reason} "
                f"Missing: {'; '.join(dict.fromkeys(what_is_missing))}"
            )
            change_records.append(
                {
                    "question_id": qid,
                    "action": "enforced_strict_abstention",
                    "new_status": answer_status,
                }
            )

        if answer_status in abstention_set:
            if not abstention_reason:
                abstention_reason = f"Abstained with status {answer_status} due to missing or blocked evidence."
            if not what_is_missing:
                inacc = ret_diag.get("relevant_inaccessible_docs", [])
                if inacc:
                    what_is_missing = [f"{x['rel_path']} ({x['access_status']})" for x in inacc]
                else:
                    what_is_missing = ["Authoritative active document passage covering the asked parameters."]
            if not answer_text:
                answer_text = f"Insufficient verified evidence ({answer_status}): {abstention_reason}"

        qa_results.append(
            {
                "question_id": qid,
                "question": question_text,
                "query_scope": query_scope,
                "answer_status": answer_status,
                "answer": answer_text,
                "claims": verified_claims,
                "multi_hop_chain": verified_hops,
                "conflicts": verified_conflicts,
                "abstention_reason": abstention_reason,
                "what_is_missing": list(dict.fromkeys(what_is_missing)),
            }
        )

    # Assemble uncertainty & manual_takeover_points
    fr_base = kb_index.get("failure_and_recovery", {})
    failure_and_recovery = {
        "skipped_files": fr_base.get("skipped_files", []),
        "permission_restricted": fr_base.get("permission_restricted", []),
        "unreadable_or_corrupted": fr_base.get("unreadable_or_corrupted", []),
        "conflicts": recorded_conflicts,
        "recovery_actions": fr_base.get("recovery_actions", []),
    }

    uncertainty_items: List[Dict[str, Any]] = []
    manual_takeovers: List[str] = []
    for pr in failure_and_recovery["permission_restricted"]:
        uncertainty_items.append({"type": "permission_restricted", "target": pr.get("rel_path", ""), "detail": pr.get("reason", "")})
        manual_takeovers.append(f"Request permission for {pr.get('rel_path', '')}")
    for ur in failure_and_recovery["unreadable_or_corrupted"]:
        uncertainty_items.append({"type": "unreadable_or_corrupted", "target": ur.get("rel_path", ""), "detail": ur.get("reason", "")})
        manual_takeovers.append(f"Inspect/OCR or repair {ur.get('rel_path', '')}")
    for qa in qa_results:
        if qa["answer_status"] in abstention_set or qa["conflicts"]:
            uncertainty_items.append(
                {
                    "type": qa["answer_status"],
                    "question_id": qa["question_id"],
                    "detail": qa["abstention_reason"] or "Cross-document conflict preserved.",
                    "what_is_missing": qa["what_is_missing"],
                }
            )
            for m in qa["what_is_missing"]:
                manual_takeovers.append(f"[{qa['question_id']}] {m}")

    if rejected_items:
        uncertainty_items.append(
            {
                "type": "quarantined_ungrounded_items",
                "count": len(rejected_items),
                "detail": "Ungrounded or stale-version items were quarantined before final output.",
            }
        )

    unc_level = "high" if kb_index.get("status") == "failed" else ("medium" if uncertainty_items else "low")

    overall_status = kb_index.get("status", "completed")
    if overall_status == "completed" and any(q["answer_status"] in abstention_set for q in qa_results):
        # Completed KB indexing with honest partial/abstained answers stays "completed" unless KB itself failed
        overall_status = "completed"

    op_ev = dict(kb_index.get("operation_evidence", {}))
    op_ev["packaged_at_utc"] = utcnow_iso()
    op_ev["pipeline_steps"] = list(op_ev.get("pipeline_steps", [])) + [
        f"package_answer.py verified {len(qa_results)} questions and quarantined {len(rejected_items)} ungrounded/stale items."
    ]

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": overall_status,
        "library_inventory": kb_index["library_inventory"],
        "version_graph": kb_index["version_graph"],
        "duplicate_clusters": kb_index["duplicate_clusters"],
        "operation_evidence": op_ev,
        "failure_and_recovery": failure_and_recovery,
        "qa_results": qa_results,
        "rejected_ungrounded_items": rejected_items,
        "uncertainty": {
            "level": unc_level,
            "items": uncertainty_items,
            "manual_takeover_points": list(dict.fromkeys(manual_takeovers)),
        },
        "change_records": change_records,
    }

    # Populate any extra dynamic output_contract keys requested by case.json
    if isinstance(output_contract, dict):
        contract_fields = output_contract.get("required_fields") or list(output_contract.keys())
        for field in contract_fields:
            if field in result:
                continue
            fl = str(field).lower()
            if fl in {"inventory", "inventory_manifest", "files"}:
                result[field] = kb_index["library_inventory"]
            elif fl in {"versions", "version_relations"}:
                result[field] = kb_index["version_graph"]
            elif fl in {"duplicates", "deduplication"}:
                result[field] = kb_index["duplicate_clusters"]
            elif fl in {"answers", "questions", "qa"}:
                result[field] = qa_results
            elif fl in {"evidence", "citations"}:
                result[field] = [
                    cit
                    for q in qa_results
                    for cl in q["claims"]
                    for cit in cl["citations"]
                ]
            elif fl in {"abstained_questions", "abstentions"}:
                result[field] = [q["question_id"] for q in qa_results if q["answer_status"] in abstention_set]
            elif fl in {"summary"}:
                result[field] = (
                    f"Indexed {len(kb_index['documents'])} files; answered {sum(1 for q in qa_results if q['answer_status'] not in abstention_set)}/{len(qa_results)} questions with verified citations."
                )

    write_json(output_dir / "result.json", result)
    write_json(output_dir / "inventory_manifest.json", kb_index["library_inventory"])
    write_text(output_dir / "qa_report.md", _render_qa_markdown(result))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify citations and package final result.json.")
    parser.add_argument("--index", required=True, help="Path to kb_index.json.")
    parser.add_argument("--qa-draft", required=True, help="Path to agent-authored qa_draft.json.")
    parser.add_argument("--retrieval", help="Optional path to retrieval_results.json.")
    parser.add_argument("--case-json", help="Optional path to /input/case.json.")
    parser.add_argument("--output-dir", required=True, help="Output directory (e.g., /app/output).")
    args = parser.parse_args()

    kb_index = load_json(Path(args.index))
    qa_draft = load_json(Path(args.qa_draft))
    retrieval_data = load_json(Path(args.retrieval)) if args.retrieval else None
    case_data = load_json(Path(args.case_json)) if args.case_json else None

    result = package_results(
        kb_index=kb_index,
        qa_draft=qa_draft,
        output_dir=Path(args.output_dir),
        retrieval_data=retrieval_data,
        case_data=case_data,
    )
    print(
        json.dumps(
            {
                "case_id": result["case_id"],
                "status": result["status"],
                "qa_count": len(result["qa_results"]),
                "rejected_ungrounded_items": len(result["rejected_ungrounded_items"]),
                "result_path": str((Path(args.output_dir) / "result.json").resolve()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
