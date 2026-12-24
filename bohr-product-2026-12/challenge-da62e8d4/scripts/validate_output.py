#!/usr/bin/env python3
"""Strict dynamic output_contract & epistemic-hygiene validator for reproduction bundles."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    VALID_DISCREPANCY_CLASSES,
    VALID_STATUSES,
    VALID_VERDICTS,
    check_finite,
    contains_placeholder,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
)


def validate_output_bundle(out_dir: Path, case_path: Path | None = None) -> Dict[str, Any]:
    """Validate result.json, contract deliverables, numeric invariants, and epistemic hygiene."""
    errors: List[str] = []
    warnings: List[str] = []

    result_path = out_dir / "result.json"
    result, err = read_json_file(result_path)
    if err or not isinstance(result, dict):
        return {
            "ok": False,
            "errors": [err or "result.json must be a JSON object."],
            "warnings": [],
        }

    finite_err = check_finite(result)
    if finite_err:
        errors.append(finite_err)

    expected_case_id = None
    expected_contract: Dict[str, str] = {}
    if case_path is not None and case_path.exists():
        raw_case, case_err = read_json_file(case_path)
        if case_err or not isinstance(raw_case, dict):
            errors.append(f"Cannot validate against case file: {case_err or 'root is not dict'}")
        else:
            expected_case_id, expected_contract = resolve_case_contract(raw_case)

    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("result.json missing non-empty string 'case_id'.")
    elif expected_case_id and case_id != expected_case_id:
        errors.append(f"case_id mismatch: got {case_id!r}, expected {expected_case_id!r}.")

    status = result.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}.")

    verdict = result.get("verdict")
    if verdict not in VALID_VERDICTS:
        errors.append(f"Invalid verdict {verdict!r}; expected one of {sorted(VALID_VERDICTS)}.")

    # Verify output_contract keys and non-empty deliverable files
    delivered = result.get("delivered_files") if isinstance(result.get("delivered_files"), dict) else {}
    for key, rel_file in expected_contract.items():
        if key not in result and key not in delivered:
            errors.append(f"Missing output_contract field {key!r} in result.json.")
        target = out_dir / rel_file
        if not target.exists():
            errors.append(f"Missing deliverable file {target} required by output_contract[{key!r}].")
        elif target.stat().st_size == 0:
            errors.append(f"Deliverable file {target} is empty.")
        elif target.suffix.lower() == ".json":
            _, j_err = read_json_file(target)
            if j_err:
                errors.append(f"Contract JSON deliverable {target} invalid: {j_err}")

    # Required top-level sections
    for req_key in ("sources", "uncertainty", "change_records"):
        if req_key not in result:
            errors.append(f"Missing required top-level field {req_key!r}.")

    uncertainty = result.get("uncertainty")
    if not isinstance(uncertainty, dict):
        errors.append("'uncertainty' must be a JSON object.")
    else:
        if not isinstance(uncertainty.get("cannot_determine_items"), list):
            errors.append("'uncertainty.cannot_determine_items' must be a list.")
        if not isinstance(uncertainty.get("missing_artifacts"), list):
            errors.append("'uncertainty.missing_artifacts' must be a list.")
        if uncertainty.get("full_original_reproduction_claimed") is True:
            if uncertainty.get("missing_artifacts"):
                errors.append("Epistemic violation: full_original_reproduction_claimed=true while missing_artifacts is non-empty.")
            if uncertainty.get("trial_scope") == "synthetic_proxy":
                errors.append("Epistemic violation: full_original_reproduction_claimed=true under synthetic_proxy trial_scope.")

    # Check placeholder contamination in summary & report
    summary = result.get("summary", "")
    if isinstance(summary, str) and (tok := contains_placeholder(summary)):
        errors.append(f"Placeholder token {tok!r} detected in summary.")

    report_path = out_dir / "reproducibility_report.md"
    if report_path.exists():
        rep_txt, rep_err = read_utf8_text(report_path)
        if rep_err:
            errors.append(rep_err)
        elif rep_txt and (tok := contains_placeholder(rep_txt)):
            errors.append(f"Placeholder token {tok!r} detected in reproducibility_report.md.")

    if status == "failed":
        if not result.get("change_records"):
            errors.append("Failed result must document failure details in 'change_records'.")
        return {"ok": len(errors) == 0, "case_id": case_id, "status": status, "verdict": verdict, "errors": errors, "warnings": warnings}

    # Verify candidate run consistency with metric_comparisons
    runs = result.get("candidate_runs")
    run_status_map: Dict[str, str] = {}
    if isinstance(runs, list):
        for r in runs:
            if isinstance(r, dict) and r.get("candidate_id"):
                run_status_map[str(r["candidate_id"])] = str(r.get("run_status", ""))

    comparisons = result.get("metric_comparisons")
    if isinstance(comparisons, list):
        for idx, cmp_item in enumerate(comparisons):
            if not isinstance(cmp_item, dict):
                errors.append(f"metric_comparisons[{idx}] must be a JSON object.")
                continue
            dclass = cmp_item.get("discrepancy_class")
            if dclass not in VALID_DISCREPANCY_CLASSES:
                errors.append(f"metric_comparisons[{idx}] invalid discrepancy_class {dclass!r}.")
            cid = str(cmp_item.get("candidate_id", ""))
            rstat = run_status_map.get(cid, "")
            if rstat not in {"success", "pre_observed"} and dclass in {"exact", "within_tolerance", "divergent"}:
                errors.append(
                    f"Integrity violation: candidate {cid!r} has run_status={rstat!r} yet metric_comparisons[{idx}] claims {dclass!r}."
                )
            if dclass in {"exact", "within_tolerance"} and cmp_item.get("target_value") is None:
                errors.append(f"Integrity violation: metric_comparisons[{idx}] claims {dclass!r} without target_value.")
            if dclass in {"exact", "within_tolerance"} and cmp_item.get("observed_value") is None:
                errors.append(f"Integrity violation: metric_comparisons[{idx}] claims {dclass!r} without observed_value.")

    # Anti-overclaiming: cannot declare reproducible if zero runnable candidates or missing artifacts
    if verdict == "reproducible":
        if isinstance(uncertainty, dict) and uncertainty.get("missing_artifacts"):
            errors.append("Epistemic violation: verdict='reproducible' while missing_artifacts is non-empty.")
        if not any(st in {"success", "pre_observed"} for st in run_status_map.values()):
            errors.append("Epistemic violation: verdict='reproducible' without any successful candidate run.")

    return {
        "ok": len(errors) == 0,
        "case_id": case_id,
        "status": status,
        "verdict": verdict,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate output bundle against contract and epistemic rules.")
    parser.add_argument("--out-dir", default="/app/output", help="Output directory containing result.json")
    parser.add_argument("--case", default=None, help="Optional path to input case.json")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    case_path = Path(args.case) if args.case else None
    report = validate_output_bundle(out_dir, case_path=case_path)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
