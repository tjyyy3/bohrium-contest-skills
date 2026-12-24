#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local structure check for search-coverage result.json.

Usage: python -B validate_output.py result.json [--case case.json]
Exit 0 = valid, 1 = structural errors, 2 = unreadable input.
Checks coverage arithmetic (overall, before/after supplementary), hit matrix
versus numerator, supplementary gains versus remaining omissions, per-omission
evidence and status honesty.  The official output_contract is authoritative;
unknown/missing contract fields are warnings only.
"""
import argparse
import json
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

STATUS_CODES = {"success", "partial", "unable_to_determine", "refused", "failed"}
ALLOWED_CLASS = {"query_term_gap", "field_restriction", "time_window_cut", "source_not_indexed", "identifier_anomaly", "inconclusive"}
HIT_STATUS = {"matched", "unmatched", "unavailable", "ambiguous"}
CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields")


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def contract_fields(case):
    out = []
    for key in CONTRACT_KEYS:
        oc = case.get(key)
        if isinstance(oc, dict):
            out.extend(str(k) for k in oc.keys())
        elif isinstance(oc, list):
            for item in oc:
                if isinstance(item, str):
                    out.append(item)
                elif isinstance(item, dict):
                    n = item.get("name") or item.get("field") or item.get("key")
                    if n:
                        out.append(str(n))
    return list(dict.fromkeys(out))


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("--case")
    args = ap.parse_args(argv)
    try:
        result = load(args.result)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    case = None
    if args.case:
        try:
            case = load(args.case)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
    errors, warnings = [], []
    if not isinstance(result, dict):
        print("ERROR: result.json must be an object")
        return 1
    if case is not None and not isinstance(case, dict):
        print("ERROR: case.json must be an object")
        return 1
    if case is not None and result.get("case_id") != case.get("case_id"):
        errors.append("case_id %r does not match input case_id %r" % (result.get("case_id"), case.get("case_id")))
    if not isinstance(result.get("case_id"), str) or not result["case_id"].strip():
        errors.append("case_id must be a non-empty string")
    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result must be an object")
        res = {}
    st = result.get("status")
    status_code = st.get("code") if isinstance(st, dict) else None
    status_reason = str(st.get("reason", "")).lower() if isinstance(st, dict) else ""
    limits_text = " ".join(str(x) for x in (res.get("limits") or []) if x).lower()
    retrieval_missing = (
        status_code in {"unable_to_determine", "partial"}
        and ("retrieval records missing" in limits_text or "retrieval records missing" in status_reason)
    )
    den = num = cov_val = None
    cov = res.get("coverage")
    if not isinstance(cov, dict):
        errors.append("result.coverage must be an object")
    else:
        den, num, c, om = cov.get("denominator"), cov.get("numerator"), cov.get("coverage"), cov.get("omission_rate")
        cov_val = c
        if not _count(den):
            errors.append("result.coverage.denominator must be a non-negative integer")
            den = None
        if not _count(num):
            errors.append("result.coverage.numerator must be a non-negative integer")
            num = None
        if den is not None and num is not None and num > den:
            errors.append("coverage numerator exceeds denominator (%s > %s)" % (num, den))
        if den == 0:
            if c is not None or om is not None:
                errors.append("coverage must be null when denominator is 0, not invented")
        elif den and num is not None:
            if c is None and om is None and retrieval_missing and num == 0:
                pass
            else:
                expect = num / den
                if not isinstance(c, (int, float)) or abs(float(c) - expect) > 1e-6:
                    errors.append("coverage value %r inconsistent with numerator/denominator (%s/%s)" % (c, num, den))
                if not isinstance(om, (int, float)) or abs(float(om) - (1 - expect)) > 1e-6:
                    errors.append("omission_rate %r inconsistent with coverage %r" % (om, c))

    def check_block(label):
        """Validate an optional {numerator, coverage} block; return its numerator or None."""
        blk = res.get(label)
        if blk is None:
            return None
        if not isinstance(blk, dict):
            errors.append("result.%s must be an object" % label)
            return None
        n = blk.get("numerator")
        if not _count(n):
            errors.append("result.%s.numerator must be a non-negative integer" % label)
            n = None
        if n is not None and den is not None and n > den:
            errors.append("result.%s.numerator exceeds denominator (%s > %s)" % (label, n, den))
        c = blk.get("coverage")
        if den == 0 and c is not None:
            errors.append("result.%s.coverage must be null when denominator is 0" % label)
        elif den and n is not None:
            if c is None and cov_val is None and retrieval_missing and n == 0:
                pass
            elif not isinstance(c, (int, float)) or abs(float(c) - n / den) > 1e-6:
                errors.append("result.%s.coverage %r inconsistent with numerator/denominator (%s/%s)" % (label, c, n, den))
        return n

    base_n = check_block("coverage_before_supplementary")
    after_n = check_block("coverage_after_supplementary")
    if base_n is not None and after_n is not None and after_n < base_n:
        errors.append("coverage_after_supplementary (%s) is below the baseline (%s)" % (after_n, base_n))
    ref_blk = res.get("reference_set")
    if isinstance(ref_blk, dict) and den is not None and _count(ref_blk.get("n_eligible")) and ref_blk["n_eligible"] != den:
        errors.append("reference_set.n_eligible (%s) does not match coverage.denominator (%s)" % (ref_blk["n_eligible"], den))
    hm = res.get("hit_matrix")
    if not isinstance(hm, list) or not hm:
        errors.append("result.hit_matrix must be a non-empty list (one row per reference item)")
        hm = hm if isinstance(hm, list) else []
    matched_rows = 0
    statuses = {}
    has_ambiguous = False
    for i, h in enumerate(hm):
        if not isinstance(h, dict):
            errors.append("hit_matrix[%d] must be an object" % i)
            continue
        rid = str(h.get("reference_id") or "").strip()
        if not rid:
            errors.append("hit_matrix[%d].reference_id required" % i)
        elif rid in statuses:
            errors.append("hit_matrix[%d] duplicates reference_id %r" % (i, rid))
        statuses[rid] = h.get("status")
        if h.get("status") not in HIT_STATUS:
            errors.append("hit_matrix[%d].status %r not allowed" % (i, h.get("status")))
        if h.get("status") == "ambiguous":
            has_ambiguous = True
        if h.get("status") == "matched":
            matched_rows += 1
            if not str(h.get("matched_record_id") or "").strip() or not str(h.get("match_method") or "").strip():
                errors.append("hit_matrix[%d] matched row needs matched_record_id and match_method" % i)
        elif h.get("matched_record_id") is not None:
            errors.append("hit_matrix[%d] non-matched row must not carry a matched_record_id" % i)
    if den is not None and num is not None and matched_rows != num:
        errors.append("hit_matrix has %d matched rows but coverage.numerator is %d" % (matched_rows, num))
    mc = res.get("missed_classification")
    if not isinstance(mc, list):
        errors.append("result.missed_classification must be a list")
        mc = []
    seen_mc = set()
    has_inconclusive = False
    for i, m in enumerate(mc):
        if not isinstance(m, dict):
            errors.append("missed_classification[%d] must be an object" % i)
            continue
        rid = str(m.get("reference_id") or "").strip()
        if not rid:
            errors.append("missed_classification[%d].reference_id required" % i)
        elif rid in seen_mc:
            errors.append("missed_classification[%d] duplicates reference_id %r" % (i, rid))
        seen_mc.add(rid)
        if m.get("classification") not in ALLOWED_CLASS:
            errors.append("missed_classification[%d].classification %r not allowed" % (i, m.get("classification")))
        if m.get("classification") == "inconclusive":
            has_inconclusive = True
        if not isinstance(m.get("evidence"), str) or not m["evidence"].strip():
            errors.append("missed_classification[%d].evidence must be a non-empty string naming query/field/window/source" % i)
        if statuses.get(rid) == "matched":
            errors.append("missed_classification lists %s but hit_matrix marks it matched" % rid)
        elif statuses.get(rid) == "unavailable":
            errors.append("missed_classification lists %s but hit_matrix marks it unavailable" % rid)
    if cov_val is not None:
        for rid, hst in statuses.items():
            if hst in {"unmatched", "ambiguous"} and rid not in seen_mc:
                errors.append("hit_matrix marks %s as %s but missed_classification has no entry for it" % (rid, hst))
    supp = res.get("supplementary")
    if not isinstance(supp, list):
        errors.append("result.supplementary must be a list (may be empty if no supplementary search)")
        supp = []
    total_new = 0
    running_n = base_n
    for i, s in enumerate(supp):
        if not isinstance(s, dict) or not str(s.get("query_id") or "").strip():
            errors.append("supplementary[%d] must be an object with query_id" % i)
            continue
        k = s.get("newly_covered")
        if not _count(k):
            errors.append("supplementary[%d].newly_covered must be a non-negative integer" % i)
            continue
        total_new += k
        new_ids = s.get("newly_covered_ids")
        if isinstance(new_ids, list) and len(new_ids) != k:
            errors.append("supplementary[%d].newly_covered_ids length (%d) != newly_covered (%d)" % (i, len(new_ids), k))
        gain = s.get("marginal_gain")
        if gain is not None and (not isinstance(gain, (int, float)) or not den or abs(float(gain) - k / den) > 1e-6):
            errors.append("supplementary[%d].marginal_gain %r inconsistent with newly_covered/denominator (%s/%s)" % (i, gain, k, den))
        got = s.get("covered_reference_items")
        if _count(got) and k > got:
            errors.append("supplementary[%d].newly_covered (%s) exceeds covered_reference_items (%s)" % (i, k, got))
        if running_n is not None and den:
            running_n += k
            ca = s.get("coverage_after")
            if ca is not None and (not isinstance(ca, (int, float)) or abs(float(ca) - running_n / den) > 1e-6):
                errors.append("supplementary[%d].coverage_after %r inconsistent with cumulative numerator %s/%s" % (i, ca, running_n, den))
    if total_new and base_n is not None and den is not None and base_n + total_new > den:
        errors.append("supplementary newly_covered total (%s) exceeds the omissions left after the baseline (%s)" % (total_new, den - base_n))
    if supp and base_n is not None and after_n is not None and base_n + total_new != after_n:
        errors.append("coverage_after_supplementary.numerator (%s) != baseline (%s) + newly_covered (%s)" % (after_n, base_n, total_new))
    if after_n is not None and num is not None and after_n != num:
        errors.append("coverage_after_supplementary.numerator (%s) != coverage.numerator (%s)" % (after_n, num))
    ev = result.get("evidence")
    if not isinstance(ev, list) or not ev:
        errors.append("evidence must be a non-empty list (sources/locators everyone can re-check)")
    else:
        for i, item in enumerate(ev):
            if not isinstance(item, dict) or not str(item.get("material_id") or "").strip() or not str(item.get("supports") or "").strip():
                errors.append("evidence[%d] needs non-empty material_id and supports" % i)
    if not isinstance(st, dict):
        errors.append("status must be an object with code and reason")
    else:
        if status_code not in STATUS_CODES:
            errors.append("status.code must be one of %s" % sorted(STATUS_CODES))
        if not isinstance(st.get("reason"), str):
            errors.append("status.reason must be a string")
        if status_code not in (None, "success") and not str(st.get("reason", "")).strip():
            errors.append("non-success status needs a non-empty reason")
        if status_code == "success":
            if cov_val is None:
                errors.append("status.code cannot be 'success' when coverage is null")
            if has_ambiguous or has_inconclusive:
                errors.append("status.code cannot be 'success' when ambiguous hits or inconclusive omissions remain")
    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties must be a list")
    if case is not None:
        for field in contract_fields(case):
            if field not in result and field not in res:
                warnings.append("output_contract field not present: %s (official contract is authoritative)" % field)
    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        print("RESULT: INVALID (%d errors, %d warnings)" % (len(errors), len(warnings)))
        return 1
    print("RESULT: VALID (0 errors, %d warnings)" % len(warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
