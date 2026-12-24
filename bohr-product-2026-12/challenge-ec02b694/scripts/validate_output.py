#!/usr/bin/env python3
"""Deterministic verification gate for constrained experimental parameter optimization outputs.

Checks:
1. Valid UTF-8 JSON and strict numerical finiteness (zero NaN/Inf).
2. Exact case_id match and dynamic output_contract key completeness.
3. Core Harbor & domain deliverables (experimental_plan, evidence_and_risks,
   confirmations_required, sources, uncertainty, change_records, planning_disclaimers).
4. Independent re-verification of recommended parameters against all hard bounds,
   step grids, coupled constraints, and prospective resource/budget arithmetic.
5. Epistemic honesty: zero placeholder tokens, prospective predictions tagged
   is_measured=False, infeasible cases never falsely marked executable.
"""

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core_optimizer import (  # noqa: E402
    analyze_parameter_domains,
    check_point_feasibility,
    compute_resource_budget_audit,
)
from inspect_case import extract_output_contract, infer_case_id  # noqa: E402


VALID_STATUSES = {"completed", "partial", "infeasible", "blocked"}

PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bPLACEHOLDER\b", re.IGNORECASE),
    re.compile(r"<fill[^>]*>", re.IGNORECASE),
    re.compile(r"\bXXX\b"),
]


