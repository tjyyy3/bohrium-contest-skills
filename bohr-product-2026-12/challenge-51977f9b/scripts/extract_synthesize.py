#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structured extraction matrix, quality/bias appraisal, contradiction accounting, and synthesis audit.

Usage:
  python -B -X utf8 scripts/extract_synthesize.py input.json [--screen screen_result.json] --out synthesis_result.json
"""

import argparse
import sys
from collections import Counter, defaultdict

from common import configure_stdio, is_non_empty_str, load_json, write_json

EFFECT_DIRECTIONS = {"positive", "negative", "null", "mixed", "unclear"}
QUALITY_TIERS = {"high", "moderate", "low", "unclear"}
REQUIRED_EXTRACTION_FIELDS = (
    "study_id",
    "source_locator",
    "study_design",
    "population_or_object",
    "intervention_or_exposure",
    "outcome_domain",
    "effect_direction",
    "key_finding",
)


def _normalize_direction(raw):
    val = str(raw or "unclear").strip().lower()
    aliases = {
        "beneficial": "positive",
        "increase": "positive",
        "improved": "positive",
        "harmful": "negative",
        "decrease": "negative",
        "worse": "negative",
        "no_effect": "null",
        "neutral": "null",
        "none": "null",
    }
    val = aliases.get(val, val)
    return val if val in EFFECT_DIRECTIONS else "unclear"


def _normalize_quality(raw):
    val = str(raw or "unclear").strip().lower()
    aliases = {
        "low_risk": "high",
        "some_concerns": "moderate",
        "moderate_risk": "moderate",
        "high_risk": "low",
        "critical_risk": "low",
    }
    val = aliases.get(val, val)
    return val if val in QUALITY_TIERS else "unclear"


def run_extract_synthesize(payload, screen_data=None):
    """Build extraction matrix, quality appraisal, conflict matrix, and audited synthesis."""
    if not isinstance(payload, dict):
        raise ValueError("Input payload must be a JSON object")

    if screen_data is not None and not isinstance(screen_data, dict):
        raise ValueError("screen_data must be a JSON object")

    case_id = str(
        (screen_data or {}).get("case_id") or payload.get("case_id") or ""
    ).strip()

    included_list = (
        screen_data.get("included_studies")
        if screen_data is not None
        else payload.get("included_studies")
    )
    if included_list is None:
        included_list = []
    if not isinstance(included_list, list):
        raise ValueError("included_studies must be a list")

    included_map = {}
    for item in included_list:
        if isinstance(item, dict) and is_non_empty_str(item.get("study_id")):
            included_map[item["study_id"].strip()] = item

    raw_extractions = payload.get("extractions")
    if raw_extractions is None:
        raw_extractions = []
    if not isinstance(raw_extractions, list):
        raise ValueError("extractions must be a list")

    extraction_matrix = []
    extraction_by_study = {}
    orphan_extractions = []

    for idx, row in enumerate(raw_extractions):
        if not isinstance(row, dict):
            raise ValueError("extractions[%d] must be an object" % idx)
        sid = str(row.get("study_id") or "").strip()
        if not sid:
            raise ValueError("extractions[%d] missing study_id" % idx)
        if included_map and sid not in included_map:
            orphan_extractions.append(sid)
            continue

        inc_meta = included_map.get(sid, {})
        direction = _normalize_direction(row.get("effect_direction"))
        source_locator = str(
            row.get("source_locator") or inc_meta.get("source_locator") or ""
        ).strip()
        record_id = str(
            row.get("record_id") or inc_meta.get("record_id") or sid
        ).strip()

        norm_row = {
            "study_id": sid,
            "record_id": record_id,
            "title": str(row.get("title") or inc_meta.get("title") or "").strip(),
            "year": row.get("year") if row.get("year") is not None else inc_meta.get("year"),
            "source_locator": source_locator,
            "study_design": str(row.get("study_design") or inc_meta.get("study_type") or "").strip(),
            "population_or_object": str(row.get("population_or_object") or "").strip(),
            "intervention_or_exposure": str(row.get("intervention_or_exposure") or "").strip(),
            "comparator": str(row.get("comparator") or "").strip(),
            "outcome_domain": str(row.get("outcome_domain") or "general").strip(),
            "comparison_axis": str(row.get("comparison_axis") or row.get("outcome_domain") or "general").strip(),
            "metric_name": str(row.get("metric_name") or "").strip(),
            "metric_value": row.get("metric_value"),
            "effect_direction": direction,
            "sample_size": row.get("sample_size"),
            "key_finding": str(row.get("key_finding") or "").strip(),
            "study_limitations": str(row.get("study_limitations") or "").strip(),
        }
        missing = [f for f in REQUIRED_EXTRACTION_FIELDS if not is_non_empty_str(str(norm_row.get(f) or ""))]
        norm_row["missing_fields"] = missing
        extraction_matrix.append(norm_row)
        extraction_by_study[sid] = norm_row

    missing_extractions = [
        sid for sid in included_map if sid not in extraction_by_study
    ]

    # Quality / Risk-of-Bias appraisal
    raw_appraisals = payload.get("quality_appraisals")
    if raw_appraisals is None:
        raw_appraisals = []
    if not isinstance(raw_appraisals, list):
        raise ValueError("quality_appraisals must be a list")

    appraisal_rows = []
    appraisal_by_study = {}
    quality_counts = Counter()

    for idx, q in enumerate(raw_appraisals):
        if not isinstance(q, dict):
            raise ValueError("quality_appraisals[%d] must be an object" % idx)
        sid = str(q.get("study_id") or "").strip()
        if not sid:
            raise ValueError("quality_appraisals[%d] missing study_id" % idx)
        if included_map and sid not in included_map:
            continue
        overall = _normalize_quality(q.get("overall_quality"))
        domains = q.get("domains") if isinstance(q.get("domains"), (list, dict)) else []
        ev_loc = str(q.get("evidence_locator") or extraction_by_study.get(sid, {}).get("source_locator") or "").strip()
        impact = str(q.get("synthesis_impact") or "").strip()
        if not impact:
            if overall == "low":
                impact = "Low quality / high risk of bias; findings down-weighted and require sensitivity check."
            elif overall == "moderate":
                impact = "Moderate quality; interpret alongside study design limitations."
            elif overall == "high":
                impact = "High quality; primary anchor for synthesis conclusions."
            else:
                impact = "Quality unclear due to insufficient reporting; cannot anchor strong claims."
        entry = {
            "study_id": sid,
            "tool": str(q.get("tool") or "domain-quality-rubric").strip(),
            "domains": domains,
            "overall_quality": overall,
            "evidence_locator": ev_loc,
            "synthesis_impact": impact,
        }
        appraisal_rows.append(entry)
        appraisal_by_study[sid] = entry
        quality_counts[overall] += 1

    missing_appraisals = [sid for sid in included_map if sid not in appraisal_by_study]

    # Heterogeneity & contradiction detection
    groups = defaultdict(list)
    for row in extraction_matrix:
        key = (row["outcome_domain"].lower(), row["comparison_axis"].lower())
        groups[key].append(row)

    supplied_conflicts = {}
    for c in payload.get("contradictions") or []:
        if isinstance(c, dict) and is_non_empty_str(c.get("outcome_domain")):
            key = (
                c["outcome_domain"].strip().lower(),
                str(c.get("comparison_axis") or c["outcome_domain"]).strip().lower(),
            )
            supplied_conflicts[key] = c

    conflict_matrix = []
    heterogeneity_summary = []
    conflict_idx = 1

    for (dom_key, axis_key), rows in sorted(groups.items()):
        dir_to_studies = defaultdict(list)
        for r in rows:
            dir_to_studies[r["effect_direction"]].append(r["study_id"])
        non_unclear_dirs = {d for d in dir_to_studies if d != "unclear"}
        opposing = (
            ("positive" in non_unclear_dirs and bool(non_unclear_dirs & {"negative", "null", "mixed"}))
            or ("negative" in non_unclear_dirs and bool(non_unclear_dirs & {"null", "mixed"}))
            or len(non_unclear_dirs) > 1
        )
        designs = sorted({r["study_design"] for r in rows if r["study_design"]})
        qualities = sorted({
            appraisal_by_study.get(r["study_id"], {}).get("overall_quality", "unclear")
            for r in rows
        })
        pops = sorted({r["population_or_object"] for r in rows if r["population_or_object"]})

        heterogeneity_summary.append({
            "outcome_domain": rows[0]["outcome_domain"],
            "comparison_axis": rows[0]["comparison_axis"],
            "study_count": len(rows),
            "effect_directions": dict(sorted((k, sorted(v)) for k, v in dir_to_studies.items())),
            "designs": designs,
            "quality_tiers": qualities,
            "has_contradiction": opposing,
        })

        if opposing:
            supplied = supplied_conflicts.get((dom_key, axis_key), {})
            moderators = list(supplied.get("moderator_hypotheses") or [])
            if not moderators:
                if len(designs) > 1:
                    moderators.append("Study design heterogeneity across conflicting studies: %s" % designs)
                if len(qualities) > 1:
                    moderators.append("Quality tier difference across conflicting studies: %s" % qualities)
                if len(pops) > 1:
                    moderators.append("Population/system differences: %s" % pops)
                if not moderators:
                    moderators.append("Opposing outcomes observed under comparable reported design/population; residual heterogeneity unresolved.")

            conflict_matrix.append({
                "conflict_id": "CONF-%02d" % conflict_idx,
                "outcome_domain": rows[0]["outcome_domain"],
                "comparison_axis": rows[0]["comparison_axis"],
                "directions_observed": sorted(dir_to_studies.keys()),
                "direction_study_map": dict(sorted((k, sorted(v)) for k, v in dir_to_studies.items())),
                "conflicting_studies": [
                    {
                        "study_id": r["study_id"],
                        "effect_direction": r["effect_direction"],
                        "metric_name": r["metric_name"],
                        "metric_value": r["metric_value"],
                        "study_design": r["study_design"],
                        "sample_size": r["sample_size"],
                        "overall_quality": appraisal_by_study.get(r["study_id"], {}).get("overall_quality", "unclear"),
                        "source_locator": r["source_locator"],
                    }
                    for r in rows
                ],
                "moderator_hypotheses": moderators,
                "resolution_status": str(supplied.get("resolution_status") or "unresolved_conflict").strip(),
            })
            conflict_idx += 1

    # Synthesis claims & backlinks audit
    raw_claims = payload.get("synthesis_claims")
    if raw_claims is None:
        raw_claims = []
    if not isinstance(raw_claims, list):
        raise ValueError("synthesis_claims must be a list")

    audited_claims = []
    backlink_errors = []
    for idx, cl in enumerate(raw_claims):
        if not isinstance(cl, dict):
            raise ValueError("synthesis_claims[%d] must be an object" % idx)
        cid = str(cl.get("claim_id") or ("CLM-%02d" % (idx + 1))).strip()
        stmt = str(cl.get("statement") or "").strip()
        sids = [str(s).strip() for s in (cl.get("supporting_study_ids") or []) if str(s).strip()]
        locs = [str(x).strip() for x in (cl.get("evidence_locators") or []) if str(x).strip()]
        # Auto-fill evidence locators from extraction_matrix ONLY for already-verified included studies if omitted?
        # Keep explicit audit: if locators omitted, record missing locator unless explicitly provided.
        invalid_sids = [s for s in sids if included_map and s not in included_map]
        if invalid_sids:
            backlink_errors.append(
                "%s cites non-included/non-existent study_id(s): %s" % (cid, invalid_sids)
            )
        if not sids:
            backlink_errors.append("%s has no supporting_study_ids" % cid)
        if not locs:
            backlink_errors.append("%s has no evidence_locators" % cid)

        audited_claims.append({
            "claim_id": cid,
            "statement": stmt,
            "supporting_study_ids": sids,
            "evidence_locators": locs,
            "certainty": str(cl.get("certainty") or "moderate").strip().lower(),
            "boundary": str(cl.get("boundary") or "").strip(),
            "valid_backlink": not invalid_sids and bool(sids) and bool(locs),
        })

    # Fact / inference / undetermined separation & gaps
    material_facts = list(payload.get("material_facts") or [])
    if not material_facts and extraction_matrix:
        for r in extraction_matrix:
            material_facts.append({
                "study_id": r["study_id"],
                "fact": r["key_finding"] or ("Outcome=%s direction=%s" % (r["outcome_domain"], r["effect_direction"])),
                "source_locator": r["source_locator"],
            })

    reasonable_inferences = list(payload.get("reasonable_inferences") or [])
    undetermined = list(payload.get("undetermined") or [])
    research_gaps = list(payload.get("research_gaps") or [])

    missing_fts = (screen_data or {}).get("unverified_or_missing_full_texts") or []
    for mft in missing_fts:
        undetermined.append(
            "Full text unavailable for %s (%s): eligibility and outcomes could not be verified."
            % (mft.get("record_id"), mft.get("title"))
        )
    for cm in conflict_matrix:
        if cm["resolution_status"] == "unresolved_conflict":
            undetermined.append(
                "Conflicting effect directions %s on %s (%s) remain unresolved."
                % (cm["directions_observed"], cm["outcome_domain"], cm["comparison_axis"])
            )
    if missing_extractions:
        undetermined.append("Missing extraction rows for included studies: %s" % missing_extractions)
    if missing_appraisals:
        undetermined.append("Missing quality appraisals for included studies: %s" % missing_appraisals)

    return {
        "case_id": case_id,
        "included_study_count": len(included_map) if included_map else len(extraction_matrix),
        "extraction_matrix": extraction_matrix,
        "orphan_extractions": orphan_extractions,
        "missing_extractions": missing_extractions,
        "quality_appraisal": {
            "studies": appraisal_rows,
            "distribution": dict(sorted(quality_counts.items())),
            "missing_appraisals": missing_appraisals,
        },
        "heterogeneity_summary": heterogeneity_summary,
        "conflict_matrix": conflict_matrix,
        "synthesis": {
            "claims": audited_claims,
            "material_facts": material_facts,
            "reasonable_inferences": reasonable_inferences,
            "undetermined": undetermined,
            "research_gaps": research_gaps,
        },
        "backlink_errors": backlink_errors,
    }


def main(argv=None):
    configure_stdio()
    ap = argparse.ArgumentParser(description="Extraction, quality appraisal, and conflict matrix builder")
    ap.add_argument("input_json", help="Input extraction/synthesis JSON bundle")
    ap.add_argument("--screen", help="Optional screen_result.json from screen_prisma.py")
    ap.add_argument("--out", required=True, help="Output synthesis JSON path")
    args = ap.parse_args(argv)
    try:
        payload = load_json(args.input_json)
        scr = load_json(args.screen) if args.screen else None
        out = run_extract_synthesize(payload, screen_data=scr)
        write_json(args.out, out)
    except (OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    print(
        "SYNTHESIS_OK: extracted=%d appraised=%d conflicts=%d claims=%d backlink_errors=%d"
        % (
            len(out["extraction_matrix"]),
            len(out["quality_appraisal"]["studies"]),
            len(out["conflict_matrix"]),
            len(out["synthesis"]["claims"]),
            len(out["backlink_errors"]),
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
