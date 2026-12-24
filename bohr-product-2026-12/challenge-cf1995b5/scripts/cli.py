"""Unified CLI entrypoint for offline experimental plan building, optimization, checking, and validation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.dont_write_bytecode = True

# Ensure parent package import works whether run as `python -m scripts.cli` or `python scripts/cli.py`
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.constraint_checker import check_full_plan
from scripts.contract_validator import audit_package, validate_result
from scripts.protocol_optimizer import optimize_candidate_plans
from scripts.stats_power import compute_power, required_n_per_group


def _load_json(path: str | Path) -> Dict[str, Any]:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON in {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {p}, got {type(data).__name__}")
    return data


def _write_json(path: str | Path, data: Dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_result_from_spec(spec: Dict[str, Any], case_data: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Run optimizer + assemble canonical result.json, preserving output_contract fields if case_data provided."""
    opt = optimize_candidate_plans(spec)
    selected_id = opt["selected_version_id"]
    selected_cand = next(c for c in opt["candidate_plans"] if c["version_id"] == selected_id)

    missing_params: List[str] = list(spec.get("missing_parameters", []))
    for w in selected_cand["parameter_evaluation"]["warnings"]:
        if w["type"] in ("unverified_basis", "missing_unit"):
            missing_params.append(w["message"])

    if not opt["any_feasible"]:
        status = "infeasible"
    elif missing_params:
        status = "partial"
    else:
        status = "complete"

    # Build basis_and_risks cleanly
    design_basis = spec.get("design_basis") or [
        {
            "item": p["name"],
            "source_basis": p.get("source_basis", "unspecified"),
            "notes": f"Value {p.get('value')} {p.get('unit', '')} checked against domain {p.get('allowed_range_or_values')}",
        }
        for p in selected_cand["parameters"]
    ]
    failure_modes = spec.get("failure_modes") or [
        {
            "risk_id": "R01_NO_SIGNAL",
            "failure_mode": "Positive control fails or signal indistinguishable from blank",
            "severity": "high",
            "observable_trigger": "Positive control readout < 2x blank or outside expected QC window",
            "stop_loss_threshold": "2 consecutive QC gate failures",
            "fallback_path": "Halt experimental batch, recalibrate instrument, verify fresh positive standard before resuming.",
        },
        {
            "risk_id": "R02_REPRODUCIBILITY_DRIFT",
            "failure_mode": "Excessive replicate variance or temporal instrument drift",
            "severity": "medium",
            "observable_trigger": "Replicate CV exceeds pre-specified tolerance",
            "stop_loss_threshold": ">20% runs exceed drift threshold",
            "fallback_path": "Re-randomize remaining blocks, insert bracketed calibration standards, restrict inference if needed.",
        },
    ]

    confirmations = spec.get("confirmations_required") or {
        "safety_ehs": [
            "Confirm actual lab ventilation, PPE, chemical/electrical interlocks, and EHS sign-off before execution."
        ],
        "ethics_compliance": [
            "Confirm whether IRB/IACUC/biosafety approvals apply (planning scenario does not grant compliance approval)."
        ],
        "equipment_and_stock": [
            "Confirm live instrument calibration, booking slot availability, and physical reagent lot/stock before starting."
        ],
        "expert_scientific_review": [
            "Domain PI review of effect-size assumption, control sufficiency, and parameter bounds."
        ],
    }

    uncertainty = {
        "missing_parameters": missing_params,
        "unverified_assumptions": list(
            spec.get(
                "unverified_assumptions",
                [
                    "Prospective equipment rates, reagent prices, and booking slots reflect planning contracts rather than binding vendor quotes.",
                    "Expected effect size and variance used in power calculation require pilot confirmation.",
                ],
            )
        ),
        "conclusion_scope_limits": [selected_cand["conclusion_scope"]],
    }

    interpretation = spec.get("interpretation_criteria") or {
        "primary_pass_criteria": "Positive and negative controls pass QC gates AND primary hypothesis test meets alpha and decision_rule.",
        "inconclusive_criteria": "Controls pass but achieved precision/power is insufficient due to variance > assumed SD.",
        "fail_criteria": "Controls fail QC gate OR primary outcome violates null-rejection criteria under valid controls.",
    }

    experimental_plan = {
        "selected_version_id": selected_id,
        "objective": spec.get("objective", ""),
        "hypotheses": spec.get("hypotheses", []),
        "variables": spec.get("variables", []),
        "controls": selected_cand["controls"],
        "steps": selected_cand["steps"],
        "parameters": selected_cand["parameters"],
        "resources": {
            "equipment": selected_cand["equipment"],
            "materials": selected_cand["materials"],
            "schedule_summary": selected_cand["schedule_summary"],
            "budget_summary": selected_cand["budget_summary"],
        },
        "statistical_design": selected_cand["statistical_design"],
        "interpretation_criteria": interpretation,
    }

    result: Dict[str, Any] = {
        "case_id": opt["case_id"],
        "status": status,
        "epistemic_notice": (
            "Planning output only: prospective prices, schedules, and statistical power calculations are derived "
            "from input contracts and mathematical models, and are NOT claimed to be executed lab runs, binding vendor quotes, "
            "EHS/ethics approvals, or measured future responses."
        ),
        "experimental_plan": experimental_plan,
        "candidate_plans": opt["candidate_plans"],
        "basis_and_risks": {
            "design_basis": design_basis,
            "failure_modes": failure_modes,
        },
        "confirmations_required": confirmations,
        "sources": spec.get("sources", []),
        "uncertainty": uncertainty,
        "change_records": opt["change_records"],
        "validation_summary": {
            "arithmetic_verified": True,
            "constraints_checked": True,
            "schema_valid": False,
            "errors": [],
            "warnings": [],
        },
    }

    # Populate dynamic output_contract fields if case_data specifies them and they map cleanly
    if case_data is not None:
        contract = case_data.get("output_contract")
        if isinstance(contract, dict):
            req_fields = contract.get("required") if isinstance(contract.get("required"), list) else list(contract.keys())
            alias_map = {
                "selected_plan": experimental_plan,
                "plan": experimental_plan,
                "plans": opt["candidate_plans"],
                "candidates": opt["candidate_plans"],
                "risks": result["basis_and_risks"],
                "confirmations": confirmations,
            }
            for f in req_fields:
                if f not in result and f in alias_map:
                    result[f] = alias_map[f]

    val = validate_result(result, case_data=case_data)
    sel_rep = val.get("candidate_reports", {}).get(selected_id, {})
    sel_warnings = list(sel_rep.get("warnings", []))
    combined_warnings = list(dict.fromkeys(list(val["warnings"]) + sel_warnings))
    for w in sel_warnings:
        if w not in result["uncertainty"]["conclusion_scope_limits"]:
            result["uncertainty"]["conclusion_scope_limits"].append(w)

    result["validation_summary"] = {
        "arithmetic_verified": True,
        "constraints_checked": True,
        "schema_valid": val["valid"],
        "errors": val["errors"],
        "warnings": combined_warnings,
    }
    return result


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Experimental Plan Generator & Optimizer CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pwr = sub.add_parser("power", help="Compute statistical power or required sample size")
    p_pwr.add_argument("--design", required=True, choices=["two_sample_t", "paired_t", "one_way_anova", "two_proportion"])
    p_pwr.add_argument("--effect-size", type=float, required=True)
    p_pwr.add_argument("--n", type=int, default=None, help="Replicates per group (if omitted, computes required n)")
    p_pwr.add_argument("--groups", type=int, default=2)
    p_pwr.add_argument("--alpha", type=float, default=0.05)
    p_pwr.add_argument("--target-power", type=float, default=0.80)
    p_pwr.add_argument("--p-baseline", type=float, default=None)

    p_opt = sub.add_parser("optimize", help="Generate and optimize 3 versioned candidate plans from spec JSON")
    p_opt.add_argument("--spec", required=True, help="Normalized input specification JSON")
    p_opt.add_argument("--out", required=True, help="Output result JSON path")
    p_opt.add_argument("--case", default=None, help="Optional original /input/case.json for output_contract checks")

    p_chk = sub.add_parser("check", help="Check constraints, arithmetic, controls, and statistics on result JSON")
    p_chk.add_argument("--result", required=True)
    p_chk.add_argument("--spec", default=None)

    p_val = sub.add_parser("validate", help="Validate result JSON against canonical and dynamic output contracts")
    p_val.add_argument("--result", required=True)
    p_val.add_argument("--case", default=None)

    p_aud = sub.add_parser("package-audit", help="Audit Skill package directory for UTF-8, hygiene, and size limits")
    p_aud.add_argument("--dir", default=str(_ROOT))

    args = parser.parse_args(argv)

    try:
        if args.cmd == "power":
            if args.n is not None:
                res = compute_power(
                    design_type=args.design,
                    n_per_group=args.n,
                    effect_size=args.effect_size,
                    alpha=args.alpha,
                    n_groups=args.groups,
                    p_baseline=args.p_baseline,
                )
            else:
                res = required_n_per_group(
                    design_type=args.design,
                    effect_size=args.effect_size,
                    target_power=args.target_power,
                    alpha=args.alpha,
                    n_groups=args.groups,
                    p_baseline=args.p_baseline,
                )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "optimize":
            spec = _load_json(args.spec)
            case_data = _load_json(args.case) if args.case else None
            res = build_result_from_spec(spec, case_data=case_data)
            _write_json(args.out, res)
            print(json.dumps({
                "case_id": res["case_id"],
                "status": res["status"],
                "selected_version_id": res["experimental_plan"]["selected_version_id"],
                "schema_valid": res["validation_summary"]["schema_valid"],
                "errors": res["validation_summary"]["errors"],
                "warnings": res["validation_summary"]["warnings"],
            }, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "check":
            res_data = _load_json(args.result)
            spec_data = _load_json(args.spec) if args.spec else {}
            chk = check_full_plan(res_data, constraints=spec_data.get("constraints"))
            print(json.dumps(chk, ensure_ascii=False, indent=2))
            return 0 if chk["valid"] else 2

        if args.cmd == "validate":
            res_data = _load_json(args.result)
            case_data = _load_json(args.case) if args.case else None
            val = validate_result(res_data, case_data=case_data)
            print(json.dumps(val, ensure_ascii=False, indent=2))
            return 0 if val["valid"] else 2

        if args.cmd == "package-audit":
            aud = audit_package(args.dir)
            print(json.dumps(aud, ensure_ascii=False, indent=2))
            return 0 if aud["valid"] else 2

    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
