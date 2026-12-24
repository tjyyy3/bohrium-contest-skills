"""Unified 2-command CLI orchestrator, dynamic output_contract validator, and Harbor bundle assembler."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common import (
    append_trace,
    check_finiteness,
    check_json_type,
    check_placeholders,
    dump_json,
    get_nested_path,
    load_json,
    parse_output_contract,
    set_nested_path,
)
from ingest_sources import ingest_corpus
from plan_compiler import compile_matrix, compile_plan, export_evidence_matrix_csv
from verify_claims import verify_all

REQUIRED_TOP_LEVEL_FIELDS = [
    "case_id",
    "status",
    "research_brief",
    "question_decomposition",
    "search_plan",
    "coverage_matrix",
    "replanning_log",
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


def _fmt_md_item(item: Any) -> str:
    if isinstance(item, dict):
        parts = [f"**{k}**: {v}" for k, v in item.items() if v not in ("", None, [])]
        return "; ".join(parts) if parts else json.dumps(item, ensure_ascii=False)
    return str(item)


def _render_report_md(result: dict[str, Any]) -> str:
    """Render clean, human-readable Markdown survey report matching result.json."""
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

    lines.extend(["", "## 2. Question Decomposition, Search Waves & Coverage Matrix"])
    qd = result.get("question_decomposition") or {}
    for sq in qd.get("sub_questions") or []:
        lines.append(
            f"- **{sq.get('sq_id')}** (`{sq.get('parent_rq')}`, perspective=`{sq.get('perspective')}`, "
            f"depends_on={sq.get('depends_on')}): {sq.get('question')}"
        )

    cov = result.get("coverage_matrix") or []
    if cov:
        lines.extend(
            [
                "",
                "| Sub-Question | Parent RQ | Wave | Verified Evidence | Sources | Status |",
                "|---|---:|---:|---:|---:|---|",
            ]
        )
        for c in cov:
            lines.append(
                f"| `{c.get('sq_id', '')}` | `{c.get('parent_rq', '')}` | {c.get('wave', 1)} | "
                f"{c.get('verified_evidence_count', c.get('evidence_count', 0))} | "
                f"{c.get('verified_source_count', c.get('source_count', 0))} | `{c.get('coverage_status', '')}` |"
            )

    replans = result.get("replanning_log") or []
    if replans:
        lines.extend(["", "### Iterative Replanning Rounds"])
        for rp in replans:
            lines.append(f"- {_fmt_md_item(rp)}")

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

    lines.extend(["", "## 5. Contradictions & Methodological Conflicts"])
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
        lines.append(f"  - {_fmt_md_item(ri)}")
    for cd in unc.get("cannot_determine") or []:
        lines.append(f"- **Cannot Determine**: {_fmt_md_item(cd)}")
    for rg in unc.get("retrieval_gaps") or []:
        lines.append(f"- **Retrieval Gap**: {_fmt_md_item(rg)}")
    for b in unc.get("biases") or []:
        lines.append(f"- **Bias / Confounder**: {_fmt_md_item(b)}")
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
            f"`sq_coverage_rate`: `{ver.get('sq_coverage_rate')}` | "
            f"`conflict_resolution_rate`: `{ver.get('conflict_resolution_rate')}`",
        ]
    )
    return "\n".join(lines) + "\n"


def validate_output_bundle(
    output_dir: Path,
    case_json_path: Path | None = None,
) -> dict[str, Any]:
    """Validate result.json and companion artifacts against core schema and dynamic Harbor output_contract."""
    errors: list[str] = []
    warnings: list[str] = []

    result_path = output_dir / "result.json"
    if not result_path.exists():
        return {"passed": False, "error_count": 1, "warning_count": 0, "errors": [f"Missing required file: {result_path}"], "warnings": []}

    try:
        result = load_json(result_path)
    except Exception as exc:  # noqa: BLE001
        return {"passed": False, "error_count": 1, "warning_count": 0, "errors": [f"Invalid JSON in result.json: {exc}"], "warnings": []}

    if not isinstance(result, dict):
        return {"passed": False, "error_count": 1, "warning_count": 0, "errors": ["result.json root must be a JSON object."], "warnings": []}

    # 1. Finiteness and placeholder hygiene
    errors.extend(check_finiteness(result))
    errors.extend(check_placeholders(result))

    # 2. Core Deep Research schema fields
    for field in REQUIRED_TOP_LEVEL_FIELDS:
        if field not in result:
            errors.append(f"Missing required top-level field: {field}")

    status = result.get("status")
    if status not in ALLOWED_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(ALLOWED_STATUSES)}")

    # 3. Dynamic case.json output_contract validation (supports JSON Schema properties/required & nested dot-paths)
    if case_json_path and case_json_path.exists():
        try:
            case_data = load_json(case_json_path)
            if isinstance(case_data, dict):
                contract_info = parse_output_contract(case_data)
                expected_cid = contract_info["case_id"]
                if expected_cid and result.get("case_id") != expected_cid:
                    errors.append(f"case_id mismatch: got {result.get('case_id')!r}, expected {expected_cid!r}")

                field_types = contract_info.get("field_types") or {}
                for rf in contract_info.get("result_json_fields") or []:
                    found, val = get_nested_path(result, rf)
                    if not found:
                        errors.append(f"Missing output_contract required field: {rf!r}")
                    elif rf in field_types and not check_json_type(val, field_types[rf]):
                        errors.append(
                            f"Type mismatch for output_contract field {rf!r}: expected {field_types[rf]!r}, got {type(val).__name__}"
                        )

                # Also type-check optional properties if present in result
                for prop_path, expected_t in field_types.items():
                    found, val = get_nested_path(result, prop_path)
                    if found and not check_json_type(val, expected_t):
                        msg = f"Type mismatch for output_contract property {prop_path!r}: expected {expected_t!r}, got {type(val).__name__}"
                        if msg not in errors:
                            errors.append(msg)

                for req_file in contract_info.get("required_files") or []:
                    fpath = output_dir / str(req_file)
                    if not fpath.exists():
                        errors.append(f"Missing output_contract required file: {req_file}")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Could not parse case.json for contract check: {exc}")

    # 4. Honest status guard
    ver = result.get("verification_summary") or {}
    sources = result.get("sources") or []
    ev_mat = result.get("evidence_matrix") or []
    rq_answers = result.get("rq_answers") or []
    if status == "ok":
        if not sources:
            errors.append("status='ok' is forbidden when sources list is empty.")
        if not ev_mat:
            errors.append("status='ok' is forbidden when evidence_matrix is empty.")
        if ver.get("critical_count", 0) > 0:
            errors.append("status='ok' is forbidden when verification_summary.critical_count > 0.")
        if ver.get("major_count", 0) > 0:
            errors.append("status='ok' is forbidden when verification_summary.major_count > 0.")
        if ver.get("passed") is False:
            errors.append("status='ok' is forbidden when verification_summary.passed is False.")
        if any(isinstance(a, dict) and a.get("answer_status") != "answered" for a in rq_answers):
            errors.append("status='ok' is forbidden when any rq_answers entry is not 'answered'.")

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


def _load_workspace_payload(
    work_dir: Path,
    workspace_path: Path | None = None,
    bundle_dir: Path | None = None,
) -> dict[str, Any]:
    """Load unified research_workspace.json or fall back gracefully to split JSON artifacts."""
    ws: dict[str, Any] = {}
    candidates = [p for p in [workspace_path, (bundle_dir / "research_workspace.json") if bundle_dir else None, work_dir / "research_workspace.json"] if p and p.exists()]
    if candidates:
        loaded = load_json(candidates[0])
        if isinstance(loaded, dict):
            ws = loaded

    def _fallback_file(name: str, key: str, default: Any) -> Any:
        if key in ws and ws[key] is not None:
            return ws[key]
        for base in [bundle_dir, work_dir]:
            if base and (base / name).exists():
                return load_json(base / name)
        return default

    return {
        "research_plan": _fallback_file("research_plan.json", "research_plan", None),
        "replanning_log": _fallback_file("replanning_log.json", "replanning_log", []),
        "screening_log": _fallback_file("screening_log.json", "screening_log", []),
        "evidence_records": _fallback_file("evidence_records.json", "evidence_records", []),
        "conflicts": _fallback_file("conflicts.json", "conflicts", []),
        "uncertainty_and_gaps": _fallback_file("uncertainty_and_gaps.json", "uncertainty_and_gaps", None),
        "synthesis_draft": _fallback_file("synthesis_draft.json", "synthesis_draft", None),
        "change_records": _fallback_file("change_records.json", "change_records", []),
        "extra_fields": _fallback_file("extra_fields.json", "extra_fields", {}),
    }


def _map_contract_alias(req_field: str, result: dict[str, Any], expected_type: str | list[str] | None) -> tuple[bool, Any]:
    """Map well-known semantic aliases to existing result fields ONLY when schema types agree."""
    status = result["status"]
    aliases: dict[str, Any] = {
        "summary": {
            "topic": result["research_brief"].get("topic", ""),
            "status": status,
            "rq_answers": result["rq_answers"],
        },
        "conclusion": {
            "topic": result["research_brief"].get("topic", ""),
            "status": status,
            "rq_answers": result["rq_answers"],
        },
        "research_product": {
            "synthesis": result["synthesis"],
            "rq_answers": result["rq_answers"],
        },
        "uncertainty": result["uncertainty_and_gaps"],
        "evidence_table": result["evidence_matrix"],
        "contradictions": result["conflicts"],
        "sub_questions": result["question_decomposition"].get("sub_questions", []),
        "search_protocol": result["search_plan"],
        "gaps": result["uncertainty_and_gaps"].get("retrieval_gaps", []),
    }
    if req_field in aliases:
        cand = aliases[req_field]
        if expected_type is None or check_json_type(cand, expected_type):
            return True, cand
        # String fallback for summary/conclusion if contract explicitly asks for a string
        if req_field in ("summary", "conclusion") and check_json_type("", expected_type):
            joined = "; ".join(
                f"{a.get('rq_id')}: {a.get('answer')}" for a in result.get("rq_answers", []) if isinstance(a, dict)
            )
            return True, joined or f"Deep research status: {status}."
    return False, None


def assemble_and_finalize(
    work_dir: Path,
    output_dir: Path,
    case_json_path: Path | None = None,
    extra_fields_path: Path | None = None,
    change_records_path: Path | None = None,
    workspace_path: Path | None = None,
    bundle_dir: Path | None = None,
    recompile: bool = True,
) -> dict[str, Any]:
    """Compile (if needed), verify, assemble final deliverables into output_dir, and validate contract."""
    output_dir.mkdir(parents=True, exist_ok=True)
    trace_path = work_dir / "trace.jsonl"

    inspection = load_json(work_dir / "case_inspection.json")
    corpus = load_json(work_dir / "corpus_index.json")

    ws = _load_workspace_payload(work_dir, workspace_path=workspace_path, bundle_dir=bundle_dir)

    need_compile = recompile or not (
        (work_dir / "research_plan_compiled.json").exists()
        and (work_dir / "compiled_matrix.json").exists()
        and (work_dir / "verification_report.json").exists()
    )

    if need_compile:
        plan = compile_plan(inspection, ws["research_plan"], work_dir)
        synth = ws["synthesis_draft"]
        if synth is None:
            rqs = (plan.get("research_brief") or {}).get("research_questions") or []
            synth = {
                "taxonomy_branches": [],
                "cross_branch_insights": [],
                "rq_answers": [
                    {
                        "rq_id": rq.get("rq_id", f"RQ{i}"),
                        "answer_status": "cannot_determine",
                        "answer": "Cannot determine from available input corpus (no verified synthesis produced).",
                        "supporting_evidence_ids": [],
                    }
                    for i, rq in enumerate(rqs, 1)
                ],
            }
        dump_json(work_dir / "synthesis_draft.json", synth)
        matrix = compile_matrix(
            corpus,
            plan,
            ws["screening_log"],
            ws["evidence_records"],
            ws["conflicts"],
            ws["uncertainty_and_gaps"],
            work_dir,
            ws["replanning_log"],
        )
        verification = verify_all(corpus, plan, matrix, synth, work_dir)
    else:
        plan = load_json(work_dir / "research_plan_compiled.json")
        matrix = load_json(work_dir / "compiled_matrix.json")
        verification = load_json(work_dir / "verification_report.json")
        synth_path = work_dir / "synthesis_draft.json"
        synth = load_json(synth_path) if synth_path.exists() else {}

    extra_fields: dict[str, Any] = dict(ws.get("extra_fields") or {})
    if extra_fields_path and extra_fields_path.exists():
        loaded_extra = load_json(extra_fields_path)
        if isinstance(loaded_extra, dict):
            extra_fields.update(loaded_extra)

    change_records: list[Any] = list(ws.get("change_records") or [])
    if change_records_path and change_records_path.exists():
        loaded_cr = load_json(change_records_path)
        if isinstance(loaded_cr, list):
            change_records = loaded_cr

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
        "coverage_matrix": verification.get("verified_coverage_matrix") or matrix.get("coverage_matrix", []),
        "replanning_log": matrix.get("replanning_log", []),
        "screening_log": matrix.get("screening_log", []),
        "tool_trace": [],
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
            "unresolved_genuine_conflicts_count": verification.get("unresolved_genuine_conflicts_count", 0),
            "issues": verification.get("issues", []),
        },
        "limitations": limitations,
        "change_records": change_records,
    }

    # Merge explicit extra_fields (supports dot-paths for nested output_contract requirements!)
    for k, v in extra_fields.items():
        if k in ("case_id", "status"):
            continue
        if "." in k:
            set_nested_path(result, k, v)
        else:
            result[k] = v

    # Map faithful domain aliases for declared output_contract fields when types match (never fabricate unknown stubs)
    field_types = inspection.get("field_types") or {}
    for req_field in inspection.get("result_json_fields") or []:
        found, _ = get_nested_path(result, req_field)
        if not found and "." not in req_field:
            mapped, val = _map_contract_alias(req_field, result, field_types.get(req_field))
            if mapped:
                result[req_field] = val

    # Record finalize trace BEFORE copying trace.jsonl to output_dir
    append_trace(
        trace_path,
        "finalize",
        "assemble_and_finalize",
        {"output_dir": str(output_dir)},
        status,
        f"Assembled final output bundle with status={status}, verified_evidence={len(verified_matrix)}, "
        f"critical={verification.get('critical_count', 0)}, major={verification.get('major_count', 0)}.",
        artifacts=[
            str(output_dir / "result.json"),
            str(output_dir / "report.md"),
            str(output_dir / "evidence_matrix.csv"),
        ],
    )

    trace_events: list[dict[str, Any]] = []
    if trace_path.exists():
        for ln in trace_path.read_text(encoding="utf-8").splitlines():
            s = ln.strip()
            if s:
                try:
                    trace_events.append(json.loads(s))
                except json.JSONDecodeError:
                    pass
    result["tool_trace"] = trace_events

    dump_json(output_dir / "result.json", result)
    (output_dir / "report.md").write_text(_render_report_md(result), encoding="utf-8")
    export_evidence_matrix_csv(verified_matrix, output_dir / "evidence_matrix.csv")
    shutil.copy2(trace_path, output_dir / "trace.jsonl")

    val_report = validate_output_bundle(output_dir, case_json_path)
    return {"result": result, "verification": verification, "validation": val_report}


def cmd_inspect(args: argparse.Namespace) -> int:
    insp, corpus = ingest_corpus(Path(args.input_dir), Path(args.work_dir))
    print(
        json.dumps(
            {
                "case_id": insp["case_id"],
                "status": insp["status"],
                "source_count": corpus["source_count"],
                "readable_source_count": insp["readable_source_count"],
                "required_contract_fields": insp["result_json_fields"],
                "required_files": insp["required_files"],
                "errors": insp["errors"],
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    if args.input_dir and not (work_dir / "case_inspection.json").exists():
        ingest_corpus(Path(args.input_dir), work_dir)

    case_json = Path(args.case_json) if args.case_json else None
    if case_json is None and args.input_dir and (Path(args.input_dir) / "case.json").exists():
        case_json = Path(args.input_dir) / "case.json"

    out = assemble_and_finalize(
        work_dir=work_dir,
        output_dir=Path(args.output_dir),
        case_json_path=case_json,
        extra_fields_path=Path(args.extra_fields) if args.extra_fields else None,
        change_records_path=Path(args.change_records) if args.change_records else None,
        workspace_path=Path(args.workspace) if args.workspace else None,
        bundle_dir=Path(args.work_bundle) if args.work_bundle else None,
        recompile=not args.skip_compile,
    )
    ver = out["verification"]
    actionable = [i for i in (ver.get("issues") or []) if i.get("severity") in ("CRITICAL", "MAJOR")][:8]
    print(
        json.dumps(
            {
                "case_id": out["result"]["case_id"],
                "status": out["result"]["status"],
                "validation_passed": out["validation"]["passed"],
                "verification_passed": ver.get("passed", False),
                "critical_count": ver.get("critical_count", 0),
                "major_count": ver.get("major_count", 0),
                "citation_trace_rate": ver.get("citation_trace_rate", 0.0),
                "sq_coverage_rate": ver.get("sq_coverage_rate", 0.0),
                "validation_errors": out["validation"]["errors"],
                "actionable_issues": actionable,
            },
            ensure_ascii=False,
        )
    )
    if not out["validation"]["passed"]:
        return 1
    if args.strict_verify and not ver.get("passed", False):
        return 1
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    insp = load_json(Path(args.inspection))
    plan_data = load_json(Path(args.plan)) if args.plan else None
    compiled = compile_plan(insp, plan_data, Path(args.work_dir))
    print(
        json.dumps(
            {
                "valid": compiled["valid"],
                "sub_questions": len(compiled["sub_questions"]),
                "waves": len(compiled["execution_waves"]),
                "errors": compiled["errors"],
                "warnings": compiled["warnings"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if compiled["valid"] else 1


def cmd_validate(args: argparse.Namespace) -> int:
    rep = validate_output_bundle(Path(args.output_dir), Path(args.case_json) if args.case_json else None)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Deep Research & Literature Evidence Synthesis CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Command 1: Inspect case.json, task.md, and ingest all corpus files.")
    p_ins.add_argument("--input-dir", required=True)
    p_ins.add_argument("--work-dir", required=True)
    p_ins.set_defaults(func=cmd_inspect)

    p_fin = sub.add_parser("finalize", help="Command 2: Compile DAG/matrix, verify claims/conflicts, assemble & validate output.")
    p_fin.add_argument("--work-dir", required=True)
    p_fin.add_argument("--output-dir", required=True)
    p_fin.add_argument("--case-json", default="")
    p_fin.add_argument("--input-dir", default="")
    p_fin.add_argument("--workspace", default="")
    p_fin.add_argument("--work-bundle", default="")
    p_fin.add_argument("--extra-fields", default="")
    p_fin.add_argument("--change-records", default="")
    p_fin.add_argument("--skip-compile", action="store_true")
    p_fin.add_argument("--strict-verify", action="store_true")
    p_fin.set_defaults(func=cmd_finalize)

    p_pl = sub.add_parser("plan", help="Helper: Compile and validate research plan DAG standalone.")
    p_pl.add_argument("--inspection", required=True)
    p_pl.add_argument("--plan", default="")
    p_pl.add_argument("--work-dir", required=True)
    p_pl.set_defaults(func=cmd_plan)

    p_val = sub.add_parser("validate", help="Helper: Validate an existing output directory.")
    p_val.add_argument("--output-dir", required=True)
    p_val.add_argument("--case-json", default="")
    p_val.set_defaults(func=cmd_validate)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
