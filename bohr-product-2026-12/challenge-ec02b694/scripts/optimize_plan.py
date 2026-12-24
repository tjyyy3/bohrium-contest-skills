#!/usr/bin/env python3
"""Run deterministic constrained experimental parameter optimization, satisfy dynamic
output_contract fields, emit /app/output/result.json + /app/output/optimization_plan.md,
and execute the built-in validation gate.
"""

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core_optimizer import run_constrained_optimization  # noqa: E402
from inspect_case import extract_output_contract, infer_case_id  # noqa: E402
from validate_output import validate_result  # noqa: E402


PLANNING_DISCLAIMERS = [
    "Prospective resource, reagent price, machine hourly rate, and booking-block figures reflect organizer planning contracts, not live vendor quotes or confirmed laboratory reservations.",
    "Safety, ethics, equipment calibration, and facility access items are pre-execution expert confirmation gates, not granted laboratory or institutional safety approvals.",
    "Predicted response metrics for unexecuted candidate parameter combinations are prospective surrogate/model estimates with quantified uncertainty (is_measured=false), not measured future experimental outcomes.",
]


def _default_exception_playbooks() -> List[Dict[str, Any]]:
    return [
        {
            "condition": "constraint_conflict_or_infeasible",
            "trigger": "Any parameter effective_min > effective_max, empty discrete grid, or coupled constraints leave zero feasible points.",
            "action": "terminate_or_escalate_to_expert",
            "fallback": "Report exact Minimal Conflict Subset (IIS) and binding sources; do not silently relax safety or material limits.",
        },
        {
            "condition": "budget_or_booking_exceeded",
            "trigger": "Total prospective cost > max_budget, booked_machine_hours > max_machine_hours, or consumable qty > max_stock.",
            "action": "degrade_scope_or_request_contract_revision",
            "fallback": "Switch to conservative fallback batch reducing candidate points while preserving mandatory controls, or escalate for budget revision.",
        },
        {
            "condition": "missing_historical_or_spec_data",
            "trigger": "Missing historical response rows, missing units, or unextracted source document.",
            "action": "proceed_as_partial_screening_or_block",
            "fallback": "Avoid fabricating surrogate predictions; execute space-filling feasible screening first or block if hard bounds are unknown.",
        },
        {
            "condition": "conflicting_response_objectives",
            "trigger": "Increasing a parameter improves one response metric while degrading another.",
            "action": "pareto_tradeoff_selection",
            "fallback": "Present Pareto-optimal candidate plans with explicit trade-off deltas and confirm preference weights with investigator.",
        },
        {
            "condition": "equipment_fault_or_permission_denied",
            "trigger": "Instrument calibration drift, interlock trip, out-of-range alarm, or missing safety/booking sign-off.",
            "action": "halt_and_escalate",
            "fallback": "Suspend run, preserve control measurements and logs, and require instrument engineer/safety officer clearance before resuming.",
        },
    ]


