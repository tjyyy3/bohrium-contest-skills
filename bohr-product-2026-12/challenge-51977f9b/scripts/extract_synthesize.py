#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structured extraction matrix, RoB2/ROBINS-I/NOS quality appraisal, quantitative
meta-analysis (IV fixed-effect, Cochran Q, I^2, DerSimonian-Laird random-effects)
with strict non-pooling of incompatible outcomes, GRADE certainty calibration,
contradiction accounting, and evidence-backlink audit.

Imported by scripts/run_review.py and also runnable standalone:
  python3 -B -X utf8 scripts/extract_synthesize.py input.json [--screen screen_result.json] --out synthesis_result.json
"""

import argparse
import math
import re
import sys
from collections import Counter, defaultdict

sys.dont_write_bytecode = True

from common import configure_stdio, is_finite_number, is_non_empty_str, load_json, write_json

EFFECT_DIRECTIONS = {"positive", "negative", "null", "mixed", "unclear"}
QUALITY_TIERS = {"high", "moderate", "low", "unclear"}
GRADE_TIERS = {"high", "moderate", "low", "very_low", "unclear"}
RATIO_SCALES = {"or", "rr", "hr", "irr", "odds_ratio", "risk_ratio", "hazard_ratio", "ratio"}
HIGH_RISK_DOMAIN_JUDGMENTS = {"high_risk", "high", "serious_risk", "serious", "critical_risk", "critical"}
Z_95 = 1.959963984540054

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
        "favorable": "positive",
        "harmful": "negative",
        "decrease": "negative",
        "worse": "negative",
        "unfavorable": "negative",
        "no_effect": "null",
        "neutral": "null",
        "none": "null",
        "non_significant": "null",
    }
    val = aliases.get(val, val)
    return val if val in EFFECT_DIRECTIONS else "unclear"


def _normalize_quality(raw, nos_score=None):
    val = str(raw or "").strip().lower().replace(" ", "_")
    aliases = {
        "low_risk": "high",
        "low_rob": "high",
        "good": "high",
        "some_concerns": "moderate",
        "moderate_risk": "moderate",
        "fair": "moderate",
        "high_risk": "low",
        "high_rob": "low",
        "serious_risk": "low",
        "serious": "low",
        "critical_risk": "low",
        "critical": "low",
        "poor": "low",
        "no_information": "unclear",
    }
    val = aliases.get(val, val)
    if val in QUALITY_TIERS:
        return val
    # Optional Newcastle-Ottawa Scale (0-9 stars) fallback
    score_val = nos_score
    if score_val is None and raw is not None:
        m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:/\s*9|stars?)?\s*$", str(raw).strip().lower())
        if m:
            score_val = float(m.group(1))
    if is_finite_number(score_val):
        if score_val >= 7:
            return "high"
        if score_val >= 4:
            return "moderate"
        if score_val >= 0:
            return "low"
    return "unclear"


def _normalize_certainty(raw):
    val = str(raw or "moderate").strip().lower().replace(" ", "_").replace("-", "_")
    if val in GRADE_TIERS:
        return val
    aliases = {
        "verylow": "very_low",
        "insufficient": "very_low",
        "unknown": "unclear",
    }
    return aliases.get(val, "unclear")


def _design_family(study_design):
    s = str(study_design or "").strip().lower()
    if not s:
        return "unspecified"
    if any(k in s for k in ("rct", "randomized", "randomised", "cluster_trial")):
        return "randomized_trial"
    if any(k in s for k in ("benchmark", "controlled_benchmark", "reader_study", "prospective_reader", "pilot", "ablation", "experimental")):
        return "experimental_or_benchmark"
    if any(k in s for k in ("cohort", "case_control", "case-control", "cross_sectional", "cross-sectional", "observational", "retrospective", "non_randomized", "quasi")):
        return "observational"
    if any(k in s for k in ("case_series", "case_report")):
        return "case_series"
    return s


def _extract_effect_and_var(row):
    """Extract (y_pool, var_pool, is_ratio, reason_if_missing) for inverse-variance pooling."""
    raw_eff = row.get("effect_size")
    if raw_eff is None:
        raw_eff = row.get("metric_value")
    if not is_finite_number(raw_eff):
        return None, None, False, "missing numeric effect_size/metric_value"
    eff = float(raw_eff)

    scale = str(row.get("effect_scale") or "").strip().lower()
    is_ratio = scale in RATIO_SCALES

    if is_ratio:
        if eff <= 0:
            return None, None, True, "non-positive ratio effect cannot be log-transformed"
        y = math.log(eff)
        # Prefer explicit log-scale SE/variance if given, else derive from ratio 95% CI
        if is_finite_number(row.get("log_variance")) and row["log_variance"] > 0:
            var = float(row["log_variance"])
        elif is_finite_number(row.get("log_se")) and row["log_se"] > 0:
            var = float(row["log_se"]) ** 2
        elif (
            is_finite_number(row.get("ci_low"))
            and is_finite_number(row.get("ci_high"))
            and 0 < row["ci_low"] < eff < row["ci_high"]
        ):
            se_log = (math.log(float(row["ci_high"])) - math.log(float(row["ci_low"]))) / (2.0 * Z_95)
            var = se_log ** 2
        elif is_finite_number(row.get("se")) and row["se"] > 0 and str(row.get("se_scale") or "").lower() == "log":
            var = float(row["se"]) ** 2
        else:
            return None, None, True, "ratio effect requires positive 95% CI [ci_low, ci_high] or log_se/log_variance"
        return y, var, True, ""

    # Additive / log-already scale (MD, SMD, RD, accuracy_delta, log_OR, etc.)
    if is_finite_number(row.get("variance")) and row["variance"] > 0:
        var = float(row["variance"])
    elif is_finite_number(row.get("se")) and row["se"] > 0:
        var = float(row["se"]) ** 2
    elif (
        is_finite_number(row.get("ci_low"))
        and is_finite_number(row.get("ci_high"))
        and row["ci_low"] < eff < row["ci_high"]
    ):
        se = (float(row["ci_high"]) - float(row["ci_low"])) / (2.0 * Z_95)
        var = se ** 2
    else:
        return None, None, False, "missing positive variance, se, or valid 95% CI [ci_low, ci_high]"
    return eff, var, False, ""


def _compute_meta_analysis(rows, dom_label, axis_label):
    """Gate pooling eligibility strictly; compute FE + Cochran Q + I^2 + DL-RE only for compatible studies."""
    if len(rows) < 2:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len({r["study_id"] for r in rows}),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Fewer than 2 studies available in this outcome/comparison group.",
        }

    # Respect explicit opt-out
    if any(r.get("poolable") is False for r in rows):
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len({r["study_id"] for r in rows}),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "One or more studies marked non-poolable due to clinical/methodological incompatibility.",
        }

    # Metric name, unit, and effect_scale compatibility gate
    metrics = {r["metric_name"].strip().lower() for r in rows if r["metric_name"].strip()}
    units = {r["metric_unit"].strip().lower() for r in rows if r["metric_unit"].strip()}
    scales = {r["effect_scale"].strip().lower() for r in rows if r["effect_scale"].strip()}
    if len(metrics) != 1:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len({r["study_id"] for r in rows}),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Incompatible or missing metric_name values across studies (%s); quantitative pooling forbidden."
            % sorted(metrics),
        }
    if len(units) > 1:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len({r["study_id"] for r in rows}),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Incompatible metric units across studies (%s); quantitative pooling forbidden."
            % sorted(units),
        }
    if len(scales) > 1:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len({r["study_id"] for r in rows}),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Incompatible effect scales across studies (%s); quantitative pooling forbidden."
            % sorted(scales),
        }

    # Study design family compatibility gate (never silently pool RCT + observational)
    design_families = {_design_family(r["study_design"]) for r in rows if r["study_design"]}
    allow_mixed = any(r.get("allow_mixed_design_pooling") is True for r in rows)
    if len(design_families) > 1 and not allow_mixed:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len({r["study_id"] for r in rows}),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Incompatible study design families (%s); do not pool across incompatible designs."
            % sorted(design_families),
        }

    # Check unique studies and numeric effect + variance availability
    study_ids = [r["study_id"] for r in rows]
    if len(set(study_ids)) < 2:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len(set(study_ids)),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Multiple rows belong to a single study_id; cannot pool correlated within-study arms.",
        }

    ys = []
    vs = []
    is_ratio = False
    missing_reasons = []
    for r in rows:
        y, var, ratio_flag, reason = _extract_effect_and_var(r)
        if reason:
            missing_reasons.append("%s: %s" % (r["study_id"], reason))
        else:
            ys.append(y)
            vs.append(var)
            is_ratio = ratio_flag

    if missing_reasons or len(ys) < 2:
        return {
            "outcome_domain": dom_label,
            "comparison_axis": axis_label,
            "k_studies": len(set(study_ids)),
            "synthesis_method": "narrative_synthesis",
            "pooling_decision": "not_pooled",
            "pooling_rationale": "Insufficient variance/SE/CI data for quantitative meta-analysis (%s)."
            % "; ".join(missing_reasons[:3]),
        }

    k = len(ys)
    ws = [1.0 / v for v in vs]
    sum_w = sum(ws)
    sum_w2 = sum(w * w for w in ws)
    theta_fe = sum(w * y for w, y in zip(ws, ys)) / sum_w
    se_fe = math.sqrt(1.0 / sum_w)
    ci_fe_lo = theta_fe - Z_95 * se_fe
    ci_fe_hi = theta_fe + Z_95 * se_fe
    z_fe = theta_fe / se_fe if se_fe > 0 else 0.0
    p_fe = math.erfc(abs(z_fe) / math.sqrt(2.0))

    q_stat = sum(w * ((y - theta_fe) ** 2) for w, y in zip(ws, ys))
    df = k - 1
    i_sq = max(0.0, (q_stat - df) / q_stat) * 100.0 if q_stat > 0 else 0.0
    c_denom = sum_w - (sum_w2 / sum_w)
    tau_sq = max(0.0, (q_stat - df) / c_denom) if c_denom > 0 else 0.0

    ws_re = [1.0 / (v + tau_sq) for v in vs]
    sum_w_re = sum(ws_re)
    theta_re = sum(w * y for w, y in zip(ws_re, ys)) / sum_w_re
    se_re = math.sqrt(1.0 / sum_w_re)
    ci_re_lo = theta_re - Z_95 * se_re
    ci_re_hi = theta_re + Z_95 * se_re
    z_re = theta_re / se_re if se_re > 0 else 0.0
    p_re = math.erfc(abs(z_re) / math.sqrt(2.0))

    def _fmt(est, lo, hi, se_val, z_val, p_val):
        if is_ratio:
            return {
                "estimate": round(math.exp(est), 6),
                "ci_low": round(math.exp(lo), 6),
                "ci_high": round(math.exp(hi), 6),
                "log_estimate": round(est, 6),
                "log_se": round(se_val, 6),
                "z_score": round(z_val, 4),
                "p_value": round(p_val, 6),
            }
        return {
            "estimate": round(est, 6),
            "ci_low": round(lo, 6),
            "ci_high": round(hi, 6),
            "se": round(se_val, 6),
            "z_score": round(z_val, 4),
            "p_value": round(p_val, 6),
        }

    recommended = "random_effects_DL" if (i_sq >= 50.0 or tau_sq > 0) else "fixed_effect_IV"
    het_grade = (
        "considerable" if i_sq >= 75.0
        else ("substantial" if i_sq >= 50.0 else ("moderate" if i_sq >= 25.0 else "low"))
    )
    caution = (
        "Considerable statistical heterogeneity (I^2 >= 75%); interpret pooled estimate cautiously and prioritize subgroup/moderator analysis."
        if i_sq >= 75.0
        else ""
    )

    return {
        "outcome_domain": dom_label,
        "comparison_axis": axis_label,
        "metric_name": next(iter(metrics)),
        "metric_unit": next(iter(units)) if units else "",
        "effect_scale": next(iter(scales)) if scales else "additive",
        "pooled_on_log_scale": is_ratio,
        "k_studies": k,
        "study_ids": sorted(set(study_ids)),
        "synthesis_method": "quantitative_meta_analysis",
        "pooling_decision": "pooled",
        "recommended_model": recommended,
        "heterogeneity": {
            "cochran_Q": round(q_stat, 6),
            "df": df,
            "i_squared_pct": round(i_sq, 2),
            "tau_squared": round(tau_sq, 6),
            "heterogeneity_level": het_grade,
        },
        "fixed_effect_IV": _fmt(theta_fe, ci_fe_lo, ci_fe_hi, se_fe, z_fe, p_fe),
        "random_effects_DL": _fmt(theta_re, ci_re_lo, ci_re_hi, se_re, z_re, p_re),
        "pooling_rationale": "Compatible metric, unit, effect scale, and study design across %d studies; inverse-variance FE and DerSimonian-Laird RE computed."
        % k,
        "caution": caution,
    }


def run_extract_synthesize(payload, screen_data=None):
    """Build extraction matrix, quality appraisal, meta-analysis/narrative synthesis,
    conflict matrix, GRADE calibration, and audited evidence backlinks."""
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
    extraction_by_study = defaultdict(list)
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
            "metric_unit": str(row.get("metric_unit") or "").strip(),
            "effect_scale": str(row.get("effect_scale") or "").strip(),
            "effect_size": row.get("effect_size"),
            "se": row.get("se"),
            "variance": row.get("variance"),
            "ci_low": row.get("ci_low"),
            "ci_high": row.get("ci_high"),
            "effect_direction": direction,
            "sample_size": row.get("sample_size"),
            "key_finding": str(row.get("key_finding") or "").strip(),
            "verbatim_quote": str(row.get("verbatim_quote") or "").strip(),
            "study_limitations": str(row.get("study_limitations") or "").strip(),
        }
        if "poolable" in row:
            norm_row["poolable"] = bool(row["poolable"])
        if "allow_mixed_design_pooling" in row:
            norm_row["allow_mixed_design_pooling"] = bool(row["allow_mixed_design_pooling"])
        if "log_se" in row:
            norm_row["log_se"] = row["log_se"]
        if "log_variance" in row:
            norm_row["log_variance"] = row["log_variance"]
        if "se_scale" in row:
            norm_row["se_scale"] = row["se_scale"]

        missing = [f for f in REQUIRED_EXTRACTION_FIELDS if not is_non_empty_str(str(norm_row.get(f) or ""))]
        norm_row["missing_fields"] = missing
        extraction_matrix.append(norm_row)
        extraction_by_study[sid].append(norm_row)

    missing_extractions = [
        sid for sid in included_map if sid not in extraction_by_study
    ]

    # Quality / Risk-of-Bias appraisal (RoB 2, ROBINS-I, NOS, Benchmark RoB)
    raw_appraisals = payload.get("quality_appraisals")
    if raw_appraisals is None:
        raw_appraisals = []
    if not isinstance(raw_appraisals, list):
        raise ValueError("quality_appraisals must be a list")

    appraisal_rows = []
    appraisal_by_study = {}
    quality_counts = Counter()
    appraisal_warnings = []

    for idx, q in enumerate(raw_appraisals):
        if not isinstance(q, dict):
            raise ValueError("quality_appraisals[%d] must be an object" % idx)
        sid = str(q.get("study_id") or "").strip()
        if not sid:
            raise ValueError("quality_appraisals[%d] missing study_id" % idx)
        if included_map and sid not in included_map:
            continue
        overall = _normalize_quality(q.get("overall_quality"), nos_score=q.get("nos_score"))
        domains = q.get("domains") if isinstance(q.get("domains"), (list, dict)) else []
        first_loc = ""
        if extraction_by_study.get(sid):
            first_loc = extraction_by_study[sid][0].get("source_locator") or ""
        ev_loc = str(q.get("evidence_locator") or first_loc).strip()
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

        # Check RoB2 / ROBINS-I worst-domain coherence
        dom_list = domains if isinstance(domains, list) else [
            {"domain": k, "judgment": v} for k, v in domains.items()
        ]
        high_risk_doms = []
        for d_item in dom_list:
            if isinstance(d_item, dict):
                jdg = str(d_item.get("judgment") or "").strip().lower().replace(" ", "_")
                if jdg in HIGH_RISK_DOMAIN_JUDGMENTS:
                    high_risk_doms.append(str(d_item.get("domain") or "unnamed_domain"))
        if high_risk_doms and overall == "high":
            appraisal_warnings.append(
                "%s marked overall_quality='high' despite high/serious/critical risk in domain(s) %s."
                % (sid, high_risk_doms)
            )

        entry = {
            "study_id": sid,
            "tool": str(q.get("tool") or "domain-quality-rubric").strip(),
            "domains": domains,
            "overall_quality": overall,
            "evidence_locator": ev_loc,
            "synthesis_impact": impact,
        }
        if is_finite_number(q.get("nos_score")):
            entry["nos_score"] = q["nos_score"]
        if is_non_empty_str(q.get("verbatim_quote")):
            entry["verbatim_quote"] = q["verbatim_quote"].strip()
        appraisal_rows.append(entry)
        appraisal_by_study[sid] = entry
        quality_counts[overall] += 1

    missing_appraisals = [sid for sid in included_map if sid not in appraisal_by_study]

    # Heterogeneity, meta-analysis vs narrative synthesis, and contradiction detection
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
    meta_analysis = []
    unresolved_conflict_studies = set()
    conflict_idx = 1

    for (dom_key, axis_key), rows in sorted(groups.items()):
        dir_to_studies = defaultdict(set)
        for r in rows:
            dir_to_studies[r["effect_direction"]].add(r["study_id"])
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
        unique_study_count = len({r["study_id"] for r in rows})

        ma_res = _compute_meta_analysis(rows, rows[0]["outcome_domain"], rows[0]["comparison_axis"])
        meta_analysis.append(ma_res)

        het_entry = {
            "outcome_domain": rows[0]["outcome_domain"],
            "comparison_axis": rows[0]["comparison_axis"],
            "study_count": unique_study_count,
            "effect_directions": dict(sorted((k, sorted(v)) for k, v in dir_to_studies.items())),
            "designs": designs,
            "quality_tiers": qualities,
            "has_contradiction": opposing,
            "synthesis_method": ma_res["synthesis_method"],
            "pooling_decision": ma_res["pooling_decision"],
        }
        if ma_res["pooling_decision"] == "pooled":
            het_entry["i_squared_pct"] = ma_res["heterogeneity"]["i_squared_pct"]
            het_entry["recommended_model"] = ma_res["recommended_model"]
        heterogeneity_summary.append(het_entry)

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

            res_status = str(supplied.get("resolution_status") or "unresolved_conflict").strip()
            if res_status == "unresolved_conflict":
                for r in rows:
                    unresolved_conflict_studies.add(r["study_id"])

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
                "resolution_status": res_status,
            })
            conflict_idx += 1

    # Synthesis claims, GRADE certainty calibration & backlinks audit
    raw_claims = payload.get("synthesis_claims")
    if raw_claims is None:
        raw_claims = []
    if not isinstance(raw_claims, list):
        raise ValueError("synthesis_claims must be a list")

    audited_claims = []
    backlink_errors = []
    certainty_warnings = []
    for idx, cl in enumerate(raw_claims):
        if not isinstance(cl, dict):
            raise ValueError("synthesis_claims[%d] must be an object" % idx)
        cid = str(cl.get("claim_id") or ("CLM-%02d" % (idx + 1))).strip()
        stmt = str(cl.get("statement") or "").strip()
        sids = [str(s).strip() for s in (cl.get("supporting_study_ids") or []) if str(s).strip()]
        locs = [str(x).strip() for x in (cl.get("evidence_locators") or []) if str(x).strip()]
        invalid_sids = [s for s in sids if included_map and s not in included_map]
        if invalid_sids:
            backlink_errors.append(
                "%s cites non-included/non-existent study_id(s): %s" % (cid, invalid_sids)
            )
        if not sids:
            backlink_errors.append("%s has no supporting_study_ids" % cid)
        if not locs:
            backlink_errors.append("%s has no evidence_locators" % cid)

        cert = _normalize_certainty(cl.get("certainty"))
        if cert == "high" and sids:
            sup_quals = [appraisal_by_study.get(s, {}).get("overall_quality", "unclear") for s in sids]
            if sup_quals and all(q == "low" for q in sup_quals):
                certainty_warnings.append(
                    "%s asserts GRADE certainty='high' although all supporting studies %s are low quality."
                    % (cid, sids)
                )
            if any(s in unresolved_conflict_studies for s in sids):
                certainty_warnings.append(
                    "%s asserts GRADE certainty='high' despite unresolved conflict involving supporting studies %s."
                    % (cid, sids)
                )

        claim_obj = {
            "claim_id": cid,
            "statement": stmt,
            "supporting_study_ids": sids,
            "evidence_locators": locs,
            "certainty": cert,
            "boundary": str(cl.get("boundary") or "").strip(),
            "valid_backlink": not invalid_sids and bool(sids) and bool(locs),
        }
        if isinstance(cl.get("grade_domains"), dict):
            claim_obj["grade_domains"] = dict(cl["grade_domains"])
        if isinstance(cl.get("verbatim_quotes"), list):
            claim_obj["verbatim_quotes"] = [str(q).strip() for q in cl["verbatim_quotes"] if str(q).strip()]
        audited_claims.append(claim_obj)

    # Fact / inference / undetermined separation & gaps
    material_facts = list(payload.get("material_facts") or [])
    if not material_facts and extraction_matrix:
        for r in extraction_matrix:
            fact_entry = {
                "study_id": r["study_id"],
                "fact": r["key_finding"] or ("Outcome=%s direction=%s" % (r["outcome_domain"], r["effect_direction"])),
                "source_locator": r["source_locator"],
            }
            if r["verbatim_quote"]:
                fact_entry["verbatim_quote"] = r["verbatim_quote"]
            material_facts.append(fact_entry)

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
        "included_study_count": len(included_map) if included_map else len(extraction_by_study),
        "extraction_matrix": extraction_matrix,
        "orphan_extractions": orphan_extractions,
        "missing_extractions": missing_extractions,
        "quality_appraisal": {
            "studies": appraisal_rows,
            "distribution": dict(sorted(quality_counts.items())),
            "missing_appraisals": missing_appraisals,
            "coherence_warnings": appraisal_warnings,
        },
        "heterogeneity_summary": heterogeneity_summary,
        "meta_analysis": meta_analysis,
        "conflict_matrix": conflict_matrix,
        "synthesis": {
            "claims": audited_claims,
            "material_facts": material_facts,
            "reasonable_inferences": reasonable_inferences,
            "undetermined": undetermined,
            "research_gaps": research_gaps,
            "certainty_warnings": certainty_warnings,
        },
        "backlink_errors": backlink_errors,
    }


def main(argv=None):
    configure_stdio()
    ap = argparse.ArgumentParser(description="Extraction, quality appraisal, meta-analysis, and conflict matrix builder")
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
    pooled_cnt = sum(1 for m in out["meta_analysis"] if m.get("pooling_decision") == "pooled")
    print(
        "SYNTHESIS_OK: extracted=%d appraised=%d pooled=%d conflicts=%d claims=%d backlink_errors=%d"
        % (
            len(out["extraction_matrix"]),
            len(out["quality_appraisal"]["studies"]),
            pooled_cnt,
            len(out["conflict_matrix"]),
            len(out["synthesis"]["claims"]),
            len(out["backlink_errors"]),
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
