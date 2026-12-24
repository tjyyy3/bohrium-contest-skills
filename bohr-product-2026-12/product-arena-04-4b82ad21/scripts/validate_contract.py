"""Step 6: Final Harbor output assembler & strict dynamic output_contract validator."""

from __future__ import annotations

import argparse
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
    load_schema,
)
from inspect_case import parse_output_contract


def validate_output_bundle(output_dir: Path, case_json_path: Path | None = None) -> dict[str, Any]:
    """Read-only strict validator for /app/output bundle against schema and dynamic output_contract."""
    errors: list[str] = []
    warnings: list[str] = []

    result_path = output_dir / "result.json"
    if not result_path.exists():
        return {
            "passed": False,
            "errors": [f"Missing required primary output: {result_path}"],
            "warnings": [],
        }

    try:
        result = load_json(result_path)
    except Exception as exc:
        return {
            "passed": False,
            "errors": [f"Invalid JSON in result.json: {exc}"],
            "warnings": [],
        }

    if not isinstance(result, dict):
        return {
            "passed": False,
            "errors": ["result.json root must be a JSON object"],
            "warnings": [],
        }

    schema = load_schema()
    for field in schema["required_top_level_fields"]:
        if field not in result:
            errors.append(f"Missing required top-level field: {field}")

    status = result.get("status")
    if status not in schema["allowed_statuses"]:
        errors.append(f"Invalid status {status!r}; allowed: {schema['allowed_statuses']}")

    # Finiteness and placeholder checks
    for bad_f in check_finiteness(result):
        errors.append(f"Non-finite numeric value: {bad_f}")
    for bad_p in check_placeholders(result, check_internal_leaks=True):
        errors.append(f"Placeholder or unrendered tag leak: {bad_p}")

    # Check deliverable files listed in target_deliverable
    td = result.get("target_deliverable") or {}
    if isinstance(td, dict):
        for fname in td.get("deliverable_files") or []:
            fpath = output_dir / str(fname)
            if not fpath.exists() or fpath.stat().st_size == 0:
                errors.append(f"Listed deliverable file missing or empty: {fname}")
            else:
                try:
                    txt = fpath.read_text(encoding="utf-8")
                    for bad_p in check_placeholders(txt, loc=fname, check_internal_leaks=True):
                        errors.append(f"Placeholder or internal tag leak in {fname}: {bad_p}")
                except UnicodeDecodeError:
                    errors.append(f"Deliverable file is not valid UTF-8: {fname}")

    # Honest status guard
    audit_sum = result.get("audit_summary") or {}
    counts = audit_sum.get("counts") or {}
    crit_cnt = int(counts.get("critical") or 0)
    maj_cnt = int(counts.get("major") or 0)
    unc_list = [str(u) for u in (result.get("uncertainty") or [])]

    if status == "ok":
        if crit_cnt > 0 or maj_cnt > 0:
            errors.append(
                f"HONEST_STATUS_VIOLATION: status='ok' is forbidden when audit critical={crit_cnt}, major={maj_cnt}"
            )
        if any(tag in " ".join(unc_list) for tag in ("[EMPTY_LITERATURE_BASE]", "[UNVERIFIED_CITATION]")):
            errors.append("HONEST_STATUS_VIOLATION: status='ok' is forbidden with [EMPTY_LITERATURE_BASE] or [UNVERIFIED_CITATION]")

    # Dynamic /input/case.json output_contract validation
    if case_json_path and case_json_path.exists():
        try:
            case_data = load_json(case_json_path)
            contract = parse_output_contract(case_data if isinstance(case_data, dict) else {})
            expected_cid = str(case_data.get("case_id") or case_data.get("id") or "").strip()
            if expected_cid and result.get("case_id") != expected_cid:
                errors.append(f"case_id mismatch: got {result.get('case_id')!r}, expected {expected_cid!r}")

            for req_field in contract["required_fields"]:
                if req_field not in result or result[req_field] is None:
                    errors.append(f"Dynamic output_contract missing required field: {req_field}")

            for req_file in contract["required_files"]:
                fpath = output_dir / req_file
                if not fpath.exists() or fpath.stat().st_size == 0:
                    errors.append(f"Dynamic output_contract missing or empty file: {req_file}")
        except Exception as exc:
            errors.append(f"Failed to parse case.json for contract validation: {exc}")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "checked_status": status,
    }