def _strip_none_recursive(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_none_recursive(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_strip_none_recursive(v) for v in obj if v is not None]
    return obj


def _build_dynamic_contract_bindings(
    result: Dict[str, Any],
    required_fields: List[str],
    field_specs: Dict[str, Any],
    overrides: Dict[str, Any],
) -> None:
    """Populate every field required by case.json's dynamic output_contract cleanly."""
    exp_plan = result["experimental_plan"]
    rec_plan = exp_plan.get("recommended_plan")
    ev_risks = result["evidence_and_risks"]
    res_audit = result["resource_budget_audit"]

    recommended_params_list: List[Dict[str, Any]] = []
    if isinstance(rec_plan, dict):
        recommended_params_list = [
            {"point_id": pt["point_id"], "params": pt["params"], "feasible": pt["feasible"]}
            for pt in rec_plan.get("candidate_points") or []
        ]

    has_rec = isinstance(rec_plan, dict) and bool(rec_plan.get("version")) and bool(rec_plan.get("overall_feasible"))

    alias_map: Dict[str, Any] = {
        "case_id": result["case_id"],
        "status": result["status"],
        "summary": result["decision_summary"],
        "decision_summary": result["decision_summary"],
        "decision_rationale": result["decision_summary"],
        "rationale": result["decision_summary"],
        "recommended_plan": rec_plan if has_rec else {"status": result["status"], "overall_feasible": False, "reason": result["decision_summary"]},
        "selected_plan": rec_plan if has_rec else {"status": result["status"], "overall_feasible": False, "reason": result["decision_summary"]},
        "selected_plan_version": rec_plan["version"] if has_rec else "none_feasible",
        "recommended_plan_version": rec_plan["version"] if has_rec else "none_feasible",
        "recommended_parameters": recommended_params_list if recommended_params_list else exp_plan["parameter_domains"],
        "parameters": exp_plan["parameter_domains"],
        "parameter_domains": exp_plan["parameter_domains"],
        "feasible_domain": exp_plan["parameter_domains"],
        "feasible_ranges": exp_plan["parameter_domains"],
        "constraints": {
            "parameter_domains": exp_plan["parameter_domains"],
            "coupled_constraints": exp_plan["coupled_constraints"],
        },
        "responses": exp_plan["response_metrics"],
        "response_metrics": exp_plan["response_metrics"],
        "surrogate_models": ev_risks["surrogate_models"],
        "controls": exp_plan["controls"],
        "hypotheses": exp_plan["hypotheses"],
        "steps": exp_plan["protocol_steps"],
        "protocol_steps": exp_plan["protocol_steps"],
        "equipment_and_materials": exp_plan["equipment_and_materials"],
        "candidate_plans": result["candidate_plans_audit"],
        "versioned_plans": result["candidate_plans_audit"],
        "plan_comparison": result["candidate_plans_audit"],
        "pareto_frontier": [p for p in result["candidate_plans_audit"] if p.get("pareto_optimal")],
        "search_strategy": result["search_strategy"],
        "stopping_criteria": result["search_strategy"]["stopping_criteria"],
        "resource_budget": res_audit,
        "resource_audit": res_audit,
        "cost_breakdown": res_audit,
        "budget_audit": res_audit,
        "booking_plan": res_audit,
        "risks": ev_risks["risks_and_exceptions"],
        "risks_and_exceptions": ev_risks["risks_and_exceptions"],
        "exception_handling": result["exception_handling"],
        "infeasibility_diagnosis": result["exception_handling"]["infeasibility_conflicts"],
        "confirmations": result["confirmations_required"],
        "expert_confirmations": result["confirmations_required"],
        "confirmations_required": result["confirmations_required"],
        "sources": result["sources"],
        "evidence": ev_risks,
        "uncertainty": result["uncertainty"],
        "change_records": result["change_records"],
        "disclaimers": result["planning_disclaimers"],
        "planning_disclaimers": result["planning_disclaimers"],
    }

    # Apply explicit agent overrides first
    for k, v in (overrides or {}).items():
        if v is not None:
            result[k] = v

    for field in required_fields:
        if field in result and result[field] not in (None, "", [], {}):
            continue
        if field in alias_map and alias_map[field] not in (None, "", [], {}):
            result[field] = alias_map[field]
            continue
        # Substring fallback matching for bespoke field names
        fl = field.lower()
        matched = False
        for ak, av in alias_map.items():
            if av in (None, "", [], {}):
                continue
            if ak in fl or fl in ak:
                result[field] = av
                matched = True
                break
        if not matched:
            fspec = field_specs.get(field)
            expected_type = fspec.get("type") if isinstance(fspec, dict) else None
            if expected_type == "array":
                result[field] = [result["decision_summary"]]
            elif expected_type == "string":
                result[field] = result["decision_summary"]
            else:
                result[field] = {
                    "status": result["status"],
                    "summary": result["decision_summary"],
                    "note": f"Mapped from canonical constrained optimization result for contract field '{field}'.",
                }


def render_markdown_report(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append(f"# Constrained Experimental Parameter Optimization Plan: {result['case_id']}")
    lines.append("")
    lines.append(f"- **Status**: `{result['status']}`")
    lines.append(f"- **Decision Action**: `{result['decision_action']}`")
    lines.append(f"- **Summary**: {result['decision_summary']}")
    lines.append("")

    lines.append("## 1. Prospective Planning Disclaimers")
    for d in result["planning_disclaimers"]:
        lines.append(f"- {d}")
    lines.append("")

    lines.append("## 2. Parameter Feasible Domains")
    lines.append("| Parameter | Unit | Kind | Effective Min | Effective Max | Step | Feasible |")
    lines.append("|---|---|---|---:|---:|---:|---|")
    for p in result["experimental_plan"]["parameter_domains"]:
        lines.append(
            f"| `{p['name']}` | {p['unit'] or '-'} | {p['kind']} | "
            f"{p.get('effective_min', '-')} | {p.get('effective_max', '-')} | "
            f"{p.get('step', '-')} | {p['feasible']} |"
        )
    lines.append("")

    lines.append("## 3. Versioned Candidate Plans Comparison")
    lines.append("| Version | Name | Param Feasible | Budget Feasible | Overall | Pareto | Points | Runs | Booked Hours | Total Cost | Best Utility |")
    lines.append("|---|---|---|---|---|---|---:|---:|---:|---:|---:|")
    for ap in result["candidate_plans_audit"]:
        ra = ap["resource_audit"]
        cost_str = f"{ra['cost_breakdown']['total_cost']} {ra['currency']}"
        util_str = str(ap["best_predicted_utility"]) if ap["has_empirical_predictions"] else "unmeasured"
        lines.append(
            f"| `{ap['version']}` | {ap['name']} | {ap['parameter_domain_feasible']} | "
            f"{ap['resource_contract_feasible']} | {ap['overall_feasible']} | {ap['pareto_optimal']} | "
            f"{ap['candidate_point_count']} | {ra['total_runs']} | {ra['booked_machine_hours']} | "
            f"{cost_str} | {util_str} |"
        )
    lines.append("")

    rec = result["experimental_plan"].get("recommended_plan")
    if isinstance(rec, dict) and rec.get("overall_feasible") and rec.get("version"):
        lines.append(f"## 4. Recommended Plan (`{rec['version']}`)")
        lines.append(f"- **Rationale**: {rec.get('rationale', '')}")
        ra = rec["resource_audit"]
        cb = ra["cost_breakdown"]
        lines.append(
            f"- **Prospective Resource Audit**: {ra['experimental_runs']} experimental + {ra['control_runs']} control = "
            f"{ra['total_runs']} total runs ({ra['total_batches']} batches, {ra['sessions_required']} session(s)), "
            f"booked `{ra['booked_machine_hours']} h`, total `{cb['total_cost']} {ra['currency']}` "
            f"(fixed={cb['fixed_setup_cost']}, machine={cb['machine_cost']}, run={cb['run_cost']}, "
            f"analysis={cb['analysis_cost']}, variable={cb['variable_param_cost']}, consumables={cb['consumable_cost']})."
        )
        lines.append("")
        lines.append("### Candidate Parameter Points")
        for pt in rec.get("candidate_points") or []:
            lines.append(f"- **`{pt['point_id']}`**: `{json.dumps(pt['params'], ensure_ascii=False)}` (feasible={pt['feasible']})")
            for rname, pred in (pt.get("predicted_responses") or {}).items():
                if "predicted_mean" in pred:
                    lines.append(
                        f"  - `{rname}` (prospective, unmeasured): mean={pred['predicted_mean']} {pred['unit']}, "
                        f"std={pred['predicted_std']}, 95% CI=[{pred['ci95_low']}, {pred['ci95_high']}], "
                        f"extrapolation={pred['extrapolation']}"
                    )
                else:
                    lines.append(f"  - `{rname}`: {pred.get('prediction_status')}")
        lines.append("")
    else:
        lines.append("## 4. Infeasibility Diagnosis (No Executable Plan)")
        for conf in result["exception_handling"]["infeasibility_conflicts"]:
            lines.append(f"- `{conf.get('conflict_id', 'conflict')}`: {conf.get('message', '')}")
        lines.append("")

    lines.append("## 5. Search Strategy & Stopping Criteria")
    ss = result["search_strategy"]
    lines.append(f"- **Method**: `{ss['selected_method']}` — {ss['selection_rationale']}")
    lines.append(f"- **Update Rule**: {ss['update_rule']}")
    for sc in ss["stopping_criteria"]:
        lines.append(f"- Stop when: {sc}")
    lines.append("")

    lines.append("## 6. Confirmations Required Before Execution")
    for c in result["confirmations_required"]:
        lines.append(f"- [{c.get('category', 'general')}] ({c.get('status', 'unconfirmed')}, blocking={c.get('blocking', True)}): {c.get('item', '')}")
    lines.append("")
    return "\n".join(lines)


def build_and_write_outputs(
    spec_path: Path,
    output_dir: Path,
    case_json_path: Optional[Path] = None,
) -> Dict[str, Any]:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    case_data: Dict[str, Any] = {}
    contract_info: Dict[str, Any] = spec.get("output_contract_detected") or {"required_fields": [], "field_specs": {}}
    if case_json_path and case_json_path.is_file():
        try:
            parsed = json.loads(case_json_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                case_data = parsed
                contract_info = extract_output_contract(case_data)
        except Exception:
            pass

    case_id = str(spec.get("case_id") or (infer_case_id(case_data, case_json_path.parent) if case_json_path else "unknown_case"))
    opt = run_constrained_optimization(spec)

    # Ensure sources and confirmations are always grounded and non-empty
    sources = list(spec.get("sources") or [])
    if not sources:
        sources = [{
            "source_id": "S_case_json",
            "file": str(case_json_path) if case_json_path else str(spec_path),
            "location": "full_file",
            "type": "case_contract",
            "summary": "Primary case input specification",
        }]

    confirmations = list(spec.get("confirmations_required") or [])
    if not confirmations:
        confirmations = [
            {
                "category": "safety",
                "item": "Verify equipment safety interlocks, material hazard limits, and SOP compliance with lab safety officer.",
                "status": "unconfirmed_requires_expert_signoff",
                "blocking": True,
            },
            {
                "category": "equipment_availability",
                "item": "Confirm actual instrument availability, calibration certificate, and facility booking confirmation.",
                "status": "unconfirmed_requires_expert_signoff",
                "blocking": True,
            },
        ]

    playbooks = list(spec.get("exception_playbooks") or []) or _default_exception_playbooks()

    rec_plan = opt["recommended_plan"]
    primary_resource_audit = (
        rec_plan["resource_audit"]
        if isinstance(rec_plan, dict)
        else (
            opt["audited_plans"][0]["resource_audit"]
            if opt["audited_plans"]
            else {"contract_basis": "organizer_prospective_planning_contract", "total_runs": 0, "within_resource_contract": False}
        )
    )

    uncertainty_block = {
        "surrogate_validation": opt["surrogate_models"],
        "extrapolation_risk": (
            f"{rec_plan['extrapolation_point_count']}/{rec_plan['candidate_point_count']} recommended point(s) lie outside historical bounding box."
            if isinstance(rec_plan, dict)
            else "No executable candidate plan selected."
        ),
        "data_gaps": opt["data_gaps"],
        "epistemic_limits": [
            "All predicted responses are prospective surrogate/model estimates (is_measured=false) until executed in the lab.",
            "Prospective resource/pricing/booking contract figures require confirmation against live facility schedules and vendor quotes.",
        ],
    }

    param_domains_clean = [
        _strip_none_recursive({
            "name": p["name"],
            "display_name": p["display_name"],
            "unit": p["unit"],
            "kind": p["kind"],
            "effective_min": p["effective_min"],
            "effective_max": p["effective_max"],
            "step": p["step"],
            "allowed_values": p["allowed_values"],
            "binding_min": p["binding_min"],
            "binding_max": p["binding_max"],
            "feasible": p["feasible"],
            "source_ids": p["source_ids"],
        })
        for p in opt["domain_analysis"]["parameters"]
    ]

    result: Dict[str, Any] = {
        "case_id": case_id,
        "title": str(spec.get("title") or f"Constrained Parameter Optimization: {case_id}"),
        "status": opt["status"],
        "decision_action": opt["decision_action"],
        "decision_summary": opt["decision_summary"],
        "planning_disclaimers": PLANNING_DISCLAIMERS,
        "experimental_plan": {
            "research_goal": str(spec.get("research_goal") or ""),
            "hypotheses": list(spec.get("hypotheses") or []),
            "parameter_domains": param_domains_clean,
            "coupled_constraints": list(spec.get("coupled_constraints") or []),
            "response_metrics": list(spec.get("responses") or []),
            "controls": list(spec.get("controls") or []),
            "equipment_and_materials": dict(spec.get("equipment_and_materials") or {"equipment": [], "materials": []}),
            "protocol_steps": list(spec.get("protocol_steps") or []),
            "recommended_plan": rec_plan if isinstance(rec_plan, dict) else {"status": opt["status"], "overall_feasible": False, "candidate_points": []},
            "interpretation_and_stopping_criteria": opt["search_strategy"]["stopping_criteria"],
        },
        "candidate_plans_audit": opt["audited_plans"],
        "search_strategy": opt["search_strategy"],
        "resource_budget_audit": primary_resource_audit,
        "evidence_and_risks": {
            "sources": sources,
            "surrogate_models": opt["surrogate_models"],
            "objective_conflicts": opt["objective_conflicts"],
            "feasible_grid_summary": {
                "grid_points_evaluated": opt["grid_evaluated"],
                "feasible_grid_points": opt["feasible_grid_size"],
            },
            "risks_and_exceptions": {
                "infeasibility_conflicts": opt["infeasibility_conflicts"],
                "data_gaps": opt["data_gaps"],
                "exception_playbooks": playbooks,
            },
        },
        "exception_handling": {
            "infeasibility_conflicts": opt["infeasibility_conflicts"],
            "objective_conflicts": opt["objective_conflicts"],
            "data_gaps": opt["data_gaps"],
            "playbooks": playbooks,
        },
        "confirmations_required": confirmations,
        "sources": sources,
        "uncertainty": uncertainty_block,
        "change_records": opt["change_records"] or [
            {"version": "v0", "action": "audit_only", "summary": opt["decision_summary"]}
        ],
    }

    _build_dynamic_contract_bindings(
        result,
        list(contract_info.get("required_fields") or []),
        dict(contract_info.get("field_specs") or {}),
        dict(spec.get("output_overrides") or {}),
    )

    result = _strip_none_recursive(result)

    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / "result.json"
    result_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    md_path = output_dir / "optimization_plan.md"
    md_path.write_text(render_markdown_report(result), encoding="utf-8")

    val_report = validate_result(result_path, case_json_path=case_json_path, spec_path=spec_path)
    return {
        "result_path": str(result_path),
        "report_path": str(md_path),
        "status": result["status"],
        "recommended_version": rec_plan["version"] if isinstance(rec_plan, dict) else None,
        "validation": val_report,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run constrained optimization and validate output.")
    parser.add_argument("--spec", default="/app/work/optimization_spec.json", help="Path to grounded optimization_spec.json")
    parser.add_argument("--case-json", default="/input/case.json", help="Path to input case.json")
    parser.add_argument("--output-dir", default="/app/output", help="Output directory for result.json and optimization_plan.md")
    args = parser.parse_args(argv)

    case_path = Path(args.case_json) if args.case_json else None
    summary = build_and_write_outputs(Path(args.spec), Path(args.output_dir), case_json_path=case_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["validation"]["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
