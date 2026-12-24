#!/usr/bin/env python3
"""Single-entry offline pipeline for challenge-c050aaed:
Inventory & Version Governance -> Multi-Carrier Annotation Extraction ->
Knowledge Card Synthesis -> Cross-Note Linking & Conflict Detection ->
Faceted Search & Question Answering -> Strict Contract Validation.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from annotation_parser import extract_annotations
from contract_validator import validate_output
from doc_inventory import scan_inventory
from knowledge_card_builder import build_knowledge_cards
from link_and_conflict import (
    build_cross_links,
    build_recovery_actions,
    reconcile_cross_version_annotations,
)
from search_engine import build_search_index, search_index


SKILL_VERSION = "1.0.0"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_case_and_task(input_dir: Path) -> tuple[dict[str, Any], str]:
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case_data: dict[str, Any] = {}
    task_text = ""

    if case_path.exists():
        try:
            loaded = json.loads(case_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                case_data = loaded
        except (OSError, json.JSONDecodeError):
            case_data = {}
    if task_path.exists():
        try:
            task_text = task_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            task_text = ""

    return case_data, task_text


def _extract_queries(
    case_data: dict[str, Any], task_text: str, cli_queries: list[str]
) -> list[dict[str, Any]]:
    queries: list[dict[str, Any]] = []
    raw_list = (
        case_data.get("questions")
        or case_data.get("queries")
        or case_data.get("searches")
        or []
    )
    if isinstance(raw_list, list):
        for idx, item in enumerate(raw_list, 1):
            if isinstance(item, str):
                queries.append({"question_id": f"Q{idx}", "query": item})
            elif isinstance(item, dict):
                qstr = str(item.get("query") or item.get("question") or item.get("text") or "")
                queries.append(
                    {
                        "question_id": str(item.get("question_id") or item.get("id") or f"Q{idx}"),
                        "query": qstr,
                        "tag": str(item.get("tag") or ""),
                        "entity": str(item.get("entity") or ""),
                        "source": str(item.get("source") or ""),
                        "color": str(item.get("color") or ""),
                        "annotation_type": str(item.get("annotation_type") or item.get("type") or ""),
                        "time_from": str(item.get("time_from") or ""),
                        "time_to": str(item.get("time_to") or ""),
                    }
                )

    if not queries and task_text:
        in_q_sec = False
        for line in task_text.splitlines():
            s = line.strip()
            if re.match(r"^#{1,4}\s*(?:questions|queries|searches|问题|检索)", s, re.IGNORECASE):
                in_q_sec = True
                continue
            if in_q_sec and s.startswith("#"):
                break
            if in_q_sec:
                m_q = re.match(r"^(?:\d+[.)]|[-*])\s*(.+)$", s)
                if m_q:
                    queries.append({"question_id": f"Q{len(queries)+1}", "query": m_q.group(1).strip()})

    for cq in cli_queries:
        queries.append({"question_id": f"CLI-Q{len(queries)+1}", "query": cq})

    return queries


def _answer_queries(
    queries: list[dict[str, Any]],
    idx_data: dict[str, Any],
    unread_boundaries: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    unread_docs = {
        b["doc_id"]: b for b in unread_boundaries if b.get("unparsed_or_unread_units")
    }
    query_results: list[dict[str, Any]] = []
    answers: list[dict[str, Any]] = []

    for qspec in queries:
        res = search_index(
            idx_data,
            query=qspec.get("query", ""),
            tag=qspec.get("tag", ""),
            entity=qspec.get("entity", ""),
            source=qspec.get("source", ""),
            color=qspec.get("color", ""),
            annotation_type=qspec.get("annotation_type", ""),
            time_from=qspec.get("time_from", ""),
            time_to=qspec.get("time_to", ""),
            top_k=8,
        )
        hits = res["hits"]
        if not hits:
            ans_status = "unsupported"
            ans_text = (
                "No verified annotation or knowledge card in the supplied library supports this query. "
                + ("Some source documents have unread/unparsed boundaries." if unread_docs else "All readable files were searched.")
            )
            citations: list[dict[str, Any]] = []
            uncertainty = "zero_recall: " + "; ".join(res["diagnostics"]["under_recall_suggestions"])
        else:
            has_low_conf = any(
                h["verification_status"] != "anchored_verified" for h in hits
            )
            ans_status = "partial_unread_boundary" if (has_low_conf or unread_docs) else "supported"
            citations = []
            snippets = []
            for h in hits[:5]:
                anc = h["provenance_anchors"][0]
                citations.append(
                    {
                        "card_id": h["card_id"],
                        "annotation_id": anc["annotation_id"],
                        "doc_id": h["doc_id"],
                        "rel_path": h["rel_path"],
                        "version_label": h["version_label"],
                        "page": anc["page"],
                        "line_start": anc["line_start"],
                        "line_end": anc["line_end"],
                        "verbatim_quote": anc["verbatim_quote"],
                        "anchor_status": anc["anchor_status"],
                    }
                )
                snippets.append(f"[{h['card_id']} @ {h['rel_path']}] {h['structured_summary']}")
            ans_text = " | ".join(snippets)
            uncertainty = (
                "Includes legacy/unanchored hits or library has unread document boundaries."
                if ans_status != "supported"
                else "All top hits carry verified source anchors."
            )

        q_record = {
            "question_id": qspec["question_id"],
            "query": qspec.get("query", ""),
            "filters": res["filters"],
            "hits": hits,
            "diagnostics": res["diagnostics"],
        }
        a_record = {
            "question_id": qspec["question_id"],
            "question": qspec.get("query", ""),
            "status": ans_status,
            "answer": ans_text,
            "provenance_citations": citations,
            "uncertainty": uncertainty,
        }
        query_results.append(q_record)
        answers.append(a_record)

    return query_results, answers


def _render_cards_md(cards: list[dict[str, Any]]) -> str:
    lines = ["# Knowledge Cards", ""]
    if not cards:
        lines.append("_No knowledge cards were synthesized from the supplied inputs._")
        return "\n".join(lines) + "\n"

    for c in cards:
        lines.append(f"## {c['card_id']} — {c['title']}")
        lines.append(f"- **Tag**: `{c['card_type']}` (secondary: `{c['secondary_tags']}`; basis: `{c['tagging_basis']}`)")
        lines.append(f"- **Source**: `{c['rel_path']}` (`{c['doc_id']}`, version `{c['version_label']}`, sha256 `{c['file_sha256'][:12]}...`)")
        lines.append(f"- **Verification**: `{c['verification_status']}` | **Boundary**: {c['unread_boundary_note']}")
        lines.append(f"- **Summary**: {c['structured_summary']}")
        lines.append(f"- **Entities**: {', '.join(c['entities']) if c['entities'] else 'none'}")
        lines.append("- **Provenance Anchors**:")
        for a in c["provenance_anchors"]:
            loc = f"p.{a['page']}" if a["page"] > 0 else f"L{a['line_start']}-{a['line_end']}"
            lines.append(
                f"  - `{a['annotation_id']}` ({a['doc_id']} {loc}, `{a['section_path']}`, `{a['anchor_status']}`): "
                f"\"{a['verbatim_quote']}\""
            )
        lines.append("")
    return "\n".join(lines)


def _render_report_md(res: dict[str, Any]) -> str:
    s = res["summary"]
    lines = [
        f"# Reading Annotation & Knowledge Synthesis Report (`{res['case_id']}`)",
        "",
        f"- **Status**: `{res['status']}`",
        f"- **Skill Version**: `{res['skill_version']}`",
        f"- **Total Files Inventoried**: {s['total_files']} (reading materials: {s['reading_materials']}, readable: {s['readable_reading_materials']}, unreadable/failed: {s['unreadable_reading_materials']})",
        f"- **Exact Duplicates**: {s['exact_duplicate_groups']} group(s) | **Version Groups**: {s['version_groups']}",
        f"- **Annotations Extracted**: {s['total_annotations']} | **Knowledge Cards**: {s['total_knowledge_cards']}",
        f"- **Cross-Links**: {s['total_cross_links']} (suppressed single-term noise: {s['suppressed_link_candidates']})",
        f"- **Conflicts Detected**: {s['total_conflicts']} | **Recovery Actions**: {s['total_recovery_actions']}",
        "",
        "## 1. File Inventory & Version Governance",
        "",
    ]
    for d in res["inventory"]:
        lines.append(
            f"- `{d['doc_id']}` `{d['rel_path']}` | role=`{d['file_role']}` | status=`{d['format_status']}` | "
            f"version=`{d.get('version_label', 'n/a')}` | sha256=`{d['sha256'][:12] if d['sha256'] else 'NONE'}`"
        )
    lines.extend(["", "## 2. Duplicates & Version Relations", ""])
    if not res["duplicates"] and not res["version_relations"]:
        lines.append("- None detected.")
    for dup in res["duplicates"]:
        lines.append(f"- Exact duplicate (sha256 `{dup['sha256'][:12]}`): canonical `{dup['canonical_rel_path']}` <- copies `{dup['duplicate_rel_paths']}`")
    for vg in res["version_relations"]:
        vstr = " -> ".join(f"{v['rel_path']} ({v['version_label']}, {v['role']})" for v in vg["versions"])
        lines.append(f"- `{vg['group_id']}` [{vg['relation_basis']}]: {vstr}")

    lines.extend(["", "## 3. Cross-Note Links & Conflicts", ""])
    if not res["cross_links"]:
        lines.append("- No cross-note links met explainability & anti-overlink thresholds.")
    for lnk in res["cross_links"]:
        lines.append(
            f"- `{lnk['link_id']}` `{lnk['source_card_id']}` <-> `{lnk['target_card_id']}` "
            f"[`{lnk['link_type']}`, conf={lnk['confidence']}]: {lnk['explanation']}"
        )
    if res["conflicts"]:
        lines.append("")
        for c in res["conflicts"]:
            lines.append(f"- **{c['conflict_id']}** (`{c['conflict_type']}`): {c['details']}")

    lines.extend(["", "## 4. Unread Boundaries, Errors & Recovery Actions", ""])
    for b in res["unread_boundaries"]:
        if b["unparsed_or_unread_units"]:
            lines.append(
                f"- Boundary `{b['rel_path']}`: coverage={b['coverage_ratio']}, unread={b['unparsed_or_unread_units']}, reason=`{b['boundary_reason']}`"
            )
    for rec in res["recovery_actions"]:
        lines.append(f"- `{rec['action_id']}` [{rec['severity']}] `{rec['target']}` (`{rec['issue_type']}`): {rec['recommended_recovery']}")

    if res["answers"]:
        lines.extend(["", "## 5. Query & Question Answers", ""])
        for ans in res["answers"]:
            lines.append(f"- **{ans['question_id']}** (`{ans['status']}`): {ans['question']}")
            lines.append(f"  - Answer: {ans['answer']}")
            lines.append(f"  - Uncertainty: {ans['uncertainty']}")

    v = res["validation"]
    lines.extend(
        [
            "",
            "## 6. Validation Summary",
            "",
            f"- Passed: `{v['passed']}` ({v['n_pass']}/{v['n_checks']} checks passed, {v['n_fail']} failed)",
        ]
    )
    for chk in v["checks"]:
        lines.append(f"  - [{'PASS' if chk['passed'] else 'FAIL'}] `{chk['check']}`: {chk['detail']}")

    return "\n".join(lines) + "\n"


def run_pipeline(
    input_dir: Path,
    output_dir: Path,
    *,
    work_dir: Path | None = None,
    cli_queries: list[str] | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)

    trace_events: list[dict[str, Any]] = []

    def log_step(step: str, detail: str, metrics: dict[str, Any] | None = None) -> None:
        trace_events.append(
            {
                "seq": len(trace_events) + 1,
                "timestamp_utc": _utc_now(),
                "step": step,
                "detail": detail,
                "metrics": metrics or {},
            }
        )

    case_data, task_text = _load_case_and_task(input_dir)
    case_id = str(case_data.get("case_id") or input_dir.name or "unknown_case")
    log_step("load_case_and_task", f"Loaded case_id='{case_id}' from {input_dir}")

    inv_res = scan_inventory(input_dir)
    log_step(
        "inventory_and_versions",
        "Completed file inventory, SHA-256 hashing, permission checks, duplicate & version grouping.",
        {
            "total_files": len(inv_res["inventory"]),
            "exact_duplicates": len(inv_res["exact_duplicates"]),
            "version_groups": len(inv_res["version_relations"]),
            "metadata_conflicts": len(inv_res["conflicts"]),
        },
    )

    parse_res = extract_annotations(input_dir, inv_res)
    log_step(
        "extract_annotations",
        "Parsed multi-carrier reading materials and tracked unread boundaries.",
        {
            "annotations": len(parse_res["annotations"]),
            "parse_errors": len(parse_res["errors"]),
        },
    )

    reconciliations, ver_conflicts = reconcile_cross_version_annotations(
        parse_res["annotations"], inv_res["version_relations"], parse_res["doc_texts"]
    )
    log_step(
        "reconcile_versions",
        "Cross-checked legacy annotations against canonical latest versions.",
        {"reconciliations": len(reconciliations), "version_drift_conflicts": len(ver_conflicts)},
    )

    cards = build_knowledge_cards(parse_res["annotations"], parse_res["unread_boundaries"])
    log_step(
        "build_knowledge_cards",
        "Synthesized provenance-anchored knowledge cards with controlled tags.",
        {"knowledge_cards": len(cards)},
    )

    cross_links, suppressed_links, claim_conflicts = build_cross_links(cards, inv_res["inventory"])
    all_conflicts = inv_res["conflicts"] + ver_conflicts + claim_conflicts
    log_step(
        "link_and_conflict",
        "Constructed explainable cross-note links with single-generic-term suppression.",
        {
            "cross_links": len(cross_links),
            "suppressed_candidates": len(suppressed_links),
            "total_conflicts": len(all_conflicts),
        },
    )

    idx_data = build_search_index(cards, parse_res["annotations"], inv_res["inventory"], inv_res["metadata"])
    queries = _extract_queries(case_data, task_text, cli_queries or [])
    query_results, answers = _answer_queries(queries, idx_data, parse_res["unread_boundaries"])
    log_step(
        "index_and_retrieve",
        "Built offline faceted search index and answered declared queries.",
        {"indexed_cards": idx_data["total_entries"], "queries_executed": len(queries)},
    )

    recovery_actions = build_recovery_actions(
        inv_res["inventory"], parse_res["unread_boundaries"], all_conflicts, parse_res["annotations"]
    )
    all_errors = inv_res["errors"] + parse_res["errors"]

    reading_docs = [d for d in inv_res["inventory"] if d["file_role"] == "reading_material"]
    readable_docs = [d for d in reading_docs if d["readable"]]
    unreadable_docs = [d for d in reading_docs if not d["readable"]]
    partial_boundaries = [b for b in parse_res["unread_boundaries"] if b["unparsed_or_unread_units"]]

    if not inv_res["inventory"] or not reading_docs or not readable_docs:
        status = "failed"
    elif unreadable_docs or partial_boundaries or all_errors:
        status = "partial"
    else:
        status = "ok"

    uncertainty_items: list[str] = []
    if unreadable_docs:
        uncertainty_items.append(
            f"{len(unreadable_docs)} reading material(s) could not be read: {[d['rel_path'] for d in unreadable_docs]}"
        )
    if partial_boundaries:
        uncertainty_items.append(
            f"{len(partial_boundaries)} document(s) have partial unread/unparsed units."
        )
    if all_conflicts:
        uncertainty_items.append(f"{len(all_conflicts)} conflict(s) detected and preserved without silent overwrite.")
    if not uncertainty_items:
        uncertainty_items.append("All readable documents parsed completely with verified provenance anchors.")

    result_files = {
        "result_json": "result.json",
        "report_md": "report.md",
        "knowledge_cards_json": "knowledge_cards.json",
        "knowledge_cards_md": "knowledge_cards.md",
        "annotations_jsonl": "annotations.jsonl",
        "search_index_json": "search_index.json",
        "trace_jsonl": "trace.jsonl",
        "trace_md": "trace.md",
    }

    result_data: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "skill_version": SKILL_VERSION,
        "summary": {
            "total_files": len(inv_res["inventory"]),
            "reading_materials": len(reading_docs),
            "readable_reading_materials": len(readable_docs),
            "unreadable_reading_materials": len(unreadable_docs),
            "exact_duplicate_groups": len(inv_res["exact_duplicates"]),
            "version_groups": len(inv_res["version_relations"]),
            "total_annotations": len(parse_res["annotations"]),
            "total_knowledge_cards": len(cards),
            "total_cross_links": len(cross_links),
            "suppressed_link_candidates": len(suppressed_links),
            "total_conflicts": len(all_conflicts),
            "total_recovery_actions": len(recovery_actions),
        },
        "inventory": inv_res["inventory"],
        "metadata": inv_res["metadata"],
        "duplicates": inv_res["exact_duplicates"],
        "version_relations": inv_res["version_relations"],
        "version_reconciliations": reconciliations,
        "annotations": parse_res["annotations"],
        "knowledge_cards": cards,
        "cross_links": cross_links,
        "suppressed_link_candidates": suppressed_links,
        "conflicts": all_conflicts,
        "search_index_meta": {
            "index_version": idx_data["index_version"],
            "total_entries": idx_data["total_entries"],
            "facet_counts": idx_data["facet_counts"],
            "index_file": "search_index.json",
        },
        "query_results": query_results,
        "answers": answers,
        "unread_boundaries": parse_res["unread_boundaries"],
        "recovery_actions": recovery_actions,
        "error_handling": all_errors,
        "errors": all_errors,
        "uncertainty": uncertainty_items,
        "operations_log": trace_events,
        "reproduce": {
            "command": f"python -B -X utf8 scripts/run_pipeline.py --input {input_dir} --output {output_dir}",
            "python_version": sys.version.split()[0],
            "deterministic_order": "sorted_lexicographical_rel_path",
        },
        "files": result_files,
        "validation": {},
    }

    # Bind any additional top-level fields requested by case.json output_contract
    oc = case_data.get("output_contract") if isinstance(case_data, dict) else None
    bound_fields: list[str] = []
    if isinstance(oc, dict):
        req_fields = oc.get("result_json_fields") or oc.get("required_fields") or []
        if isinstance(req_fields, list):
            for fname in req_fields:
                fstr = str(fname)
                bound_fields.append(fstr)
                if fstr not in result_data:
                    # Map common aliases or attach explicit honest summary container
                    alias_map = {
                        "sources": inv_res["inventory"],
                        "limitations": uncertainty_items,
                        "methods": {
                            "pipeline": "inventory -> parse -> version_reconcile -> cards -> link_and_conflict -> index -> validate",
                            "skill_version": SKILL_VERSION,
                        },
                        "trace": trace_events,
                        "search_index": idx_data,
                    }
                    result_data[fstr] = alias_map.get(fstr, {"status": "bound_empty_not_applicable", "detail": "Not supplied in input."})
    result_data["output_contract_binding"] = {
        "contract_present": isinstance(oc, dict),
        "bound_fields": bound_fields,
    }

    # Write non-result artifacts first so validator verifies their presence
    (output_dir / "knowledge_cards.json").write_text(
        json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "knowledge_cards.md").write_text(_render_cards_md(cards), encoding="utf-8")
    with (output_dir / "annotations.jsonl").open("w", encoding="utf-8") as fh:
        for ann in parse_res["annotations"]:
            fh.write(json.dumps(ann, ensure_ascii=False) + "\n")
    (output_dir / "search_index.json").write_text(
        json.dumps(idx_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    log_step("write_artifacts", "Wrote knowledge cards, annotations.jsonl, and search_index.json.")
    with (output_dir / "trace.jsonl").open("w", encoding="utf-8") as fh:
        for ev in trace_events:
            fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    trace_md_lines = ["# Execution Trace", ""] + [
        f"- `#{ev['seq']}` [{ev['timestamp_utc']}] **{ev['step']}**: {ev['detail']} `{json.dumps(ev['metrics'], ensure_ascii=False)}`"
        for ev in trace_events
    ]
    (output_dir / "trace.md").write_text("\n".join(trace_md_lines) + "\n", encoding="utf-8")

    # Pre-validate before writing report.md and result.json
    # Write placeholder report.md first so required_output_files_exist sees it, then update with final validation
    (output_dir / "report.md").write_text("# Pending validation\n", encoding="utf-8")
    validation = validate_output(
        output_dir,
        result_data,
        case_data=case_data,
        doc_texts=parse_res["doc_texts"],
        input_file_count=len(inv_res["inventory"]),
    )
    result_data["validation"] = validation
    (output_dir / "report.md").write_text(_render_report_md(result_data), encoding="utf-8")
    (output_dir / "result.json").write_text(
        json.dumps(result_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return result_data


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run reading-annotation extraction, knowledge-card synthesis, linking, and retrieval."
    )
    parser.add_argument("--input", required=True, help="Input case directory (containing case.json/task.md/materials)")
    parser.add_argument("--output", required=True, help="Output directory for result.json and artifacts")
    parser.add_argument("--work", default="", help="Optional working directory")
    parser.add_argument("--query", action="append", default=[], help="Optional extra retrieval query (repeatable)")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if validation fails or status=='failed'")
    args = parser.parse_args()

    res = run_pipeline(
        Path(args.input),
        Path(args.output),
        work_dir=Path(args.work) if args.work else None,
        cli_queries=args.query,
    )
    if args.strict and (not res["validation"]["passed"] or res["status"] == "failed"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
