#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate a methods/statistics review result.json.

Usage:
  python -B validate_output.py result.json [--case case.json] [--index source_index.json]
Exit 0 = valid, 1 = structural errors, 2 = unreadable file.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import os

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from review_common import (  # noqa: E402
    FINDING_STATUS_ALLOWED,
    OVERALL_STATUS_ALLOWED,
    SEVERITY_ALLOWED,
    SUMMARY_RESULT_ALLOWED,
    TYPE_ALLOWED,
    extract_contract_fields,
    extract_nested_result_fields,
    extract_quote,
    has_locator,
    load_json_safe,
    quote_in_source,
)


def validate(result, case=None, source_text=None, per_material=None):
    """Validate result dict against structural rules and optional case/source.

    Returns (errors, warnings, n_findings).
    """
    errors, warnings = [], []
    if not isinstance(result, dict):
        return ["result.json must be an object"], warnings, 0
    if case is not None and not isinstance(case, dict):
        return ["case.json must be an object"], warnings, 0

    expected_case_id = None
    if case is not None:
        expected_case_id = case.get("case_id") or case.get("id")
        if expected_case_id and result.get("case_id") != expected_case_id:
            errors.append(
                "case_id %r does not match input case_id %r"
                % (result.get("case_id"), expected_case_id)
            )
    if not isinstance(result.get("case_id"), str) or not result["case_id"].strip():
        errors.append("case_id must be a non-empty string")

    st = result.get("status")
    status_code = "success"
    if not isinstance(st, dict):
        errors.append("status must be an object")
    else:
        status_code = st.get("code")
        if status_code not in OVERALL_STATUS_ALLOWED:
            errors.append("status.code must be one of %s" % sorted(OVERALL_STATUS_ALLOWED))
        if not isinstance(st.get("reason"), str):
            errors.append("status.reason must be a string")
        elif status_code not in (None, "success") and not st["reason"].strip():
            errors.append("non-success status needs a non-empty reason")

    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result must be an object")
        res = {}

    summary = res.get("summary_result")
    if summary is not None and summary not in SUMMARY_RESULT_ALLOWED:
        errors.append("result.summary_result %r is not allowed" % (summary,))

    coverage = res.get("coverage")
    if coverage is None:
        errors.append("result.coverage is missing; record checked facets and their finding ids")
    elif not isinstance(coverage, list):
        errors.append("result.coverage must be a list")
    elif not coverage:
        errors.append("result.coverage is empty; record at least the checked facets")
    else:
        for i, c in enumerate(coverage):
            if not isinstance(c, dict):
                errors.append("result.coverage[%d] must be an object" % i)
                continue
            if not isinstance(c.get("facet"), str) or not c["facet"].strip():
                errors.append("result.coverage[%d].facet must be a non-empty string" % i)
            if not isinstance(c.get("checked"), bool):
                errors.append("result.coverage[%d].checked must be true or false" % i)

    findings = res.get("findings")
    if not isinstance(findings, list):
        errors.append("result.findings must be a list")
        findings = []
    elif not findings:
        is_clean_pass = (
            summary == "pass"
            and status_code == "success"
            and isinstance(coverage, list)
            and any(isinstance(c, dict) and c.get("checked") is True for c in coverage)
        )
        is_unreviewable = status_code in {"unable_to_determine", "refused", "failed"}
        if not (is_clean_pass or is_unreviewable):
            errors.append(
                "result.findings is empty; a review must list findings (or set summary_result='pass' with checked coverage, or non-success status)"
            )

    ids = set()
    for i, f in enumerate(findings):
        tag = "result.findings[%d]" % i
        if not isinstance(f, dict):
            errors.append("%s must be an object" % tag)
            continue
        fid = f.get("id")
        if not isinstance(fid, str) or not fid.strip():
            errors.append("%s.id must be a non-empty string" % tag)
        elif fid in ids:
            errors.append("duplicate finding id: %s" % fid)
        else:
            ids.add(fid)
        if not has_locator(f.get("location")):
            errors.append("%s.location must be a non-empty locator" % tag)
        quote = extract_quote(f)
        if not isinstance(quote, str) or not quote.strip():
            errors.append("%s must include a non-empty quote from the source (finding.quote or location.quote)" % tag)
        elif source_text is not None or per_material:
            matched, _ = quote_in_source(quote, source_text or "")
            if not matched and per_material:
                for mtxt in per_material.values():
                    matched, _ = quote_in_source(quote, mtxt)
                    if matched:
                        break
            if not matched:
                errors.append("%s.quote not found in source text: %r" % (tag, quote[:80]))
        if f.get("type") not in TYPE_ALLOWED:
            errors.append("%s.type %r is not allowed" % (tag, f.get("type")))
        if f.get("severity") not in SEVERITY_ALLOWED:
            errors.append("%s.severity %r is not allowed" % (tag, f.get("severity")))
        for key in ("evidence", "suggestion"):
            if not isinstance(f.get(key), str) or not f[key].strip():
                errors.append("%s.%s must be a non-empty string" % (tag, key))
        fst = f.get("status")
        if fst is not None and fst not in FINDING_STATUS_ALLOWED:
            errors.append("%s.status %r is not allowed" % (tag, fst))

    ev = result.get("evidence")
    if not isinstance(ev, list):
        errors.append("evidence must be a list")
    elif not ev:
        if status_code in {"unable_to_determine", "refused", "failed"}:
            warnings.append("evidence is empty for non-success status; record inspected/missing materials if available")
        else:
            errors.append("evidence is empty; map each finding to the source material it relies on")
    else:
        for i, item in enumerate(ev):
            if not isinstance(item, dict):
                errors.append("evidence[%d] must be an object" % i)
                continue
            for key in ("material_id", "supports"):
                if not isinstance(item.get(key), str) or not item[key].strip():
                    errors.append("evidence[%d].%s must be a non-empty string" % (i, key))

    ch = result.get("changes")
    if not isinstance(ch, list):
        errors.append("changes must be a list")

    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties must be a list")

    if case is not None:
        oc = case.get("output_contract")
        oc_dict = oc if isinstance(oc, dict) else {}
        for field in extract_contract_fields(case):
            if field not in result:
                errors.append("output_contract field missing from result: %s" % field)
            elif field in oc_dict:
                tmpl = oc_dict[field]
                if isinstance(tmpl, dict) and not isinstance(result[field], dict):
                    errors.append("output_contract field %s must be an object" % field)
                elif isinstance(tmpl, list) and not isinstance(result[field], list):
                    errors.append("output_contract field %s must be a list" % field)
        oc_res = oc_dict.get("result") if isinstance(oc_dict.get("result"), dict) else {}
        for nf in extract_nested_result_fields(case):
            if nf not in res:
                errors.append("output_contract.result field missing from result.result: %s" % nf)
            elif nf in oc_res:
                tmpl = oc_res[nf]
                if isinstance(tmpl, dict) and not isinstance(res[nf], dict):
                    errors.append("output_contract.result.%s must be an object" % nf)
                elif isinstance(tmpl, list) and not isinstance(res[nf], list):
                    errors.append("output_contract.result.%s must be a list" % nf)

    return errors, warnings, len(findings)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("--case")
    ap.add_argument("--index", help="Optional source_index.json to also verify quote grounding")
    args = ap.parse_args(argv)

    result, err = load_json_safe(args.result)
    if err:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2

    case = None
    if args.case:
        case, err = load_json_safe(args.case)
        if err:
            print("ERROR: %s" % err, file=sys.stderr)
            return 2

    source_text = None
    per_material = None
    if args.index:
        idx_obj, err = load_json_safe(args.index)
        if err or not isinstance(idx_obj, dict):
            print("ERROR: invalid index %s" % (err or "not object"), file=sys.stderr)
            return 2
        per_material = {
            str(m.get("material_id", "")): str(m.get("text", ""))
            for m in idx_obj.get("materials", [])
            if isinstance(m, dict)
        }
        source_text = "\n\n".join(per_material.values())

    errors, warnings, n_findings = validate(
        result, case=case, source_text=source_text, per_material=per_material
    )
    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        print("RESULT: INVALID (%d errors, %d warnings)" % (len(errors), len(warnings)))
        return 1
    print("RESULT: VALID (0 errors, %d warnings) | findings=%d" % (len(warnings), n_findings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