def assemble_final_output(
    work_dir: Path,
    output_dir: Path,
    case_json_path: Path | None = None,
    extra_fields_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble /app/output artifacts and validate against output_contract."""
    output_dir.mkdir(parents=True, exist_ok=True)
    trace_path = work_dir / "trace.jsonl"

    inspection = load_json(work_dir / "case_inspection.json")
    catalog = load_json(work_dir / "literature_catalog.json")
    facts = load_json(work_dir / "manuscript_facts.json")
    blueprint = load_json(work_dir / "writing_blueprint.json")
    rendered = load_json(work_dir / "rendered_draft.json")
    claim_map = load_json(work_dir / "citation_claim_map.json")
    audit = load_json(work_dir / "audit_report.json")

    extra_fields: dict[str, Any] = {}
    if extra_fields_path and extra_fields_path.exists():
        loaded_ef = load_json(extra_fields_path)
        if isinstance(loaded_ef, dict):
            extra_fields = loaded_ef

    # Copy supporting deliverables into /app/output
    deliverable_files: list[str] = ["intro_and_related_work.md"]
    shutil.copy2(work_dir / "intro_and_related_work.md", output_dir / "intro_and_related_work.md")

    tex_src = work_dir / "intro_and_related_work.tex"
    if tex_src.exists():
        shutil.copy2(tex_src, output_dir / "intro_and_related_work.tex")
        deliverable_files.append("intro_and_related_work.tex")

    for fname in (
        "related_work_matrix.csv",
        "citation_claim_map.json",
        "gap_derivation.json",
        "contribution_alignment.json",
        "audit_report.json",
        "review_checklist.md",
    ):
        src = work_dir / fname
        if src.exists():
            shutil.copy2(src, output_dir / fname)

    change_records = rendered.get("change_records") or []
    dump_json(output_dir / "change_records.json", change_records)

    # Collect uncertainty tags & human confirmation items honestly
    uncertainty_items: list[str] = list(dict.fromkeys(catalog.get("warnings") or []))
    for iss in audit.get("issues") or []:
        if iss["severity"] in ("CRITICAL", "MAJOR"):
            uncertainty_items.append(f"[{iss['severity']}:{iss['code']}] {iss['message']}")
    uncertainty_items = list(dict.fromkeys(uncertainty_items))

    human_confirmation_items: list[str] = []
    material_gaps: list[str] = []
    exceptions: list[str] = []

    for w in uncertainty_items:
        if any(tag in w for tag in ("[EMPTY_LITERATURE_BASE]", "[INSUFFICIENT_CONTEXT]", "[UNREADABLE_SOURCE]", "[SOURCE_TRUNCATED]")):
            material_gaps.append(w)
        if any(tag in w for tag in ("[MISSING_METADATA]", "[UNKNOWN_CITATION_STYLE]", "[AUTHOR_JUDGMENT]", "[CONFLICTING_EVIDENCE]")):
            human_confirmation_items.append(w)
        if any(tag in w for tag in ("[CRITICAL:", "[UNVERIFIED_CITATION]", "[UNALIGNED_CONTRIBUTION]", "[UNREADABLE_SOURCE]", "[SOURCE_TRUNCATED]")):
            exceptions.append(w)

    # Include author-judgment gaps for explicit human review
    for g in blueprint.get("gap_derivation_chains") or []:
        if g.get("evidence_status") == "author_judgment" or "[AUTHOR_JUDGMENT]" in (g.get("gap_statement") or ""):
            human_confirmation_items.append(f"[AUTHOR_JUDGMENT] {g.get('gap_id')}: {g.get('gap_statement')}")

    human_confirmation_items = list(dict.fromkeys(human_confirmation_items))
    material_gaps = list(dict.fromkeys(material_gaps))
    exceptions = list(dict.fromkeys(exceptions))

    sources_summary = [
        {
            "ref_id": r["ref_id"],
            "cite_key": r["cite_key"],
            "authors": r["authors"],
            "year": r["year"],
            "title": r["title"],
            "venue": r["venue"],
            "doi_or_url": r["doi_or_url"],
            "metadata_completeness": r["metadata_completeness"],
            "source_locator": r["source_locator"],
        }
        for r in (catalog.get("references") or [])
    ]

    status = audit.get("recommended_status", "partial")
    if inspection.get("status") == "failed" and not sources_summary and not rendered.get("full_text_md", "").strip():
        status = "failed"

    sections = rendered.get("sections") or {}
    full_text = rendered.get("full_text_tex") or rendered.get("full_text_md") or ""

    result: dict[str, Any] = {
        "case_id": inspection.get("case_id", "unknown_case"),
        "status": status,
        "sources": sources_summary,
        "target_deliverable": {
            "format": rendered.get("output_format", "markdown"),
            "language": rendered.get("language", "zh"),
            "citation_style": rendered.get("citation_style", "ieee"),
            "deliverable_files": deliverable_files,
            "sections": sections,
            "full_text": full_text,
        },
        "fact_and_source_mapping": {
            "citation_claim_map": claim_map,
            "contribution_evidence_map": blueprint.get("contribution_alignment") or [],
            "gap_derivation_map": blueprint.get("gap_derivation_chains") or [],
            "numeric_and_figure_anchors": (facts.get("figures_tables") or []) + (facts.get("quantitative_metrics") or []),
        },
        "version_and_boundaries": {
            "change_records": change_records,
            "human_confirmation_items": human_confirmation_items,
            "material_gaps": material_gaps,
            "exceptions": exceptions,
            "editable_notice": "Editable manuscript sections and comparative tables; unconfirmed items are explicitly marked.",
        },
        "blueprint_summary": {
            "route_groups_count": len(blueprint.get("related_work_groups") or []),
            "gaps_count": len(blueprint.get("gap_derivation_chains") or []),
            "contributions_count": len(blueprint.get("contribution_alignment") or []),
            "citation_coverage_plan": blueprint.get("citation_coverage_plan") or {},
        },
        "audit_summary": {
            "passed": audit.get("passed", False),
            "overall_audit_score": audit.get("overall_audit_score", 0.0),
            "pillar_scores": audit.get("pillar_scores", {}),
            "counts": audit.get("counts", {}),
            "metrics": audit.get("metrics", {}),
        },
        "uncertainty": uncertainty_items,
        "change_records": change_records,
    }

    # Merge explicit extra_fields
    for k, v in extra_fields.items():
        if k not in ("case_id", "status"):
            result[k] = v

    # Satisfy dynamic output_contract required_fields via safe semantic mapping
    alias_map = {
        "introduction": sections.get("research_background", "") + "\n\n" + sections.get("research_gap", "") + "\n\n" + sections.get("contributions", ""),
        "introduction_text": sections.get("research_background", "") + "\n\n" + sections.get("research_gap", "") + "\n\n" + sections.get("contributions", ""),
        "research_background": sections.get("research_background", ""),
        "related_work": sections.get("related_work", ""),
        "related_work_text": sections.get("related_work", ""),
        "research_gap": sections.get("research_gap", ""),
        "contributions": sections.get("contributions", ""),
        "manuscript": full_text,
        "writing_output": full_text,
        "draft_text": full_text,
        "citations": claim_map,
        "citation_table": claim_map,
        "references": sources_summary,
        "summary": {
            "case_id": result["case_id"],
            "status": status,
            "audit_score": audit.get("overall_audit_score", 0.0),
            "cited_refs": len(rendered.get("cited_ref_ids") or []),
        },
    }

    for req_field in (inspection.get("output_contract") or {}).get("required_fields") or []:
        if req_field not in result:
            if req_field in alias_map:
                val = alias_map[req_field]
                result[req_field] = val.strip() if isinstance(val, str) else val
            else:
                result[req_field] = {
                    "status": status,
                    "note": f"Mapped from primary deliverable; no separate field payload provided for {req_field}.",
                }

    append_trace(
        trace_path,
        "finalize",
        "assemble_final_output",
        {"output_dir": str(output_dir)},
        status,
        f"Assembled final output bundle with status={status}, audit_score={audit.get('overall_audit_score', 0.0)}.",
        artifacts=[str(output_dir / "result.json"), str(output_dir / "intro_and_related_work.md")],
    )

    if trace_path.exists():
        shutil.copy2(trace_path, output_dir / "trace.jsonl")

    dump_json(output_dir / "result.json", result)
    validation = validate_output_bundle(output_dir, case_json_path)
    return {"result": result, "validation": validation}


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate /app/output against schema and dynamic output_contract.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--case-json", default="")
    args = parser.parse_args()

    rep = validate_output_bundle(Path(args.output_dir), Path(args.case_json) if args.case_json else None)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
