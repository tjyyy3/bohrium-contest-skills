"""Protocol builder and versioned candidate optimizer with real arithmetic.

Handles:
- Finite parameter domain & safety/equipment limit checks
- DAG + exclusive-equipment schedule & critical-path calculation
- Itemized equipment, reagent, consumable, and fixed-setup budget arithmetic
- Statistical power / replicate trade-offs
- 3 versioned candidate plans (v1 full reference, v2 resource-optimized, v3 contingency)
  and explicit change_records documenting rationale & conclusion-scope impact.
"""

from __future__ import annotations

import copy
import math
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

from .stats_power import compute_power, required_n_per_group


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def evaluate_parameters(parameters: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Check every parameter against finite domains, equipment limits, and safety limits."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    unsafe_violations: List[Dict[str, Any]] = []
    checked: List[Dict[str, Any]] = []

    for idx, param in enumerate(parameters):
        name = str(param.get("name", f"param_{idx}")).strip()
        if not name:
            errors.append({"index": idx, "type": "missing_name", "message": "Parameter name is empty"})
            continue

        val = param.get("value")
        unit = str(param.get("unit", "")).strip()
        domain_type = str(param.get("domain_type", "")).strip()
        allowed = param.get("allowed_range_or_values")
        basis = str(param.get("source_basis", "")).strip()
        oor_action = str(param.get("out_of_range_action", "")).strip()

        item_status = "ok"
        if not unit:
            warnings.append({"parameter": name, "type": "missing_unit", "message": f"{name} is missing unit"})
        if not basis or basis.lower() in ("unknown", "unverified_assumption", "none"):
            warnings.append({
                "parameter": name,
                "type": "unverified_basis",
                "message": f"{name} relies on unverified basis ({basis or 'missing'})",
            })
        if not oor_action:
            warnings.append({
                "parameter": name,
                "type": "missing_out_of_range_action",
                "message": f"{name} lacks out_of_range_action",
            })

        # Domain check
        if domain_type == "discrete":
            if not isinstance(allowed, list) or len(allowed) == 0:
                errors.append({
                    "parameter": name,
                    "type": "invalid_domain",
                    "message": f"{name} has discrete domain_type without non-empty list",
                })
                item_status = "error"
            elif val not in allowed:
                errors.append({
                    "parameter": name,
                    "type": "domain_violation",
                    "message": f"{name}={val!r} not in allowed discrete values {allowed!r}",
                })
                item_status = "error"
        elif domain_type == "continuous_interval":
            if (
                not isinstance(allowed, (list, tuple))
                or len(allowed) != 2
                or not _is_finite_number(allowed[0])
                or not _is_finite_number(allowed[1])
                or float(allowed[0]) > float(allowed[1])
            ):
                errors.append({
                    "parameter": name,
                    "type": "invalid_domain",
                    "message": f"{name} requires [min, max] continuous interval, got {allowed!r}",
                })
                item_status = "error"
            elif not _is_finite_number(val):
                errors.append({
                    "parameter": name,
                    "type": "non_numeric_value",
                    "message": f"{name} requires finite numeric value, got {val!r}",
                })
                item_status = "error"
            else:
                v = float(val)
                if v < float(allowed[0]) or v > float(allowed[1]):
                    errors.append({
                        "parameter": name,
                        "type": "domain_violation",
                        "message": f"{name}={v} outside allowed interval [{allowed[0]}, {allowed[1]}]",
                    })
                    item_status = "error"
        else:
            errors.append({
                "parameter": name,
                "type": "invalid_domain_type",
                "message": f"{name} has unsupported domain_type {domain_type!r}",
            })
            item_status = "error"

        # Numeric equipment & safety limit checks
        if _is_finite_number(val):
            v = float(val)
            eq_lim = param.get("equipment_limit")
            if isinstance(eq_lim, (list, tuple)) and len(eq_lim) == 2 and all(_is_finite_number(x) for x in eq_lim):
                if v < float(eq_lim[0]) or v > float(eq_lim[1]):
                    errors.append({
                        "parameter": name,
                        "type": "equipment_limit_violation",
                        "message": f"{name}={v} {unit} outside equipment limit [{eq_lim[0]}, {eq_lim[1]}]",
                    })
                    item_status = "error"

            saf_lim = param.get("safety_limit")
            if isinstance(saf_lim, (list, tuple)) and len(saf_lim) == 2 and all(_is_finite_number(x) for x in saf_lim):
                if v < float(saf_lim[0]) or v > float(saf_lim[1]):
                    violation = {
                        "parameter": name,
                        "type": "safety_violation",
                        "message": f"UNSAFE: {name}={v} {unit} outside safety limit [{saf_lim[0]}, {saf_lim[1]}]",
                    }
                    unsafe_violations.append(violation)
                    errors.append(violation)
                    item_status = "unsafe"
            elif isinstance(saf_lim, dict):
                s_min = saf_lim.get("min")
                s_max = saf_lim.get("max")
                if _is_finite_number(s_min) and v < float(s_min):
                    violation = {
                        "parameter": name,
                        "type": "safety_violation",
                        "message": f"UNSAFE: {name}={v} {unit} below safety min {s_min}",
                    }
                    unsafe_violations.append(violation)
                    errors.append(violation)
                    item_status = "unsafe"
                if _is_finite_number(s_max) and v > float(s_max):
                    violation = {
                        "parameter": name,
                        "type": "safety_violation",
                        "message": f"UNSAFE: {name}={v} {unit} above safety max {s_max}",
                    }
                    unsafe_violations.append(violation)
                    errors.append(violation)
                    item_status = "unsafe"

        checked.append({"name": name, "value": val, "unit": unit, "status": item_status})

    return {
        "valid": len(errors) == 0,
        "unsafe": len(unsafe_violations) > 0,
        "errors": errors,
        "unsafe_violations": unsafe_violations,
        "warnings": warnings,
        "checked_parameters": checked,
    }


def compute_schedule(
    steps: List[Dict[str, Any]],
    equipment: List[Dict[str, Any]],
    total_runs: int,
    time_window_hours: Optional[float] = None,
    parallel_capacity: int = 1,
) -> Dict[str, Any]:
    """Compute exact DAG critical path, serialized exclusive-equipment contention, and machine hours.

    Steps may specify `scale_with_runs: bool` (default False for setup/prep, or True when a step
    repeats per run). If `parallel_capacity > 1` on an exclusive instrument or batch step, batching
    is computed via `math.ceil(total_runs / batch_size)`.
    """
    if not steps:
        raise ValueError("steps must not be empty")
    if total_runs < 1:
        raise ValueError(f"total_runs must be >= 1, got {total_runs}")

    eq_map: Dict[str, Dict[str, Any]] = {str(e["equipment_id"]): e for e in equipment if "equipment_id" in e}
    step_map: Dict[str, Dict[str, Any]] = {}
    for s in steps:
        sid = str(s.get("step_id", "")).strip()
        if not sid:
            raise ValueError("Every step must define non-empty step_id")
        if sid in step_map:
            raise ValueError(f"Duplicate step_id {sid!r}")
        dur = s.get("duration_min")
        if not _is_finite_number(dur) or float(dur) <= 0.0:
            raise ValueError(f"Step {sid} duration_min must be > 0, got {dur!r}")
        step_map[sid] = s

    # Topological sort (Kahn) to verify DAG and find dependency critical path
    indegree: Dict[str, int] = {sid: 0 for sid in step_map}
    adj: Dict[str, List[str]] = {sid: [] for sid in step_map}
    for sid, s in step_map.items():
        deps = s.get("depends_on") or []
        for dep in deps:
            if dep not in step_map:
                raise ValueError(f"Step {sid} depends on unknown step_id {dep!r}")
            adj[dep].append(sid)
            indegree[sid] += 1

    queue = [sid for sid, deg in indegree.items() if deg == 0]
    topo: List[str] = []
    while queue:
        cur = queue.pop(0)
        topo.append(cur)
        for nxt in adj[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if len(topo) != len(step_map):
        raise ValueError("Step dependency graph contains a cycle")

    # Compute effective duration (minutes) for each step
    eff_dur_min: Dict[str, float] = {}
    for sid in topo:
        s = step_map[sid]
        base_min = float(s["duration_min"])
        if s.get("scale_with_runs", False):
            batch_cap = int(s.get("batch_size", parallel_capacity))
            batch_cap = max(1, batch_cap)
            n_batches = math.ceil(total_runs / batch_cap)
            eff_dur_min[sid] = base_min * n_batches
        else:
            eff_dur_min[sid] = base_min

    # Earliest start/finish respecting DAG
    es: Dict[str, float] = {}
    ef: Dict[str, float] = {}
    for sid in topo:
        deps = step_map[sid].get("depends_on") or []
        start = max((ef[d] for d in deps), default=0.0)
        es[sid] = start
        ef[sid] = start + eff_dur_min[sid]

    # Enforce exclusive-equipment serialization if steps share an exclusive instrument concurrently
    eq_busy_until: Dict[str, float] = {eid: 0.0 for eid in eq_map}
    # Sort by topological earliest start, then step_id for determinism
    ordered = sorted(topo, key=lambda sid: (es[sid], sid))
    res_es: Dict[str, float] = {}
    res_ef: Dict[str, float] = {}
    eq_active_min: Dict[str, float] = {eid: 0.0 for eid in eq_map}

    for sid in ordered:
        s = step_map[sid]
        deps = s.get("depends_on") or []
        dep_ready = max((res_ef[d] for d in deps), default=0.0)
        eq_ids = s.get("equipment_ids") or []
        exclusive_eq = [
            eid for eid in eq_ids if eid in eq_map and eq_map[eid].get("exclusive", True)
        ]
        eq_ready = max((eq_busy_until[eid] for eid in exclusive_eq), default=0.0)
        start = max(dep_ready, eq_ready)
        finish = start + eff_dur_min[sid]
        res_es[sid] = start
        res_ef[sid] = finish
        for eid in eq_ids:
            if eid in eq_active_min:
                eq_active_min[eid] += eff_dur_min[sid]
            if eid in eq_busy_until and eq_map[eid].get("exclusive", True):
                eq_busy_until[eid] = finish

    total_sequential_hours = sum(eff_dur_min.values()) / 60.0
    critical_path_hours = max(res_ef.values()) / 60.0

    # Machine hours & booking contract checks
    eq_booking_details: List[Dict[str, Any]] = []
    total_machine_hours = 0.0
    booking_conflicts: List[str] = []

    for eid, eq in eq_map.items():
        raw_hours = eq_active_min.get(eid, 0.0) / 60.0
        setup_hr = float(eq.get("setup_overhead_hours", 0.0))
        active_plus_setup = raw_hours + (setup_hr if raw_hours > 0.0 else 0.0)
        min_block = float(eq.get("min_booking_block_hours", 0.0))
        if active_plus_setup > 0.0 and min_block > 0.0:
            billable = math.ceil(active_plus_setup / min_block) * min_block
        else:
            billable = active_plus_setup
        total_machine_hours += billable

        available_hours = eq.get("available_hours")
        slot_ok = True
        if available_hours is not None:
            if not _is_finite_number(available_hours):
                raise ValueError(f"Equipment {eid} available_hours invalid: {available_hours!r}")
            if billable > float(available_hours) + 1e-9:
                slot_ok = False
                booking_conflicts.append(
                    f"Equipment {eid} requires {billable:.4f} h > available {float(available_hours):.4f} h"
                )
        if eq.get("available", True) is False and raw_hours > 0.0:
            slot_ok = False
            booking_conflicts.append(f"Equipment {eid} is marked unavailable (available=false)")

        eq_booking_details.append({
            "equipment_id": eid,
            "model": eq.get("model", eid),
            "active_hours": float(raw_hours),
            "billable_hours": float(billable),
            "available_hours": float(available_hours) if available_hours is not None else None,
            "slot_feasible": slot_ok,
        })

    within_time_window = True
    if time_window_hours is not None:
        if not _is_finite_number(time_window_hours) or float(time_window_hours) <= 0.0:
            raise ValueError(f"time_window_hours must be > 0, got {time_window_hours!r}")
        within_time_window = critical_path_hours <= float(time_window_hours) + 1e-9

    return {
        "total_sequential_hours": float(total_sequential_hours),
        "critical_path_hours": float(critical_path_hours),
        "total_machine_hours": float(total_machine_hours),
        "time_window_hours": float(time_window_hours) if time_window_hours is not None else None,
        "within_time_window": bool(within_time_window),
        "booking_feasible": len(booking_conflicts) == 0,
        "booking_conflicts": booking_conflicts,
        "equipment_hours": eq_booking_details,
        "step_timeline_min": [
            {"step_id": sid, "start_min": float(res_es[sid]), "end_min": float(res_ef[sid])}
            for sid in ordered
        ],
    }


def compute_budget(
    equipment: List[Dict[str, Any]],
    schedule: Dict[str, Any],
    materials: List[Dict[str, Any]],
    n_conditions: int,
    n_replicates: int,
    control_runs: int,
    qc_runs: int = 0,
    fixed_costs: Optional[List[Dict[str, Any]]] = None,
    budget_cap: Optional[float] = None,
    currency: str = "USD",
) -> Dict[str, Any]:
    """Exact itemized budget arithmetic."""
    total_runs = n_conditions * n_replicates + control_runs + qc_runs
    if total_runs < 1:
        raise ValueError("total_runs must be >= 1")

    eq_map = {str(e["equipment_id"]): e for e in equipment if "equipment_id" in e}
    eq_hours_map = {d["equipment_id"]: d["billable_hours"] for d in schedule.get("equipment_hours", [])}

    equipment_cost = 0.0
    eq_line_items: List[Dict[str, Any]] = []
    for eid, eq in eq_map.items():
        hours = float(eq_hours_map.get(eid, 0.0))
        rate = float(eq.get("hourly_rate", 0.0))
        booking_fee = float(eq.get("booking_fee", 0.0)) if hours > 0.0 else 0.0
        cost = hours * rate + booking_fee
        equipment_cost += cost
        eq_line_items.append({
            "equipment_id": eid,
            "billable_hours": hours,
            "hourly_rate": rate,
            "booking_fee": booking_fee,
            "subtotal": float(cost),
        })

    material_cost = 0.0
    mat_line_items: List[Dict[str, Any]] = []
    stock_conflicts: List[str] = []
    for m in materials:
        mid = str(m.get("material_id", m.get("name", "unknown")))
        in_stock = m.get("in_stock", True)
        if not in_stock:
            stock_conflicts.append(f"Material {mid} is out of stock (in_stock=false)")
        model = str(m.get("pricing_model", "per_run")).lower()
        qty_per_unit = float(m.get("quantity_per_unit", 1.0))
        unit_price = float(m.get("unit_price", 0.0))
        pack_size = m.get("pack_size")

        if model == "per_run":
            raw_qty = qty_per_unit * total_runs
        elif model == "per_condition":
            raw_qty = qty_per_unit * n_conditions
        elif model == "per_batch":
            batch_sz = max(1, int(m.get("batch_size", 1)))
            raw_qty = qty_per_unit * math.ceil(total_runs / batch_sz)
        elif model == "fixed":
            raw_qty = qty_per_unit
        else:
            raise ValueError(f"Material {mid} has unsupported pricing_model {model!r}")

        if pack_size is not None and _is_finite_number(pack_size) and float(pack_size) > 0.0:
            ps = float(pack_size)
            billable_packs = math.ceil(raw_qty / ps)
            billable_qty = billable_packs * ps
            cost = billable_packs * unit_price if m.get("price_per_pack", False) else billable_qty * unit_price
        else:
            billable_qty = raw_qty
            cost = billable_qty * unit_price

        material_cost += cost
        mat_line_items.append({
            "material_id": mid,
            "pricing_model": model,
            "raw_quantity": float(raw_qty),
            "billable_quantity": float(billable_qty),
            "unit_price": unit_price,
            "subtotal": float(cost),
            "in_stock": bool(in_stock),
        })

    fixed_setup_cost = 0.0
    for fc in fixed_costs or []:
        fixed_setup_cost += float(fc.get("amount", 0.0))

    total_estimated_cost = equipment_cost + material_cost + fixed_setup_cost
    within_budget = True
    if budget_cap is not None:
        if not _is_finite_number(budget_cap) or float(budget_cap) < 0.0:
            raise ValueError(f"budget_cap must be >= 0, got {budget_cap!r}")
        within_budget = total_estimated_cost <= float(budget_cap) + 1e-9

    return {
        "n_conditions": int(n_conditions),
        "n_replicates": int(n_replicates),
        "control_runs": int(control_runs),
        "qc_runs": int(qc_runs),
        "total_runs": int(total_runs),
        "equipment_cost": float(equipment_cost),
        "material_cost": float(material_cost),
        "fixed_setup_cost": float(fixed_setup_cost),
        "fixed_costs": list(fixed_costs or []),
        "total_estimated_cost": float(total_estimated_cost),
        "budget_cap": float(budget_cap) if budget_cap is not None else None,
        "within_budget": bool(within_budget),
        "stock_feasible": len(stock_conflicts) == 0,
        "stock_conflicts": stock_conflicts,
        "currency": currency,
        "equipment_line_items": eq_line_items,
        "material_line_items": mat_line_items,
    }


def _evaluate_candidate(
    spec: Dict[str, Any],
    version_id: str,
    label: str,
    n_conditions: int,
    n_replicates: int,
    controls: List[Dict[str, Any]],
    parameters: List[Dict[str, Any]],
    equipment: List[Dict[str, Any]],
    materials: List[Dict[str, Any]],
    steps: List[Dict[str, Any]],
    conclusion_scope: str,
    tradeoff_summary: str,
) -> Dict[str, Any]:
    """Evaluate one candidate plan completely with real arithmetic."""
    constraints = spec.get("constraints", {})
    stat_cfg = spec.get("statistical_goal", {})
    budget_cap = constraints.get("budget_cap")
    time_window = constraints.get("time_window_hours")
    currency = str(constraints.get("currency", "USD"))
    qc_runs = int(constraints.get("qc_runs", 0))
    fixed_costs = constraints.get("fixed_costs", [])

    control_runs = sum(int(c.get("n_runs", 1)) for c in controls)
    total_runs = n_conditions * n_replicates + control_runs + qc_runs

    param_eval = evaluate_parameters(parameters)
    schedule = compute_schedule(
        steps=steps,
        equipment=equipment,
        total_runs=total_runs,
        time_window_hours=time_window,
        parallel_capacity=int(constraints.get("parallel_capacity", 1)),
    )
    budget = compute_budget(
        equipment=equipment,
        schedule=schedule,
        materials=materials,
        n_conditions=n_conditions,
        n_replicates=n_replicates,
        control_runs=control_runs,
        qc_runs=qc_runs,
        fixed_costs=fixed_costs,
        budget_cap=budget_cap,
        currency=currency,
    )

    design_type = str(stat_cfg.get("design_type", "one_way_anova" if n_conditions > 2 else "two_sample_t"))
    alpha = float(stat_cfg.get("alpha", 0.05))
    effect_size = float(stat_cfg.get("target_effect_size", 0.8))
    if n_replicates >= 2:
        stat = compute_power(
            design_type=design_type,
            n_per_group=n_replicates,
            effect_size=effect_size,
            alpha=alpha,
            n_groups=max(2, n_conditions),
            two_sided=bool(stat_cfg.get("two_sided", True)),
            p_baseline=stat_cfg.get("p_baseline"),
        )
    else:
        stat = {
            "design_type": design_type,
            "n_per_group": n_replicates,
            "n_groups": max(2, n_conditions),
            "degrees_of_freedom": 0,
            "alpha": alpha,
            "two_sided": bool(stat_cfg.get("two_sided", True)),
            "effect_size_metric": "cohens_d",
            "effect_size": effect_size,
            "achieved_power": 0.0,
            "mde_at_80pct_power": 999.0,
            "is_power_adequate": False,
        }
    stat["n_conditions"] = int(n_conditions)
    stat["replicates_per_condition"] = int(n_replicates)
    stat["control_runs"] = int(control_runs)
    stat["qc_runs"] = int(qc_runs)
    stat["total_runs"] = int(total_runs)
    stat["randomization"] = str(stat_cfg.get("randomization", "Randomized complete block run order"))

    infeasibility_reasons: List[str] = []
    if not param_eval["valid"]:
        infeasibility_reasons.extend(e["message"] for e in param_eval["errors"])
    if not budget["within_budget"]:
        infeasibility_reasons.append(
            f"Estimated cost {budget['total_estimated_cost']:.2f} {currency} exceeds budget_cap {float(budget_cap):.2f} {currency}"
        )
    if not schedule["within_time_window"]:
        infeasibility_reasons.append(
            f"Critical path {schedule['critical_path_hours']:.2f} h exceeds time_window_hours {float(time_window):.2f} h"
        )
    if not schedule["booking_feasible"]:
        infeasibility_reasons.extend(schedule["booking_conflicts"])
    if not budget["stock_feasible"]:
        infeasibility_reasons.extend(budget["stock_conflicts"])
    if len(controls) == 0:
        infeasibility_reasons.append("No control groups defined")

    feasible = len(infeasibility_reasons) == 0
    return {
        "version_id": version_id,
        "label": label,
        "feasible": feasible,
        "unsafe": param_eval["unsafe"],
        "infeasibility_reasons": infeasibility_reasons,
        "n_conditions": int(n_conditions),
        "n_replicates": int(n_replicates),
        "controls": controls,
        "parameters": parameters,
        "equipment": equipment,
        "materials": materials,
        "steps": steps,
        "parameter_evaluation": param_eval,
        "schedule_summary": schedule,
        "budget_summary": budget,
        "statistical_design": stat,
        "conclusion_scope": conclusion_scope,
        "tradeoff_summary": tradeoff_summary,
    }


def _apply_substitutes(
    equipment: List[Dict[str, Any]],
    materials: List[Dict[str, Any]],
    steps: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """Switch out-of-stock/unavailable or expensive replaceable items to approved substitutes and remap step IDs."""
    new_eq = copy.deepcopy(equipment)
    new_mat = copy.deepcopy(materials)
    new_steps = copy.deepcopy(steps)
    eq_remap: Dict[str, str] = {}
    mat_remap: Dict[str, str] = {}
    notes: List[str] = []

    for eq in new_eq:
        subs = eq.get("approved_substitutes") or []
        if eq.get("replaceable", False) and subs:
            # Prefer an available substitute when unavailable or cheaper
            avail_subs = [s for s in subs if s.get("available", True)]
            if avail_subs:
                cheapest = min(avail_subs, key=lambda s: float(s.get("hourly_rate", 0.0)))
                if (not eq.get("available", True)) or (
                    float(cheapest.get("hourly_rate", 1e18)) < float(eq.get("hourly_rate", 0.0))
                ):
                    old_id = str(eq.get("equipment_id", ""))
                    for k, v in cheapest.items():
                        eq[k] = v
                    eq["available"] = True
                    new_id = str(eq.get("equipment_id", old_id))
                    if old_id and new_id != old_id:
                        eq_remap[old_id] = new_id
                    notes.append(f"Replaced equipment {old_id} with approved substitute {new_id}")

    for m in new_mat:
        subs = m.get("approved_substitutes") or []
        if m.get("replaceable", False) and subs:
            avail_subs = [s for s in subs if s.get("in_stock", True)]
            if avail_subs:
                cheapest = min(avail_subs, key=lambda s: float(s.get("unit_price", 0.0)))
                if (not m.get("in_stock", True)) or (
                    float(cheapest.get("unit_price", 1e18)) < float(m.get("unit_price", 0.0))
                ):
                    old_id = str(m.get("material_id", m.get("name", "")))
                    for k, v in cheapest.items():
                        m[k] = v
                    m["in_stock"] = True
                    new_id = str(m.get("material_id", m.get("name", old_id)))
                    if old_id and new_id != old_id:
                        mat_remap[old_id] = new_id
                    notes.append(f"Replaced material {old_id} with approved substitute {new_id}")

    if eq_remap or mat_remap:
        for st in new_steps:
            if eq_remap and st.get("equipment_ids"):
                st["equipment_ids"] = [eq_remap.get(eid, eid) for eid in st["equipment_ids"]]
            if mat_remap and st.get("material_ids"):
                st["material_ids"] = [mat_remap.get(mid, mid) for mid in st["material_ids"]]

    return new_eq, new_mat, new_steps, notes


def _repair_unsafe_parameters(parameters: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Clamp parameters inside discrete/interval & safety limits if possible."""
    repaired = copy.deepcopy(parameters)
    notes: List[str] = []
    for p in repaired:
        val = p.get("value")
        if not _is_finite_number(val):
            continue
        v = float(val)
        # Determine upper/lower safety & equipment bounds
        lo_bound = -math.inf
        hi_bound = math.inf
        for lim_key in ("equipment_limit", "safety_limit"):
            lim = p.get(lim_key)
            if isinstance(lim, (list, tuple)) and len(lim) == 2 and all(_is_finite_number(x) for x in lim):
                lo_bound = max(lo_bound, float(lim[0]))
                hi_bound = min(hi_bound, float(lim[1]))
            elif isinstance(lim, dict):
                if _is_finite_number(lim.get("min")):
                    lo_bound = max(lo_bound, float(lim["min"]))
                if _is_finite_number(lim.get("max")):
                    hi_bound = min(hi_bound, float(lim["max"]))

        if p.get("domain_type") == "discrete" and isinstance(p.get("allowed_range_or_values"), list):
            candidates = [
                x for x in p["allowed_range_or_values"]
                if _is_finite_number(x) and lo_bound <= float(x) <= hi_bound
            ]
            if candidates and (v not in candidates):
                best = min(candidates, key=lambda x: abs(float(x) - v))
                p["value"] = best
                notes.append(f"Adjusted discrete parameter {p['name']} from {val} to safe/in-domain {best}")
        elif p.get("domain_type") == "continuous_interval" and isinstance(p.get("allowed_range_or_values"), list):
            d_lo, d_hi = float(p["allowed_range_or_values"][0]), float(p["allowed_range_or_values"][1])
            lo_eff = max(lo_bound, d_lo)
            hi_eff = min(hi_bound, d_hi)
            if lo_eff <= hi_eff and (v < lo_eff or v > hi_eff):
                clamped = min(max(v, lo_eff), hi_eff)
                p["value"] = clamped
                notes.append(f"Clamped parameter {p['name']} from {val} to safe/in-domain {clamped}")
    return repaired, notes


def optimize_candidate_plans(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Generate and evaluate 3 versioned candidate plans + change_records.

    If `spec` contains pre-defined `candidate_plans` (3 explicit versions), evaluates all 3
    with real arithmetic. Otherwise generates v1 (full reference), v2 (resource-optimized),
    and v3 (minimal contingency) from the specification's finite domains & constraints.
    """
    case_id = str(spec.get("case_id", "")).strip()
    if not case_id:
        raise ValueError("Input specification must contain non-empty case_id")

    base_controls = copy.deepcopy(spec.get("controls", []))
    base_params = copy.deepcopy(spec.get("parameters", []))
    base_eq = copy.deepcopy(spec.get("equipment", []))
    base_mat = copy.deepcopy(spec.get("materials", []))
    base_steps = copy.deepcopy(spec.get("steps", []))
    constraints = spec.get("constraints", {})
    stat_cfg = spec.get("statistical_goal", {})

    base_n_cond = int(spec.get("n_conditions", constraints.get("base_n_conditions", 4)))
    min_n_cond = int(constraints.get("min_n_conditions", 2))
    target_power = float(stat_cfg.get("target_power", 0.80))
    alpha = float(stat_cfg.get("alpha", 0.05))
    effect_size = float(stat_cfg.get("target_effect_size", 0.8))
    design_type = str(stat_cfg.get("design_type", "one_way_anova" if base_n_cond > 2 else "two_sample_t"))

    # Determine ideal replicate count for v1
    if "base_n_replicates" in spec:
        ideal_rep = int(spec["base_n_replicates"])
    else:
        try:
            req = required_n_per_group(
                design_type=design_type,
                effect_size=effect_size,
                target_power=target_power,
                alpha=alpha,
                n_groups=max(2, base_n_cond),
                two_sided=bool(stat_cfg.get("two_sided", True)),
                p_baseline=stat_cfg.get("p_baseline"),
                max_n=50,
            )
            ideal_rep = int(req["n_per_group"])
        except ValueError:
            ideal_rep = int(constraints.get("min_replicates", 3))

    min_rep = int(constraints.get("min_replicates", 2))
    max_rep = max(ideal_rep, int(constraints.get("max_replicates", ideal_rep)))

    # v1: Full reference design (preserving user's initial parameters & ideal statistical power)
    v1 = _evaluate_candidate(
        spec=spec,
        version_id="v1_full_reference",
        label="Full Reference Design (Target Power & Full Factor Levels)",
        n_conditions=base_n_cond,
        n_replicates=ideal_rep,
        controls=base_controls,
        parameters=base_params,
        equipment=base_eq,
        materials=base_mat,
        steps=base_steps,
        conclusion_scope=f"Covers all {base_n_cond} planned conditions with n={ideal_rep} replicates/condition (target power {target_power:.0%}).",
        tradeoff_summary="Maximizes statistical power and factor-level coverage without resource pruning.",
    )

    # Prepare repaired/substituted baseline for v2 & v3 search
    safe_params, param_notes = _repair_unsafe_parameters(base_params)
    sub_eq, sub_mat, sub_steps, sub_notes = _apply_substitutes(base_eq, base_mat, base_steps)

    # Search over finite grid of (n_conditions, n_replicates) under both original and substituted resources
    search_pool: List[Dict[str, Any]] = []
    resource_variants = [("original_resources", base_eq, base_mat, base_steps, [])]
    if sub_notes:
        resource_variants.append(("approved_substitutes", sub_eq, sub_mat, sub_steps, sub_notes))

    for res_tag, eq_cand, mat_cand, steps_cand, res_notes in resource_variants:
        for nc in range(base_n_cond, min_n_cond - 1, -1):
            for nr in range(max_rep, min_rep - 1, -1):
                cand = _evaluate_candidate(
                    spec=spec,
                    version_id="v2_candidate_probe",
                    label=f"Feasible Probe ({res_tag})",
                    n_conditions=nc,
                    n_replicates=nr,
                    controls=copy.deepcopy(base_controls),
                    parameters=copy.deepcopy(safe_params),
                    equipment=copy.deepcopy(eq_cand),
                    materials=copy.deepcopy(mat_cand),
                    steps=copy.deepcopy(steps_cand),
                    conclusion_scope="",
                    tradeoff_summary="",
                )
                cand["_meta_notes"] = param_notes + res_notes
                cand["_res_tag"] = res_tag
                search_pool.append(cand)

    feasible_pool = [c for c in search_pool if c["feasible"]]

    def _score_v2(c: Dict[str, Any]) -> Tuple[int, float, int, float]:
        # Maximize condition coverage -> statistical power -> replicates -> lower cost
        return (
            c["n_conditions"],
            round(c["statistical_design"]["achieved_power"], 6),
            c["n_replicates"],
            -c["budget_summary"]["total_estimated_cost"],
        )

    if feasible_pool:
        best_v2_src = max(feasible_pool, key=_score_v2)
        v2_notes = best_v2_src.pop("_meta_notes", [])
        v2_res_tag = best_v2_src.pop("_res_tag", None)
        v2 = copy.deepcopy(best_v2_src)
        v2["version_id"] = "v2_resource_optimized"
        v2["label"] = "Resource-Optimized Feasible Design"
        v2["conclusion_scope"] = (
            f"Covers {v2['n_conditions']}/{base_n_cond} conditions with n={v2['n_replicates']} replicates/condition; "
            f"achieved power={v2['statistical_design']['achieved_power']:.3f}, "
            f"MDE(80%)={v2['statistical_design']['mde_at_80pct_power']:.3f}."
        )
        v2["tradeoff_summary"] = (
            "; ".join(v2_notes) if v2_notes else "Balances factor coverage and replicate power within budget/time/booking limits."
        )
    else:
        v2_res_tag = None
        # Pick the candidate with smallest constraint violation
        def _penalty(c: Dict[str, Any]) -> Tuple[int, float, float]:
            b_cap = constraints.get("budget_cap")
            over_b = max(0.0, c["budget_summary"]["total_estimated_cost"] - float(b_cap)) if b_cap is not None else 0.0
            t_cap = constraints.get("time_window_hours")
            over_t = max(0.0, c["schedule_summary"]["critical_path_hours"] - float(t_cap)) if t_cap is not None else 0.0
            return (1 if c["unsafe"] else 0, over_b, over_t)

        best_v2_src = min(search_pool, key=_penalty)
        best_v2_src.pop("_meta_notes", None)
        best_v2_src.pop("_res_tag", None)
        v2 = copy.deepcopy(best_v2_src)
        v2["version_id"] = "v2_resource_optimized"
        v2["label"] = "Closest Resource-Reduced Candidate (Still Infeasible Under Current Constraints)"
        v2["conclusion_scope"] = (
            f"INFEASIBLE under current hard constraints; closest configuration uses {v2['n_conditions']} conditions, "
            f"n={v2['n_replicates']} replicates."
        )
        v2["tradeoff_summary"] = "Requires relaxing budget/time cap or resolving stock/booking blockers before execution."

    # v3: Contingency / Minimum-Viable / Stress-Test Design (lower cost/time or fallback controls)
    if feasible_pool:
        # Select a lower-cost/faster feasible contingency distinct from v2 if available
        cheaper = [
            c for c in feasible_pool
            if (c["n_conditions"], c["n_replicates"], c.get("_res_tag")) != (v2["n_conditions"], v2["n_replicates"], v2_res_tag)
        ]
        if cheaper:
            v3_src = min(
                cheaper,
                key=lambda c: (
                    c["budget_summary"]["total_estimated_cost"],
                    c["schedule_summary"]["critical_path_hours"],
                    -c["statistical_design"]["achieved_power"],
                ),
            )
        else:
            v3_src = copy.deepcopy(v2)
        v3_notes = v3_src.pop("_meta_notes", [])
        v3_src.pop("_res_tag", None)
        v3 = copy.deepcopy(v3_src)
        v3["version_id"] = "v3_contingency_minimal"
        v3["label"] = "Minimum-Viable Contingency Design (Low-Cost / Short-Window Fallback)"
        v3["conclusion_scope"] = (
            f"Exploratory/screening scope: {v3['n_conditions']}/{base_n_cond} conditions, n={v3['n_replicates']} replicates/condition; "
            f"power={v3['statistical_design']['achieved_power']:.3f}, MDE(80%)={v3['statistical_design']['mde_at_80pct_power']:.3f}."
        )
        v3["tradeoff_summary"] = (
            "Minimizes budget and machine-hour footprint as a contingency if slots or budget shrink further."
            + (f" ({'; '.join(v3_notes)})" if v3_notes else "")
        )
    else:
        # Build explicit minimal exploratory diagnostic (n_conditions=min_n_cond, n_replicates=min_rep) with substitutes
        v3 = _evaluate_candidate(
            spec=spec,
            version_id="v3_contingency_minimal",
            label="Minimum-Viable Diagnostic Baseline (Infeasible Under Current Caps)",
            n_conditions=min_n_cond,
            n_replicates=min_rep,
            controls=copy.deepcopy(base_controls),
            parameters=copy.deepcopy(safe_params),
            equipment=copy.deepcopy(sub_eq),
            materials=copy.deepcopy(sub_mat),
            steps=copy.deepcopy(sub_steps),
            conclusion_scope=f"Diagnostic minimum ({min_n_cond} conditions, n={min_rep} replicates); cannot satisfy current constraints without cap adjustment.",
            tradeoff_summary="Establishes the hard lower bound on budget/time/power required for a minimally controlled experiment.",
        )

    candidates = [v1, v2, v3]
    change_records = [
        _diff_versions(v1, v2, trigger="Resource/safety/booking constraint optimization"),
        _diff_versions(v2, v3, trigger="Contingency / tightened-resource fallback derivation"),
    ]

    # Select best feasible candidate (prefer v2 if feasible, else v1 if feasible, else v3)
    selected = next((c for c in (v2, v1, v3) if c["feasible"]), v2)

    return {
        "case_id": case_id,
        "selected_version_id": selected["version_id"],
        "any_feasible": any(c["feasible"] for c in candidates),
        "candidate_plans": candidates,
        "change_records": change_records,
    }


def _diff_versions(v_from: Dict[str, Any], v_to: Dict[str, Any], trigger: str) -> Dict[str, Any]:
    """Build structured version delta documenting parameter/design changes & scope impact."""
    changes: List[str] = []
    if v_from["n_conditions"] != v_to["n_conditions"]:
        changes.append(f"n_conditions: {v_from['n_conditions']} -> {v_to['n_conditions']}")
    if v_from["n_replicates"] != v_to["n_replicates"]:
        changes.append(f"n_replicates: {v_from['n_replicates']} -> {v_to['n_replicates']}")

    p_from = {p["name"]: p["value"] for p in v_from.get("parameters", []) if "name" in p}
    p_to = {p["name"]: p["value"] for p in v_to.get("parameters", []) if "name" in p}
    for pname, val_from in p_from.items():
        if pname in p_to and p_to[pname] != val_from:
            changes.append(f"parameter {pname}: {val_from!r} -> {p_to[pname]!r}")

    eq_from = [e.get("equipment_id") for e in v_from.get("equipment", [])]
    eq_to = [e.get("equipment_id") for e in v_to.get("equipment", [])]
    if eq_from != eq_to:
        changes.append(f"equipment: {eq_from} -> {eq_to}")

    mat_from = [m.get("material_id", m.get("name")) for m in v_from.get("materials", [])]
    mat_to = [m.get("material_id", m.get("name")) for m in v_to.get("materials", [])]
    if mat_from != mat_to:
        changes.append(f"materials: {mat_from} -> {mat_to}")

    cost_delta = v_to["budget_summary"]["total_estimated_cost"] - v_from["budget_summary"]["total_estimated_cost"]
    time_delta = v_to["schedule_summary"]["critical_path_hours"] - v_from["schedule_summary"]["critical_path_hours"]
    pwr_delta = v_to["statistical_design"]["achieved_power"] - v_from["statistical_design"]["achieved_power"]

    if not changes:
        changes.append("No structural factor/parameter change required")

    return {
        "from_version": v_from["version_id"],
        "to_version": v_to["version_id"],
        "trigger": trigger,
        "changes": changes,
        "rationale": (
            f"Cost delta: {cost_delta:+.2f} {v_to['budget_summary']['currency']}; "
            f"critical-path delta: {time_delta:+.2f} h; "
            f"power delta: {pwr_delta:+.3f}."
        ),
        "impact_on_conclusion_scope": v_to["conclusion_scope"],
    }
