#!/usr/bin/env python3
"""Step 6: Assemble final /app/output/result.json with dynamic output_contract mapping,
copy readable KG exports, and run validate_kg.py as the final release gate.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import dedupe_preserve_order, read_json, utc_now_iso, write_json  # noqa: E402
from validate_kg import validate_deliverable  # noqa: E402


def _populate_dynamic_contract_fields(result: Dict[str, Any], output_contract: Dict[str, Any]) -> None:
    """Populate any extra case-specific output_contract keys transparently from verified KG fields."""
    req_keys: List[str] = []
    if isinstance(output_contract.get("required_fields"), list):
        req_keys.extend(str(x) for x in output_contract["required_fields"])
    if isinstance(output_contract.get("required"), list):
        req_keys.extend(str(x) for x in output_contract["required"])
    if isinstance(output_contract.get("fields"), dict):
        req_keys.extend(str(k) for k in output_contract["fields"].keys())

    kg = result["knowledge_graph"]
    alias_builders = {
        "entities": lambda: kg["nodes"],
        "nodes": lambda: kg["nodes"],
        "relations": lambda: kg["edges"],
        "edges": lambda: kg["edges"],
        "graph": lambda: kg,
        "alignment": lambda: kg["alignment_decisions"],
        "alignment_decisions": lambda: kg["alignment_decisions"],
        "conflicts": lambda: kg["conflicts"],
        "query_results": lambda: result["queries"],
        "evidence": lambda: [
            ev
            for item in kg["nodes"] + kg["edges"]
            for ev in item.get("evidence", [])
        ],
        "limitations": lambda: result["uncertainty"],
        "summary": lambda: (
            f"Constructed verified knowledge graph for case {result['case_id']} from {len(result['sources'])} "
            f"source(s): {kg['stats']['node_count']} nodes, {kg['stats']['edge_count']} edges, "
            f"{len(result['queries'])} executed queries, {kg['stats']['conflict_count']} conflict(s)."
        ),
        "answer": lambda: [
            {"query_id": q["query_id"], "question": q["question"], "status": q["status"], "answer_summary": q["answer_summary"]}
            for q in result["queries"]
        ],
    }

    for k in dedupe_preserve_order(req_keys):
        if k not in result:
            if k in alias_builders:
                result[k] = alias_builders[k]()
            else:
                result[k] = {
                    "note": f"Case-specific output_contract key '{k}' populated with verified KG summary.",
                    "status": result["status"],
                    "source_ids": [s["source_id"] for s in result["sources"]],
                }


def export_final_result(
    corpus_index_path: Path,
    graph_path: Path,
    queries_path: Path,
    output_dir: Path,
    case_json_path: Optional[Path] = None,
    base_graph_path: Optional[Path] = None,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    corpus = read_json(corpus_index_path)
    kg = read_json(graph_path)
    qdata = read_json(queries_path) if queries_path.exists() else {"queries": []}

    output_contract = corpus.get("output_contract", {})
    if case_json_path and case_json_path.exists():
        cdata = read_json(case_json_path)
        if isinstance(cdata, dict) and isinstance(cdata.get("output_contract"), dict):
            output_contract = cdata["output_contract"]

    # Copy readable sidecar artifacts into output_dir if present beside graph_path
    work_dir = graph_path.parent
    artifacts_exported: List[str] = []
    for fname in ("knowledge_graph.json", "graph.graphml", "graph.mmd", "graph_report.md"):
        src_file = work_dir / fname
        if src_file.exists():
            dst_file = output_dir / fname
            if src_file.resolve() != dst_file.resolve():
                shutil.copyfile(src_file, dst_file)
            artifacts_exported.append(fname)
    if queries_path.exists():
        dst_q = output_dir / "query_results.json"
        if queries_path.resolve() != dst_q.resolve():
            shutil.copyfile(queries_path, dst_q)
        artifacts_exported.append("query_results.json")

    # Determine honest overall status
    ingest_status = corpus.get("status", "success")
    node_cnt = len(kg.get("nodes", []))
    edge_cnt = len(kg.get("edges", []))
    rejected_cnt = len(kg.get("rejected_ungrounded_items", []))
    manual_takeover = list(corpus.get("manual_takeover_points", []))

    if ingest_status == "failed" or node_cnt == 0:
        status = "failed" if ingest_status == "failed" else "unverifiable"
        status_reason = corpus.get("status_reason") or "No evidence-grounded entities could be verified from the corpus."
    elif ingest_status == "partial" or rejected_cnt > 0:
        status = "partial"
        status_reason = (
            f"Completed graph with {node_cnt} verified node(s) and {edge_cnt} edge(s); "
            f"ingest_status={ingest_status}, rejected_ungrounded={rejected_cnt}."
        )
        if rejected_cnt > 0:
            manual_takeover.append(f"Review {rejected_cnt} quarantined ungrounded item(s) in knowledge_graph.json.")
    else:
        status = "success"
        status_reason = (
            f"Verified multi-paper knowledge graph built from {len(corpus.get('sources', []))} distinct source(s) "
            f"with {node_cnt} node(s), {edge_cnt} edge(s), and {len(qdata.get('queries', []))} executed queries."
        )

    # Merge uncertainty entries from ingest + graph unreported boundaries
    uncertainty = list(corpus.get("uncertainty", []))
    for u in kg.get("unreported_or_unverifiable", []):
        uncertainty.append(
            {
                "category": str(u.get("category") or "unreported_in_source"),
                "description": str(u.get("description") or str(u)),
                "affected_sources": list(u.get("affected_sources") or kg.get("distinct_source_ids", [])),
            }
        )
    if kg.get("conflicts"):
        uncertainty.append(
            {
                "category": "unresolved_evidence_conflicts",
                "description": f"{len(kg['conflicts'])} conflict(s) preserved explicitly without collapsing incompatible claims.",
                "affected_sources": kg.get("distinct_source_ids", []),
            }
        )

    change_records = list(kg.get("change_records", []))
    change_records.append(
        {
            "step": "result_exported",
            "timestamp_utc": utc_now_iso(),
            "summary": f"Assembled result.json with artifacts: {', '.join(artifacts_exported)}.",
        }
    )

    result: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "case_id": corpus.get("case_id", kg.get("case_id", "unknown")),
        "status": status,
        "status_reason": status_reason,
        "manual_takeover_points": dedupe_preserve_order(manual_takeover),
        "sources": corpus.get("sources", []),
        "deduplicated_alternate_formats": corpus.get("deduplicated_alternate_formats", []),
        "formula_cross_checks": corpus.get("formula_cross_checks", []),
        "knowledge_graph": {
            "stats": kg.get("stats", {}),
            "nodes": kg.get("nodes", []),
            "edges": kg.get("edges", []),
            "alignment_decisions": kg.get("alignment_decisions", {"merged": [], "not_merged": []}),
            "conflicts": kg.get("conflicts", []),
            "unreported_or_unverifiable": kg.get("unreported_or_unverifiable", []),
        },
        "queries": qdata.get("queries", []),
        "uncertainty": uncertainty,
        "change_records": change_records,
        "exported_artifacts": artifacts_exported,
        "validation_report": {"passed": False, "error_count": 0, "warning_count": 0, "checks": []},
    }

    _populate_dynamic_contract_fields(result, output_contract)

    result_path = output_dir / "result.json"
    write_json(result_path, result)

    # Run independent validator as final release gate
    val_report = validate_deliverable(
        target_path=result_path,
        corpus_index_path=corpus_index_path,
        base_graph_path=base_graph_path,
        case_json_path=case_json_path,
        report_output_path=output_dir / "validation_report.json",
    )
    result["validation_report"] = val_report
    if not val_report["passed"] and result["status"] == "success":
        result["status"] = "partial"
        result["status_reason"] += f" Validation reported {val_report['error_count']} error(s)."
        result["manual_takeover_points"] = dedupe_preserve_order(
            result["manual_takeover_points"] + ["Resolve validation errors listed in validation_report.json."]
        )
    write_json(result_path, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Export final result.json and run validation gate.")
    parser.add_argument("--corpus-index", required=True, help="Path to corpus_index.json.")
    parser.add_argument("--graph", required=True, help="Path to knowledge_graph.json.")
    parser.add_argument("--queries-output", required=True, help="Path to query_results.json.")
    parser.add_argument("--output-dir", required=True, help="Final output directory (e.g., /app/output).")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--base-graph", default=None, help="Optional base knowledge_graph.json for incremental audit.")
    args = parser.parse_args()

    res = export_final_result(
        corpus_index_path=Path(args.corpus_index),
        graph_path=Path(args.graph),
        queries_path=Path(args.queries_output),
        output_dir=Path(args.output_dir),
        case_json_path=Path(args.case_json) if args.case_json else None,
        base_graph_path=Path(args.base_graph) if args.base_graph else None,
    )
    print(
        json.dumps(
            {
                "case_id": res["case_id"],
                "status": res["status"],
                "validation_passed": res["validation_report"]["passed"],
                "error_count": res["validation_report"]["error_count"],
                "exported_artifacts": res["exported_artifacts"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if res["validation_report"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
