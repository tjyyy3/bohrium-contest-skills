#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble final Harbor-compliant result.json from screening + synthesis outputs.

Usage:
  python -B -X utf8 scripts/assemble_result.py --screen screen_result.json --synthesis synthesis_result.json [--case case.json] [--out result.json]
"""

import argparse
import sys

from common import configure_stdio, is_non_empty_str, load_json, write_json

CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields")


def _extract_contract_field_names(case):
    names = []
    if not isinstance(case, dict):
        return names
    for key in CONTRACT_KEYS:
        oc = case.get(key)
        if isinstance(oc, dict):
            names.extend(str(k) for k in oc.keys())
        elif isinstance(oc, list):
            for item in oc:
                if isinstance(item, str):
                    names.append(item)
                elif isinstance(item, dict):
                    n = item.get("name") or item.get("field") or item.get("key")
                    if n:
                        names.append(str(n))
    return list(dict.fromkeys(names))


def assemble(screen_data, synthesis_data, case_data=None, change_records=None, extra_evidence=None):
    """Merge screening and synthesis results with honest status, evidence, and uncertainties."""
    if not isinstance(screen_data, dict):
        raise ValueError("screen_data must be a JSON object")
    if not isinstance(synthesis_data, dict):
        raise ValueError("synthesis_data must be a JSON object")
    if case_data is not None and not isinstance(case_data, dict):
        raise ValueError("case_data must be a JSON object")

    case_id = str(
        (case_data or {}).get("case_id")
        or screen_data.get("case_id")
        or synthesis_data.get("case_id")
        or ""
    ).strip()

    pf = screen_data.get("prisma_flow") or {}
    records_missing = bool(screen_data.get("records_missing"))
    n_identified = pf.get("records_identified", 0)
    n_included = pf.get("studies_included", 0)
    missing_fts = screen_data.get("unverified_or_missing_full_texts") or []
    unresolved_disagreements = int(screen_data.get("unresolved_disagreements") or 0)
    ta_pending = int(pf.get("title_abstract_pending") or 0)
    ft_pending = int(pf.get("full_text_pending") or 0)
    missing_ext = synthesis_data.get("missing_extractions") or []
    missing_app = (synthesis_data.get("quality_appraisal") or {}).get("missing_appraisals") or []
    backlink_errors = synthesis_data.get("backlink_errors") or []
    orphan_ext = synthesis_data.get("orphan_extractions") or []
    conflicts = synthesis_data.get("conflict_matrix") or []
    unresolved_conflicts = [c for c in conflicts if c.get("resolution_status") == "unresolved_conflict"]

    # Determine honest status
    reasons = []
    if records_missing or (
        n_identified == 0 and not (screen_data.get("search_strategy") or {}).get("queries")
    ):
        status_code = "unable_to_determine"
        reasons.append("No bibliographic records or executable search queries provided.")
    elif n_identified == 0:
        status_code = "partial"
        reasons.append("Search queries executed but returned 0 records; no studies eligible for synthesis.")
    else:
        partial_flags = []
        if missing_fts:
            partial_flags.append("%d unretrieved full text(s)" % len(missing_fts))
        if unresolved_disagreements:
            partial_flags.append("%d unresolved screening disagreement(s)" % unresolved_disagreements)
        if ta_pending or ft_pending:
            partial_flags.append("%d pending screening decision(s)" % (ta_pending + ft_pending))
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
            reasons.append(
                "Completed protocol-locked PRISMA screening (%d identified -> %d included), extraction, quality appraisal, and evidence-backlinked synthesis."
                % (n_identified, n_included)
            )

    # Collect verifiable evidence locators
    evidence = list(extra_evidence or [])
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
            evidence.append({
                "material_id": row.get("study_id"),
                "locator": loc,
                "supports": "Extracted outcome (%s: %s)" % (row.get("outcome_domain"), row.get("effect_direction")),
            })
    if not evidence and case_id:
        evidence.append({
            "material_id": case_id,
            "locator": "input/case.json",
            "supports": "Input specification and honest status accounting",
        })

    # Collect uncertainties
    uncertainties = []
    for lim in screen_data.get("limits") or []:
        uncertainties.append(lim)
    for item in (synthesis_data.get("synthesis") or {}).get("undetermined") or []:
        if item not in uncertainties:
            uncertainties.append(item)
    for err in backlink_errors:
        uncertainties.append("Backlink audit issue: " + err)
    if unresolved_conflicts and not any("unresolved" in str(u).lower() for u in uncertainties):
        uncertainties.append("%d outcome conflict(s) remain unresolved." % len(unresolved_conflicts))

    result_block = {
        "research_question": screen_data.get("research_question") or "",
        "pico": screen_data.get("pico") or {},
        "protocol_version": screen_data.get("protocol_version") or "v1.0",
        "search_strategy": screen_data.get("search_strategy") or {},
        "eligibility_criteria": screen_data.get("eligibility_criteria") or {},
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
        "quality_appraisal": synthesis_data.get("quality_appraisal") or {},
        "heterogeneity_summary": synthesis_data.get("heterogeneity_summary") or [],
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
        "change_records": list(change_records or []),
    }

    # If the case specifies top-level contract keys that mirror fields inside result_block,
    # surface references cleanly without stripping nested result_block fields.
    if case_data is not None:
        for field in _extract_contract_field_names(case_data):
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
