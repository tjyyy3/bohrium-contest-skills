#!/usr/bin/env python3
"""Pure Python 3 stdlib constrained experimental parameter optimization engine.

Capabilities:
- Finite parameter domain construction & multi-source bound intersection
- Safe AST-based coupled constraint & mutual-exclusion evaluation
- Minimal conflict (IIS) infeasibility diagnosis with non-silent escalation
- Prospective resource / pricing / booking-block arithmetic verification
- Regularized RBF kernel (GP-like) + linear ridge response surrogate with LOOCV uncertainty
- Constraint-aware search strategy & multi-objective Pareto ranking
- 3-version candidate plan auditing, comparison, synthesis, and change tracking
"""

import sys

sys.dont_write_bytecode = True

import ast
import itertools
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple


EPS = 1e-9

SAFE_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "ceil": math.ceil,
    "floor": math.floor,
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
}

SAFE_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}

SAFE_UNARYOPS = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
    ast.Not: lambda a: not a,
}

SAFE_CMPOPS = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b + EPS if _both_num(a, b) else a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b - EPS if _both_num(a, b) else a >= b,
    ast.Eq: lambda a, b: abs(a - b) <= EPS if _both_num(a, b) else a == b,
    ast.NotEq: lambda a, b: abs(a - b) > EPS if _both_num(a, b) else a != b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def _both_num(a: Any, b: Any) -> bool:
    return isinstance(a, (int, float)) and not isinstance(a, bool) and isinstance(b, (int, float)) and not isinstance(b, bool)


