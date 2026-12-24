#!/usr/bin/env python3
"""Rigorous temporal bibliometrics, topic evolution, method-shift, representative
work selection, conflict detection, and evidence-anchored gap analyzer.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    read_json,
    safe_round,
    tokenize_terms,
    write_json,
)

DEFAULT_TAXONOMY_PATH = SCRIPT_DIR.parent / "references" / "default-taxonomy-aliases.json"


def load_taxonomy(custom_path: Optional[Path], case_meta: Dict[str, Any]) -> Dict[str, Any]:
    """Load baseline alias taxonomy and merge case-specific overrides."""
    base: Dict[str, Any] = {
        "topic_aliases": {},
        "method_aliases": {},
        "gap_and_limitation_cues": [],
        "conflict_cues": [],
    }
    if DEFAULT_TAXONOMY_PATH.exists():
        loaded = read_json(DEFAULT_TAXONOMY_PATH)
        for k in base:
            if k in loaded:
                base[k] = loaded[k]

    if custom_path and custom_path.exists():
        custom = read_json(custom_path)
        for map_key in ("topic_aliases", "method_aliases"):
            if isinstance(custom.get(map_key), dict):
                for canon, syns in custom[map_key].items():
                    existing = set(base[map_key].get(canon, []))
                    existing.update(syns if isinstance(syns, list) else [syns])
                    base[map_key][canon] = sorted(existing)
        for list_key in ("gap_and_limitation_cues", "conflict_cues"):
            if isinstance(custom.get(list_key), list):
                base[list_key] = sorted(set(base[list_key]) | set(custom[list_key]))

    case_aliases = case_meta.get("topic_aliases") or case_meta.get("aliases") or {}
    if isinstance(case_aliases, dict):
        for canon, syns in case_aliases.items():
            existing = set(base["topic_aliases"].get(canon, []))
            existing.update(syns if isinstance(syns, list) else [syns])
            base["topic_aliases"][canon] = sorted(existing)

    return base


def build_alias_lookup(alias_map: Dict[str, List[str]]) -> Dict[str, str]:
    """Map every lowercased surface alias -> canonical term."""
    lookup: Dict[str, str] = {}
    for canon, syns in alias_map.items():
        c_low = canon.strip().lower()
        lookup[c_low] = c_low
        for syn in syns:
            s_low = str(syn).strip().lower()
            if s_low:
                lookup[s_low] = c_low
    return lookup


def extract_record_concepts(
    rec: Dict[str, Any],
    topic_lookup: Dict[str, str],
    method_lookup: Dict[str, str],
) -> Tuple[List[str], List[str], Dict[str, List[str]], Set[str]]:
    """Extract canonical topics, canonical methods, surface->canonical hits, and context tokens."""
    text_blob = " ".join(
        [
            rec.get("title") or "",
            rec.get("abstract") or "",
            rec.get("findings") or "",
            (rec.get("full_text") or "")[:3000],
        ]
    ).lower()

    raw_topics: List[str] = []
    surface_to_canon: Dict[str, List[str]] = defaultdict(list)

    # 1. Explicit keywords
    for kw in rec.get("keywords") or []:
        k_low = kw.strip().lower()
        if not k_low:
            continue
        canon = topic_lookup.get(k_low, k_low)
        raw_topics.append(canon)
        if k_low != canon:
            surface_to_canon[canon].append(k_low)

    # 2. Alias matching in text
    for surface, canon in topic_lookup.items():
        if len(surface) <= 2:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(surface) + r"(?![a-z0-9])"
        if re.search(pattern, text_blob):
            raw_topics.append(canon)
            surface_to_canon[canon].append(surface)

    # 3. Fallback if record had no keywords and no dictionary matches: top title/abstract bigrams/tokens
    tokens = tokenize_terms(" ".join([rec.get("title") or "", rec.get("abstract") or ""]))
    if not raw_topics:
        freq = Counter(tokens)
        for tok, _ in freq.most_common(4):
            raw_topics.append(topic_lookup.get(tok, tok))

    # Deduplicate preserving order
    seen_t: Set[str] = set()
    canon_topics: List[str] = []
    for t in raw_topics:
        if t not in seen_t:
            seen_t.add(t)
            canon_topics.append(t)

    # Methods
    raw_methods: List[str] = []
    for m in rec.get("methods") or []:
        m_low = m.strip().lower()
        if m_low:
            raw_methods.append(method_lookup.get(m_low, m_low))
    for surface, canon in method_lookup.items():
        if len(surface) <= 2:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(surface) + r"(?![a-z0-9])"
        if re.search(pattern, text_blob):
            raw_methods.append(canon)

    seen_m: Set[str] = set()
    canon_methods: List[str] = []
    for m in raw_methods:
        if m not in seen_m:
            seen_m.add(m)
            canon_methods.append(m)

    clean_surface_map = {k: sorted(set(v)) for k, v in surface_to_canon.items()}
    return canon_topics, canon_methods, clean_surface_map, set(tokens)


def compute_temporal_trends(
    records: List[Dict[str, Any]],
    case_meta: Dict[str, Any],
) -> Dict[str, Any]:
    """Compute annual distribution, shares, growth rates, bursts, turning points, and date-basis audit."""
    n_total = len(records)
    dated = [r for r in records if r.get("year") is not None]
    missing_year_records = [r for r in records if r.get("year") is None]

    year_basis_counts: Dict[str, int] = Counter(r.get("year_basis", "missing") for r in records)
    date_conflict_recs = [r for r in records if r.get("date_conflict_note")]

    if n_total == 0:
        return {
            "temporal_adequacy": "empty",
            "total_records": 0,
            "records_with_year": 0,
            "records_missing_year": 0,
            "year_basis_breakdown": dict(year_basis_counts),
            "date_conflicts_count": 0,
            "annual_series": [],
            "burst_years": [],
            "turning_points": [],
            "partial_final_year_flagged": False,
            "warnings": ["empty_corpus:no_records_available_for_temporal_analysis"],
        }

    if not dated:
        return {
            "temporal_adequacy": "no_valid_years",
            "total_records": n_total,
            "records_with_year": 0,
            "records_missing_year": len(missing_year_records),
            "year_basis_breakdown": dict(year_basis_counts),
            "date_conflicts_count": len(date_conflict_recs),
            "annual_series": [],
            "burst_years": [],
            "turning_points": [],
            "partial_final_year_flagged": False,
            "warnings": ["no_valid_years:cannot_compute_temporal_trends_without_publication_years"],
        }

    counts_by_year: Dict[int, int] = Counter(int(r["year"]) for r in dated)
    min_y = min(counts_by_year)
    max_y = max(counts_by_year)
    distinct_years = sorted(counts_by_year.keys())
    n_dated = len(dated)

    if len(distinct_years) == 1:
        adequacy = "single_year"
    elif len(distinct_years) < 3 or n_dated < 4:
        adequacy = "sparse"
    else:
        adequacy = "adequate"

    annual_series: List[Dict[str, Any]] = []
    cum = 0
    prev_count: Optional[int] = None
    for y in range(min_y, max_y + 1):
        c = counts_by_year.get(y, 0)
        cum += c
        share = safe_round(c / n_dated, 6)
        entry: Dict[str, Any] = {
            "year": y,
            "count": c,
            "cumulative_count": cum,
            "share_of_dated_corpus": share,
        }
        if prev_count is None:
            entry["yoy_status"] = "undefined_first_year"
        elif prev_count == 0:
            entry["yoy_status"] = "undefined_zero_baseline"
        else:
            entry["yoy_status"] = "defined"
            entry["yoy_growth_rate"] = safe_round((c - prev_count) / prev_count, 6)
        annual_series.append(entry)
        prev_count = c

    warnings: List[str] = []
    if missing_year_records:
        warnings.append(
            f"missing_years:{len(missing_year_records)}_of_{n_total}_records_excluded_from_annual_series"
        )
    if adequacy == "single_year":
        warnings.append(
            f"single_year_corpus:{distinct_years[0]}_only;multi_year_growth_and_burst_detection_suppressed"
        )
    elif adequacy == "sparse":
        warnings.append(
            f"sparse_temporal_coverage:{n_dated}_dated_records_across_{len(distinct_years)}_years;interpret_slopes_cautiously"
        )

    # Date-basis sensitivity check (preprint vs published)
    preprint_count = year_basis_counts.get("preprint_year", 0)
    if preprint_count > 0:
        warnings.append(
            f"mixed_date_basis:{preprint_count}_records_dated_by_preprint_year_which_may_lead_journal_publication_by_1_to_2_years"
        )
    if date_conflict_recs:
        warnings.append(
            f"date_basis_spread_detected:{len(date_conflict_recs)}_records_have_multiple_date_bases"
        )

    # Partial final-year truncation check
    partial_flagged = bool(case_meta.get("partial_final_year"))
    if len(annual_series) >= 3:
        last_c = annual_series[-1]["count"]
        prev_avg = (annual_series[-2]["count"] + annual_series[-3]["count"]) / 2.0
        if prev_avg >= 2.0 and last_c < 0.6 * prev_avg:
            partial_flagged = True
    if partial_flagged:
        warnings.append(
            f"partial_final_year_warning:year_{max_y}_count_may_reflect_indexing_cutoff_rather_than_field_decline"
        )

    # Burst z-scores & turning points (only if adequacy in ("adequate", "sparse") and >=3 years span)
    burst_years: List[Dict[str, Any]] = []
    turning_points: List[Dict[str, Any]] = []

    if len(annual_series) >= 3 and adequacy != "single_year":
        vals = [row["count"] for row in annual_series]
        mean_c = sum(vals) / len(vals)
        var_c = sum((v - mean_c) ** 2 for v in vals) / len(vals)
        std_c = math.sqrt(var_c)

        for idx, row in enumerate(annual_series):
            z = ((row["count"] - mean_c) / std_c) if std_c > 0 else 0.0
            row["burst_z_score"] = safe_round(z, 6)
            if z >= 1.25 and row["count"] >= 2:
                # Check if sustained (next year also above mean or final year)
                sustained = (
                    (idx + 1 < len(annual_series) and annual_series[idx + 1]["count"] >= mean_c)
                    or (idx > 0 and annual_series[idx - 1]["count"] >= mean_c)
                )
                burst_years.append({
                    "year": row["year"],
                    "count": row["count"],
                    "burst_z_score": safe_round(z, 6),
                    "is_sustained": sustained,
                    "interpretation": "sustained_surge" if sustained else "isolated_spike_or_boundary",
                })

        # Inflection / turning points via local slope change
        for idx in range(1, len(annual_series) - 1):
            slope_before = annual_series[idx]["count"] - annual_series[idx - 1]["count"]
            slope_after = annual_series[idx + 1]["count"] - annual_series[idx]["count"]
            delta = slope_after - slope_before
            if slope_before <= 0 and slope_after > 0 and annual_series[idx + 1]["count"] >= 2:
                turning_points.append({
                    "year": annual_series[idx]["year"],
                    "type": "takeoff_inflection",
                    "slope_before": slope_before,
                    "slope_after": slope_after,
                    "evidence": f"output shifted from {annual_series[idx-1]['count']}->{annual_series[idx]['count']}->{annual_series[idx+1]['count']}",
                })
            elif slope_before > 0 and slope_after < 0 and annual_series[idx]["count"] >= 2:
                is_final_drop = (idx + 1 == len(annual_series) - 1) and partial_flagged
                turning_points.append({
                    "year": annual_series[idx]["year"],
                    "type": "peak_or_cutoff" if is_final_drop else "local_peak_turn",
                    "slope_before": slope_before,
                    "slope_after": slope_after,
                    "note": "final_year_may_be_partial_cutoff" if is_final_drop else "observed_post_peak_decline",
                    "delta_slope": delta,
                })

    result: Dict[str, Any] = {
        "temporal_adequacy": adequacy,
        "total_records": n_total,
        "records_with_year": n_dated,
        "records_missing_year": len(missing_year_records),
        "min_year": min_y,
        "max_year": max_y,
        "distinct_years_count": len(distinct_years),
        "year_basis_breakdown": dict(year_basis_counts),
        "date_conflicts_count": len(date_conflict_recs),
        "partial_final_year_flagged": partial_flagged,
        "annual_series": annual_series,
        "burst_years": burst_years,
        "turning_points": turning_points,
        "warnings": warnings,
    }

    # Optional CAGR if span >= 2 and initial non-zero count > 0 and adequacy == "adequate"
    if adequacy == "adequate" and len(annual_series) >= 3:
        first_nonzero = next((r for r in annual_series if r["count"] > 0), None)
        end_row = annual_series[-2] if (partial_flagged and len(annual_series) >= 4) else annual_series[-1]
        if first_nonzero and end_row["year"] > first_nonzero["year"] and first_nonzero["count"] > 0 and end_row["count"] > 0:
            span = end_row["year"] - first_nonzero["year"]
            cagr = (end_row["count"] / first_nonzero["count"]) ** (1.0 / span) - 1.0
            result["cagr_window"] = {
                "start_year": first_nonzero["year"],
                "end_year": end_row["year"],
                "cagr": safe_round(cagr, 6),
                "excluded_partial_final_year": partial_flagged,
            }

    return result


def build_phases(min_y: int, max_y: int) -> List[Dict[str, Any]]:
    """Create contiguous non-overlapping chronological phases."""
    span = max_y - min_y + 1
    if span <= 1:
        return [{"phase_id": "P1", "label": f"Single-Year ({min_y})", "start_year": min_y, "end_year": max_y}]
    if span <= 4:
        mid = min_y + (span // 2) - 1
        return [
            {"phase_id": "P1", "label": f"Early ({min_y}-{mid})", "start_year": min_y, "end_year": mid},
            {"phase_id": "P2", "label": f"Recent ({mid+1}-{max_y})", "start_year": mid + 1, "end_year": max_y},
        ]
    step = span / 3.0
    p1_end = min_y + int(round(step)) - 1
    p2_end = min_y + int(round(2 * step)) - 1
    p1_end = max(min_y, min(p1_end, max_y - 2))
    p2_end = max(p1_end + 1, min(p2_end, max_y - 1))
    return [
        {"phase_id": "P1", "label": f"Emergence ({min_y}-{p1_end})", "start_year": min_y, "end_year": p1_end},
        {"phase_id": "P2", "label": f"Expansion ({p1_end+1}-{p2_end})", "start_year": p1_end + 1, "end_year": p2_end},
        {"phase_id": "P3", "label": f"Frontier ({p2_end+1}-{max_y})", "start_year": p2_end + 1, "end_year": max_y},
    ]


def assign_phase(year: Optional[int], phases: List[Dict[str, Any]]) -> str:
    """Assign a record's year to its chronological phase_id."""
    if year is None or not phases:
        return "undated"
    for ph in phases:
        if ph["start_year"] <= year <= ph["end_year"]:
            return ph["phase_id"]
    return phases[-1]["phase_id"]


