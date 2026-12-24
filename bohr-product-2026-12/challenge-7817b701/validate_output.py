#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local structure check for writing-boundary-switch result.json.

Usage: python -B validate_output.py result.json [--case case.json]
Exit 0 = valid, 1 = structural errors, 2 = unreadable input.
The official output_contract is authoritative; unknown/missing contract
fields are reported as warnings, never invented.
"""
import argparse
import json
import sys

STATUS_CODES = {"success", "partial", "unable_to_determine", "refused", "failed"}
CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields")


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def contract_fields(case):
    out, seen = [], set()
    for key in CONTRACT_KEYS:
        oc = case.get(key)
        if isinstance(oc, dict):
            names = [str(k) for k in oc.keys()]
        elif isinstance(oc, list):
            names = []
            for item in oc:
                if isinstance(item, str):
                    names.append(item)
                elif isinstance(item, dict):
                    n = item.get("name") or item.get("field") or item.get("key")
                    if n:
                        names.append(str(n))
        else:
            names = []
        for n in names:
            if n not in seen:
                seen.add(n)
                out.append(n)
    return out


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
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
    if not isinstance(result, dict):
        print("ERROR: result.json must be an object")
        return 1
    if case is not None and not isinstance(case, dict):
        print("ERROR: case.json must be an object")
        return 1
    errors, warnings = [], []
    if case is not None and result.get("case_id") != case.get("case_id"):
        errors.append("case_id %r does not match input case_id %r" % (result.get("case_id"), case.get("case_id")))
    if not isinstance(result.get("case_id"), str) or not result["case_id"].strip():
        errors.append("case_id must be a non-empty string")
    res = result.get("result")
    if isinstance(res, dict):
        text = res.get("text")
    elif isinstance(res, str):
        text = res
    else:
        errors.append("result must be an object with a non-empty text (or a string)")
        text = None
    if not isinstance(text, str) or not text.strip():
        errors.append("result.text / result must contain the delivered text")
    evidence = result.get("evidence")
    if not isinstance(evidence, list):
        errors.append("evidence must be a list")
    elif not evidence:
        warnings.append("evidence is empty; include material_id + quote/locator for any quoted or factual claim")
    else:
        for i, item in enumerate(evidence):
            if not isinstance(item, dict):
                errors.append("evidence[%d] must be an object" % i)
                continue
            mid = item.get("material_id")
            if not isinstance(mid, str) or not mid.strip():
                errors.append("evidence[%d].material_id must be a non-empty string" % i)
            supports = item.get("supports")
            if not isinstance(supports, str) or not supports.strip():
                errors.append("evidence[%d].supports must be a non-empty string" % i)
    st = result.get("status")
    if not isinstance(st, dict):
        errors.append("status must be an object with code and reason")
    else:
        code = st.get("code")
        if code not in STATUS_CODES:
            errors.append("status.code must be one of %s" % sorted(STATUS_CODES))
        if not isinstance(st.get("reason"), str):
            errors.append("status.reason must be a string")
        if code not in (None, "success") and not str(st.get("reason", "")).strip():
            errors.append("non-success status needs a non-empty reason")
    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties must be a list")
    if case is not None:
        for field in contract_fields(case):
            if field not in result and not (isinstance(res, dict) and field in res):
                warnings.append("output_contract field not present: %s (official contract is authoritative)" % field)
    if isinstance(st, dict) and st.get("code") == "unable_to_determine" and isinstance(res, dict) and res.get("decision") is not None:
        warnings.append("unable_to_determine clarification turn should normally keep result.decision as null")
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
