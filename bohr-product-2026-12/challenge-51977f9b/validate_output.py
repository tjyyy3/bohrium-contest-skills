#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Strict output-contract, PRISMA arithmetic, and evidence-backlink validator.

Usage:
  python -B -X utf8 validate_output.py result.json [--case case.json]

Exit codes:
  0 = valid (0 errors)
  1 = validation errors (contract, PRISMA arithmetic, screening log, backlinks, or status honesty)
  2 = unreadable input or invalid CLI arguments
"""

import argparse
import os
import sys
from collections import Counter, defaultdict

SCRIPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from common import (  # noqa: E402
    STATUS_CODES,
    check_finite,
    configure_stdio,
    has_placeholder_text,
    is_non_empty_str,
    is_non_neg_int,
    load_json,
)

CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields", "schema")
QUALITY_TIERS = {"high", "moderate", "low", "unclear"}

JSON_TYPE_MAP = {
    "string": (str,),
    "str": (str,),
    "integer": (int,),
    "int": (int,),
    "number": (int, float),
    "float": (int, float),
    "boolean": (bool,),
    "bool": (bool,),
    "object": (dict,),
    "dict": (dict,),
    "array": (list,),
    "list": (list,),
    "null": (type(None),),
}


def _check_json_type(val, expected_type):
    if isinstance(expected_type, list):
        return any(_check_json_type(val, t) for t in expected_type)
    et = str(expected_type).strip().lower()
    if et in {"integer", "int", "number", "float"} and isinstance(val, bool):
        return False
    py_types = JSON_TYPE_MAP.get(et)
    if py_types is None:
        return True
    return isinstance(val, py_types)


def _validate_schema_node(spec, val, path, errors):
    """Recursively validate a value against an arbitrary JSON-Schema-like contract node."""
    if not isinstance(spec, dict):
        if isinstance(spec, str) and spec.strip().lower() in JSON_TYPE_MAP:
            if not _check_json_type(val, spec):
                errors.append("Contract type mismatch at %s: expected %s, got %s" % (path, spec, type(val).__name__))
        return

    expected_type = spec.get("type")
    if expected_type is not None and not _check_json_type(val, expected_type):
        errors.append("Contract type mismatch at %s: expected %s, got %s" % (path, expected_type, type(val).__name__))
        return

    if "enum" in spec and isinstance(spec["enum"], list) and val not in spec["enum"]:
        errors.append("Contract enum mismatch at %s: %r not in %s" % (path, val, spec["enum"]))

    if isinstance(val, str):
        min_len = spec.get("minLength")
        if isinstance(min_len, int) and len(val.strip()) < min_len:
            errors.append("Contract minLength violated at %s: len=%d < %d" % (path, len(val.strip()), min_len))

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if "minimum" in spec and val < spec["minimum"]:
            errors.append("Contract minimum violated at %s: %s < %s" % (path, val, spec["minimum"]))
        if "maximum" in spec and val > spec["maximum"]:
            errors.append("Contract maximum violated at %s: %s > %s" % (path, val, spec["maximum"]))

    if isinstance(val, list):
        min_items = spec.get("minItems")
        if isinstance(min_items, int) and len(val) < min_items:
            errors.append("Contract minItems violated at %s: len=%d < %d" % (path, len(val), min_items))
        if isinstance(spec.get("items"), dict):
            for idx, item in enumerate(val):
                _validate_schema_node(spec["items"], item, "%s[%d]" % (path, idx), errors)

    if isinstance(val, dict):
        req = spec.get("required")
        if isinstance(req, list):
            for rk in req:
                if rk not in val or val[rk] is None:
                    errors.append("Contract missing required field %s.%s" % (path, rk))
        props = spec.get("properties")
        if isinstance(props, dict):
            for pk, pspec in props.items():
                if pk in val:
                    _validate_schema_node(pspec, val[pk], "%s.%s" % (path, pk), errors)


def validate_arbitrary_contracts(case, result, res_block, errors):
    """Support arbitrary output_contract representations in case.json."""
    if not isinstance(case, dict):
        return
    for key in CONTRACT_KEYS:
        if key not in case or case[key] is None:
            continue
        contract = case[key]
        if isinstance(contract, dict):
            # Case 1: JSON-Schema-style root contract
            if any(k in contract for k in ("properties", "required", "type")):
                _validate_schema_node(contract, result, "root", errors)
            else:
                # Case 2: Mapping of field_name -> type string / nested dict / spec dict
                for fname, fspec in contract.items():
                    target_val = None
                    found = False
                    if fname in result:
                        target_val = result[fname]
                        found = True
                    elif isinstance(res_block, dict) and fname in res_block:
                        target_val = res_block[fname]
                        found = True
                    if not found:
                        errors.append("Contract field %r from %s is missing in result" % (fname, key))
                        continue
                    if isinstance(fspec, dict) and not any(
                        sk in fspec for sk in ("type", "required", "properties", "enum", "items", "minItems", "minLength")
                    ):
                        # Nested plain dict mapping subfields
                        _validate_schema_node({"type": "object", "required": list(fspec.keys()), "properties": fspec}, target_val, fname, errors)
                    else:
                        _validate_schema_node(fspec, target_val, fname, errors)
        elif isinstance(contract, list):
            for idx, item in enumerate(contract):
                if isinstance(item, str):
                    fname = item.strip()
                    if fname and fname not in result and not (isinstance(res_block, dict) and fname in res_block):
                        errors.append("Contract field %r from %s[%d] is missing" % (fname, key, idx))
                elif isinstance(item, dict):
                    fname = str(item.get("name") or item.get("field") or item.get("key") or "").strip()
                    if not fname:
                        continue
                    req_flag = item.get("required", True)
                    found_val = None
                    found = False
                    if fname in result:
                        found_val = result[fname]
                        found = True
                    elif isinstance(res_block, dict) and fname in res_block:
                        found_val = res_block[fname]
                        found = True
                    if not found:
                        if req_flag:
                            errors.append("Contract required field %r from %s[%d] is missing" % (fname, key, idx))
                    else:
                        _validate_schema_node(item, found_val, fname, errors)


def validate_result(result, case=None):
    """Run all contract, PRISMA, backlink, conflict, and honesty validations."""
    errors = []
    warnings = []

    if not isinstance(result, dict):
        return ["result.json must be a JSON object"], []

    try:
        check_finite(result, "result")
    except ValueError as exc:
        errors.append(str(exc))

    # case_id check
    cid = result.get("case_id")
    if not is_non_empty_str(cid):
        errors.append("case_id must be a non-empty string")
    if isinstance(case, dict) and is_non_empty_str(case.get("case_id")) and cid != case.get("case_id"):
        errors.append("case_id %r does not match case.json case_id %r" % (cid, case.get("case_id")))

    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result must be an object")
        res = {}

    # Arbitrary output_contract check
    if case is not None:
        if not isinstance(case, dict):
            errors.append("case.json must be a JSON object")
        else:
            validate_arbitrary_contracts(case, result, res, errors)

    # Status check
    st = result.get("status")
    status_code = None
    if not isinstance(st, dict):
        errors.append("status must be an object with {code, reason}")
    else:
        status_code = st.get("code")
        if status_code not in STATUS_CODES:
            errors.append("status.code %r must be one of %s" % (status_code, sorted(STATUS_CODES)))
        if not isinstance(st.get("reason"), str):
            errors.append("status.reason must be a string")
        elif status_code != "success" and not st["reason"].strip():
            errors.append("non-success status requires a non-empty reason")
        elif has_placeholder_text(st["reason"]):
            errors.append("status.reason contains placeholder text")

    # Evidence & uncertainties check
    ev = result.get("evidence")
    if not isinstance(ev, list) or not ev:
        errors.append("evidence must be a non-empty list")
    else:
        for i, item in enumerate(ev):
            if not isinstance(item, dict):
                errors.append("evidence[%d] must be an object" % i)
                continue
            mid = item.get("material_id") or item.get("study_id") or item.get("source")
            sup = item.get("supports") or item.get("locator")
            if not is_non_empty_str(str(mid or "")) or not is_non_empty_str(str(sup or "")):
                errors.append("evidence[%d] needs non-empty material_id and supports/locator" % i)

    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties must be a list")

    # PRISMA flow arithmetic invariants
    pf = res.get("prisma_flow")
    if not isinstance(pf, dict):
        errors.append("result.prisma_flow must be an object")
        pf = {}
    else:
        req_counts = (
            "records_identified",
            "duplicates_removed",
            "records_screened",
            "title_abstract_included",
            "title_abstract_excluded",
            "reports_sought_for_retrieval",
            "reports_not_retrieved",
            "reports_assessed_for_eligibility",
            "studies_included",
            "full_text_excluded",
        )
        for ck in req_counts:
            if not is_non_neg_int(pf.get(ck)):
                errors.append("prisma_flow.%s must be a non-negative integer" % ck)
        ta_pending = pf.get("title_abstract_pending", 0)
        ft_pending = pf.get("full_text_pending", 0)
        if not is_non_neg_int(ta_pending):
            errors.append("prisma_flow.title_abstract_pending must be a non-negative integer")
            ta_pending = 0
        if not is_non_neg_int(ft_pending):
            errors.append("prisma_flow.full_text_pending must be a non-negative integer")
            ft_pending = 0

        if all(is_non_neg_int(pf.get(k)) for k in req_counts):
            if pf["records_identified"] - pf["duplicates_removed"] != pf["records_screened"]:
                errors.append(
                    "PRISMA mismatch: identified(%d) - duplicates(%d) != screened(%d)"
                    % (pf["records_identified"], pf["duplicates_removed"], pf["records_screened"])
                )
            if pf["records_screened"] != pf["title_abstract_included"] + pf["title_abstract_excluded"] + ta_pending:
                errors.append(
                    "PRISMA mismatch: screened(%d) != ta_in(%d) + ta_out(%d) + ta_pending(%d)"
                    % (pf["records_screened"], pf["title_abstract_included"], pf["title_abstract_excluded"], ta_pending)
                )
            if pf["reports_sought_for_retrieval"] != pf["title_abstract_included"]:
                errors.append(
                    "PRISMA mismatch: reports_sought(%d) != ta_included(%d)"
                    % (pf["reports_sought_for_retrieval"], pf["title_abstract_included"])
                )
            if pf["reports_sought_for_retrieval"] != pf["reports_not_retrieved"] + pf["reports_assessed_for_eligibility"]:
                errors.append(
                    "PRISMA mismatch: sought(%d) != not_retrieved(%d) + assessed(%d)"
                    % (pf["reports_sought_for_retrieval"], pf["reports_not_retrieved"], pf["reports_assessed_for_eligibility"])
                )
            if pf["reports_assessed_for_eligibility"] != pf["studies_included"] + pf["full_text_excluded"] + ft_pending:
                errors.append(
                    "PRISMA mismatch: assessed(%d) != included(%d) + ft_out(%d) + ft_pending(%d)"
                    % (pf["reports_assessed_for_eligibility"], pf["studies_included"], pf["full_text_excluded"], ft_pending)
                )

    # Screening log reconciliation
    slog = res.get("screening_log")
    if not isinstance(slog, list):
        errors.append("result.screening_log must be a list")
        slog = []

    log_status_counts = Counter()
    not_retrieved_ids = set()
    excluded_ids = set()
    for i, row in enumerate(slog):
        if not isinstance(row, dict):
            errors.append("screening_log[%d] must be an object" % i)
            continue
        fst = str(row.get("final_status") or "").strip()
        log_status_counts[fst] += 1
        sid = str(row.get("study_id") or row.get("record_id") or "").strip()
        if fst in {"excluded_title_abstract", "excluded_full_text"}:
            excluded_ids.add(sid)
            if not is_non_empty_str(row.get("exclusion_reason")) and not is_non_empty_str(row.get("exclusion_criterion_id")):
                errors.append("screening_log[%d] (%s) excluded without exclusion_reason or exclusion_criterion_id" % (i, sid))
        elif fst == "full_text_not_retrieved":
            not_retrieved_ids.add(sid)

    if slog and isinstance(pf, dict) and is_non_neg_int(pf.get("records_screened")):
        if len(slog) != pf["records_screened"]:
            errors.append("screening_log length (%d) != prisma_flow.records_screened (%d)" % (len(slog), pf["records_screened"]))
        if log_status_counts["included"] != pf.get("studies_included", 0):
            errors.append("screening_log included count (%d) != prisma_flow.studies_included (%s)" % (log_status_counts["included"], pf.get("studies_included")))
        if log_status_counts["excluded_title_abstract"] != pf.get("title_abstract_excluded", 0):
            errors.append("screening_log stage1 excluded (%d) != prisma_flow.title_abstract_excluded (%s)" % (log_status_counts["excluded_title_abstract"], pf.get("title_abstract_excluded")))
        if log_status_counts["excluded_full_text"] != pf.get("full_text_excluded", 0):
            errors.append("screening_log stage2 excluded (%d) != prisma_flow.full_text_excluded (%s)" % (log_status_counts["excluded_full_text"], pf.get("full_text_excluded")))
        if log_status_counts["full_text_not_retrieved"] != pf.get("reports_not_retrieved", 0):
            errors.append("screening_log not_retrieved (%d) != prisma_flow.reports_not_retrieved (%s)" % (log_status_counts["full_text_not_retrieved"], pf.get("reports_not_retrieved")))

    # Included studies vs unretrieved/excluded check
    inc_studies = res.get("included_studies")
    if not isinstance(inc_studies, list):
        errors.append("result.included_studies must be a list")
        inc_studies = []
    inc_ids = set()
    for i, st_item in enumerate(inc_studies):
        if not isinstance(st_item, dict) or not is_non_empty_str(st_item.get("study_id")):
            errors.append("included_studies[%d] requires non-empty study_id" % i)
            continue
        sid = st_item["study_id"].strip()
        inc_ids.add(sid)
        if sid in not_retrieved_ids:
            errors.append("Unretrieved full-text study %s cannot appear in included_studies" % sid)
        if sid in excluded_ids:
            errors.append("Excluded study %s cannot appear in included_studies" % sid)

    if isinstance(pf, dict) and is_non_neg_int(pf.get("studies_included")) and len(inc_studies) != pf["studies_included"]:
        errors.append("included_studies length (%d) != prisma_flow.studies_included (%d)" % (len(inc_studies), pf["studies_included"]))

    # Extraction matrix & contradiction accounting
    ext_matrix = res.get("extraction_matrix")
    if not isinstance(ext_matrix, list):
        errors.append("result.extraction_matrix must be a list")
        ext_matrix = []
    ext_ids = set()
    domain_dirs = defaultdict(set)
    for i, row in enumerate(ext_matrix):
        if not isinstance(row, dict) or not is_non_empty_str(row.get("study_id")):
            errors.append("extraction_matrix[%d] requires non-empty study_id" % i)
            continue
        sid = row["study_id"].strip()
        ext_ids.add(sid)
        if sid in not_retrieved_ids:
            errors.append("Unretrieved full-text study %s cannot appear in extraction_matrix" % sid)
        if inc_ids and sid not in inc_ids:
            errors.append("extraction_matrix[%d] study_id %s is not in included_studies" % (i, sid))
        if not is_non_empty_str(row.get("source_locator")):
            errors.append("extraction_matrix[%d] (%s) missing source_locator" % (i, sid))
        dom = str(row.get("outcome_domain") or "general").strip().lower()
        axis = str(row.get("comparison_axis") or dom).strip().lower()
        eff = str(row.get("effect_direction") or "unclear").strip().lower()
        if eff != "unclear":
            domain_dirs[(dom, axis)].add(eff)

    # Check if opposing effect directions are accounted for in conflict_matrix
    conflicts = res.get("conflict_matrix")
    if not isinstance(conflicts, list):
        errors.append("result.conflict_matrix must be a list")
        conflicts = []
    accounted_axes = set()
    for c in conflicts:
        if isinstance(c, dict):
            dom = str(c.get("outcome_domain") or "").strip().lower()
            axis = str(c.get("comparison_axis") or dom).strip().lower()
            accounted_axes.add((dom, axis))
    for (dom, axis), dirs in domain_dirs.items():
        if len(dirs) > 1 and (dom, axis) not in accounted_axes:
            errors.append(
                "Contradictory effect directions %s for (%s, %s) not accounted for in conflict_matrix"
                % (sorted(dirs), dom, axis)
            )

    # Quality appraisal check
    qa = res.get("quality_appraisal")
    qa_ids = set()
    if not isinstance(qa, dict):
        errors.append("result.quality_appraisal must be an object")
    else:
        qa_studies = qa.get("studies")
        if not isinstance(qa_studies, list):
            errors.append("quality_appraisal.studies must be a list")
            qa_studies = []
        for i, q in enumerate(qa_studies):
            if not isinstance(q, dict) or not is_non_empty_str(q.get("study_id")):
                errors.append("quality_appraisal.studies[%d] requires study_id" % i)
                continue
            sid = q["study_id"].strip()
            qa_ids.add(sid)
            if q.get("overall_quality") not in QUALITY_TIERS:
                errors.append("quality_appraisal.studies[%d].overall_quality %r invalid" % (i, q.get("overall_quality")))
            if not is_non_empty_str(q.get("evidence_locator")):
                warnings.append("quality_appraisal.studies[%d] (%s) missing evidence_locator" % (i, sid))

    # Synthesis claims & evidence backlink check
    syn = res.get("synthesis")
    claims_bad = False
    if not isinstance(syn, dict):
        errors.append("result.synthesis must be an object")
        syn = {}
    else:
        claims = syn.get("claims")
        if not isinstance(claims, list):
            errors.append("result.synthesis.claims must be a list")
            claims = []
        for i, cl in enumerate(claims):
            if not isinstance(cl, dict):
                errors.append("synthesis.claims[%d] must be an object" % i)
                claims_bad = True
                continue
            if not is_non_empty_str(cl.get("statement")):
                errors.append("synthesis.claims[%d] missing statement" % i)
                claims_bad = True
            sids = cl.get("supporting_study_ids")
            locs = cl.get("evidence_locators")
            if not isinstance(sids, list) or not sids:
                errors.append("synthesis.claims[%d] missing supporting_study_ids" % i)
                claims_bad = True
            else:
                for sid in sids:
                    if sid not in inc_ids:
                        errors.append("synthesis.claims[%d] cites non-included study_id %r" % (i, sid))
                        claims_bad = True
            if not isinstance(locs, list) or not any(is_non_empty_str(str(x)) for x in locs):
                errors.append("synthesis.claims[%d] missing evidence_locators" % i)
                claims_bad = True

    # Status honesty gates
    missing_fts = res.get("unverified_or_missing_full_texts") or []
    unresolved_disagreements = int(res.get("unresolved_disagreements") or 0)
    if status_code == "success":
        if not pf or pf.get("records_identified", 0) == 0:
            errors.append("status.code cannot be 'success' when records_identified is 0")
        if missing_fts:
            errors.append("status.code cannot be 'success' while %d full text(s) remain unretrieved" % len(missing_fts))
        if unresolved_disagreements > 0:
            errors.append("status.code cannot be 'success' with %d unresolved screening disagreement(s)" % unresolved_disagreements)
        if pf.get("title_abstract_pending", 0) > 0 or pf.get("full_text_pending", 0) > 0:
            errors.append("status.code cannot be 'success' while screening decisions remain pending")
        if inc_ids and (inc_ids - ext_ids):
            errors.append("status.code cannot be 'success' while included studies lack extraction: %s" % sorted(inc_ids - ext_ids))
        if inc_ids and (inc_ids - qa_ids):
            errors.append("status.code cannot be 'success' while included studies lack quality appraisal: %s" % sorted(inc_ids - qa_ids))
        if claims_bad:
            errors.append("status.code cannot be 'success' while synthesis claims have backlink errors")

    return errors, warnings


def main(argv=None):
    configure_stdio()
    ap = argparse.ArgumentParser(description="Validate systematic review result.json")
    ap.add_argument("result", help="Path to result.json")
    ap.add_argument("--case", help="Optional path to case.json with output_contract")
    args = ap.parse_args(argv)

    try:
        result = load_json(args.result)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print("ERROR: cannot load result JSON: %s" % exc, file=sys.stderr)
        return 2

    case = None
    if args.case:
        try:
            case = load_json(args.case)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            print("ERROR: cannot load case JSON: %s" % exc, file=sys.stderr)
            return 2

    errors, warnings = validate_result(result, case=case)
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
