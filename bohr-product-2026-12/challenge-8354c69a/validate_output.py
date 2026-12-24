#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate experiment interpretation result.json (structure + honest evidence)."""
import argparse
import json
import math
import sys

STATUS = {"success", "partial", "unable_to_determine", "failed"}
DIRECTIONS = {"rise", "fall", "plateau", "insufficient_points"}
STRENGTH = {"high", "medium", "low", "insufficient"}
STRENGTH_RANK = {"high": 0, "medium": 1, "low": 2, "insufficient": 3}
STAT_BASIS = {"series", "replicate_group", "pooled"}
DEVIATION_BASIS = {"value", "replicate"}
PLAN_KEYS = ("experiment_plan", "basis_and_risks", "confirmations")


def _s(v):
    return isinstance(v, str) and v.strip() != ""


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _str_list(v):
    return isinstance(v, list) and all(_s(x) for x in v)


def _check_plan_sections(res, errors, warnings):
    for key in PLAN_KEYS:
        if key not in res:
            warnings.append("result.%s absent: the task output table lists 实验方案/依据与风险/确认项" % key)
    plan = res.get("experiment_plan")
    if plan is None:
        pass
    elif not isinstance(plan, dict):
        errors.append("result.experiment_plan must be an object")
    else:
        if not _s(plan.get("status")):
            errors.append("experiment_plan.status missing")
        for key in ("hypotheses", "steps", "variables", "controls", "readout_criteria", "targets", "missing_inputs"):
            if not isinstance(plan.get(key), list):
                errors.append("experiment_plan.%s must be a list" % key)
        for key in ("hypotheses", "steps"):
            if isinstance(plan.get(key), list) and not plan.get(key):
                errors.append("experiment_plan.%s must not be empty" % key)
        if not _str_list(plan.get("hypotheses")) or not _str_list(plan.get("steps")):
            errors.append("experiment_plan.hypotheses/steps entries must be non-empty strings")
        if not isinstance(plan.get("parameters"), (dict, list)):
            errors.append("experiment_plan.parameters must be an object or list")
        resources = plan.get("resources")
        if not (isinstance(resources, (list, dict)) or _s(resources)):
            errors.append("experiment_plan.resources missing")
    risks = res.get("basis_and_risks")
    if risks is None:
        pass
    elif not isinstance(risks, dict):
        errors.append("result.basis_and_risks must be an object")
    else:
        for key in ("basis", "risks"):
            if not _str_list(risks.get(key)) or not risks.get(key):
                errors.append("basis_and_risks.%s must be a non-empty list of strings" % key)
    confirms = res.get("confirmations")
    if confirms is None:
        pass
    elif not isinstance(confirms, list):
        errors.append("result.confirmations must be a list")
    else:
        for i, c in enumerate(confirms):
            if not isinstance(c, dict) or not _s(c.get("item")):
                errors.append("confirmation[%d] needs item" % i)
            elif not _s(c.get("status")):
                errors.append("confirmation[%d] needs status" % i)


