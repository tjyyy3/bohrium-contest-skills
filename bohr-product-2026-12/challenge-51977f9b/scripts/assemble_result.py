#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble final Harbor-compliant result.json from screening + synthesis outputs.

Imported by scripts/run_review.py and also runnable standalone:
  python3 -B -X utf8 scripts/assemble_result.py --screen screen_result.json --synthesis synthesis_result.json [--case case.json] [--out result.json]
"""

import argparse
import sys

sys.dont_write_bytecode = True

from common import (
    configure_stdio,
    is_non_empty_str,
    load_json,
    set_dotted_path,
    write_json,
)

CONTRACT_KEYS = (
    "output_contract",
    "output_contract_fields",
    "required_fields",
    "required_output_fields",
    "schema",
)


def _collect_contract_names_from_obj(oc, names):
    if isinstance(oc, dict):
        # Wrapper dicts (e.g. {"schema": {...}, "required_fields": [...]})
        wrapped = False
        for wk in ("schema", "fields", "required_fields", "output_contract"):
            if wk in oc and isinstance(oc[wk], (dict, list)):
                _collect_contract_names_from_obj(oc[wk], names)
                wrapped = True
        # JSON Schema root node: extract required + properties keys
        if "required" in oc and isinstance(oc["required"], list):
            for rk in oc["required"]:
                if is_non_empty_str(rk):
                    names.append(rk.strip())
            wrapped = True
        if "properties" in oc and isinstance(oc["properties"], dict):
            for pk in oc["properties"].keys():
                if is_non_empty_str(pk):
                    names.append(pk.strip())
            wrapped = True
        if not wrapped and "type" not in oc:
            for k in oc.keys():
                if is_non_empty_str(k):
                    names.append(k.strip())
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str) and item.strip():
                names.append(item.strip())
            elif isinstance(item, dict):
                n = item.get("name") or item.get("field") or item.get("key")
                if is_non_empty_str(n):
                    names.append(n.strip())


def _extract_contract_field_names(case):
    names = []
    if not isinstance(case, dict):
        return names
    for key in CONTRACT_KEYS:
        if key in case and case[key] is not None:
            _collect_contract_names_from_obj(case[key], names)
    return list(dict.fromkeys(names))


def assemble(
    screen_data,
    synthesis_data,
    case_data=None,
    change_records=None,
    extra_evidence=None,
    contract_fields=None,
):
    """Merge screening and synthesis results with calibrated honest status, evidence, and uncertainties."""
    if not isinstance(screen_data, dict):
        raise ValueError("screen_data must be a JSON object")
    if not isinstance(synthesis_data, dict):
        raise ValueError("synthesis_data must be a JSON object")
    if case_data is not None and not isinstance(case_data, dict):
        raise ValueError("case_data must be a JSON object")

    case_id = str(
        (case_data or {}).get("case_id")
        or (case_data or {}).get("id")
        or screen_data.get("case_id")
        or synthesis_data.get("case_id")
        or ""
    ).strip()

    review_mode = str(screen_data.get("review_mode") or "full_review").strip().lower()
    pf = screen_data.get("prisma_flow") or {}
    records_missing = bool(screen_data.get("records_missing"))
    strict_retrieval = bool(screen_data.get("strict_retrieval"))
    n_identified = int(pf.get("records_identified") or 0)
    n_sought = int(pf.get("reports_sought_for_retrieval") or 0)
    n_assessed = int(pf.get("reports_assessed_for_eligibility") or 0)
    n_included = int(pf.get("studies_included") or 0)
    missing_fts = screen_data.get("unverified_or_missing_full_texts") or []
    unresolved_disagreements = int(screen_data.get("unresolved_disagreements") or 0)
    ta_pending = int(pf.get("title_abstract_pending") or 0)
    ft_pending = int(pf.get("full_text_pending") or 0)
    missing_ext = synthesis_data.get("missing_extractions") or []
    qa_block = synthesis_data.get("quality_appraisal") or {}
    missing_app = qa_block.get("missing_appraisals") or []
    backlink_errors = synthesis_data.get("backlink_errors") or []
    orphan_ext = synthesis_data.get("orphan_extractions") or []
    conflicts = synthesis_data.get("conflict_matrix") or []
    unresolved_conflicts = [c for c in conflicts if c.get("resolution_status") == "unresolved_conflict"]
    queries = (screen_data.get("search_strategy") or {}).get("queries") or []
    elig = screen_data.get("eligibility_criteria") or {}
    has_elig = bool((elig.get("inclusion") or []) or (elig.get("exclusion") or []))

    # Calibrated honest status (never falsely downgrading valid completed reviews or prospective protocols)
    reasons = []
    if review_mode == "prospective_protocol":
        proto_gaps = []
        if not is_non_empty_str(screen_data.get("research_question") or ""):
            proto_gaps.append("missing research_question")
        if not queries:
            proto_gaps.append("missing search_strategy.queries")
        if not has_elig:
            proto_gaps.append("missing eligibility_criteria clauses")
        if proto_gaps:
            status_code = "partial"
            reasons.append("Prospective protocol incomplete: " + "; ".join(proto_gaps) + ".")
        else:
            status_code = "success"
            reasons.append(
                "Completed prospective PRISMA 2020 protocol (%d search query block(s), versioned eligibility criteria); corpus screening not yet executed."
                % len(queries)
            )
    elif records_missing or (n_identified == 0 and not queries):
        status_code = "unable_to_determine"
        reasons.append("No bibliographic records or executable search queries provided.")
    elif n_identified == 0:
        status_code = "partial"
        reasons.append("Search queries executed but returned 0 records; no studies eligible for synthesis.")
    else:
        partial_flags = []
        if n_sought > 0 and n_assessed == 0:
            partial_flags.append("0 of %d sought full text(s) retrieved for eligibility assessment" % n_sought)
        elif missing_fts and (strict_retrieval or len(missing_fts) > n_assessed):
            partial_flags.append(
                "%d unretrieved full text(s) exceed strict/majority retrieval threshold (assessed=%d)"
                % (len(missing_fts), n_assessed)
            )
        if unresolved_disagreements:
            partial_flags.append("%d unresolved screening disagreement(s)" % unresolved_disagreements)
        if ta_pending or ft_pending:
            partial_flags.append("%d pending screening decision(s)" % (ta_pending + ft_pending))
        if review_mode != "screening_only":
            if missing_ext:
                partial_flags.append("%d included study/studies missing extraction" % len(missing_ext))
            if missing_app:
                partial_flags.append("%d included study/studies missing quality appraisal" % len(missing_app))
        if backlink_errors:
            partial_flags.append("%d claim backlink error(s)" % len(backlink_errors))
        if orphan_ext:
            partial_flags.append("%d orphan extraction(s)" % len(orphan_ext))

        if partial_flags:
            status_code = "partial"
            reasons.append("Partial completion: " + "; ".join(partial_flags) + ".")
        else:
            status_code = "success"
            base_msg = (
                "Completed protocol-locked PRISMA 2020 review (%d identified -> %d screened -> %d included)"
                % (n_identified, int(pf.get("records_screened") or 0), n_included)
            )
            if missing_fts:
                base_msg += (
                    "; %d report(s) not retrieved and excluded from synthesis (documented in uncertainties/limits)"
                    % len(missing_fts)
                )
            reasons.append(base_msg + ".")

    # Collect verifiable evidence locators (including verbatim_quote when present)
    merged_extra_ev = list(screen_data.get("extra_evidence") or [])
    if extra_evidence:
        merged_extra_ev.extend(extra_evidence)
    evidence = list(merged_extra_ev)

    for st in screen_data.get("included_studies") or []:
        loc = st.get("source_locator")
        if is_non_empty_str(loc):
            evidence.append({
                "material_id": st.get("study_id") or st.get("record_id"),
                "locator": loc,
                "supports": "Included study metadata and eligibility verification",
            })
    for row in synthesis_data.get("extraction_matrix") or []:
        loc = row.get("source_locator")
        if is_non_empty_str(loc):
            ev_item = {
                "material_id": row.get("study_id"),
                "locator": loc,
                "supports": "Extracted outcome (%s: %s)" % (row.get("outcome_domain"), row.get("effect_direction")),
            }
            if is_non_empty_str(row.get("verbatim_quote")):
                ev_item["verbatim_quote"] = row["verbatim_quote"].strip()
            evidence.append(ev_item)
    if not evidence:
        for srow in screen_data.get("screening_log") or []:
            loc = srow.get("source_locator") or (srow.get("stage1_title_abstract") or {}).get("locator")
            if is_non_empty_str(loc):
                evidence.append({
                    "material_id": srow.get("record_id") or srow.get("study_id"),
                    "locator": loc,
                    "supports": "Screening decision (%s)" % srow.get("final_status"),
                })
    if not evidence and case_id:
        evidence.append({
            "material_id": case_id,
            "locator": "input/case.json",
            "supports": "Input specification, protocol definition, and honest status accounting",
        })

    # Collect uncertainties
    uncertainties = []
    for lim in screen_data.get("limits") or []:
        if lim not in uncertainties:
            uncertainties.append(lim)
    for item in (synthesis_data.get("synthesis") or {}).get("undetermined") or []:
        if item not in uncertainties:
            uncertainties.append(item)
    for err in backlink_errors:
        msg = "Backlink audit issue: " + err
        if msg not in uncertainties:
            uncertainties.append(msg)
    for warn in qa_block.get("coherence_warnings") or []:
        if warn not in uncertainties:
            uncertainties.append(warn)
    for warn in (synthesis_data.get("synthesis") or {}).get("certainty_warnings") or []:
        if warn not in uncertainties:
            uncertainties.append(warn)
    if unresolved_conflicts and not any("unresolved" in str(u).lower() for u in uncertainties):
        uncertainties.append("%d outcome conflict(s) remain unresolved." % len(unresolved_conflicts))

    # Merge change_records from screening payload and explicit argument
    merged_changes = list(screen_data.get("change_records") or [])
    if change_records:
        for ch in change_records:
            if ch not in merged_changes:
                merged_changes.append(ch)

    result_block = {
        "review_mode": review_mode,
        "research_question": screen_data.get("research_question") or "",
        "pico": screen_data.get("pico") or {},
        "question_framework": screen_data.get("question_framework") or {"type": "PICO", "elements": screen_data.get("pico") or {}},
        "protocol_version": screen_data.get("protocol_version") or "v1.0",
        "search_strategy": screen_data.get("search_strategy") or {},
        "eligibility_criteria": elig,
        "prisma_flow": pf,
        "duplicates": screen_data.get("duplicates") or [],
        "ambiguous_duplicates": screen_data.get("ambiguous_duplicates") or [],
        "screening_log": screen_data.get("screening_log") or [],
        "included_studies": screen_data.get("included_studies") or [],
        "unverified_or_missing_full_texts": missing_fts,
        "disagreements": screen_data.get("disagreements") or [],
        "unresolved_disagreements": unresolved_disagreements,
        "criterion_conflicts": screen_data.get("criterion_conflicts") or [],
        "extraction_matrix": synthesis_data.get("extraction_matrix") or [],
        "quality_appraisal": qa_block,
        "heterogeneity_summary": synthesis_data.get("heterogeneity_summary") or [],
        "meta_analysis": synthesis_data.get("meta_analysis") or [],
        "conflict_matrix": conflicts,
        "synthesis": synthesis_data.get("synthesis") or {},
        "limits": screen_data.get("limits") or [],
    }

    output = {
        "case_id": case_id,
        "result": result_block,
        "evidence": evidence,
        "status": {
            "code": status_code,
            "reason": " ".join(reasons),
        },
        "uncertainties": uncertainties,
        "change_records": merged_changes,
    }

    # Apply explicit contract_fields / extra_fields (supports top-level keys and dotted nested paths)
    merged_cf = dict(screen_data.get("contract_fields") or {})
    if isinstance(contract_fields, dict):
        merged_cf.update(contract_fields)
    for k, v in merged_cf.items():
        if "." in str(k):
            set_dotted_path(output, str(k), v)
        else:
            output[k] = v

    # Surface any top-level contract keys from case.json that mirror fields inside result_block
    if case_data is not None:
        for field in _extract_contract_field_names(case_data):
            if "." in field:
                continue
            if field not in output and field in result_block:
                output[field] = result_block[field]

    return output


def main(argv=None):
    configure_stdio()
    ap = argparse.ArgumentParser(description="Assemble systematic review result.json")
    ap.add_argument("--screen", required=True, help="screen_result.json path")
    ap.add_argument("--synthesis", required=True, help="synthesis_result.json path")
    ap.add_argument("--case", help="Optional case.json path for case_id and contract alignment")
    ap.add_argument("--out", required=True, help="Output result.json path")
    args = ap.parse_args(argv)
    try:
        scr = load_json(args.screen)
        syn = load_json(args.synthesis)
        case = load_json(args.case) if args.case else None
        out = assemble(scr, syn, case_data=case)
        write_json(args.out, out)
    except (OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    print("ASSEMBLE_OK: case_id=%s status=%s" % (out["case_id"], out["status"]["code"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