def analyze_topics_and_evolution(
    records: List[Dict[str, Any]],
    temporal: Dict[str, Any],
    taxonomy: Dict[str, Any],
) -> Dict[str, Any]:
    """Track topic lifecycles, terminology drift, homonyms, merges/splits, and method shifts."""
    topic_lookup = build_alias_lookup(taxonomy.get("topic_aliases", {}))
    method_lookup = build_alias_lookup(taxonomy.get("method_aliases", {}))

    adequacy = temporal["temporal_adequacy"]
    if adequacy in ("empty", "no_valid_years"):
        phases: List[Dict[str, Any]] = []
    elif adequacy == "single_year":
        y = temporal["min_year"]
        phases = [{"phase_id": "P1", "label": f"Single-Year ({y})", "start_year": y, "end_year": y}]
    else:
        phases = build_phases(temporal["min_year"], temporal["max_year"])

    rec_annotations: Dict[str, Dict[str, Any]] = {}
    topic_records: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    method_records: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    topic_surfaces: Dict[str, Set[str]] = defaultdict(set)
    topic_contexts: Dict[str, List[Set[str]]] = defaultdict(list)
    phase_rec_counts: Dict[str, int] = Counter()

    for rec in records:
        topics, methods, surf_map, ctx_tokens = extract_record_concepts(rec, topic_lookup, method_lookup)
        ph_id = assign_phase(rec.get("year"), phases)
        phase_rec_counts[ph_id] += 1
        rec_annotations[rec["record_id"]] = {
            "topics": topics,
            "methods": methods,
            "phase_id": ph_id,
            "context_tokens": ctx_tokens,
        }
        for t in topics:
            topic_records[t].append(rec)
            topic_contexts[t].append(ctx_tokens - {t})
            for s in surf_map.get(t, []):
                topic_surfaces[t].add(s)
        for m in methods:
            method_records[m].append(rec)

    # Enrich phase summaries
    phase_summaries: List[Dict[str, Any]] = []
    for ph in phases:
        pid = ph["phase_id"]
        ph_recs = [r for r in records if rec_annotations[r["record_id"]]["phase_id"] == pid]
        t_counts = Counter(t for r in ph_recs for t in rec_annotations[r["record_id"]]["topics"])
        m_counts = Counter(m for r in ph_recs for m in rec_annotations[r["record_id"]]["methods"])
        phase_summaries.append({
            **ph,
            "record_count": len(ph_recs),
            "share_of_corpus": safe_round(len(ph_recs) / len(records), 6) if records else 0.0,
            "top_topics": [{"topic": k, "count": v} for k, v in t_counts.most_common(5)],
            "top_methods": [{"method": k, "count": v} for k, v in m_counts.most_common(5)],
        })

    # Topic trajectories & lifecycle classification
    topic_trajectories: List[Dict[str, Any]] = []
    for topic, recs in sorted(topic_records.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        years = sorted(int(r["year"]) for r in recs if r.get("year") is not None)
        ph_counts = Counter(rec_annotations[r["record_id"]]["phase_id"] for r in recs)
        ph_shares = {
            ph["phase_id"]: safe_round(ph_counts[ph["phase_id"]] / max(1, phase_rec_counts[ph["phase_id"]]), 6)
            for ph in phases
        }
        lifecycle = "undated_or_single_phase"
        if len(phases) >= 2:
            first_sh = ph_shares[phases[0]["phase_id"]]
            last_sh = ph_shares[phases[-1]["phase_id"]]
            mid_sh = ph_shares[phases[1]["phase_id"]] if len(phases) == 3 else first_sh
            if first_sh == 0.0 and last_sh > 0.0:
                lifecycle = "emerging"
            elif last_sh >= first_sh + 0.15 or (first_sh > 0 and last_sh >= 1.5 * first_sh):
                lifecycle = "growing"
            elif last_sh == 0.0 and first_sh > 0.0:
                lifecycle = "declining"
            elif first_sh > 0 and last_sh <= 0.6 * first_sh:
                lifecycle = "declining"
            elif len(phases) == 3 and mid_sh > first_sh and last_sh <= mid_sh and last_sh >= first_sh:
                lifecycle = "plateauing"
            else:
                lifecycle = "stable"

        traj_entry: Dict[str, Any] = {
            "topic": topic,
            "total_records": len(recs),
            "phase_counts": {ph["phase_id"]: ph_counts[ph["phase_id"]] for ph in phases},
            "phase_shares": ph_shares,
            "lifecycle": lifecycle,
            "observed_surface_variants": sorted(topic_surfaces.get(topic, set())),
            "evidence_record_ids": [r["record_id"] for r in recs],
        }
        if years:
            traj_entry["first_year"] = years[0]
            traj_entry["last_year"] = years[-1]
        else:
            traj_entry["year_span_status"] = "undated"
        topic_trajectories.append(traj_entry)

    # Terminology drift detection:
    # 1) Canonical terms with multiple observed surface forms across time
    # 2) Unlabeled early-vs-late surface pairs with high context Jaccard similarity
    terminology_drift: List[Dict[str, Any]] = []
    for canon, variants in sorted(topic_surfaces.items()):
        if len(variants) >= 2:
            terminology_drift.append({
                "drift_type": "canonical_alias_consolidation",
                "canonical_topic": canon,
                "surface_variants": sorted(variants),
                "evidence_record_ids": [r["record_id"] for r in topic_records[canon]],
                "note": "Multiple surface terms mapped to one canonical concept to prevent false novelty inflation.",
            })

    if len(phases) >= 2:
        early_pid = phases[0]["phase_id"]
        late_pid = phases[-1]["phase_id"]
        early_only = [
            t for t in topic_trajectories
            if t["phase_counts"].get(early_pid, 0) > 0 and t["phase_counts"].get(late_pid, 0) == 0
        ]
        late_only = [
            t for t in topic_trajectories
            if t["phase_counts"].get(late_pid, 0) > 0 and t["phase_counts"].get(early_pid, 0) == 0
        ]
        for et in early_only[:12]:
            e_ctx = set().union(*topic_contexts[et["topic"]]) if topic_contexts[et["topic"]] else set()
            for lt in late_only[:12]:
                l_ctx = set().union(*topic_contexts[lt["topic"]]) if topic_contexts[lt["topic"]] else set()
                if not e_ctx or not l_ctx:
                    continue
                jaccard = len(e_ctx & l_ctx) / len(e_ctx | l_ctx)
                if jaccard >= 0.25 and len(e_ctx & l_ctx) >= 3:
                    terminology_drift.append({
                        "drift_type": "candidate_unlabeled_rebranding",
                        "early_term": et["topic"],
                        "late_term": lt["topic"],
                        "context_jaccard": safe_round(jaccard, 6),
                        "shared_context_terms": sorted(e_ctx & l_ctx)[:8],
                        "evidence_record_ids": sorted(set(et["evidence_record_ids"] + lt["evidence_record_ids"])),
                        "note": "Early and late terms share strong methodological/domain context; verify whether terminology shifted rather than a new topic emerging.",
                    })

    # Homonym / polysemy warnings: a topic appearing in >= 4 records whose record contexts split cleanly
    homonym_warnings: List[Dict[str, Any]] = []
    for topic, ctx_list in sorted(topic_contexts.items()):
        if len(ctx_list) < 4:
            continue
        # Compare first record's context with others; check if >=2 records have zero overlap with first
        base_ctx = ctx_list[0]
        disjoint_indices = [
            idx for idx, c in enumerate(ctx_list[1:], start=1)
            if base_ctx and c and (len(base_ctx & c) / len(base_ctx | c)) < 0.05
        ]
        if len(disjoint_indices) >= 2:
            recs_for_t = topic_records[topic]
            homonym_warnings.append({
                "topic": topic,
                "record_count": len(recs_for_t),
                "disjoint_context_count": len(disjoint_indices),
                "sample_record_ids": [recs_for_t[0]["record_id"]] + [recs_for_t[i]["record_id"] for i in disjoint_indices[:3]],
                "note": "Term co-occurs with nearly disjoint vocabularies across papers; check for polysemy or cross-domain homonymy.",
            })

    # Merge / split transition events across consecutive phases
    merge_split_events: List[Dict[str, Any]] = []
    if len(phases) >= 2:
        for i in range(len(phases) - 1):
            p_prev = phases[i]["phase_id"]
            p_next = phases[i + 1]["phase_id"]
            prev_recs = [r for r in records if rec_annotations[r["record_id"]]["phase_id"] == p_prev]
            next_recs = [r for r in records if rec_annotations[r["record_id"]]["phase_id"] == p_next]

            # Look for pairs of distinct p_prev topics that frequently co-occur in p_next -> merge
            prev_top = [t["topic"] for t in topic_trajectories if t["phase_counts"].get(p_prev, 0) >= 1][:10]
            for a_idx in range(len(prev_top)):
                for b_idx in range(a_idx + 1, len(prev_top)):
                    ta, tb = prev_top[a_idx], prev_top[b_idx]
                    co_prev = sum(1 for r in prev_recs if ta in rec_annotations[r["record_id"]]["topics"] and tb in rec_annotations[r["record_id"]]["topics"])
                    co_next_recs = [r for r in next_recs if ta in rec_annotations[r["record_id"]]["topics"] and tb in rec_annotations[r["record_id"]]["topics"]]
                    if co_prev == 0 and len(co_next_recs) >= 2:
                        merge_split_events.append({
                            "event_type": "topic_convergence_or_merge",
                            "from_phase": p_prev,
                            "to_phase": p_next,
                            "topics": [ta, tb],
                            "co_occurring_next_phase_count": len(co_next_recs),
                            "evidence_record_ids": [r["record_id"] for r in co_next_recs],
                        })

            # Look for a topic in p_prev that diversifies into >=2 newly appearing subtopics in p_next -> split
            for tp in prev_top:
                sub_counts: Counter[str] = Counter()
                sub_recs: Dict[str, List[str]] = defaultdict(list)
                for r in next_recs:
                    ts = rec_annotations[r["record_id"]]["topics"]
                    if tp in ts:
                        for other in ts:
                            if other != tp:
                                sub_counts[other] += 1
                                sub_recs[other].append(r["record_id"])
                novel_subs = [
                    s for s, c in sub_counts.items()
                    if c >= 1 and sum(1 for r in prev_recs if s in rec_annotations[r["record_id"]]["topics"]) == 0
                ]
                if len(novel_subs) >= 2:
                    ev_ids = sorted({rid for s in novel_subs[:3] for rid in sub_recs[s]})
                    merge_split_events.append({
                        "event_type": "topic_branching_or_split",
                        "from_phase": p_prev,
                        "to_phase": p_next,
                        "parent_topic": tp,
                        "emerging_subtopics": novel_subs[:4],
                        "evidence_record_ids": ev_ids,
                    })

    # Method evolution tracking
    method_evolution: List[Dict[str, Any]] = []
    for method, recs in sorted(method_records.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        ph_counts = Counter(rec_annotations[r["record_id"]]["phase_id"] for r in recs)
        ph_shares = {
            ph["phase_id"]: safe_round(ph_counts[ph["phase_id"]] / max(1, phase_rec_counts[ph["phase_id"]]), 6)
            for ph in phases
        }
        share_delta = 0.0
        direction = "stable_or_single_phase"
        if len(phases) >= 2:
            share_delta = safe_round(ph_shares[phases[-1]["phase_id"]] - ph_shares[phases[0]["phase_id"]], 6)
            if share_delta >= 0.15:
                direction = "rising_paradigm"
            elif share_delta <= -0.15:
                direction = "declining_paradigm"
            else:
                direction = "persistent"
        method_evolution.append({
            "method": method,
            "total_records": len(recs),
            "phase_counts": {ph["phase_id"]: ph_counts[ph["phase_id"]] for ph in phases},
            "phase_shares": ph_shares,
            "share_change_first_to_last": share_delta,
            "shift_direction": direction,
            "evidence_record_ids": [r["record_id"] for r in recs],
        })

    return {
        "phases": phase_summaries,
        "rec_annotations": {
            rid: {
                "topics": ann["topics"],
                "methods": ann["methods"],
                "phase_id": ann["phase_id"],
            }
            for rid, ann in rec_annotations.items()
        },
        "topic_trajectories": topic_trajectories,
        "terminology_drift": terminology_drift,
        "homonym_warnings": homonym_warnings,
        "merge_split_events": merge_split_events,
        "method_evolution": method_evolution,
    }


def select_representative_works(
    records: List[Dict[str, Any]],
    evolution: Dict[str, Any],
    temporal: Dict[str, Any],
) -> Dict[str, Any]:
    """Select multi-role representative works per phase without raw-citation bias."""
    if not records:
        return {
            "selection_methodology": "Multi-dimensional selection across pioneer origin, age-normalized velocity, cross-topic bridge, and recent phase exemplar; disabled on empty corpus.",
            "works": [],
        }

    ref_year = temporal.get("max_year") or 2025
    rec_by_id = {r["record_id"]: r for r in records}
    ann = evolution["rec_annotations"]
    phases = evolution["phases"]

    selected: List[Dict[str, Any]] = []
    seen_pairs: Set[Tuple[str, str]] = set()

    def add_work(rec: Dict[str, Any], phase_id: str, role: str, basis: str, coverage: str) -> None:
        key = (rec["record_id"], role)
        if key in seen_pairs:
            return
        seen_pairs.add(key)
        work_entry: Dict[str, Any] = {
            "record_id": rec["record_id"],
            "title": rec["title"],
            "year_basis": rec.get("year_basis") or "missing",
            "phase_id": phase_id,
            "role": role,
            "citations": rec.get("citations") if rec.get("citations") is not None else 0,
            "citations_known": rec.get("citations") is not None,
            "topics": ann[rec["record_id"]]["topics"],
            "methods": ann[rec["record_id"]]["methods"],
            "selection_basis": basis,
            "coverage_scope": coverage,
            "source_file": rec.get("source_file") or "",
            "locator": rec.get("locator") or "",
        }
        if rec.get("year") is not None:
            work_entry["year"] = rec["year"]
        else:
            work_entry["year_status"] = "missing"
        selected.append(work_entry)

    # 1. Methodological / pioneer originators (earliest record per top topic/method or pioneer hint)
    dated_sorted = sorted(
        records,
        key=lambda r: (r.get("year") if r.get("year") is not None else 9999, -(r.get("citations") or 0), r["record_id"]),
    )
    for rec in dated_sorted:
        if rec.get("is_pioneer_hint"):
            ph = ann[rec["record_id"]]["phase_id"]
            add_work(
                rec,
                ph,
                "foundational_pioneer",
                "Marked or verified as seminal/method-originator in corpus; retained regardless of raw citation rank.",
                f"Topics: {', '.join(ann[rec['record_id']]['topics'][:3]) or 'general'}",
            )

    # Ensure earliest work of top 2 topics is represented if not already covered
    for traj in evolution["topic_trajectories"][:2]:
        t_recs = [rec_by_id[rid] for rid in traj["evidence_record_ids"] if rid in rec_by_id]
        t_recs.sort(key=lambda r: (r.get("year") if r.get("year") is not None else 9999, r["record_id"]))
        if t_recs:
            first_rec = t_recs[0]
            add_work(
                first_rec,
                ann[first_rec["record_id"]]["phase_id"],
                "topic_originator",
                f"Earliest observed corpus record introducing/anchoring canonical topic '{traj['topic']}' (long-tail protection).",
                f"Topic anchor for '{traj['topic']}'",
            )

    # 2. Per-phase representatives (age-normalized velocity + cross-topic bridge + recent exemplar)
    for ph in phases:
        pid = ph["phase_id"]
        ph_recs = [r for r in records if ann[r["record_id"]]["phase_id"] == pid]
        if not ph_recs:
            continue

        # Age-normalized citation velocity
        with_cites = [r for r in ph_recs if r.get("citations") is not None]
        if with_cites:
            def velocity(r: Dict[str, Any]) -> float:
                age = max(1, ref_year - (r.get("year") or ref_year) + 1)
                return (r["citations"] or 0) / age

            top_vel = max(with_cites, key=velocity)
            vel_val = safe_round(velocity(top_vel), 4)
            add_work(
                top_vel,
                pid,
                "high_velocity_impact",
                f"Highest age-normalized citation velocity in {pid} ({vel_val} cites/yr relative to {ref_year}), mitigating citation-lag bias.",
                f"Phase {pid} ({ph['start_year']}-{ph['end_year']})",
            )

        # Cross-topic / method bridge
        bridge = max(
            ph_recs,
            key=lambda r: (len(ann[r["record_id"]]["topics"]) + len(ann[r["record_id"]]["methods"]), r.get("citations") or 0),
        )
        add_work(
            bridge,
            pid,
            "cross_topic_bridge",
            f"Bridges {len(ann[bridge['record_id']]['topics'])} canonical topics and {len(ann[bridge['record_id']]['methods'])} methods within {pid}.",
            f"Phase {pid} cross-cutting synthesis",
        )

    return {
        "selection_methodology": "Multi-criteria selection combining foundational/topic originators, age-normalized citation velocity, and cross-topic bridging per phase; avoids raw total-citation sorting bias.",
        "works": selected,
    }


def detect_conflicts_and_gaps(
    records: List[Dict[str, Any]],
    evolution: Dict[str, Any],
    temporal: Dict[str, Any],
    taxonomy: Dict[str, Any],
    case_info: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Detect opposing trends/claims and evidence-anchored research gaps."""
    conflicts: List[Dict[str, Any]] = []
    gaps: List[Dict[str, Any]] = []
    ann = evolution["rec_annotations"]
    rec_by_id = {r["record_id"]: r for r in records}

    if not records:
        return [], []

    # 1. Stance conflicts within the same canonical topic
    for traj in evolution["topic_trajectories"]:
        pos_ids: List[str] = []
        neg_ids: List[str] = []
        for rid in traj["evidence_record_ids"]:
            st = (rec_by_id[rid].get("stance") or "").lower()
            if st in ("positive", "effective", "supports", "promising", "rising"):
                pos_ids.append(rid)
            elif st in ("negative", "ineffective", "mixed", "limited", "fails", "contradicts"):
                neg_ids.append(rid)
        if pos_ids and neg_ids:
            conflicts.append({
                "conflict_type": "opposing_findings_within_topic",
                "topic": traj["topic"],
                "supporting_record_ids": pos_ids,
                "contradicting_or_limiting_record_ids": neg_ids,
                "summary": f"Within topic '{traj['topic']}', {len(pos_ids)} record(s) report positive/supporting evidence while {len(neg_ids)} record(s) report negative, mixed, or failing evidence.",
            })

    # 2. Sub-corpus directional conflict (e.g. corpus_subset A rising vs subset B declining)
    subsets = sorted({r.get("corpus_subset") or "default" for r in records})
    if len(subsets) >= 2 and len(evolution["phases"]) >= 2:
        p_first = evolution["phases"][0]["phase_id"]
        p_last = evolution["phases"][-1]["phase_id"]
        subset_slopes: Dict[str, int] = {}
        for sub in subsets:
            sub_recs = [r for r in records if (r.get("corpus_subset") or "default") == sub]
            c_first = sum(1 for r in sub_recs if ann[r["record_id"]]["phase_id"] == p_first)
            c_last = sum(1 for r in sub_recs if ann[r["record_id"]]["phase_id"] == p_last)
            subset_slopes[sub] = c_last - c_first
        rising = [s for s, d in subset_slopes.items() if d > 0]
        falling = [s for s, d in subset_slopes.items() if d < 0]
        if rising and falling:
            conflicts.append({
                "conflict_type": "subcorpus_directional_divergence",
                "rising_subsets": rising,
                "declining_subsets": falling,
                "subset_phase_deltas": subset_slopes,
                "summary": f"Sub-corpora show opposing temporal trajectories between {p_first} and {p_last}: rising={rising}, declining={falling}.",
            })

    # 3. Textual contradiction cues
    conflict_cues = taxonomy.get("conflict_cues", [])
    cue_hits: List[Dict[str, Any]] = []
    for rec in records:
        text = " ".join([rec.get("findings") or "", rec.get("limitations") or "", rec.get("abstract") or ""])
        for cue in conflict_cues:
            if re.search(cue, text, re.I):
                cue_hits.append({
                    "record_id": rec["record_id"],
                    "cue": cue,
                    "excerpt": (rec.get("findings") or rec.get("limitations") or rec.get("abstract") or "")[:220],
                    "locator": rec.get("locator"),
                })
                break
    if cue_hits:
        conflicts.append({
            "conflict_type": "explicit_literature_conflict_markers",
            "record_ids": [h["record_id"] for h in cue_hits],
            "evidence_excerpts": cue_hits[:6],
            "summary": f"{len(cue_hits)} record(s) contain explicit contradiction or mixed-evidence language.",
        })

    # 4. Research gaps from explicit limitations / failures (positive evidence!)
    gap_cues = taxonomy.get("gap_and_limitation_cues", [])
    limitation_records: List[Dict[str, Any]] = []
    for rec in records:
        lim_text = (rec.get("limitations") or "").strip()
        full_probe = " ".join([lim_text, rec.get("findings") or "", rec.get("abstract") or ""])
        matched_cues = [c for c in gap_cues if c.lower() in full_probe.lower()]
        if lim_text or matched_cues:
            snippet = lim_text if lim_text else full_probe[:240]
            limitation_records.append({
                "record_id": rec["record_id"],
                "year": rec.get("year"),
                "topics": ann[rec["record_id"]]["topics"],
                "matched_cues": matched_cues[:5],
                "snippet": snippet[:260],
                "source_file": rec.get("source_file"),
                "locator": rec.get("locator"),
            })

    search_scope_desc = json.dumps(case_info.get("search_scope") or {"scope": "provided_corpus"}, ensure_ascii=False)
    exclusion_desc = ", ".join(case_info.get("exclusion_rules") or []) or "none_explicitly_declared"

    if limitation_records:
        # Group recurring limitation topics
        topic_lim_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for lr in limitation_records:
            for t in (lr["topics"][:2] or ["general"]):
                topic_lim_map[t].append(lr)

        for topic, items in sorted(topic_lim_map.items(), key=lambda kv: -len(kv[1])):
            gap_type = "recurring_unsolved_problem" if len(items) >= 2 else "documented_method_or_regime_limitation"
            gaps.append({
                "gap_id": f"GAP-{len(gaps)+1:02d}",
                "gap_type": gap_type,
                "topic": topic,
                "claim": f"Documented unresolved limitation/failure around '{topic}' across {len(items)} source record(s).",
                "evidence_record_ids": [it["record_id"] for it in items],
                "evidence_refs": [
                    {
                        "record_id": it["record_id"],
                        "source_file": it["source_file"],
                        "locator": it["locator"],
                        "snippet": it["snippet"],
                    }
                    for it in items[:4]
                ],
                "search_scope_checked": search_scope_desc,
                "exclusion_boundaries": exclusion_desc,
                "verification_needed": "Confirm whether newer external work outside the declared search scope resolves this failure mode.",
            })

    # Convert unresolved conflicts into explicit conflict-anchored research gaps
    for conf in conflicts:
        if conf["conflict_type"] == "opposing_findings_within_topic":
            rids = conf["supporting_record_ids"] + conf["contradicting_or_limiting_record_ids"]
            gaps.append({
                "gap_id": f"GAP-{len(gaps)+1:02d}",
                "gap_type": "unresolved_empirical_conflict",
                "topic": conf["topic"],
                "claim": f"Unresolved empirical/methodological conflict in '{conf['topic']}' prevents consensus; controlled boundary conditions remain missing.",
                "evidence_record_ids": rids,
                "evidence_refs": [
                    {
                        "record_id": rid,
                        "source_file": rec_by_id[rid]["source_file"],
                        "locator": rec_by_id[rid]["locator"],
                        "snippet": (rec_by_id[rid].get("findings") or rec_by_id[rid].get("abstract") or "")[:200],
                    }
                    for rid in rids[:4]
                ],
                "search_scope_checked": search_scope_desc,
                "exclusion_boundaries": exclusion_desc,
                "verification_needed": "Reconcile experimental regimes, metrics, and dataset assumptions across conflicting studies.",
            })

    # 5. Bounded coverage matrix (topic x scale/object) - explicitly labeled as candidate unaddressed cells
    observed_scales = sorted({sc.lower() for r in records for sc in (r.get("scales_or_objects") or [])})
    top_topics = [t["topic"] for t in evolution["topic_trajectories"][:4]]
    if len(top_topics) >= 2 and len(observed_scales) >= 2:
        covered_pairs = {
            (t, sc.lower())
            for r in records
            for t in ann[r["record_id"]]["topics"]
            for sc in (r.get("scales_or_objects") or [])
        }
        missing_cells = [
            {"topic": t, "scale_or_object": sc}
            for t in top_topics
            for sc in observed_scales
            if (t, sc) not in covered_pairs
        ]
        if missing_cells:
            gaps.append({
                "gap_id": f"GAP-{len(gaps)+1:02d}",
                "gap_type": "bounded_matrix_unexplored_cell",
                "topic": "cross_topic_scale_coverage",
                "claim": f"Within the declared corpus scope, {len(missing_cells)} topic×scale/object cell(s) have zero observed coverage (candidate gap only; NOT proof of global non-existence).",
                "unaddressed_cells": missing_cells[:8],
                "evidence_record_ids": [r["record_id"] for r in records[:4]],
                "search_scope_checked": search_scope_desc,
                "exclusion_boundaries": exclusion_desc,
                "verification_needed": "Perform targeted query expansion on the missing topic×scale combinations before claiming an absolute literature void.",
            })

    return conflicts, gaps


def build_conclusion_boundaries(
    records: List[Dict[str, Any]],
    temporal: Dict[str, Any],
    evolution: Dict[str, Any],
    reps: Dict[str, Any],
    conflicts: List[Dict[str, Any]],
    gaps: List[Dict[str, Any]],
    ingestion_audit: Dict[str, Any],
) -> Dict[str, Any]:
    """Explicitly separate observed facts, bounded inferences, indeterminate items, and forecasting limits."""
    observed_facts: List[Dict[str, Any]] = []
    bounded_inferences: List[Dict[str, Any]] = []
    indeterminate_items: List[Dict[str, Any]] = []

    if records:
        observed_facts.append({
            "statement": (
                f"Corpus contains {len(records)} included records ({temporal['records_with_year']} with valid years, "
                f"{temporal['records_missing_year']} missing year); duplicates merged={ingestion_audit.get('duplicates_merged', 0)}."
            ),
            "evidence_record_ids": [r["record_id"] for r in records[:10]],
        })
        if temporal["temporal_adequacy"] in ("adequate", "sparse") and temporal["annual_series"]:
            peak_row = max(temporal["annual_series"], key=lambda x: x["count"])
            observed_facts.append({
                "statement": (
                    f"Observed dated span is {temporal['min_year']}-{temporal['max_year']} with peak annual volume "
                    f"of {peak_row['count']} record(s) in {peak_row['year']}."
                ),
                "evidence_record_ids": [r["record_id"] for r in records if r.get("year") == peak_row["year"]],
            })
        if evolution["topic_trajectories"]:
            top_t = evolution["topic_trajectories"][0]
            observed_facts.append({
                "statement": f"Most frequent canonical topic is '{top_t['topic']}' ({top_t['total_records']} records).",
                "evidence_record_ids": top_t["evidence_record_ids"],
            })

    # Bounded inferences
    if temporal["temporal_adequacy"] == "adequate":
        emerging = [t for t in evolution["topic_trajectories"] if t["lifecycle"] in ("emerging", "growing")]
        if emerging:
            bounded_inferences.append({
                "statement": f"Emerging/growing topics within corpus scope: {', '.join(t['topic'] for t in emerging[:5])}.",
                "condition": f"Conditioned on corpus date basis {temporal['year_basis_breakdown']} and phase split.",
                "evidence_record_ids": sorted({rid for t in emerging[:5] for rid in t["evidence_record_ids"]}),
            })
        rising_m = [m for m in evolution["method_evolution"] if m["shift_direction"] == "rising_paradigm"]
        if rising_m:
            bounded_inferences.append({
                "statement": f"Rising methodological paradigm(s): {', '.join(m['method'] for m in rising_m[:4])}.",
                "condition": "Share delta measured from first to final chronological phase; sensitive to corpus completeness.",
                "evidence_record_ids": sorted({rid for m in rising_m[:4] for rid in m["evidence_record_ids"]}),
            })
    elif records:
        bounded_inferences.append({
            "statement": "Multi-year trend inference is withheld because temporal coverage is single-year, sparse, or undated.",
            "condition": f"temporal_adequacy={temporal['temporal_adequacy']}",
            "evidence_record_ids": [r["record_id"] for r in records[:5]],
        })

    # Indeterminate / uncertainty items
    for w in temporal.get("warnings", []):
        indeterminate_items.append({"category": "temporal_or_date_basis", "detail": w})
    for w in ingestion_audit.get("warnings", []):
        indeterminate_items.append({"category": "ingestion_or_parsing", "detail": w})
    for hw in evolution.get("homonym_warnings", []):
        indeterminate_items.append({
            "category": "potential_homonym_or_polysemy",
            "detail": f"Topic '{hw['topic']}' appears in disjoint context clusters across records {hw['sample_record_ids']}.",
        })
    for conf in conflicts:
        indeterminate_items.append({
            "category": "unresolved_conflict",
            "detail": conf["summary"],
        })

    forecasting_boundaries = [
        "Do not extrapolate annual growth rates or burst scores beyond the observed corpus cutoff without accounting for partial-year indexing lag.",
        "Do not equate zero coverage in bounded_matrix_unexplored_cell with global research absence outside the declared search_scope.",
        "Preprint-dated records may lead peer-reviewed journal counts by 1-2 years; separate date bases before claiming publication acceleration.",
    ]

    return {
        "observed_facts": observed_facts,
        "bounded_inferences": bounded_inferences,
        "indeterminate_and_uncertain": indeterminate_items,
        "forecasting_boundaries": forecasting_boundaries,
    }


def analyze_corpus(corpus: Dict[str, Any], custom_taxonomy_path: Optional[Path] = None) -> Dict[str, Any]:
    """Run full trend, frontier, representative, conflict, and gap analysis."""
    records = corpus.get("records") or []
    case_meta = corpus.get("case_metadata") or {}
    taxonomy = load_taxonomy(custom_taxonomy_path, case_meta)

    temporal = compute_temporal_trends(records, case_meta)
    evolution = analyze_topics_and_evolution(records, temporal, taxonomy)
    reps = select_representative_works(records, evolution, temporal)
    conflicts, gaps = detect_conflicts_and_gaps(records, evolution, temporal, taxonomy, corpus)
    boundaries = build_conclusion_boundaries(
        records, temporal, evolution, reps, conflicts, gaps, corpus.get("ingestion_audit", {})
    )

    if not records:
        status = "insufficient_data"
    elif temporal["temporal_adequacy"] in ("no_valid_years", "single_year") or corpus.get("ingestion_audit", {}).get("warnings"):
        status = "partial_with_warnings"
    else:
        status = "completed"

    return {
        "case_id": corpus.get("case_id", "standalone_case"),
        "research_question": corpus.get("research_question", ""),
        "analysis_status": status,
        "temporal_trends": temporal,
        "topic_evolution": evolution,
        "representative_works": reps,
        "conflicting_evidence": conflicts,
        "research_gaps": gaps,
        "conclusion_boundaries": boundaries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze temporal trends, topic evolution, representative works, and gaps.")
    parser.add_argument("--corpus", type=Path, required=True, help="Normalized corpus JSON from ingest_corpus.py")
    parser.add_argument("--taxonomy", type=Path, help="Optional custom taxonomy/alias JSON")
    parser.add_argument("--out", type=Path, required=True, help="Output analysis JSON path")
    args = parser.parse_args()

    corpus = read_json(args.corpus)
    analysis = analyze_corpus(corpus, custom_taxonomy_path=args.taxonomy)
    write_json(args.out, analysis)
    print(
        json.dumps(
            {
                "status": analysis["analysis_status"],
                "case_id": analysis["case_id"],
                "temporal_adequacy": analysis["temporal_trends"]["temporal_adequacy"],
                "topics_tracked": len(analysis["topic_evolution"]["topic_trajectories"]),
                "representative_works": len(analysis["representative_works"]["works"]),
                "research_gaps": len(analysis["research_gaps"]),
                "out": str(args.out),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