def is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def safe_eval_ast(node: ast.AST, env: Dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return safe_eval_ast(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)):
            return node.value
        raise ValueError(f"Unsupported constant type: {type(node.value).__name__}")
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise KeyError(f"Unknown identifier '{node.id}'")
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        vals = [safe_eval_ast(elt, env) for elt in node.elts]
        return tuple(vals) if isinstance(node, ast.Tuple) else vals
    if isinstance(node, ast.UnaryOp):
        op_fn = SAFE_UNARYOPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported unary op: {type(node.op).__name__}")
        return op_fn(safe_eval_ast(node.operand, env))
    if isinstance(node, ast.BinOp):
        op_fn = SAFE_BINOPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported binary op: {type(node.op).__name__}")
        left = safe_eval_ast(node.left, env)
        right = safe_eval_ast(node.right, env)
        res = op_fn(left, right)
        if isinstance(res, float) and not math.isfinite(res):
            raise ValueError("Non-finite arithmetic result")
        return res
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(bool(safe_eval_ast(v, env)) for v in node.values)
        if isinstance(node.op, ast.Or):
            return any(bool(safe_eval_ast(v, env)) for v in node.values)
        raise ValueError("Unsupported boolean op")
    if isinstance(node, ast.Compare):
        left = safe_eval_ast(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            op_fn = SAFE_CMPOPS.get(type(op))
            if op_fn is None:
                raise ValueError(f"Unsupported comparison op: {type(op).__name__}")
            right = safe_eval_ast(comp, env)
            if not op_fn(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCTIONS:
            raise ValueError("Unsupported function call in expression")
        args = [safe_eval_ast(a, env) for a in node.args]
        res = SAFE_FUNCTIONS[node.func.id](*args)
        if isinstance(res, float) and not math.isfinite(res):
            raise ValueError("Non-finite function result")
        return res
    raise ValueError(f"Disallowed AST node: {type(node).__name__}")


def safe_eval_expr(expr: str, env: Dict[str, Any]) -> Tuple[bool, Any, Optional[str]]:
    try:
        tree = ast.parse(expr, mode="eval")
        val = safe_eval_ast(tree, env)
        return True, val, None
    except Exception as exc:
        return False, None, str(exc)


def compute_comparison_margin(expr: str, env: Dict[str, Any]) -> Optional[float]:
    """For a single inequality like `lhs <= rhs` or `lhs >= rhs`, return positive slack when satisfied."""
    try:
        tree = ast.parse(expr, mode="eval")
        if isinstance(tree.body, ast.Compare) and len(tree.body.ops) == 1:
            left = safe_eval_ast(tree.body.left, env)
            right = safe_eval_ast(tree.body.comparators[0], env)
            if _both_num(left, right):
                op = tree.body.ops[0]
                if isinstance(op, (ast.LtE, ast.Lt)):
                    return float(right) - float(left)
                if isinstance(op, (ast.GtE, ast.Gt)):
                    return float(left) - float(right)
                if isinstance(op, ast.Eq):
                    return -abs(float(left) - float(right))
    except Exception:
        return None
    return None


def analyze_parameter_domains(parameters: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Intersect multi-source hard bounds per parameter and enumerate finite grids."""
    param_summaries: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    by_name: Dict[str, Dict[str, Any]] = {}

    for p in parameters:
        name = str(p.get("name", "")).strip()
        if not name:
            continue
        kind = str(p.get("kind", "continuous")).lower()
        unit = str(p.get("unit", ""))
        allowed_values = p.get("allowed_values")
        if allowed_values is not None and not isinstance(allowed_values, list):
            allowed_values = None
        if kind == "categorical" or (allowed_values is not None and any(isinstance(v, str) for v in allowed_values)):
            kind = "categorical"

        hard_bounds: List[Dict[str, Any]] = []
        soft_bounds: List[Dict[str, Any]] = []

        dmin = to_float(p.get("domain_min"))
        dmax = to_float(p.get("domain_max"))
        if dmin is None:
            dmin = to_float(p.get("min"))
        if dmax is None:
            dmax = to_float(p.get("max"))

        if dmin is not None or dmax is not None:
            hard_bounds.append({
                "id": f"domain_{name}",
                "category": "declared_domain",
                "min": dmin,
                "max": dmax,
                "hard": True,
                "source_id": (p.get("source_ids") or ["S_spec"])[0],
                "rationale": "Declared finite parameter domain",
            })

        for idx, b in enumerate(p.get("bounds") or [], start=1):
            if not isinstance(b, dict):
                continue
            entry = {
                "id": str(b.get("id") or f"B_{name}_{idx}"),
                "category": str(b.get("category") or "constraint"),
                "min": to_float(b.get("min")),
                "max": to_float(b.get("max")),
                "hard": bool(b.get("hard", True)),
                "source_id": str(b.get("source_id") or (p.get("source_ids") or ["S_spec"])[0]),
                "rationale": str(b.get("rationale") or b.get("description") or ""),
            }
            if entry["hard"]:
                hard_bounds.append(entry)
            else:
                soft_bounds.append(entry)

        step = to_float(p.get("step"))
        if kind == "integer" and step is None:
            step = 1.0
        step_origin = to_float(p.get("step_origin"))

        eff_min: Optional[float] = None
        eff_max: Optional[float] = None
        binding_min: Optional[Dict[str, Any]] = None
        binding_max: Optional[Dict[str, Any]] = None
        feasible = True
        finite_grid: List[Any] = []
        param_conflicts: List[Dict[str, Any]] = []

        if kind == "categorical":
            vals = list(allowed_values or [])
            if not vals:
                feasible = False
                param_conflicts.append({
                    "conflict_id": f"CONF_{name}_empty_domain",
                    "parameter": name,
                    "type": "empty_categorical_domain",
                    "message": f"Categorical parameter '{name}' has no allowed_values defined.",
                })
            finite_grid = vals
        else:
            for hb in hard_bounds:
                bmin = hb["min"]
                bmax = hb["max"]
                if bmin is not None and (eff_min is None or bmin > eff_min):
                    eff_min = bmin
                    binding_min = hb
                if bmax is not None and (eff_max is None or bmax < eff_max):
                    eff_max = bmax
                    binding_max = hb

            if eff_min is None or eff_max is None:
                feasible = False
                param_conflicts.append({
                    "conflict_id": f"CONF_{name}_unbounded",
                    "parameter": name,
                    "type": "missing_finite_bounds",
                    "message": f"Numeric parameter '{name}' lacks finite lower or upper bound.",
                })
            elif eff_min > eff_max + EPS:
                feasible = False
                deficit = round(eff_max - eff_min, 8)
                param_conflicts.append({
                    "conflict_id": f"CONF_{name}_bound_inversion",
                    "parameter": name,
                    "type": "hard_bound_conflict",
                    "lower_bound": binding_min,
                    "upper_bound": binding_max,
                    "gap": deficit,
                    "unit": unit,
                    "message": (
                        f"Parameter '{name}' has empty feasible interval: lower bound "
                        f"{eff_min} {unit} ({binding_min['id']} / {binding_min['category']}) "
                        f"> upper bound {eff_max} {unit} ({binding_max['id']} / {binding_max['category']}); "
                        f"deficit = {deficit} {unit}."
                    ),
                })
            else:
                if allowed_values is not None:
                    finite_grid = [
                        v for v in allowed_values
                        if is_finite_number(v) and eff_min - EPS <= float(v) <= eff_max + EPS
                    ]
                    if not finite_grid:
                        feasible = False
                        param_conflicts.append({
                            "conflict_id": f"CONF_{name}_no_allowed_in_bounds",
                            "parameter": name,
                            "type": "discrete_domain_empty",
                            "message": f"No allowed_values for '{name}' fall within [{eff_min}, {eff_max}] {unit}.",
                        })
                elif step is not None and step > 0:
                    origin = step_origin if step_origin is not None else eff_min
                    k_start = math.ceil((eff_min - origin - EPS) / step)
                    k_end = math.floor((eff_max - origin + EPS) / step)
                    if k_start > k_end:
                        feasible = False
                        param_conflicts.append({
                            "conflict_id": f"CONF_{name}_step_alignment_empty",
                            "parameter": name,
                            "type": "step_grid_empty",
                            "message": f"No step-aligned value (origin={origin}, step={step}) lies in [{eff_min}, {eff_max}] {unit}.",
                        })
                    else:
                        count = k_end - k_start + 1
                        if count <= 25:
                            ks = range(k_start, k_end + 1)
                        else:
                            # Representative grid capped at 11 evenly spaced step-aligned points
                            ks = sorted({
                                k_start + round(i * (k_end - k_start) / 10.0)
                                for i in range(11)
                            })
                        for k in ks:
                            val = origin + k * step
                            val = round(val, 10)
                            if kind == "integer":
                                val = int(round(val))
                            finite_grid.append(val)
                else:
                    # Continuous without step: create 7 representative finite levels including endpoints
                    if abs(eff_max - eff_min) <= EPS:
                        finite_grid = [round(eff_min, 10)]
                    else:
                        finite_grid = [
                            round(eff_min + (eff_max - eff_min) * i / 6.0, 10)
                            for i in range(7)
                        ]

        conflicts.extend(param_conflicts)
        summary = {
            "name": name,
            "display_name": str(p.get("display_name") or name),
            "unit": unit,
            "kind": kind,
            "effective_min": eff_min,
            "effective_max": eff_max,
            "step": step,
            "step_origin": step_origin if step_origin is not None else eff_min,
            "allowed_values": allowed_values,
            "binding_min": binding_min,
            "binding_max": binding_max,
            "hard_bounds": hard_bounds,
            "soft_bounds": soft_bounds,
            "finite_grid": finite_grid,
            "feasible": feasible,
            "conflicts": param_conflicts,
            "source_ids": list(p.get("source_ids") or []),
        }
        param_summaries.append(summary)
        by_name[name] = summary

    return {
        "parameters": param_summaries,
        "by_name": by_name,
        "all_univariate_feasible": all(p["feasible"] for p in param_summaries) and len(param_summaries) > 0,
        "conflicts": conflicts,
    }


def check_point_feasibility(
    point: Dict[str, Any],
    domain_info: Dict[str, Any],
    coupled_constraints: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Strictly verify a candidate parameter point against all bounds, step grids, and coupled constraints."""
    hard_violations: List[Dict[str, Any]] = []
    soft_warnings: List[Dict[str, Any]] = []
    margins: Dict[str, float] = {}
    env: Dict[str, Any] = {}

    for p in domain_info["parameters"]:
        name = p["name"]
        if name not in point:
            hard_violations.append({
                "constraint_id": f"missing_{name}",
                "category": "missing_parameter",
                "parameter": name,
                "message": f"Candidate point omits required parameter '{name}'.",
            })
            continue
        val = point[name]
        env[name] = val

        if p["kind"] == "categorical":
            if p["allowed_values"] is not None and val not in p["allowed_values"]:
                hard_violations.append({
                    "constraint_id": f"domain_{name}",
                    "category": "categorical_domain",
                    "parameter": name,
                    "value": val,
                    "allowed": p["allowed_values"],
                    "message": f"Value '{val}' for '{name}' is not in allowed_values {p['allowed_values']}.",
                })
        else:
            fval = to_float(val)
            if fval is None:
                hard_violations.append({
                    "constraint_id": f"type_{name}",
                    "category": "invalid_numeric_value",
                    "parameter": name,
                    "value": val,
                    "message": f"Numeric parameter '{name}' has non-finite value '{val}'.",
                })
                continue
            env[name] = fval

            # Check every individual hard bound so exact source/category is reported
            for hb in p["hard_bounds"]:
                if hb["min"] is not None and fval < hb["min"] - EPS:
                    hard_violations.append({
                        "constraint_id": hb["id"],
                        "category": hb["category"],
                        "parameter": name,
                        "value": fval,
                        "limit": hb["min"],
                        "direction": "min",
                        "margin": round(fval - hb["min"], 8),
                        "source_id": hb["source_id"],
                        "message": f"{name}={fval} {p['unit']} < hard min {hb['min']} {p['unit']} ({hb['id']} / {hb['category']}).",
                    })
                if hb["max"] is not None and fval > hb["max"] + EPS:
                    hard_violations.append({
                        "constraint_id": hb["id"],
                        "category": hb["category"],
                        "parameter": name,
                        "value": fval,
                        "limit": hb["max"],
                        "direction": "max",
                        "margin": round(hb["max"] - fval, 8),
                        "source_id": hb["source_id"],
                        "message": f"{name}={fval} {p['unit']} > hard max {hb['max']} {p['unit']} ({hb['id']} / {hb['category']}).",
                    })

            if p["effective_min"] is not None and p["effective_max"] is not None:
                margins[f"{name}_min_margin"] = round(fval - p["effective_min"], 8)
                margins[f"{name}_max_margin"] = round(p["effective_max"] - fval, 8)

            # Check allowed values or step alignment
            if p["allowed_values"] is not None:
                if not any(abs(fval - float(av)) <= EPS for av in p["allowed_values"] if is_finite_number(av)):
                    hard_violations.append({
                        "constraint_id": f"allowed_{name}",
                        "category": "discrete_domain",
                        "parameter": name,
                        "value": fval,
                        "message": f"{name}={fval} is not in allowed finite values {p['allowed_values']}.",
                    })
            elif p["step"] is not None and p["step"] > 0:
                origin = p["step_origin"] if p["step_origin"] is not None else 0.0
                steps_off = (fval - origin) / p["step"]
                if abs(steps_off - round(steps_off)) > 1e-6:
                    hard_violations.append({
                        "constraint_id": f"step_{name}",
                        "category": "step_resolution",
                        "parameter": name,
                        "value": fval,
                        "step": p["step"],
                        "step_origin": origin,
                        "message": f"{name}={fval} {p['unit']} is not aligned to step={p['step']} from origin={origin}.",
                    })

            for sb in p["soft_bounds"]:
                if sb["min"] is not None and fval < sb["min"] - EPS:
                    soft_warnings.append({
                        "constraint_id": sb["id"],
                        "category": sb["category"],
                        "message": f"Soft bound warning: {name}={fval} < {sb['min']} ({sb['id']}).",
                    })
                if sb["max"] is not None and fval > sb["max"] + EPS:
                    soft_warnings.append({
                        "constraint_id": sb["id"],
                        "category": sb["category"],
                        "message": f"Soft bound warning: {name}={fval} > {sb['max']} ({sb['id']}).",
                    })

    # Coupled constraints
    for idx, cc in enumerate(coupled_constraints or [], start=1):
        if not isinstance(cc, dict):
            continue
        cid = str(cc.get("id") or f"CC{idx}")
        is_hard = bool(cc.get("hard", True))
        category = str(cc.get("category") or "coupled_constraint")
        source_id = str(cc.get("source_id") or "S_spec")
        desc = str(cc.get("description") or cc.get("expression") or cid)

        violated = False
        detail_msg = ""
        margin = None

        if cc.get("type") == "mutex" or ("if" in cc and "forbid" in cc):
            cond = cc.get("if") or {}
            forbid = cc.get("forbid") or {}
            cond_met = True
            for ck, cv in cond.items():
                if ck not in env or env[ck] != cv:
                    cond_met = False
                    break
            if cond_met:
                for fk, fv in forbid.items():
                    if fk.endswith("_gt"):
                        pname = fk[:-3]
                        if pname in env and is_finite_number(env[pname]) and float(env[pname]) > float(fv) + EPS:
                            violated = True
                            margin = round(float(fv) - float(env[pname]), 8)
                            detail_msg = f"Mutex violated ({cid}): when {cond}, {pname}={env[pname]} > {fv}."
                    elif fk.endswith("_lt"):
                        pname = fk[:-3]
                        if pname in env and is_finite_number(env[pname]) and float(env[pname]) < float(fv) - EPS:
                            violated = True
                            margin = round(float(env[pname]) - float(fv), 8)
                            detail_msg = f"Mutex violated ({cid}): when {cond}, {pname}={env[pname]} < {fv}."
                    elif fk in env:
                        if isinstance(fv, list) and env[fk] in fv:
                            violated = True
                            detail_msg = f"Mutex violated ({cid}): when {cond}, {fk}={env[fk]} is forbidden."
                        elif env[fk] == fv:
                            violated = True
                            detail_msg = f"Mutex violated ({cid}): when {cond}, {fk}={env[fk]} is forbidden."
        elif cc.get("expression"):
            ok, val, err = safe_eval_expr(str(cc["expression"]), env)
            if not ok:
                violated = True
                detail_msg = f"Coupled constraint {cid} could not be evaluated: {err}"
            else:
                margin = compute_comparison_margin(str(cc["expression"]), env)
                if margin is not None:
                    margins[f"{cid}_margin"] = round(margin, 8)
                if not bool(val):
                    violated = True
                    detail_msg = f"Coupled constraint {cid} violated: {desc}"

        if violated:
            rec = {
                "constraint_id": cid,
                "category": category,
                "source_id": source_id,
                "message": detail_msg,
            }
            if margin is not None:
                rec["margin"] = round(margin, 8)
            if is_hard:
                hard_violations.append(rec)
            else:
                soft_warnings.append(rec)

    return {
        "feasible": len(hard_violations) == 0,
        "hard_violations": hard_violations,
        "soft_warnings": soft_warnings,
        "margins": margins,
    }


def enumerate_feasible_candidates(
    domain_info: Dict[str, Any],
    coupled_constraints: List[Dict[str, Any]],
    max_raw_grid: int = 4096,
) -> Dict[str, Any]:
    """Enumerate finite feasible candidate pool and diagnose coupled infeasibility (IIS) if empty."""
    if not domain_info["all_univariate_feasible"]:
        return {
            "feasible_points": [],
            "grid_evaluated": 0,
            "infeasibility_iis": domain_info["conflicts"],
        }

    params = domain_info["parameters"]
    grids: List[List[Any]] = [list(p["finite_grid"]) for p in params]
    names = [p["name"] for p in params]

    # Cap Cartesian product deterministically if dimensions are large
    total_size = 1
    for g in grids:
        total_size *= max(1, len(g))
    if total_size > max_raw_grid:
        # Thin larger grids uniformly while keeping endpoints
        while total_size > max_raw_grid:
            longest_idx = max(range(len(grids)), key=lambda i: len(grids[i]))
            g = grids[longest_idx]
            if len(g) <= 2:
                break
            new_len = max(2, len(g) - 1)
            if new_len == 2:
                grids[longest_idx] = [g[0], g[-1]]
            else:
                idxs = sorted({round(i * (len(g) - 1) / (new_len - 1)) for i in range(new_len)})
                grids[longest_idx] = [g[i] for i in idxs]
            total_size = 1
            for gg in grids:
                total_size *= max(1, len(gg))

    raw_points: List[Dict[str, Any]] = []
    feasible_points: List[Dict[str, Any]] = []
    hard_cc = [c for c in (coupled_constraints or []) if isinstance(c, dict) and bool(c.get("hard", True))]

    for combo in itertools.product(*grids):
        pt = {names[i]: combo[i] for i in range(len(names))}
        raw_points.append(pt)
        chk = check_point_feasibility(pt, domain_info, coupled_constraints)
        if chk["feasible"]:
            feasible_points.append({"params": pt, "margins": chk["margins"], "soft_warnings": chk["soft_warnings"]})

    iis: List[Dict[str, Any]] = []
    if not feasible_points and raw_points and hard_cc:
        # Identify minimal conflicting subset of coupled constraints against univariate domains
        single_blockers = []
        for c in hard_cc:
            if not any(check_point_feasibility(pt, domain_info, [c])["feasible"] for pt in raw_points):
                single_blockers.append({
                    "conflict_id": f"IIS_{c.get('id', 'coupled')}",
                    "type": "coupled_vs_domain_conflict",
                    "constraints_involved": [str(c.get("id", "coupled"))],
                    "source_ids": [str(c.get("source_id", "S_spec"))],
                    "message": (
                        f"Hard coupled constraint '{c.get('id', 'coupled')}' "
                        f"({c.get('description') or c.get('expression')}) has zero feasible points "
                        f"over the finite parameter domains."
                    ),
                })
        if single_blockers:
            iis.extend(single_blockers)
        else:
            # Pairwise check
            found_pair = False
            for c1, c2 in itertools.combinations(hard_cc, 2):
                if not any(check_point_feasibility(pt, domain_info, [c1, c2])["feasible"] for pt in raw_points):
                    found_pair = True
                    iis.append({
                        "conflict_id": f"IIS_{c1.get('id', 'c1')}_{c2.get('id', 'c2')}",
                        "type": "pairwise_coupled_conflict",
                        "constraints_involved": [str(c1.get("id", "c1")), str(c2.get("id", "c2"))],
                        "source_ids": [str(c1.get("source_id", "S_spec")), str(c2.get("source_id", "S_spec"))],
                        "message": (
                            f"Coupled constraints '{c1.get('id')}' and '{c2.get('id')}' are mutually "
                            f"inconsistent over the finite parameter domains."
                        ),
                    })
            if not found_pair:
                iis.append({
                    "conflict_id": "IIS_joint_coupled",
                    "type": "joint_coupled_conflict",
                    "constraints_involved": [str(c.get("id", i)) for i, c in enumerate(hard_cc)],
                    "message": "Joint combination of hard coupled constraints leaves zero feasible points in the finite domain.",
                })

    return {
        "feasible_points": feasible_points,
        "grid_evaluated": len(raw_points),
        "infeasibility_iis": iis,
    }


def _solve_linear_system(a_in: List[List[float]], b_in: List[float]) -> Optional[List[float]]:
    """Gaussian elimination with partial pivoting (pure stdlib)."""
    n = len(b_in)
    if n == 0:
        return []
    a = [row[:] for row in a_in]
    b = b_in[:]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        if pivot != col:
            a[col], a[pivot] = a[pivot], a[col]
            b[col], b[pivot] = b[pivot], b[col]
        piv_val = a[col][col]
        for r in range(col + 1, n):
            factor = a[r][col] / piv_val
            if factor == 0.0:
                continue
            for c in range(col, n):
                a[r][c] -= factor * a[col][c]
            b[r] -= factor * b[col]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = b[r] - sum(a[r][c] * x[c] for c in range(r + 1, n))
        if abs(a[r][r]) < 1e-12:
            return None
        val = s / a[r][r]
        if not math.isfinite(val):
            return None
        x[r] = val
    return x


def _encode_point(point: Dict[str, Any], domain_info: Dict[str, Any]) -> Tuple[List[float], List[str]]:
    vec: List[float] = []
    names: List[str] = []
    for p in domain_info["parameters"]:
        pname = p["name"]
        val = point.get(pname)
        if p["kind"] == "categorical":
            cats = list(p.get("allowed_values") or [])
            for c in cats:
                vec.append(1.0 if val == c else 0.0)
                names.append(f"{pname}=={c}")
        else:
            fval = to_float(val, 0.0)
            emin = p["effective_min"] if p["effective_min"] is not None else 0.0
            emax = p["effective_max"] if p["effective_max"] is not None else 1.0
            span = emax - emin
            norm = (fval - emin) / span if span > EPS else 0.0
            vec.append(norm)
            names.append(pname)
    return vec, names


def _sq_dist(u: Sequence[float], v: Sequence[float]) -> float:
    return sum((a - b) ** 2 for a, b in zip(u, v))


class ResponseSurrogate:
    """Regularized RBF kernel (GP-like) & linear ridge surrogate with LOOCV validation."""

    def __init__(self, response_spec: Dict[str, Any], domain_info: Dict[str, Any], historical_data: List[Dict[str, Any]]):
        self.spec = response_spec
        self.name = str(response_spec["name"])
        self.domain_info = domain_info
        self.xs: List[List[float]] = []
        self.ys: List[float] = []
        self.feature_names: List[str] = []
        self.hist_param_bounds: Dict[str, Tuple[float, float]] = {}

        for row in historical_data or []:
            if not isinstance(row, dict):
                continue
            params = row.get("params") if isinstance(row.get("params"), dict) else row
            resps = row.get("responses") if isinstance(row.get("responses"), dict) else row
            y = to_float(resps.get(self.name))
            if y is None:
                continue
            if not all(p["name"] in params for p in domain_info["parameters"]):
                continue
            vec, fnames = _encode_point(params, domain_info)
            self.xs.append(vec)
            self.ys.append(y)
            self.feature_names = fnames
            for p in domain_info["parameters"]:
                if p["kind"] != "categorical":
                    fv = to_float(params.get(p["name"]))
                    if fv is not None:
                        lo, hi = self.hist_param_bounds.get(p["name"], (fv, fv))
                        self.hist_param_bounds[p["name"]] = (min(lo, fv), max(hi, fv))

        self.n = len(self.ys)
        self.model_type = "none_no_historical_data"
        self.y_mean = sum(self.ys) / self.n if self.n else 0.0
        self.y_std = math.sqrt(sum((y - self.y_mean) ** 2 for y in self.ys) / max(1, self.n - 1)) if self.n > 1 else 0.0
        self.loocv_rmse: Optional[float] = None
        self.loocv_mae: Optional[float] = None
        self.loocv_r2: Optional[float] = None
        self.lengthscale = 0.7
        self.ridge_lambda = 1e-2
        self.rbf_alpha: Optional[List[float]] = None
        self.rbf_k_mat: Optional[List[List[float]]] = None
        self.linear_weights: Optional[List[float]] = None
        self.linear_effects: Dict[str, float] = {}
        self.notes: List[str] = []

        if self.n == 0:
            self.notes.append("No historical measurements provided; empirical surrogate not fitted.")
        elif self.n < 4:
            self.model_type = "small_sample_idw"
            self.notes.append(f"Only {self.n} historical point(s); insufficient for LOOCV, using distance-weighted baseline with wide epistemic uncertainty.")
        else:
            self._fit_and_select()

    def _fit_linear_ridge(self, xs: List[List[float]], ys: List[float], lam: float = 0.05) -> Optional[List[float]]:
        d = len(xs[0]) + 1
        xtx = [[0.0] * d for _ in range(d)]
        xty = [0.0] * d
        for x, y in zip(xs, ys):
            row = [1.0] + x
            for i in range(d):
                xty[i] += row[i] * y
                for j in range(d):
                    xtx[i][j] += row[i] * row[j]
        for i in range(1, d):
            xtx[i][i] += lam
        return _solve_linear_system(xtx, xty)

    def _fit_rbf(self, xs: List[List[float]], ys: List[float], lengthscale: float, lam: float) -> Tuple[Optional[List[float]], List[List[float]]]:
        n = len(xs)
        ym = sum(ys) / n
        y_centered = [y - ym for y in ys]
        inv_2l2 = 1.0 / (2.0 * lengthscale * lengthscale)
        kmat = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                kmat[i][j] = math.exp(-_sq_dist(xs[i], xs[j]) * inv_2l2)
            kmat[i][i] += lam
        alpha = _solve_linear_system(kmat, y_centered)
        return alpha, kmat

    def _loocv_linear(self) -> Tuple[float, float, float]:
        errs = []
        for i in range(self.n):
            xs_tr = self.xs[:i] + self.xs[i + 1:]
            ys_tr = self.ys[:i] + self.ys[i + 1:]
            w = self._fit_linear_ridge(xs_tr, ys_tr)
            if w is None:
                pred = sum(ys_tr) / len(ys_tr)
            else:
                pred = w[0] + sum(wj * xj for wj, xj in zip(w[1:], self.xs[i]))
            errs.append(pred - self.ys[i])
        return self._metrics_from_errors(errs)

    def _loocv_rbf(self, lengthscale: float, lam: float) -> Tuple[float, float, float]:
        errs = []
        inv_2l2 = 1.0 / (2.0 * lengthscale * lengthscale)
        for i in range(self.n):
            xs_tr = self.xs[:i] + self.xs[i + 1:]
            ys_tr = self.ys[:i] + self.ys[i + 1:]
            ym = sum(ys_tr) / len(ys_tr)
            alpha, _ = self._fit_rbf(xs_tr, ys_tr, lengthscale, lam)
            if alpha is None:
                pred = ym
            else:
                ks = [math.exp(-_sq_dist(self.xs[i], xj) * inv_2l2) for xj in xs_tr]
                pred = ym + sum(a * k for a, k in zip(alpha, ks))
            errs.append(pred - self.ys[i])
        return self._metrics_from_errors(errs)

    def _metrics_from_errors(self, errs: List[float]) -> Tuple[float, float, float]:
        mse = sum(e * e for e in errs) / len(errs)
        rmse = math.sqrt(mse)
        mae = sum(abs(e) for e in errs) / len(errs)
        sst = sum((y - self.y_mean) ** 2 for y in self.ys)
        r2 = 1.0 - (sum(e * e for e in errs) / sst) if sst > EPS else 0.0
        return rmse, mae, r2

    def _fit_and_select(self) -> None:
        # Always fit linear ridge for interpretable directional sensitivity
        self.linear_weights = self._fit_linear_ridge(self.xs, self.ys)
        if self.linear_weights is not None:
            for fname, coef in zip(self.feature_names, self.linear_weights[1:]):
                self.linear_effects[fname] = round(coef, 6)

        lin_rmse, lin_mae, lin_r2 = self._loocv_linear()
        best = ("ridge_linear_surrogate", lin_rmse, lin_mae, lin_r2, 0.7, 0.05)

        for l in (0.4, 0.8, 1.4):
            for lam in (1e-2, 1e-1):
                rmse, mae, r2 = self._loocv_rbf(l, lam)
                if rmse < best[1] - 1e-9:
                    best = ("rbf_kernel_surrogate", rmse, mae, r2, l, lam)

        self.model_type = best[0]
        self.loocv_rmse = round(best[1], 6)
        self.loocv_mae = round(best[2], 6)
        self.loocv_r2 = round(best[3], 6)
        self.lengthscale = best[4]
        self.ridge_lambda = best[5]
        if self.model_type == "rbf_kernel_surrogate":
            self.rbf_alpha, self.rbf_k_mat = self._fit_rbf(self.xs, self.ys, self.lengthscale, self.ridge_lambda)

    def predict(self, point: Dict[str, Any]) -> Dict[str, Any]:
        if self.n == 0:
            return {
                "response": self.name,
                "unit": str(self.spec.get("unit", "")),
                "is_measured": False,
                "prediction_status": "unmeasured_no_historical_data",
                "model_type": self.model_type,
                "extrapolation": True,
            }

        vec, _ = _encode_point(point, self.domain_info)
        dists = [math.sqrt(_sq_dist(vec, x)) for x in self.xs]
        min_dist = min(dists) if dists else 1.0
        extrap = False
        for pname, (lo, hi) in self.hist_param_bounds.items():
            fv = to_float(point.get(pname))
            if fv is not None and (fv < lo - EPS or fv > hi + EPS):
                extrap = True
                break

        if self.model_type == "small_sample_idw":
            weights = [1.0 / (d * d + 0.05) for d in dists]
            wsum = sum(weights)
            mean = sum(w * y for w, y in zip(weights, self.ys)) / wsum
            base_sd = max(self.y_std, abs(mean) * (to_float(self.spec.get("acceptable_cv_pct"), 10.0) / 100.0), 1e-3)
            std = base_sd * (1.0 + min_dist)
        elif self.model_type == "rbf_kernel_surrogate" and self.rbf_alpha is not None and self.rbf_k_mat is not None:
            inv_2l2 = 1.0 / (2.0 * self.lengthscale * self.lengthscale)
            ks = [math.exp(-_sq_dist(vec, xj) * inv_2l2) for xj in self.xs]
            mean = self.y_mean + sum(a * k for a, k in zip(self.rbf_alpha, ks))
            v = _solve_linear_system(self.rbf_k_mat, ks)
            prior_var_frac = max(0.0, 1.0 - sum(ki * vi for ki, vi in zip(ks, v))) if v is not None else 1.0
            noise_var = (self.loocv_rmse or 0.0) ** 2
            signal_var = max(self.y_std ** 2, noise_var, 1e-6)
            std = math.sqrt(noise_var + signal_var * prior_var_frac)
            if extrap:
                std *= 1.25
        else:
            w = self.linear_weights
            if w is not None:
                mean = w[0] + sum(wj * xj for wj, xj in zip(w[1:], vec))
            else:
                mean = self.y_mean
            base_sd = max(self.loocv_rmse or 0.0, self.y_std * 0.15, 1e-6)
            std = base_sd * (1.0 + 0.75 * min_dist + (0.25 if extrap else 0.0))

        return {
            "response": self.name,
            "unit": str(self.spec.get("unit", "")),
            "is_measured": False,
            "prediction_status": "prospective_surrogate_prediction",
            "model_type": self.model_type,
            "predicted_mean": round(mean, 6),
            "predicted_std": round(std, 6),
            "ci95_low": round(mean - 1.96 * std, 6),
            "ci95_high": round(mean + 1.96 * std, 6),
            "min_normalized_distance_to_data": round(min_dist, 6),
            "extrapolation": extrap,
        }

    def summary(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "response": self.name,
            "unit": str(self.spec.get("unit", "")),
            "goal": str(self.spec.get("goal", "maximize")),
            "measurement_method": str(self.spec.get("measurement_method", "unspecified_requires_confirmation")),
            "historical_sample_size": self.n,
            "model_type": self.model_type,
            "directional_linear_effects_normalized": self.linear_effects,
            "notes": self.notes,
        }
        if self.loocv_rmse is not None:
            out["loocv_rmse"] = self.loocv_rmse
            out["loocv_mae"] = self.loocv_mae
            out["loocv_r2"] = self.loocv_r2
        return out


def compute_resource_budget_audit(
    plan: Dict[str, Any],
    resource_contract: Dict[str, Any],
    controls_spec: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Exact, auditable arithmetic for prospective cost, machine hours, booking blocks, and stock."""
    rc = resource_contract or {}
    points = list(plan.get("candidate_points") or [])
    n_candidates = len(points)
    replicates = int(to_float(plan.get("replicates"), to_float(rc.get("replicates_per_candidate"), 1.0)) or 1)
    replicates = max(1, replicates)
    rounds = int(to_float(plan.get("rounds"), 1.0) or 1)
    rounds = max(1, rounds)

    default_ctrl = sum(int(to_float(c.get("runs_per_round"), 1.0) or 0) for c in (controls_spec or []) if isinstance(c, dict))
    rc_ctrl = int(to_float(rc.get("control_runs_per_round"), float(default_ctrl)) or 0)
    if plan.get("control_runs") is not None:
        total_control_runs = max(0, int(to_float(plan.get("control_runs"), 0.0) or 0))
    else:
        total_control_runs = max(0, rc_ctrl * rounds)

    experimental_runs = n_candidates * replicates
    total_runs = experimental_runs + total_control_runs

    batch_capacity = max(1, int(to_float(rc.get("batch_capacity"), 1.0) or 1))
    total_batches = math.ceil(total_runs / batch_capacity) if total_runs > 0 else 0

    run_hours_per_batch = max(0.0, to_float(rc.get("run_hours_per_batch"), 1.0) or 0.0)
    run_hours_expr = rc.get("run_hours_expression")
    raw_run_hours = 0.0
    expr_errors: List[str] = []
    if run_hours_expr and points:
        per_run_hrs: List[float] = []
        for pt in points:
            params = pt.get("params") if isinstance(pt, dict) and isinstance(pt.get("params"), dict) else pt
            ok, val, err = safe_eval_expr(str(run_hours_expr), params if isinstance(params, dict) else {})
            if ok and is_finite_number(val):
                per_run_hrs.extend([max(0.0, float(val))] * replicates)
            else:
                expr_errors.append(f"run_hours_expression error: {err}")
                per_run_hrs.extend([run_hours_per_batch] * replicates)
        per_run_hrs.extend([run_hours_per_batch] * total_control_runs)
        per_run_hrs.sort(reverse=True)
        for i in range(0, len(per_run_hrs), batch_capacity):
            raw_run_hours += max(per_run_hrs[i:i + batch_capacity])
    else:
        raw_run_hours = total_batches * run_hours_per_batch

    setup_hours_per_session = max(0.0, to_float(rc.get("setup_hours_per_session"), 0.0) or 0.0)
    booking_block_hours = max(0.0, to_float(rc.get("booking_block_hours"), 0.0) or 0.0)
    max_hours_per_session = to_float(rc.get("max_hours_per_session"))
    sessions = max(1, int(to_float(plan.get("sessions"), float(rounds)) or 1)) if total_runs > 0 else 0

    # Ensure sessions suffice for max_hours_per_session if declared
    if sessions > 0 and max_hours_per_session is not None and max_hours_per_session > setup_hours_per_session:
        usable_per_session = max_hours_per_session - setup_hours_per_session
        min_sessions = math.ceil(raw_run_hours / usable_per_session) if raw_run_hours > 0 else 1
        sessions = max(sessions, min_sessions)

    raw_machine_hours = raw_run_hours + sessions * setup_hours_per_session
    if booking_block_hours > 0 and raw_machine_hours > 0:
        booked_machine_hours = math.ceil((raw_machine_hours - EPS) / booking_block_hours) * booking_block_hours
    else:
        booked_machine_hours = raw_machine_hours

    fixed_setup_cost = max(0.0, to_float(rc.get("fixed_setup_cost"), 0.0) or 0.0) if total_runs > 0 else 0.0
    cost_per_run = max(0.0, to_float(rc.get("cost_per_run"), 0.0) or 0.0)
    analysis_cost_per_run = max(0.0, to_float(rc.get("analysis_cost_per_run"), 0.0) or 0.0)
    machine_hourly_rate = max(0.0, to_float(rc.get("machine_hourly_rate"), 0.0) or 0.0)

    machine_cost = booked_machine_hours * machine_hourly_rate
    run_cost = total_runs * cost_per_run
    analysis_cost = total_runs * analysis_cost_per_run

    variable_cost_expr = rc.get("variable_cost_expression")
    variable_param_cost = 0.0
    if variable_cost_expr and points:
        for pt in points:
            params = pt.get("params") if isinstance(pt, dict) and isinstance(pt.get("params"), dict) else pt
            ok, val, err = safe_eval_expr(str(variable_cost_expr), params if isinstance(params, dict) else {})
            if ok and is_finite_number(val):
                variable_param_cost += max(0.0, float(val)) * replicates
            else:
                expr_errors.append(f"variable_cost_expression error: {err}")

    consumable_items: List[Dict[str, Any]] = []
    consumable_cost_total = 0.0
    stock_violations: List[Dict[str, Any]] = []
    for cons in rc.get("consumables") or []:
        if not isinstance(cons, dict):
            continue
        cname = str(cons.get("name", "consumable"))
        per_run_qty = max(0.0, to_float(cons.get("per_run_qty"), 0.0) or 0.0)
        unit_price = max(0.0, to_float(cons.get("unit_price"), 0.0) or 0.0)
        max_stock = to_float(cons.get("max_stock"))
        total_qty = total_runs * per_run_qty
        ccost = total_qty * unit_price
        consumable_cost_total += ccost
        item_rec: Dict[str, Any] = {
            "name": cname,
            "unit": str(cons.get("unit", "unit")),
            "per_run_qty": per_run_qty,
            "total_qty": round(total_qty, 6),
            "unit_price": unit_price,
            "total_cost": round(ccost, 6),
        }
        if max_stock is not None:
            item_rec["max_stock"] = max_stock
            item_rec["within_stock"] = total_qty <= max_stock + EPS
            if total_qty > max_stock + EPS:
                stock_violations.append({
                    "constraint_id": f"stock_{cname}",
                    "category": "consumable_stock",
                    "message": f"Consumable '{cname}' required qty {round(total_qty, 4)} > max_stock {max_stock}.",
                })
        consumable_items.append(item_rec)

    total_cost = fixed_setup_cost + machine_cost + run_cost + analysis_cost + variable_param_cost + consumable_cost_total

    # Check hard resource contract limits
    contract_violations: List[Dict[str, Any]] = list(stock_violations)
    max_budget = to_float(rc.get("max_budget"))
    max_machine_hours = to_float(rc.get("max_machine_hours"))
    max_runs = to_float(rc.get("max_runs"))
    max_days = to_float(rc.get("max_days"))

    if max_budget is not None and total_cost > max_budget + EPS:
        contract_violations.append({
            "constraint_id": "resource_max_budget",
            "category": "budget_limit",
            "actual": round(total_cost, 6),
            "limit": max_budget,
            "deficit": round(max_budget - total_cost, 6),
            "message": f"Total prospective cost {round(total_cost, 2)} {rc.get('currency', 'USD')} > max_budget {max_budget}.",
        })
    if max_machine_hours is not None and booked_machine_hours > max_machine_hours + EPS:
        contract_violations.append({
            "constraint_id": "resource_max_machine_hours",
            "category": "booking_limit",
            "actual": round(booked_machine_hours, 6),
            "limit": max_machine_hours,
            "deficit": round(max_machine_hours - booked_machine_hours, 6),
            "message": f"Booked machine hours {round(booked_machine_hours, 4)} h > max_machine_hours {max_machine_hours} h.",
        })
    if max_runs is not None and total_runs > max_runs + EPS:
        contract_violations.append({
            "constraint_id": "resource_max_runs",
            "category": "throughput_limit",
            "actual": total_runs,
            "limit": int(max_runs),
            "deficit": int(max_runs) - total_runs,
            "message": f"Total runs {total_runs} > max_runs {int(max_runs)}.",
        })
    if max_days is not None and sessions > max_days + EPS:
        contract_violations.append({
            "constraint_id": "resource_max_days",
            "category": "schedule_limit",
            "actual": sessions,
            "limit": int(max_days),
            "deficit": int(max_days) - sessions,
            "message": f"Required sessions/days {sessions} > max_days {int(max_days)}.",
        })

    warnings: List[str] = list(expr_errors)
    if (controls_spec or rc_ctrl > 0) and total_control_runs == 0 and total_runs > 0:
        warnings.append("Plan omits mandatory control runs despite controls being specified.")

    out: Dict[str, Any] = {
        "contract_basis": str(rc.get("contract_basis") or "organizer_prospective_planning_contract"),
        "currency": str(rc.get("currency") or "USD"),
        "candidate_point_count": n_candidates,
        "replicates_per_candidate": replicates,
        "experimental_runs": experimental_runs,
        "control_runs": total_control_runs,
        "total_runs": total_runs,
        "batch_capacity": batch_capacity,
        "total_batches": total_batches,
        "sessions_required": sessions,
        "raw_run_hours": round(raw_run_hours, 6),
        "setup_hours_total": round(sessions * setup_hours_per_session, 6),
        "raw_machine_hours": round(raw_machine_hours, 6),
        "booking_block_hours": booking_block_hours,
        "booked_machine_hours": round(booked_machine_hours, 6),
        "cost_breakdown": {
            "fixed_setup_cost": round(fixed_setup_cost, 6),
            "machine_cost": round(machine_cost, 6),
            "run_cost": round(run_cost, 6),
            "analysis_cost": round(analysis_cost, 6),
            "variable_param_cost": round(variable_param_cost, 6),
            "consumable_cost": round(consumable_cost_total, 6),
            "total_cost": round(total_cost, 6),
        },
        "consumables": consumable_items,
        "within_resource_contract": len(contract_violations) == 0,
        "contract_violations": contract_violations,
        "warnings": warnings,
    }
    if max_budget is not None:
        out["max_budget"] = max_budget
        out["budget_headroom"] = round(max_budget - total_cost, 6)
    if max_machine_hours is not None:
        out["max_machine_hours"] = max_machine_hours
        out["machine_hours_headroom"] = round(max_machine_hours - booked_machine_hours, 6)
    if max_runs is not None:
        out["max_runs"] = int(max_runs)
    if max_days is not None:
        out["max_days"] = int(max_days)
    return out


def _score_point_objectives(
    predictions: Dict[str, Dict[str, Any]],
    responses: List[Dict[str, Any]],
    ucb_beta: float = 1.0,
) -> Dict[str, Any]:
    """Compute scalarized utility + per-response goal attainment from surrogate predictions."""
    total_w = 0.0
    weighted_sum = 0.0
    weighted_ucb = 0.0
    per_resp: Dict[str, float] = {}
    target_checks: List[Dict[str, Any]] = []
    has_numeric = False

    for r in responses or []:
        rname = str(r.get("name", ""))
        pred = predictions.get(rname)
        if not pred or "predicted_mean" not in pred:
            continue
        has_numeric = True
        w = max(0.0, to_float(r.get("weight"), 1.0) or 1.0)
        mean = float(pred["predicted_mean"])
        std = float(pred.get("predicted_std", 0.0))
        goal = str(r.get("goal", "maximize")).lower()
        tmin = to_float(r.get("target_min"))
        tmax = to_float(r.get("target_max"))

        if goal == "minimize":
            util = -mean
            ucb_util = -(mean - ucb_beta * std)
            if tmax is not None:
                target_checks.append({
                    "response": rname,
                    "goal": "minimize",
                    "target_max": tmax,
                    "mean_meets_target": mean <= tmax + EPS,
                    "ci95_meets_target": float(pred["ci95_high"]) <= tmax + EPS,
                })
        elif goal == "target_range" and tmin is not None and tmax is not None:
            mid = 0.5 * (tmin + tmax)
            half = max(0.5 * (tmax - tmin), 1e-6)
            util = -abs(mean - mid) / half
            ucb_util = util + 0.25 * ucb_beta * (std / half)
            target_checks.append({
                "response": rname,
                "goal": "target_range",
                "target_min": tmin,
                "target_max": tmax,
                "mean_meets_target": tmin - EPS <= mean <= tmax + EPS,
                "ci95_meets_target": tmin - EPS <= float(pred["ci95_low"]) and float(pred["ci95_high"]) <= tmax + EPS,
            })
        else:
            util = mean
            ucb_util = mean + ucb_beta * std
            if tmin is not None:
                target_checks.append({
                    "response": rname,
                    "goal": "maximize",
                    "target_min": tmin,
                    "mean_meets_target": mean >= tmin - EPS,
                    "ci95_meets_target": float(pred["ci95_low"]) >= tmin - EPS,
                })

        per_resp[rname] = round(util, 6)
        weighted_sum += w * util
        weighted_ucb += w * ucb_util
        total_w += w

    return {
        "has_numeric_score": has_numeric,
        "scalarized_mean_utility": round(weighted_sum / total_w, 6) if total_w > 0 else 0.0,
        "scalarized_ucb_score": round(weighted_ucb / total_w, 6) if total_w > 0 else 0.0,
        "per_response_utility": per_resp,
        "target_checks": target_checks,
    }


def _select_maximin_subset(
    candidates: List[Dict[str, Any]],
    domain_info: Dict[str, Any],
    k: int,
    seed_first_idx: int = 0,
) -> List[Dict[str, Any]]:
    if not candidates or k <= 0:
        return []
    if len(candidates) <= k:
        return list(candidates)
    vecs = [_encode_point(c["params"], domain_info)[0] for c in candidates]
    chosen_idxs = [min(seed_first_idx, len(candidates) - 1)]
    while len(chosen_idxs) < k:
        best_i = -1
        best_min_d = -1.0
        for i in range(len(candidates)):
            if i in chosen_idxs:
                continue
            md = min(_sq_dist(vecs[i], vecs[j]) for j in chosen_idxs)
            if md > best_min_d:
                best_min_d = md
                best_i = i
        if best_i < 0:
            break
        chosen_idxs.append(best_i)
    return [candidates[i] for i in chosen_idxs]


def _max_feasible_candidate_count(
    resource_contract: Dict[str, Any],
    controls_spec: List[Dict[str, Any]],
    replicates: int,
    desired_max: int,
    sample_point: Dict[str, Any],
) -> int:
    """Find largest candidate count in [1..desired_max] that stays within the resource contract."""
    for k in range(desired_max, 0, -1):
        probe_plan = {
            "candidate_points": [{"point_id": f"probe_{i}", "params": sample_point} for i in range(k)],
            "replicates": replicates,
            "rounds": 1,
            "sessions": 1,
        }
        audit = compute_resource_budget_audit(probe_plan, resource_contract, controls_spec)
        if audit["within_resource_contract"]:
            return k
    return 0


def audit_candidate_plan(
    plan: Dict[str, Any],
    domain_info: Dict[str, Any],
    coupled_constraints: List[Dict[str, Any]],
    surrogates: Dict[str, ResponseSurrogate],
    responses: List[Dict[str, Any]],
    resource_contract: Dict[str, Any],
    controls_spec: List[Dict[str, Any]],
    ucb_beta: float,
) -> Dict[str, Any]:
    """Perform full parameter-feasibility, surrogate-prediction, and resource-contract audit on one plan version."""
    raw_points = list(plan.get("candidate_points") or [])
    audited_points: List[Dict[str, Any]] = []
    all_param_violations: List[Dict[str, Any]] = []
    extrapolation_count = 0
    utilities: List[float] = []
    ucbs: List[float] = []

    for idx, item in enumerate(raw_points, start=1):
        if isinstance(item, dict) and isinstance(item.get("params"), dict):
            pid = str(item.get("point_id") or f"P{idx}")
            params = item["params"]
        elif isinstance(item, dict):
            pid = str(item.get("point_id") or f"P{idx}")
            params = {k: v for k, v in item.items() if k != "point_id"}
        else:
            continue

        feas = check_point_feasibility(params, domain_info, coupled_constraints)
        preds = {rname: surr.predict(params) for rname, surr in surrogates.items()}
        obj = _score_point_objectives(preds, responses, ucb_beta=ucb_beta)

        if any(pr.get("extrapolation") for pr in preds.values()):
            extrapolation_count += 1
        if obj["has_numeric_score"]:
            utilities.append(obj["scalarized_mean_utility"])
            ucbs.append(obj["scalarized_ucb_score"])

        for v in feas["hard_violations"]:
            rec = dict(v)
            rec["point_id"] = pid
            all_param_violations.append(rec)

        audited_points.append({
            "point_id": pid,
            "params": params,
            "feasible": feas["feasible"],
            "hard_violations": feas["hard_violations"],
            "soft_warnings": feas["soft_warnings"],
            "margins": feas["margins"],
            "predicted_responses": preds,
            "objective_summary": obj,
        })

    resource_audit = compute_resource_budget_audit(plan, resource_contract, controls_spec)
    param_feasible = len(audited_points) > 0 and len(all_param_violations) == 0
    overall_feasible = param_feasible and resource_audit["within_resource_contract"]

    best_utility = round(max(utilities), 6) if utilities else 0.0
    mean_utility = round(sum(utilities) / len(utilities), 6) if utilities else 0.0
    best_ucb = round(max(ucbs), 6) if ucbs else 0.0

    return {
        "version": str(plan.get("version") or "v1"),
        "name": str(plan.get("name") or "candidate_plan"),
        "rationale": str(plan.get("rationale") or ""),
        "origin": str(plan.get("origin") or "provided_in_spec"),
        "source_ids": list(plan.get("source_ids") or []),
        "overall_feasible": overall_feasible,
        "parameter_domain_feasible": param_feasible,
        "resource_contract_feasible": resource_audit["within_resource_contract"],
        "candidate_point_count": len(audited_points),
        "parameter_violation_count": len(all_param_violations),
        "resource_violation_count": len(resource_audit["contract_violations"]),
        "extrapolation_point_count": extrapolation_count,
        "best_predicted_utility": best_utility,
        "mean_predicted_utility": mean_utility,
        "best_ucb_score": best_ucb,
        "has_empirical_predictions": len(utilities) > 0,
        "parameter_violations": all_param_violations,
        "resource_audit": resource_audit,
        "candidate_points": audited_points,
    }


def compute_pareto_flags(audited_plans: List[Dict[str, Any]]) -> None:
    """Annotate feasible plans with Pareto dominance over (higher utility, lower cost, lower hours)."""
    feasible_idxs = [i for i, p in enumerate(audited_plans) if p["overall_feasible"]]
    for i, p in enumerate(audited_plans):
        p["pareto_optimal"] = False
        p["dominated_by"] = []

    for i in feasible_idxs:
        pi = audited_plans[i]
        ui = pi["best_predicted_utility"] if pi["has_empirical_predictions"] else float(pi["candidate_point_count"])
        ci = pi["resource_audit"]["cost_breakdown"]["total_cost"]
        hi = pi["resource_audit"]["booked_machine_hours"]
        dom_by = []
        for j in feasible_idxs:
            if i == j:
                continue
            pj = audited_plans[j]
            uj = pj["best_predicted_utility"] if pj["has_empirical_predictions"] else float(pj["candidate_point_count"])
            cj = pj["resource_audit"]["cost_breakdown"]["total_cost"]
            hj = pj["resource_audit"]["booked_machine_hours"]
            better_or_eq = (uj >= ui - EPS) and (cj <= ci + EPS) and (hj <= hi + EPS)
            strictly_better = (uj > ui + EPS) or (cj < ci - EPS) or (hj < hi - EPS)
            if better_or_eq and strictly_better:
                dom_by.append(pj["version"])
        pi["dominated_by"] = dom_by
        pi["pareto_optimal"] = len(dom_by) == 0


def synthesize_missing_plans(
    existing_plans: List[Dict[str, Any]],
    feasible_pool: List[Dict[str, Any]],
    domain_info: Dict[str, Any],
    surrogates: Dict[str, ResponseSurrogate],
    responses: List[Dict[str, Any]],
    resource_contract: Dict[str, Any],
    controls_spec: List[Dict[str, Any]],
    search_cfg: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Ensure 3 versioned candidate plans exist for structured comparison whenever feasible points exist."""
    plans = [dict(p) for p in existing_plans]
    if len(plans) >= 3 or not feasible_pool:
        return plans

    ucb_beta = to_float(search_cfg.get("ucb_beta"), 1.5) or 1.5
    desired_k = max(1, int(to_float(search_cfg.get("candidates_per_round"), 4.0) or 4))
    base_reps = max(1, int(to_float(resource_contract.get("replicates_per_candidate"), 1.0) or 1))

    scored_pool: List[Tuple[float, float, Dict[str, Any]]] = []
    for item in feasible_pool:
        preds = {rname: surr.predict(item["params"]) for rname, surr in surrogates.items()}
        obj = _score_point_objectives(preds, responses, ucb_beta=ucb_beta)
        min_margin = min(item["margins"].values()) if item["margins"] else 0.0
        scored_pool.append((obj["scalarized_ucb_score"], min_margin, item))

    # Determine feasible batch sizes under resource contract
    sample_pt = feasible_pool[0]["params"]
    max_k = _max_feasible_candidate_count(resource_contract, controls_spec, base_reps, min(desired_k, len(feasible_pool)), sample_pt)
    if max_k == 0 and base_reps > 1:
        max_k = _max_feasible_candidate_count(resource_contract, controls_spec, 1, min(desired_k, len(feasible_pool)), sample_pt)
        use_reps = 1
    else:
        use_reps = base_reps
    k_opt = max(1, max_k) if max_k > 0 else min(desired_k, len(feasible_pool))
    k_cons = max(1, min(k_opt, max(1, k_opt // 2)))

    existing_versions = {str(p.get("version", "")) for p in plans}

    def next_version(preferred: str) -> str:
        if preferred not in existing_versions:
            existing_versions.add(preferred)
            return preferred
        idx = len(existing_versions) + 1
        while f"v{idx}" in existing_versions:
            idx += 1
        v = f"v{idx}"
        existing_versions.add(v)
        return v

    # Candidate template 1: Space-filling screening baseline
    if len(plans) < 3:
        chosen = _select_maximin_subset(feasible_pool, domain_info, k_opt, seed_first_idx=0)
        plans.append({
            "version": next_version("v1"),
            "name": "v1_feasible_screening_baseline",
            "origin": "synthesized_maximin_screening",
            "rationale": "Maximin space-filling feasible screening batch covering interior and boundary corners within hard bounds and prospective budget.",
            "replicates": use_reps,
            "rounds": 1,
            "sessions": 1,
            "candidate_points": [{"point_id": f"S{i+1}", "params": c["params"]} for i, c in enumerate(chosen)],
            "source_ids": ["S_case_json"],
        })

    # Candidate template 2: Surrogate/UCB-guided optimized batch (diverse top candidates)
    if len(plans) < 3:
        ranked = sorted(scored_pool, key=lambda t: (t[0], t[1]), reverse=True)
        top_slice = [t[2] for t in ranked[: max(k_opt * 3, k_opt)]]
        chosen_opt = _select_maximin_subset(top_slice, domain_info, k_opt, seed_first_idx=0)
        plans.append({
            "version": next_version("v2"),
            "name": "v2_constrained_pareto_optimized",
            "origin": "synthesized_surrogate_ucb",
            "rationale": "Constraint-aware surrogate/UCB-guided batch balancing predicted response gain, uncertainty reduction, and prospective budget limits.",
            "replicates": use_reps,
            "rounds": 1,
            "sessions": 1,
            "candidate_points": [{"point_id": f"O{i+1}", "params": c["params"]} for i, c in enumerate(chosen_opt)],
            "source_ids": ["S_case_json"],
        })

    # Candidate template 3: Conservative low-cost / high-safety-margin fallback
    if len(plans) < 3:
        ranked_safe = sorted(scored_pool, key=lambda t: (t[1], t[0]), reverse=True)
        safe_slice = [t[2] for t in ranked_safe[: max(k_cons * 2, k_cons)]]
        chosen_safe = _select_maximin_subset(safe_slice, domain_info, k_cons, seed_first_idx=0)
        plans.append({
            "version": next_version("v3"),
            "name": "v3_conservative_budget_fallback",
            "origin": "synthesized_conservative_fallback",
            "rationale": "Lower-cost, higher-safety-margin feasible batch preserving mandatory controls while reducing machine hours and reagent spend.",
            "replicates": use_reps,
            "rounds": 1,
            "sessions": 1,
            "candidate_points": [{"point_id": f"C{i+1}", "params": c["params"]} for i, c in enumerate(chosen_safe)],
            "source_ids": ["S_case_json"],
        })

    return plans


def select_search_strategy(
    search_cfg: Dict[str, Any],
    domain_info: Dict[str, Any],
    historical_data: List[Dict[str, Any]],
    grid_evaluated: int,
) -> Dict[str, Any]:
    requested = str(search_cfg.get("method") or "auto").lower()
    n_hist = len(historical_data or [])
    n_params = len(domain_info["parameters"])

    if requested == "auto":
        if n_hist >= 4:
            chosen = "sequential_bayesian_ucb"
            why = f"Selected sequential UCB over finite feasible domain because {n_hist} historical runs allow LOOCV-validated surrogate modeling."
        elif grid_evaluated <= 64 and n_params <= 3:
            chosen = "constrained_grid_pareto"
            why = f"Selected constrained grid Pareto screening because finite feasible space ({grid_evaluated} grid points, {n_params} params) is compact and no tabular history is fitted."
        else:
            chosen = "staged_screening"
            why = f"Selected staged maximin screening -> local refinement because historical sample count ({n_hist}) is below surrogate CV threshold."
    else:
        chosen = requested
        why = f"Used search strategy '{requested}' specified in case/optimization specification."

    return {
        "selected_method": chosen,
        "selection_rationale": why,
        "rounds_planned": int(to_float(search_cfg.get("rounds"), 2.0) or 2),
        "candidates_per_round": int(to_float(search_cfg.get("candidates_per_round"), 4.0) or 4),
        "ucb_beta": to_float(search_cfg.get("ucb_beta"), 1.5) or 1.5,
        "initial_point_rule": str(
            search_cfg.get("initial_point_rule")
            or "Start from feasible interior and maximin space-filling points verified against hard bounds and coupled constraints."
        ),
        "update_rule": str(
            search_cfg.get("update_rule")
            or "After each batch, check control drift, refit regularized surrogate via LOOCV, and tighten active bounds if safety margins shrink."
        ),
        "stopping_criteria": list(
            search_cfg.get("stopping_criteria")
            or [
                "All primary response targets satisfied with 95% confidence interval inside specification",
                "Remaining prospective budget or machine hours cannot fund one complete batch plus controls",
                "Predicted incremental response gain falls below acceptable measurement noise floor",
                "Safety, equipment fault, or constraint-infeasibility stop rule triggered",
            ]
        ),
    }


def detect_objective_conflicts(surrogates: Dict[str, ResponseSurrogate], responses: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Detect competing response objectives where increasing a parameter helps one response and hurts another."""
    conflicts: List[Dict[str, Any]] = []
    goal_sign = {"maximize": 1.0, "minimize": -1.0}
    resp_goals = {str(r["name"]): str(r.get("goal", "maximize")).lower() for r in responses or [] if r.get("name")}
    rnames = [r for r in resp_goals if r in surrogates and surrogates[r].linear_effects]

    for r1, r2 in itertools.combinations(rnames, 2):
        s1 = goal_sign.get(resp_goals[r1])
        s2 = goal_sign.get(resp_goals[r2])
        if s1 is None or s2 is None:
            continue
        eff1 = surrogates[r1].linear_effects
        eff2 = surrogates[r2].linear_effects
        for pname in eff1:
            if pname not in eff2:
                continue
            d1 = eff1[pname] * s1
            d2 = eff2[pname] * s2
            if d1 * d2 < -1e-4:
                conflicts.append({
                    "parameter": pname,
                    "response_a": r1,
                    "response_b": r2,
                    "effect_a_toward_goal": round(d1, 6),
                    "effect_b_toward_goal": round(d2, 6),
                    "resolution": "Use Pareto frontier and explicit weighted cost-response trade-off rather than single-objective optimization.",
                })
    return conflicts


def run_constrained_optimization(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Execute end-to-end constrained parameter optimization, plan auditing, and diagnostics."""
    parameters = list(spec.get("parameters") or [])
    coupled = list(spec.get("coupled_constraints") or [])
    responses = list(spec.get("responses") or [])
    historical_data = list(spec.get("historical_data") or [])
    resource_contract = dict(spec.get("resource_contract") or {})
    controls = list(spec.get("controls") or [])
    search_cfg = dict(spec.get("search_strategy") or {})
    provided_plans = list(spec.get("candidate_plans") or [])

    domain_info = analyze_parameter_domains(parameters)
    enum_info = enumerate_feasible_candidates(domain_info, coupled)
    feasible_pool = enum_info["feasible_points"]

    surrogates: Dict[str, ResponseSurrogate] = {
        str(r["name"]): ResponseSurrogate(r, domain_info, historical_data)
        for r in responses
        if isinstance(r, dict) and r.get("name")
    }
    surrogate_summaries = [s.summary() for s in surrogates.values()]
    objective_conflicts = detect_objective_conflicts(surrogates, responses)
    strategy = select_search_strategy(search_cfg, domain_info, historical_data, enum_info["grid_evaluated"])

    preserve_exact = bool(spec.get("preserve_exact_candidate_plans", False))
    candidate_plans = provided_plans if preserve_exact else synthesize_missing_plans(
        provided_plans, feasible_pool, domain_info, surrogates, responses, resource_contract, controls, search_cfg
    )

    ucb_beta = strategy["ucb_beta"]
    audited_plans = [
        audit_candidate_plan(
            pl, domain_info, coupled, surrogates, responses, resource_contract, controls, ucb_beta
        )
        for pl in candidate_plans
    ]

    # If provided plans all failed constraints/budget while a feasible point exists, attempt one verified repair
    if (
        not preserve_exact
        and feasible_pool
        and audited_plans
        and not any(p["overall_feasible"] for p in audited_plans)
    ):
        repaired_candidates = synthesize_missing_plans(
            [], feasible_pool, domain_info, surrogates, responses, resource_contract, controls, search_cfg
        )
        for cand in repaired_candidates:
            cand["version"] = f"v{len(audited_plans) + 1}_repaired"
            cand["name"] = "repaired_feasible_plan"
            cand["origin"] = "synthesized_constraint_repair"
            cand["rationale"] = (
                "Synthesized verified repair after all supplied candidate plans violated hard bounds or resource contracts."
            )
            rep_audit = audit_candidate_plan(
                cand, domain_info, coupled, surrogates, responses, resource_contract, controls, ucb_beta
            )
            if rep_audit["overall_feasible"]:
                audited_plans.append(rep_audit)
                break

    compute_pareto_flags(audited_plans)

    # Select best overall feasible plan
    feasible_plans = [p for p in audited_plans if p["overall_feasible"]]
    recommended_plan: Optional[Dict[str, Any]] = None
    if feasible_plans:
        feasible_plans_sorted = sorted(
            feasible_plans,
            key=lambda p: (
                1 if p["pareto_optimal"] else 0,
                p["best_predicted_utility"] if p["has_empirical_predictions"] else float(p["candidate_point_count"]),
                -p["resource_audit"]["cost_breakdown"]["total_cost"],
                -p["extrapolation_point_count"],
            ),
            reverse=True,
        )
        recommended_plan = feasible_plans_sorted[0]

    # Determine honest execution status and exception diagnostics
    data_gaps = list(spec.get("data_gaps") or [])
    if not parameters:
        data_gaps.append("No experimental parameters defined in optimization_spec.json.")
    if not responses:
        data_gaps.append("No response metrics defined in optimization_spec.json.")
    if not historical_data:
        data_gaps.append("No tabular historical response measurements provided; empirical surrogate predictions unavailable.")

    infeasibility_conflicts = list(enum_info["infeasibility_iis"])
    if not feasible_plans and audited_plans:
        for ap in audited_plans:
            for rv in ap["resource_audit"]["contract_violations"]:
                infeasibility_conflicts.append({
                    "conflict_id": f"{ap['version']}_{rv['constraint_id']}",
                    "type": "resource_contract_violation",
                    "plan_version": ap["version"],
                    "message": rv["message"],
                })

    if not parameters:
        status = "blocked"
        decision_action = "escalate_for_missing_inputs"
        decision_summary = "Cannot design executable parameter plan because no finite parameter domains were provided."
    elif not feasible_pool:
        status = "infeasible"
        decision_action = "terminate_or_escalate_for_constraint_revision"
        decision_summary = (
            f"No feasible parameter combination exists within hard equipment/material/safety bounds "
            f"({len(infeasibility_conflicts)} conflict(s) identified). Do not execute; escalate to domain expert."
        )
    elif recommended_plan is None:
        status = "infeasible"
        decision_action = "degrade_scope_or_request_budget_increase"
        decision_summary = (
            "Parameter domain is feasible, but no audited candidate plan satisfies the prospective "
            "resource/price/booking contract. Escalate for budget/booking revision or reduced-scope batch."
        )
    elif data_gaps:
        status = "partial"
        decision_action = "proceed_with_screening_after_confirmations"
        decision_summary = (
            f"Selected verified feasible plan '{recommended_plan['version']}' ({recommended_plan['name']}) "
            f"within all hard bounds and prospective resource limits, with documented data gaps requiring screening."
        )
    else:
        status = "completed"
        decision_action = "ready_for_expert_signoff_before_execution"
        decision_summary = (
            f"Selected verified feasible plan '{recommended_plan['version']}' ({recommended_plan['name']}) "
            f"satisfying all hard parameter/coupled constraints and prospective resource/booking contracts."
        )

    # Build versioned change records comparing plans sequentially
    change_records: List[Dict[str, Any]] = []
    for idx, ap in enumerate(audited_plans):
        if idx == 0:
            change_records.append({
                "version": ap["version"],
                "action": "initial_audit",
                "summary": (
                    f"Audited {ap['version']} ({ap['name']}): {ap['candidate_point_count']} point(s), "
                    f"feasible={ap['overall_feasible']}, total_cost={ap['resource_audit']['cost_breakdown']['total_cost']} "
                    f"{ap['resource_audit']['currency']}, booked_hours={ap['resource_audit']['booked_machine_hours']} h."
                ),
            })
        else:
            prev = audited_plans[idx - 1]
            cost_delta = round(
                ap["resource_audit"]["cost_breakdown"]["total_cost"]
                - prev["resource_audit"]["cost_breakdown"]["total_cost"],
                6,
            )
            hrs_delta = round(
                ap["resource_audit"]["booked_machine_hours"]
                - prev["resource_audit"]["booked_machine_hours"],
                6,
            )
            viol_delta = (
                (ap["parameter_violation_count"] + ap["resource_violation_count"])
                - (prev["parameter_violation_count"] + prev["resource_violation_count"])
            )
            change_records.append({
                "version": ap["version"],
                "from_version": prev["version"],
                "action": "plan_comparison_revision",
                "cost_delta": cost_delta,
                "booked_hours_delta": hrs_delta,
                "violation_count_delta": viol_delta,
                "summary": (
                    f"Compared {ap['version']} vs {prev['version']}: feasible {prev['overall_feasible']}->{ap['overall_feasible']}, "
                    f"cost_delta={cost_delta:+} {ap['resource_audit']['currency']}, "
                    f"hours_delta={hrs_delta:+} h, violation_delta={viol_delta:+}."
                ),
            })

    return {
        "status": status,
        "decision_action": decision_action,
        "decision_summary": decision_summary,
        "domain_analysis": domain_info,
        "feasible_grid_size": len(feasible_pool),
        "grid_evaluated": enum_info["grid_evaluated"],
        "surrogate_models": surrogate_summaries,
        "objective_conflicts": objective_conflicts,
        "search_strategy": strategy,
        "audited_plans": audited_plans,
        "recommended_plan": recommended_plan,
        "infeasibility_conflicts": infeasibility_conflicts,
        "data_gaps": data_gaps,
        "change_records": change_records,
    }
