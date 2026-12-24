#!/usr/bin/env python3
"""Deterministic Output & Contract Validator (Command 2 of 2).

Verifies /app/output/result.json and deliverables against /input/case.json
dynamic output_contract, finite JSON rules, citation numbering contiguity,
provenance integrity, and honest uncertainty/status reporting.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.parsers import parse_output_contract


def check_finite(obj: Any, path: str = "$") -> List[str]:
    errs: List[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            errs.append(f"Non-finite float at {path}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errs.extend(check_finite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            errs.extend(check_finite(v, f"{path}[{i}]"))
    return errs


def validate(input_dir: Path, output_dir: Path) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks_passed: List[str] = []

    result_path = output_dir / "result.json"
    if not result_path.exists():
        return {
            "passed": False,
            "errors": [f"Missing required result file: {result_path}"],
            "warnings": [],
            "checks_passed": [],
        }

    try:
        raw_text = result_path.read_text(encoding="utf-8")
        result = json.loads(raw_text)
    except Exception as exc:
        return {
            "passed": False,
            "errors": [f"result.json is not valid UTF-8 JSON: {exc}"],
            "warnings": [],
            "checks_passed": [],
        }

    if not isinstance(result, dict):
        errors.append("result.json root must be a JSON object")
        return {"passed": False, "errors": errors, "warnings": warnings, "checks_passed": checks_passed}

    # 1. Finite JSON check
    nf_errs = check_finite(result)
    if nf_errs:
        errors.extend(nf_errs)
    else:
        checks_passed.append("finite_json")

    # 2. Load case.json for case_id and dynamic output_contract
    case_path = input_dir / "case.json"
    case_data: Dict[str, Any] = {}
    if case_path.exists():
        try:
            loaded_case = json.loads(case_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded_case, dict):
                case_data = loaded_case
        except Exception as exc:
            warnings.append(f"Could not parse input case.json during validation: {exc}")

    expected_case_id = str(case_data.get("case_id") or case_data.get("id") or case_data.get("task_id") or "")
    actual_case_id = str(result.get("case_id") or "")
    if not actual_case_id:
        errors.append("Missing or empty 'case_id' in result.json")
    elif expected_case_id and actual_case_id != expected_case_id:
        errors.append(f"case_id mismatch: expected '{expected_case_id}', got '{actual_case_id}'")
    else:
        checks_passed.append("case_id_match")

    # 3. Base contract fields
    for base_field, expected_cls in (
        ("status", str),
        ("sources", list),
        ("uncertainty", list),
        ("change_records", list),
        ("deliverables", dict),
        ("audit_summary", dict),
    ):
        if base_field not in result:
            errors.append(f"Missing required base field '{base_field}'")
        elif not isinstance(result[base_field], expected_cls):
            errors.append(f"Field '{base_field}' must be {expected_cls.__name__}, got {type(result[base_field]).__name__}")

    if result.get("status") not in ("completed", "partial", "blocked"):
        errors.append(f"Invalid status '{result.get('status')}'; must be one of completed|partial|blocked")
    else:
        checks_passed.append("base_contract_fields")

    # 4. Dynamic output_contract enforcement
    contract = parse_output_contract(case_data)
    missing_contract: List[str] = []
    unfilled_markers: List[str] = []
    for req_field in contract.get("required_fields", []):
        if req_field not in result or result[req_field] is None:
            missing_contract.append(req_field)
        elif isinstance(result[req_field], str) and result[req_field].startswith("[UNFILLED_CUSTOM_CONTRACT_FIELD:"):
            unfilled_markers.append(req_field)
    if missing_contract:
        errors.append(f"Missing dynamic output_contract field(s): {missing_contract}")
    else:
        checks_passed.append("dynamic_output_contract_present")
    if unfilled_markers:
        warnings.append(
            f"Custom output_contract field(s) still carry placeholder markers (fill via overrides.json if required): {unfilled_markers}"
        )

    # 5. Deliverable files exist & non-empty
    deliverables = result.get("deliverables") or {}
    if isinstance(deliverables, dict):
        missing_files = []
        for label, fpath in deliverables.items():
            p = Path(str(fpath))
            if not p.exists() or p.stat().st_size == 0:
                missing_files.append(f"{label} -> {fpath}")
        if missing_files:
            errors.append(f"Missing or empty deliverable artifact(s): {missing_files}")
        else:
            checks_passed.append("deliverables_exist")

    # 6. Bibliography & sequential numbering integrity
    ref_list = result.get("reference_list") or []
    if isinstance(ref_list, list):
        cids = [r.get("canonical_id") for r in ref_list if isinstance(r, dict)]
        if len(cids) != len(set(cids)):
            errors.append("Duplicate canonical_id detected in final reference_list")
        else:
            checks_passed.append("no_duplicate_canonical_ids")

        if result.get("citation_mode") in ("numeric", "footnote") and ref_list:
            nums = [r.get("number") for r in ref_list if isinstance(r, dict)]
            expected_nums = list(range(1, len(ref_list) + 1))
            if nums != expected_nums:
                errors.append(f"Non-contiguous reference numbering: got {nums}, expected {expected_nums}")
            else:
                checks_passed.append("contiguous_sequential_numbering")

    # 7. Honest uncertainty & status checks
    uncertainty = result.get("uncertainty") or []
    unc_codes = {str(u.get("code", "")) for u in uncertainty if isinstance(u, dict)}
    ghosts = result.get("ghost_citations") or []
    if ghosts and "GHOST_CITATION" not in unc_codes:
        errors.append("Ghost citations were detected but not reported in 'uncertainty'")
    if ghosts and result.get("status") == "completed":
        errors.append("Status cannot be 'completed' while unresolved ghost citations remain; must be 'partial'")

    summary = result.get("audit_summary") or {}
    if (
        isinstance(summary, dict)
        and summary.get("canonical_record_count", 0) == 0
        and not result.get("revised_manuscript")
        and result.get("status") == "completed"
    ):
        errors.append("Status cannot be 'completed' when no manuscript and no bibliography records were processed")
    else:
        checks_passed.append("honest_status_and_uncertainty")

    report = {
        "passed": len(errors) == 0,
        "case_id": actual_case_id,
        "status": result.get("status"),
        "checks_passed": checks_passed,
        "errors": errors,
        "warnings": warnings,
    }
    val_path = output_dir / "validation_report.json"
    val_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate citation pipeline output contract and consistency.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Input case directory")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"), help="Output directory")
    args = parser.parse_args()

    report = validate(args.input_dir, args.output_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
