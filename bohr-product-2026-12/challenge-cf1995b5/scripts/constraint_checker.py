"""Constraint, statistical-design, control-coverage, and arithmetic consistency checker."""

from __future__ import annotations

import math
import sys
from typing import Any, Dict, List

sys.dont_write_bytecode = True

from .protocol_optimizer import compute_budget, compute_schedule, evaluate_parameters


def check_controls(controls: List[Dict[str, Any]], n_conditions: int) -> Dict[str, Any]:
    """Audit control-group sufficiency and confounder-elimination rationale."""
    errors: List[str] = []
    warnings: List[str] = []

    if not controls:
        errors.append("Missing control groups: at least one explicit control is required.")
        return {"valid": False, "errors": errors, "warnings": warnings, "control_types": []}

    types = [str(c.get("control_type", "")).strip().lower() for c in controls]
    distinct_types = sorted(set(t for t in types if t))

    for idx, c in enumerate(controls):
        cid = c.get("control_id", f"C{idx+1}")
        if not str(c.get("confounder_ruled_out", "")).strip():
            errors.append(f"Control {cid} does not specify confounder_ruled_out.")
        if not str(c.get("expected_readout", "")).strip():
            warnings.append(f"Control {cid} is missing expected_readout.")
        n_runs = c.get("n_runs", 0)
        if not isinstance(n_runs, int) or n_runs < 1:
            errors.append(f"Control {cid} must have integer n_runs >= 1, got {n_runs!r}.")

    if n_conditions >= 2 and len(distinct_types) == 1 and distinct_types[0] == "blank":
        warnings.append(
            "Only a 'blank' control is present; consider adding a positive/reference-benchmark or vehicle/negative control to separate assay failure from true null effect."
        )

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "control_types": distinct_types,
    }


def check_variables_and_hypotheses(plan: Dict[str, Any]) -> Dict[str, Any]:
    """Verify falsifiable hypotheses and operationalized variables."""
    errors: List[str] = []
    warnings: List[str] = []

    hypotheses = plan.get("hypotheses") or []
    if not hypotheses:
        errors.append("No testable hypotheses defined.")
    for idx, h in enumerate(hypotheses):
        hid = h.get("id", f"H{idx+1}")
        if not str(h.get("null_hypothesis", "")).strip():
            errors.append(f"Hypothesis {hid} lacks null_hypothesis (H0).")
        if not str(h.get("decision_rule", "")).strip():
            errors.append(f"Hypothesis {hid} lacks quantitative decision_rule.")

    variables = plan.get("variables") or []
    if not variables:
        errors.append("No variables defined.")
        return {"valid": False, "errors": errors, "warnings": warnings}

    roles = {str(v.get("role", "")).strip().lower() for v in variables}
    if "independent" not in roles:
        errors.append("Variables must include at least one 'independent' variable.")
    if "dependent" not in roles:
        errors.append("Variables must include at least one 'dependent' variable.")
    if "confounder" not in roles:
        warnings.append("No explicit 'confounder' variable recorded; verify potential nuisance factors.")

    for idx, v in enumerate(variables):
        vname = v.get("name", f"var_{idx+1}")
        if not str(v.get("operational_definition", "")).strip():
            errors.append(f"Variable {vname} lacks operational_definition.")
        if not str(v.get("measurement_method", "")).strip():
            errors.append(f"Variable {vname} lacks measurement_method.")
        if v.get("role") in ("independent", "dependent") and not str(v.get("unit", "")).strip():
            warnings.append(f"Variable {vname} ({v.get('role')}) lacks unit.")

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


