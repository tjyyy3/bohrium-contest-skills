"""Strict output-contract validator and final Harbor result assembler."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from pathlib import Path
from typing import Any

from common import (
    append_trace,
    check_finiteness,
    check_placeholders,
    dump_json,
    load_json,
    normalize_ws,
)
from plan_compiler import export_evidence_matrix_csv

REQUIRED_TOP_LEVEL_FIELDS = [
    "case_id",
    "status",
    "research_brief",
    "question_decomposition",
    "search_plan",
    "screening_log",
    "tool_trace",
    "sources",
    "evidence_matrix",
    "conflicts",
    "synthesis",
    "rq_answers",
    "uncertainty_and_gaps",
    "verification_summary",
    "limitations",
    "change_records",
]

ALLOWED_STATUSES = {"ok", "partial", "cannot_determine", "failed"}


def _render_report_md(result: dict[str, Any]) -> str:
    """Render human-readable Markdown survey report matching result.json."""
    brief = result.get("research_brief") or {}
    lines: list[str] = [
        f"# Deep Research Report: {brief.get('topic', result.get('case_id', 'Unknown'))}",
        "",
        f"- **Case ID**: `{result.get('case_id', '')}`",
        f"- **Status**: `{result.get('status', '')}`",
        f"- **Scope**: {brief.get('scope', '')}",
        f"- **Core Angle**: {brief.get('core_angle', '')}",
        "",
        "## 1. Research Questions",
    ]
    for rq in brief.get("research_questions") or []:
        if isinstance(rq, dict):
            lines.append(f"- **{rq.get('rq_id', 'RQ')}**: {rq.get('question', '')}")

    lines.extend(["", "## 2. Question Decomposition & Search Plan"])
    qd = result.get("question_decomposition") or {}
    for sq in qd.get("sub_questions") or []:
        lines.append(
            f"- **{sq.get('sq_id')}** (`{sq.get('parent_rq')}`, perspective=`{sq.get('perspective')}`, "
            f"depends_on={sq.get('depends_on')}): {sq.get('question')}"
        )

    lines.extend(["", "## 3. Sources & Screening Summary"])
    for src in result.get("sources") or []:
        lines.append(
            f"- `{src.get('source_id')}` ({src.get('source_tier')}, {src.get('locator_type')}): "
            f"{src.get('title')} [{src.get('year', '')}]"
        )

    lines.extend(["", "## 4. Synthesis & Cross-Source Comparison"])
    synth = result.get("synthesis") or {}
    for br in synth.get("taxonomy_branches") or []:
        if isinstance(br, dict):
            lines.append(f"### {br.get('theme', 'Theme')}")
            lines.append(br.get("narrative", ""))
            lines.append("")

    if synth.get("cross_branch_insights"):
        lines.append("### Cross-Branch Insights")
        for ins in synth["cross_branch_insights"]:
            lines.append(f"- {ins}")

    lines.extend(["", "## 5. Contradictions & Condition Analysis"])
    conflicts = result.get("conflicts") or []
    if conflicts:
        for c in conflicts:
            lines.append(
                f"- **{c.get('sq_id', '')} / {c.get('metric', '')}** (`{c.get('resolution_type', '')}`): "
                f"Sources {c.get('source_ids', [])}. Condition analysis: {c.get('condition_analysis', '')} "
                f"Scope boundary: {c.get('scope_boundary', '')}"
            )
    else:
        lines.append("- No cross-source contradictions detected within verified evidence.")

    lines.extend(["", "## 6. Research Question Answers"])
    for ans in result.get("rq_answers") or []:
        if isinstance(ans, dict):
            lines.append(
                f"- **{ans.get('rq_id')}** [`{ans.get('answer_status')}`]: {ans.get('answer')} "
                f"(Evidence: {ans.get('supporting_evidence_ids', [])})"
            )

    unc = result.get("uncertainty_and_gaps") or {}
    lines.extend(["", "## 7. Epistemic Boundaries, Gaps & Limitations"])
    lines.append(f"- **Material Facts**: {len(unc.get('material_facts') or [])} verified locator-pinned item(s)")
    lines.append(f"- **Reasonable Inferences**: {len(unc.get('reasonable_inferences') or [])} item(s)")
    for ri in unc.get("reasonable_inferences") or []:
        lines.append(f"  - {ri.get('statement', ri) if isinstance(ri, dict) else ri}")
    for cd in unc.get("cannot_determine") or []:
        lines.append(f"- **Cannot Determine**: {cd}")
    for rg in unc.get("retrieval_gaps") or []:
        lines.append(f"- **Retrieval Gap**: {rg}")
    for lim in result.get("limitations") or []:
        lines.append(f"- **Limitation**: {lim}")

    ver = result.get("verification_summary") or {}
    lines.extend(
        [
            "",
            "## 8. Verification Summary",
            f"- `passed`: `{ver.get('passed')}` | `critical`: `{ver.get('critical_count')}` | "
            f"`major`: `{ver.get('major_count')}` | `minor`: `{ver.get('minor_count')}` | "
            f"`citation_trace_rate`: `{ver.get('citation_trace_rate')}` | "
            f"`sq_coverage_rate`: `{ver.get('sq_coverage_rate')}`",
        ]
    )
    return "\n".join(lines) + "\n"


def validate_output_bundle(
    output_dir: Path,
    case_json_path: Path | None = None,
) -> dict[str, Any]:
    """Validate result.json and companion artifacts against schema and Harbor output_contract."""
    errors: list[str] = []
    warnings: list[str] = []

    result_path = output_dir / "result.json"
    if not result_path.exists():
        return {"passed": False, "errors": [f"Missing required file: {result_path}"], "warnings": []}

    try:
        result = load_json(result_path)
    except Exception as exc:  # noqa: BLE001
        return {"passed": False, "errors": [f"Invalid JSON in result.json: {exc}"], "warnings": []}

    if not isinstance(result, dict):
        return {"passed": False, "errors": ["result.json root must be a JSON object."], "warnings": []}

    # 1. Finiteness and placeholder hygiene
    for issue in check_finiteness(result):
        errors.append(issue)
    for issue in check_placeholders(result):
        errors.append(issue)

    # 2. Core Deep Research schema fields
    for field in REQUIRED_TOP_LEVEL_FIELDS:
        if field not in result:
            errors.append(f"Missing required top-level field: {field}")

    status = result.get("status")
    if status not in ALLOWED_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(ALLOWED_STATUSES)}")

    # 3. Dynamic case.json output_contract validation
    if case_json_path and case_json_path.exists():
        try:
            case_data = load_json(case_json_path)
            expected_cid = str(case_data.get("case_id") or case_data.get("id") or "").strip()
            if expected_cid and result.get("case_id") != expected_cid:
                errors.append(f"case_id mismatch: got {result.get('case_id')!r}, expected {expected_cid!r}")

            contract = case_data.get("output_contract")
            if isinstance(contract, dict):
                for rf in contract.get("result_json_fields") or contract.get("required_fields") or []:
                    if rf not in result:
                        errors.append(f"Missing output_contract result_json_fields key: {rf!r}")
                for req_file in contract.get("required_files") or contract.get("files") or []:
                    fpath = output_dir / str(req_file)
                    if not fpath.exists():
                        errors.append(f"Missing output_contract required file: {req_file}")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Could not parse case.json for contract check: {exc}")

    # 4. Honest status guard
    ver = result.get("verification_summary") or {}
    sources = result.get("sources") or []
    if status == "ok":
        if not sources:
            errors.append("status='ok' is forbidden when sources list is empty.")
        if ver.get("critical_count", 0) > 0:
            errors.append("status='ok' is forbidden when verification_summary.critical_count > 0.")
        if ver.get("major_count", 0) > 0:
            errors.append("status='ok' is forbidden when verification_summary.major_count > 0.")

    # 5. Uncertainty and gaps structure check
    unc = result.get("uncertainty_and_gaps")
    if isinstance(unc, dict):
        for k in ("material_facts", "reasonable_inferences", "cannot_determine", "biases", "retrieval_gaps"):
            if k not in unc or not isinstance(unc[k], list):
                errors.append(f"uncertainty_and_gaps.{k} must be a list.")
    else:
        errors.append("uncertainty_and_gaps must be an object.")

    # 6. Companion files check (report.md, evidence_matrix.csv, trace.jsonl)
    csv_path = output_dir / "evidence_matrix.csv"
    if csv_path.exists():
        try:
            with csv_path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
            if rows:
                header_len = len(rows[0])
                for idx, row in enumerate(rows[1:], 2):
                    if len(row) != header_len:
                        errors.append(f"evidence_matrix.csv row {idx} has {len(row)} columns, expected {header_len}.")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Failed validating evidence_matrix.csv: {exc}")
    else:
        warnings.append("evidence_matrix.csv not found in output_dir.")

    for companion in ("report.md", "trace.jsonl"):
        if not (output_dir / companion).exists():
            warnings.append(f"Companion artifact {companion} not found in output_dir.")

    report = {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "validated_case_id": result.get("case_id", ""),
        "validated_status": status,
    }
    dump_json(output_dir / "validation_report.json", report)
    return report


def assemble_and_finalize(
    work_dir: Path,
    output_dir: Path,
    case_json_path: Path | None = None,
    extra_fields_path: Path | None = None,
    change_records_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble final deliverables into output_dir and validate contract."""
    output_dir.mkdir(parents=True, exist_ok=True)
    trace_path = work_dir / "trace.jsonl"

    inspection = load_json(work_dir / "case_inspection.json")
    corpus = load_json(work_dir / "corpus_index.json")
    plan = load_json(work_dir / "research_plan_compiled.json")
    matrix = load_json(work_dir / "compiled_matrix.json")
    verification = load_json(work_dir / "verification_report.json")
    synth_path = work_dir / "synthesis_draft.json"
    synth = load_json(synth_path) if synth_path.exists() else {}

    extra_fields: dict[str, Any] = {}
    if extra_fields_path and extra_fields_path.exists():
        loaded_extra = load_json(extra_fields_path)
        if isinstance(loaded_extra, dict):
            extra_fields = loaded_extra

    change_records: list[Any] = []
    if change_records_path and change_records_path.exists():
        loaded_cr = load_json(change_records_path)
        if isinstance(loaded_cr, list):
            change_records = loaded_cr

    # Load trace events
    trace_events: list[dict[str, Any]] = []
    if trace_path.exists():
        for line in trace_path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s:
                try:
                    trace_events.append(json.loads(s))
                except json.JSONDecodeError:
                    pass

    limitations: list[str] = []
    for err in inspection.get("errors") or []:
        limitations.append(str(err))
    for cf in corpus.get("corrupted_files") or []:
        limitations.append(f"Corrupted source file isolated: {cf.get('file')} ({cf.get('reason')})")
    for updf in corpus.get("unreadable_pdfs") or []:
        limitations.append(f"Unreadable PDF not fabricated: {updf.get('file')} ({updf.get('reason')})")
    for iss in verification.get("issues") or []:
        if iss.get("severity") in ("CRITICAL", "MAJOR"):
            limitations.append(f"[{iss['severity']}:{iss['code']}] {iss['message']}")

    verified_set = set(verification.get("verified_evidence_ids") or [])
    verified_matrix = [r for r in matrix.get("evidence_matrix", []) if r.get("evidence_id") in verified_set]

    sources_summary = [
        {
            "source_id": s.get("source_id"),
            "record_id": s.get("record_id"),
            "title": s.get("title"),
            "doi": s.get("doi"),
            "year": s.get("year"),
            "source_tier": s.get("source_tier"),
            "locator_type": s.get("locator_type"),
            "pdf_page_available": s.get("pdf_page_available", False),
            "sha256": s.get("sha256"),
            "alternate_files": s.get("alternate_files", []),
            "paragraph_count": len(s.get("paragraphs") or []),
        }
        for s in corpus.get("sources", [])
    ]

    status = verification.get("recommended_status", "partial")
    if inspection.get("status") == "failed" or len(sources_summary) == 0:
        status = "failed"

    result: dict[str, Any] = {
        "case_id": inspection.get("case_id", "unknown"),
        "status": status,
        "research_brief": plan.get("research_brief") or {
            "topic": inspection.get("topic", ""),
            "research_questions": inspection.get("questions", []),
            "scope": "Bounded to verified materials in input corpus.",
            "core_angle": "Evidence-grounded synthesis with explicit condition boundaries and gaps.",
        },
        "question_decomposition": {
            "sub_questions": plan.get("sub_questions", []),
            "execution_waves": plan.get("execution_waves", []),
            "dependency_edges": plan.get("dependency_edges", []),
        },
        "search_plan": {
            "waves": plan.get("execution_waves", []),
            "deduplication_notes": plan.get("deduplication_notes", []),
            "stop_rules": plan.get("stop_rules", []),
            "perspective_coverage": plan.get("perspective_coverage", {}),
        },
        "screening_log": matrix.get("screening_log", []),
        "tool_trace": trace_events,
        "sources": sources_summary,
        "evidence_matrix": verified_matrix,
        "quarantined_evidence": [
            r for r in matrix.get("evidence_matrix", []) if r.get("evidence_id") not in verified_set
        ],
        "conflicts": matrix.get("conflicts", []),
        "synthesis": {
            "taxonomy_branches": synth.get("taxonomy_branches", []),
            "cross_branch_insights": synth.get("cross_branch_insights", []),
            "weaving_summary": {
                "in_sentence_comparisons": verification.get("in_sentence_comparisons", 0),
                "comparison_groups_count": len(matrix.get("comparison_groups", {})),
            },
        },
        "rq_answers": synth.get("rq_answers", []),
        "uncertainty_and_gaps": matrix.get("uncertainty_and_gaps", {
            "material_facts": [],
            "reasonable_inferences": [],
            "cannot_determine": [],
            "biases": [],
            "retrieval_gaps": [],
        }),
        "verification_summary": {
            "passed": verification.get("passed", False),
            "critical_count": verification.get("critical_count", 0),
            "major_count": verification.get("major_count", 0),
            "minor_count": verification.get("minor_count", 0),
            "citation_trace_rate": verification.get("citation_trace_rate", 0.0),
            "sq_coverage_rate": verification.get("sq_coverage_rate", 0.0),
            "conflict_resolution_rate": verification.get("conflict_resolution_rate", 1.0),
            "issues": verification.get("issues", []),
        },
        "limitations": limitations,
        "change_records": change_records,
    }

    # Merge any extra fields and ensure dynamic output_contract fields exist
    for k, v in extra_fields.items():
        if k not in ("case_id", "status"):
            result[k] = v

    for req_field in inspection.get("result_json_fields") or []:
        if req_field not in result:
            # Map common aliases or supply honest structured summary
            if req_field in ("summary", "conclusion"):
                result[req_field] = {
                    "topic": result["research_brief"].get("topic", ""),
                    "status": status,
                    "rq_answers": result["rq_answers"],
                }
            elif req_field == "research_product":
                result[req_field] = {
                    "synthesis": result["synthesis"],
                    "rq_answers": result["rq_answers"],
                }
            elif req_field == "uncertainty":
                result[req_field] = result["uncertainty_and_gaps"]
            else:
                result[req_field] = {"status": status, "note": f"No dedicated input payload for {req_field}; see primary fields."}

    # Record finalize trace BEFORE copying trace.jsonl to output_dir
    append_trace(
        trace_path,
        "finalize",
        "assemble_and_finalize",
        {"output_dir": str(output_dir)},
        status,
        f"Assembled final output bundle with status={status}, verified_evidence={len(verified_matrix)}.",
        artifacts=[
            str(output_dir / "result.json"),
            str(output_dir / "report.md"),
            str(output_dir / "evidence_matrix.csv"),
        ],
    )
    # Refresh tool_trace in result.json to include finalize step
    result["tool_trace"] = [
        json.loads(ln)
        for ln in trace_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    dump_json(output_dir / "result.json", result)
    (output_dir / "report.md").write_text(_render_report_md(result), encoding="utf-8")
    export_evidence_matrix_csv(verified_matrix, output_dir / "evidence_matrix.csv")
    shutil.copy2(trace_path, output_dir / "trace.jsonl")

    val_report = validate_output_bundle(output_dir, case_json_path)
    return {"result": result, "validation": val_report}


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate /app/output bundle against Deep Research output contract.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--case-json", default="")
    args = parser.parse_args()

    rep = validate_output_bundle(Path(args.output_dir), Path(args.case_json) if args.case_json else None)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