def validate(obj, case_obj=None):
    errors, warnings = [], []
    if not isinstance(obj, dict):
        return ["root must be a JSON object"], warnings
    if not _s(obj.get("case_id")):
        errors.append("case_id missing or empty")
    if case_obj and isinstance(case_obj, dict):
        want = case_obj.get("case_id")
        if want and str(want) != str(obj.get("case_id")):
            errors.append("case_id mismatch: case=%s result=%s" % (want, obj.get("case_id")))
    res = obj.get("result")
    if not isinstance(res, dict):
        errors.append("result must be an object")
        res = {}
    for key in ("summary",):
        if not _s(res.get(key)):
            errors.append("result.%s missing or empty" % key)
    for key in ("trends", "anomalies", "possible_causes", "verification_steps", "next_steps"):
        if not isinstance(res.get(key), list):
            errors.append("result.%s must be a list" % key)
    cov = res.get("coverage")
    if not isinstance(cov, dict):
        errors.append("result.coverage must be an object")
        cov = {}
    n_rec = cov.get("n_records")
    if not _int(n_rec) or n_rec < 0:
        errors.append("result.coverage.n_records must be a non-negative integer")
    n_ser = cov.get("n_series")
    if not _int(n_ser) or n_ser < 0:
        errors.append("result.coverage.n_series must be a non-negative integer")
    for t in res.get("trends", []) or []:
        if not isinstance(t, dict):
            errors.append("trend entry must be an object")
            continue
        if t.get("direction") not in DIRECTIONS:
            errors.append("trend direction invalid: %r" % (t.get("direction"),))
        if not _int(t.get("n")) or t.get("n") < 1:
            errors.append("trend n must be positive integer")
        elif t.get("n") < 2 and t.get("direction") != "insufficient_points":
            errors.append("trend with n < 2 must use direction 'insufficient_points'")
        if not _s(t.get("evidence")):
            errors.append("trend evidence missing")
    for a in res.get("anomalies", []) or []:
        if not isinstance(a, dict):
            errors.append("anomaly entry must be an object")
            continue
        for key in ("record_id", "rule", "evidence"):
            if not _s(a.get(key)):
                errors.append("anomaly.%s missing" % key)
        # x may be null when the input has no x field; y must be numeric
        if a.get("x") is not None and not _num(a.get("x")):
            errors.append("anomaly.x must be numeric or null")
        if not _num(a.get("y")):
            errors.append("anomaly.y must be numeric")
        if not _num(a.get("threshold")):
            errors.append("anomaly.threshold must be numeric")
        if "z" in a and a.get("z") is not None and not _num(a.get("z")):
            errors.append("anomaly.z must be numeric or null")
        if a.get("stat_basis") is not None and a.get("stat_basis") not in STAT_BASIS:
            errors.append("anomaly.stat_basis invalid: %r" % (a.get("stat_basis"),))
        if a.get("deviation_basis") is not None and a.get("deviation_basis") not in DEVIATION_BASIS:
            errors.append("anomaly.deviation_basis invalid: %r" % (a.get("deviation_basis"),))
    prev_rank = -1
    order_warned = False
    for c in res.get("possible_causes", []) or []:
        if not isinstance(c, dict):
            errors.append("possible_cause entry must be an object")
            continue
        if not _s(c.get("cause")):
            errors.append("possible_cause.cause missing")
        st_val = c.get("evidence_strength")
        if st_val not in STRENGTH:
            errors.append("possible_cause.evidence_strength invalid: %r" % (st_val,))
        else:
            rank = STRENGTH_RANK[st_val]
            if rank < prev_rank and not order_warned:
                warnings.append("possible_causes not sorted by evidence_strength (high -> medium -> low -> insufficient)")
                order_warned = True
            prev_rank = rank
        if not _s(c.get("support")):
            errors.append("possible_cause.support missing (no evidence)")
        if not _s(c.get("exclude")):
            errors.append("possible_cause.exclude missing")
    for v in res.get("verification_steps", []) or []:
        if not isinstance(v, dict):
            errors.append("verification_steps entry must be an object")
            continue
        if not _s(v.get("step")):
            errors.append("verification step missing")
        if not _s(v.get("evidence_ref")):
            errors.append("verification step evidence_ref missing")
    for v in res.get("next_steps", []) or []:
        if not isinstance(v, dict):
            errors.append("next_steps entry must be an object")
            continue
        if not _s(v.get("step")):
            errors.append("next step missing")
        if not _s(v.get("rationale")):
            errors.append("next step rationale missing")
    _check_plan_sections(res, errors, warnings)
    ev = obj.get("evidence")
    if not isinstance(ev, list) or not ev:
        errors.append("evidence must be a non-empty list")
    else:
        for e in ev:
            if not isinstance(e, dict) or not _s(e.get("material_id")) or not _s(e.get("supports")):
                errors.append("evidence entries need material_id and supports")
    st = obj.get("status")
    if not isinstance(st, dict):
        errors.append("status must be an object {code, reason}")
        st = {}
    if st.get("code") not in STATUS:
        errors.append("status.code invalid: %r" % (st.get("code"),))
    if st.get("code") != "success" and not _s(st.get("reason")):
        errors.append("non-success status needs reason")
    if st.get("code") == "success" and n_rec == 0:
        errors.append("status success but coverage.n_records == 0")
    if st.get("code") == "success" and n_ser == 0:
        errors.append("status success but coverage.n_series == 0")
    if not isinstance(obj.get("uncertainties"), list):
        errors.append("uncertainties must be a list")
    if case_obj and isinstance(case_obj, dict):
        contract = case_obj.get("output_contract")
        if isinstance(contract, dict):
            for field in contract:
                if field not in obj and field not in res and field != "case_id":
                    warnings.append("output_contract field not present: %s" % field)
            for field in obj:
                if field not in contract and field not in ("case_id", "result", "evidence", "status", "uncertainties"):
                    warnings.append("extra top-level field: %s" % field)
    return errors, warnings


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("--case", default="")
    args = ap.parse_args(argv)
    try:
        with open(args.result, "r", encoding="utf-8-sig") as f:
            obj = json.load(f)
        case_obj = None
        if args.case:
            with open(args.case, "r", encoding="utf-8-sig") as f:
                case_obj = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        errors, warnings = validate(obj, case_obj)
    except (TypeError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    for w in warnings:
        print("WARNING: " + w)
    for e in errors:
        print("ERROR: " + e)
    print("RESULT: %s (%d errors, %d warnings)" % ("VALID" if not errors else "INVALID", len(errors), len(warnings)))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