def check_candidate_plan(candidate: Dict[str, Any], constraints: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Independently re-verify arithmetic, domains, controls, statistics, and safety for one candidate."""
    constraints = constraints or {}
    errors: List[str] = []
    warnings: List[str] = []

    controls = candidate.get("controls") or []
    n_cond = int(candidate.get("n_conditions", 0))
    n_rep = int(candidate.get("n_replicates", 0))
    if n_cond < 1 or n_rep < 1:
        errors.append(f"n_conditions ({n_cond}) and n_replicates ({n_rep}) must be >= 1.")
        return {"valid": False, "errors": errors, "warnings": warnings}

    ctrl_chk = check_controls(controls, n_cond)
    errors.extend(ctrl_chk["errors"])
    warnings.extend(ctrl_chk["warnings"])

    param_eval = evaluate_parameters(candidate.get("parameters") or [])
    if not param_eval["valid"]:
        errors.extend(e["message"] for e in param_eval["errors"])
    warnings.extend(w["message"] for w in param_eval["warnings"])

    # Independent arithmetic re-check
    budget = candidate.get("budget_summary") or {}
    schedule = candidate.get("schedule_summary") or {}
    qc_runs = int(budget.get("qc_runs", constraints.get("qc_runs", 0)))
    control_runs = sum(int(c.get("n_runs", 1)) for c in controls)
    expected_total_runs = n_cond * n_rep + control_runs + qc_runs

    if budget.get("total_runs") != expected_total_runs:
        errors.append(
            f"total_runs mismatch: reported {budget.get('total_runs')} vs expected {expected_total_runs}"
        )

    # Recompute schedule & budget if steps/equipment/materials are attached
    if candidate.get("steps") and candidate.get("equipment") is not None:
        re_sched = compute_schedule(
            steps=candidate["steps"],
            equipment=candidate["equipment"],
            total_runs=expected_total_runs,
            time_window_hours=constraints.get("time_window_hours", schedule.get("time_window_hours")),
            parallel_capacity=int(constraints.get("parallel_capacity", 1)),
        )
        if abs(re_sched["critical_path_hours"] - float(schedule.get("critical_path_hours", -1.0))) > 1e-5:
            errors.append(
                f"critical_path_hours mismatch: reported {schedule.get('critical_path_hours')} vs recomputed {re_sched['critical_path_hours']}"
            )
        if not re_sched["within_time_window"]:
            errors.append(
                f"Critical path {re_sched['critical_path_hours']:.2f} h exceeds time window {re_sched['time_window_hours']}"
            )
        if not re_sched["booking_feasible"]:
            errors.extend(re_sched["booking_conflicts"])

        if candidate.get("materials") is not None:
            fixed_costs = constraints.get("fixed_costs")
            if fixed_costs is None:
                fixed_costs = budget.get("fixed_costs")
            if fixed_costs is None and budget.get("fixed_setup_cost", 0.0):
                fixed_costs = [{"name": "fixed_setup_cost", "amount": float(budget["fixed_setup_cost"])}]
            re_budget = compute_budget(
                equipment=candidate["equipment"],
                schedule=re_sched,
                materials=candidate["materials"],
                n_conditions=n_cond,
                n_replicates=n_rep,
                control_runs=control_runs,
                qc_runs=qc_runs,
                fixed_costs=fixed_costs or [],
                budget_cap=constraints.get("budget_cap", budget.get("budget_cap")),
                currency=str(budget.get("currency", constraints.get("currency", "USD"))),
            )
            if abs(re_budget["total_estimated_cost"] - float(budget.get("total_estimated_cost", -1.0))) > 1e-4:
                errors.append(
                    f"total_estimated_cost mismatch: reported {budget.get('total_estimated_cost')} vs recomputed {re_budget['total_estimated_cost']}"
                )
            if not re_budget["within_budget"]:
                errors.append(
                    f"Estimated cost {re_budget['total_estimated_cost']:.2f} exceeds budget_cap {re_budget['budget_cap']}"
                )
            if not re_budget["stock_feasible"]:
                errors.extend(re_budget["stock_conflicts"])
    else:
        eq_c = float(budget.get("equipment_cost", 0.0))
        mat_c = float(budget.get("material_cost", 0.0))
        fix_c = float(budget.get("fixed_setup_cost", 0.0))
        tot_c = float(budget.get("total_estimated_cost", -1.0))
        if not (math.isfinite(eq_c) and math.isfinite(mat_c) and math.isfinite(fix_c) and math.isfinite(tot_c)):
            errors.append("Non-finite budget component detected.")
        elif abs((eq_c + mat_c + fix_c) - tot_c) > 1e-4:
            errors.append(f"Cost sum mismatch: {eq_c} + {mat_c} + {fix_c} != {tot_c}")

    # Statistical design checks
    stat = candidate.get("statistical_design") or {}
    if n_rep < 3:
        warnings.append(
            f"Low replicate count (n={n_rep} < 3); restrict conclusions to exploratory/pilot claims."
        )
    if stat.get("achieved_power") is not None and float(stat["achieved_power"]) < 0.80:
        warnings.append(
            f"Statistical power {float(stat['achieved_power']):.3f} < 0.80; MDE={stat.get('mde_at_80pct_power')}."
        )
    if not str(stat.get("randomization", "")).strip():
        errors.append("statistical_design must specify randomization / run-order blocking.")

    return {
        "valid": len(errors) == 0,
        "unsafe": param_eval["unsafe"],
        "errors": errors,
        "warnings": warnings,
    }


def check_full_plan(result: Dict[str, Any], constraints: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Run comprehensive scientific, statistical, resource, and risk checks on a full plan result."""
    errors: List[str] = []
    warnings: List[str] = []

    exp_plan = result.get("experimental_plan") or {}
    vh = check_variables_and_hypotheses(exp_plan)
    errors.extend(vh["errors"])
    warnings.extend(vh["warnings"])

    basis_risks = result.get("basis_and_risks") or {}
    fms = basis_risks.get("failure_modes") or []
    if not fms:
        errors.append("basis_and_risks.failure_modes must define at least one concrete failure mode.")
    for idx, fm in enumerate(fms):
        rid = fm.get("risk_id", f"R{idx+1}")
        if not str(fm.get("observable_trigger", "")).strip():
            errors.append(f"Failure mode {rid} lacks observable_trigger.")
        if not str(fm.get("stop_loss_threshold", "")).strip():
            errors.append(f"Failure mode {rid} lacks stop_loss_threshold.")
        if not str(fm.get("fallback_path", "")).strip():
            errors.append(f"Failure mode {rid} lacks fallback_path.")

    candidates = result.get("candidate_plans") or []
    if len(candidates) < 3:
        errors.append(f"Expected 3 versioned candidate_plans, found {len(candidates)}.")

    cand_reports: Dict[str, Any] = {}
    for c in candidates:
        vid = str(c.get("version_id", "unknown"))
        rep = check_candidate_plan(c, constraints=constraints)
        cand_reports[vid] = rep
        if vid == exp_plan.get("selected_version_id") and not rep["valid"] and result.get("status") == "complete":
            errors.append(f"Selected plan {vid} failed constraint/arithmetic checks while status='complete'.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "candidate_reports": cand_reports,
    }
