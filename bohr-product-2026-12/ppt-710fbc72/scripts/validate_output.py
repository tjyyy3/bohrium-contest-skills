#!/usr/bin/env python3
"""Standalone Harbor output_contract, OOXML integrity, and anti-fabrication validator."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    VALID_STATUSES,
    assert_finite_json,
    extract_output_contract,
    find_placeholders,
    load_json_strict,
    read_text_safe,
)
from pptx_ooxml import inspect_pptx  # noqa: E402


def _resolve_out_file(raw: str, out_dir: Path) -> Path:
    norm = raw.strip().replace("\\", "/")
    if norm.startswith("/app/output/"):
        return out_dir / norm[len("/app/output/"):]
    p = Path(raw)
    if p.is_absolute() and p.exists():
        return p
    return out_dir / norm.lstrip("/")


def validate_output(
    case_path: Path,
    result_path: Path,
    task_path: Path | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not result_path.exists():
        return {"valid": False, "errors": [f"Missing result file: {result_path}"], "warnings": []}

    try:
        result = load_json_strict(result_path)
    except Exception as exc:
        return {"valid": False, "errors": [f"Invalid or non-finite JSON in {result_path}: {exc}"], "warnings": []}

    if not isinstance(result, dict):
        return {"valid": False, "errors": ["result.json top-level must be a JSON object."], "warnings": []}

    try:
        assert_finite_json(result)
    except ValueError as exc:
        errors.append(str(exc))

    for ph in find_placeholders(result):
        errors.append(f"Placeholder token detected in result.json: {ph}")

    for env_k in ("case_id", "status", "sources", "uncertainty", "change_records"):
        if env_k not in result or result[env_k] is None:
            errors.append(f"Missing required envelope field: {env_k}")

    status = result.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}")

    out_dir = result_path.parent
    contract: dict[str, Any] = {}
    if case_path.exists():
        try:
            case_obj = load_json_strict(case_path)
            task_txt = ""
            if task_path and task_path.exists():
                t_val, _, _, _ = read_text_safe(task_path)
                if t_val:
                    task_txt = t_val
            contract = extract_output_contract(case_obj, task_txt)
            if str(result.get("case_id", "")) != contract["case_id"]:
                errors.append(f"case_id mismatch: expected {contract['case_id']!r}, got {result.get('case_id')!r}")
            for req_k in contract["required_fields"]:
                if req_k not in result or result[req_k] is None:
                    errors.append(f"Missing required output_contract field: {req_k}")
            for exp_f in contract["expected_output_files"]:
                fp = _resolve_out_file(exp_f, out_dir)
                if not fp.exists() or fp.stat().st_size == 0:
                    if status == "completed" or strict:
                        errors.append(f"Missing expected output file: {fp}")
                    else:
                        warnings.append(f"Expected output file missing under status={status!r}: {fp}")
        except Exception as exc:
            errors.append(f"Failed parsing case/contract: {exc}")

    # Verify PPTX OOXML integrity if status != failed
    pptx_raw = result.get("pptx_path") or (result.get("deliverables") or {}).get("pptx")
    if status != "failed":
        if not pptx_raw or not isinstance(pptx_raw, str):
            errors.append("Missing deliverables.pptx / pptx_path when status != 'failed'.")
        else:
            pptx_file = _resolve_out_file(pptx_raw, out_dir)
            if not pptx_file.exists():
                errors.append(f"PPTX deliverable does not exist: {pptx_file}")
            else:
                insp = inspect_pptx(pptx_file)
                if not insp.get("valid"):
                    errors.append(f"Corrupt PPTX deliverable: {insp.get('error')}")
                elif insp.get("slide_count", 0) <= 0:
                    errors.append("PPTX deliverable contains 0 slides.")
                elif insp.get("broken_relationships"):
                    errors.append(f"PPTX has broken relationships: {insp['broken_relationships']}")
                else:
                    # Check aspect distortion
                    for s in insp.get("slides") or []:
                        for im in s.get("images") or []:
                            d = im.get("distortion_pct")
                            if d is not None and d > 2.0:
                                warnings.append(f"Slide {s['slide_number']} image distortion {d}% > 2%")

    # Anti-fabrication guard: completed cannot claim skipped/missing render or empty uncertainty conflicts
    render_audit = result.get("render_audit") or {}
    if status == "completed":
        r_status = render_audit.get("status")
        if r_status and r_status != "passed":
            errors.append(f"status='completed' is invalid when render_audit.status={r_status!r}.")
        pdf_raw = render_audit.get("pdf_path") or result.get("pdf_path")
        if pdf_raw:
            pdf_file = _resolve_out_file(str(pdf_raw), out_dir)
            if not pdf_file.exists() or pdf_file.stat().st_size == 0:
                errors.append(f"Claimed rendered PDF does not exist: {pdf_file}")
        ev_audit = (result.get("audit_report") or {})
        if isinstance(ev_audit, dict) and ev_audit.get("all_grounded") is False:
            errors.append("status='completed' invalid when ungrounded evidence anchors exist.")

    if status == "partial" and not result.get("uncertainty"):
        warnings.append("status='partial' should document reasons in uncertainty[].")

    return {
        "valid": len(errors) == 0,
        "case_id": result.get("case_id"),
        "status": status,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate /app/output/result.json and PPTX deliverables.")
    parser.add_argument("--case", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--task", default="/input/task.md", help="Path to /input/task.md")
    parser.add_argument("--result", default="/app/output/result.json", help="Path to /app/output/result.json")
    parser.add_argument("--strict", action="store_true", help="Treat missing expected files as errors regardless of status")
    args = parser.parse_args()

    report = validate_output(
        case_path=Path(args.case),
        result_path=Path(args.result),
        task_path=Path(args.task) if args.task else None,
        strict=args.strict,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