def _check_finite_and_placeholders(obj: Any, path: str, errors: List[str]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        if not math.isfinite(float(obj)):
            errors.append(f"non_finite_number at {path}: {obj!r}")
        return
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                errors.append(f"placeholder_string at {path}: matched {pat.pattern!r}")
                break
        return
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_finite_and_placeholders(item, f"{path}[{idx}]", errors)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            _check_finite_and_placeholders(v, f"{path}.{k}", errors)


def _check_measured_flags(obj: Any, path: str, errors: List[str]) -> None:
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_measured_flags(item, f"{path}[{idx}]", errors)
    elif isinstance(obj, dict):
        if "predicted_mean" in obj and obj.get("is_measured") is not False:
            errors.append(f"predicted_response_missing_unmeasured_flag at {path}")
        for k, v in obj.items():
            _check_measured_flags(v, f"{path}.{k}", errors)


def _is_non_empty(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, (str, list, dict)):
        return len(val) > 0
    return True


def validate_result(
    result_path: Path,
    case_json_path: Optional[Path] = None,
    spec_path: Optional[Path] = None,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks_passed: List[str] = []

    if not result_path.is_file():
        return {
            "valid": False,
            "errors": [f"result_file_missing: {result_path}"],
            "warnings": [],
            "checks_passed": [],
        }

    try:
        raw_text = result_path.read_text(encoding="utf-8")
        result = json.loads(raw_text)
    except Exception as exc:
        return {
            "valid": False,
            "errors": [f"invalid_json: {exc}"],
            "warnings": [],
            "checks_passed": [],
        }

    if not isinstance(result, dict):
        return {
            "valid": False,
            "errors": ["result_root_not_object"],
            "warnings": [],
            "checks_passed": [],
        }
    checks_passed.append("valid_utf8_json_object")

    # 1. Finiteness & placeholder scan
    pre_err = len(errors)
    _check_finite_and_placeholders(result, "$", errors)
    _check_measured_flags(result, "$", errors)
    if len(errors) == pre_err:
        checks_passed.append("strict_finiteness_no_placeholders_unmeasured_tags")

    # 2. Core Harbor fields
    required_core = [
        "case_id",
        "status",
        "sources",
        "uncertainty",
        "change_records",
        "experimental_plan",
        "evidence_and_risks",
        "confirmations_required",
        "planning_disclaimers",
    ]
    missing_core = [k for k in required_core if k not in result or not _is_non_empty(result.get(k))]
    if missing_core:
        errors.append(f"missing_or_empty_core_fields: {missing_core}")
    else:
        checks_passed.append("core_harbor_and_domain_blocks_present")

    status = str(result.get("status", ""))
    if status not in VALID_STATUSES:
        errors.append(f"invalid_status: {status!r} not in {sorted(VALID_STATUSES)}")
    else:
        checks_passed.append("valid_status_enum")

    # Check planning disclaimers cover the required honesty clauses
    disclaimers = result.get("planning_disclaimers")
    disc_text = json.dumps(disclaimers, ensure_ascii=False).lower() if disclaimers else ""
    required_disclaimer_concepts = [
        ("prospective_contract", ("prospective", "planning", "quote")),
        ("safety_approval", ("safety", "approval", "confirm")),
        ("unmeasured_prediction", ("measured", "prospective", "prediction")),
    ]
    for label, keywords in required_disclaimer_concepts:
        if not any(kw in disc_text for kw in keywords):
            errors.append(f"missing_planning_disclaimer_clause: {label}")
    if not any(e.startswith("missing_planning_disclaimer_clause") for e in errors):
        checks_passed.append("epistemic_planning_disclaimers_verified")

    # 3. Dynamic output_contract & case_id verification against case.json
    if case_json_path and case_json_path.is_file():
        try:
            case_data = json.loads(case_json_path.read_text(encoding="utf-8"))
            if isinstance(case_data, dict):
                expected_case_id = infer_case_id(case_data, case_json_path.parent)
                if str(result.get("case_id", "")) != expected_case_id:
                    errors.append(
                        f"case_id_mismatch: result has {result.get('case_id')!r}, expected {expected_case_id!r}"
                    )
                else:
                    checks_passed.append("case_id_matches_input")

                contract = extract_output_contract(case_data)
                req_fields = contract.get("required_fields") or []
                missing_contract = [
                    f for f in req_fields if f not in result or not _is_non_empty(result.get(f))
                ]
                if missing_contract:
                    errors.append(f"missing_or_empty_output_contract_fields: {missing_contract}")
                else:
                    checks_passed.append(f"dynamic_output_contract_satisfied ({len(req_fields)} fields)")
        except Exception as exc:
            warnings.append(f"Could not parse case.json for contract check: {exc}")

    # 4. Independent constraint & resource arithmetic re-verification against optimization_spec.json
    if spec_path and spec_path.is_file():
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"invalid_spec_json: {exc}")
            spec = None

        if isinstance(spec, dict):
            domain_info = analyze_parameter_domains(list(spec.get("parameters") or []))
            coupled = list(spec.get("coupled_constraints") or [])
            rc = dict(spec.get("resource_contract") or {})
            controls = list(spec.get("controls") or [])

            exp_plan = result.get("experimental_plan") or {}
            rec_plan = exp_plan.get("recommended_plan") if isinstance(exp_plan, dict) else None

            if status in ("completed", "partial"):
                if not isinstance(rec_plan, dict) or not rec_plan.get("candidate_points"):
                    errors.append(f"status_{status}_missing_recommended_candidate_points")
                else:
                    # Independently re-verify every candidate point
                    point_err_count = 0
                    for pt in rec_plan.get("candidate_points") or []:
                        params = pt.get("params") if isinstance(pt, dict) and isinstance(pt.get("params"), dict) else pt
                        chk = check_point_feasibility(params, domain_info, coupled)
                        if not chk["feasible"]:
                            point_err_count += 1
                            errors.append(
                                f"recommended_point_violates_hard_constraint ({pt.get('point_id', '?')}): "
                                f"{chk['hard_violations'][0]['message']}"
                            )
                    if point_err_count == 0:
                        checks_passed.append("independent_hard_constraint_reverification_passed")

                    # Independently re-verify resource/cost/booking arithmetic
                    reported_audit = rec_plan.get("resource_audit") or {}
                    probe_plan = {
                        "candidate_points": rec_plan.get("candidate_points") or [],
                        "replicates": reported_audit.get("replicates_per_candidate", rc.get("replicates_per_candidate", 1)),
                        "control_runs": reported_audit.get("control_runs"),
                        "rounds": rec_plan.get("rounds", 1),
                        "sessions": reported_audit.get("sessions_required", 1),
                    }
                    recomputed = compute_resource_budget_audit(probe_plan, rc, controls)
                    if not recomputed["within_resource_contract"]:
                        errors.append(
                            f"recommended_plan_violates_resource_contract: {recomputed['contract_violations']}"
                        )
                    else:
                        checks_passed.append("independent_resource_contract_reverification_passed")

                    rep_cost = (reported_audit.get("cost_breakdown") or {}).get("total_cost")
                    rec_cost = recomputed["cost_breakdown"]["total_cost"]
                    if rep_cost is None or abs(float(rep_cost) - float(rec_cost)) > 1e-4:
                        errors.append(f"cost_arithmetic_mismatch: reported={rep_cost}, recomputed={rec_cost}")
                    else:
                        checks_passed.append("cost_arithmetic_exact_match")

                    rep_hrs = reported_audit.get("booked_machine_hours")
                    rec_hrs = recomputed["booked_machine_hours"]
                    if rep_hrs is None or abs(float(rep_hrs) - float(rec_hrs)) > 1e-4:
                        errors.append(f"booking_hours_arithmetic_mismatch: reported={rep_hrs}, recomputed={rec_hrs}")
                    else:
                        checks_passed.append("booking_hours_arithmetic_exact_match")
            elif status == "infeasible":
                exc_block = result.get("exception_handling") or {}
                conflicts = exc_block.get("infeasibility_conflicts") if isinstance(exc_block, dict) else []
                if not conflicts:
                    errors.append("infeasible_status_missing_conflict_diagnosis")
                else:
                    checks_passed.append("infeasible_conflict_diagnosis_present")
                if isinstance(rec_plan, dict) and rec_plan.get("overall_feasible") is True:
                    errors.append("infeasible_status_contradicts_feasible_recommended_plan")
                else:
                    checks_passed.append("infeasible_status_consistent_with_plan")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "checks_passed": checks_passed,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate constrained optimization result.json.")
    parser.add_argument("--result", default="/app/output/result.json", help="Path to result.json")
    parser.add_argument("--case-json", default="/input/case.json", help="Path to input case.json")
    parser.add_argument("--spec", default="/app/work/optimization_spec.json", help="Path to optimization_spec.json")
    args = parser.parse_args(argv)

    case_path = Path(args.case_json) if args.case_json else None
    spec_path = Path(args.spec) if args.spec else None
    report = validate_result(Path(args.result), case_json_path=case_path, spec_path=spec_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
