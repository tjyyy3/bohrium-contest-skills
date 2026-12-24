#!/usr/bin/env python3
"""Prior-art overlap, comparison matrix, innovation taxonomy, and conflict analyzer."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    as_list,
    as_text,
    read_json_file,
    read_utf8_text,
    shared_terms,
    similarity_score,
    write_json_file,
)

VALID_INNOVATION_TYPES = {
    "method_innovation",
    "data_innovation",
    "domain_or_scenario_transfer",
    "conclusion_revision",
    "engineering_integration",
    "unspecified",
}

CONFLICT_HINTS = (
    "negative result",
    "fails to",
    "failed to",
    "no significant improvement",
    "contradicts",
    "worse than",
    "underperforms",
    "refutes",
    "counterexample",
    "反例",
    "未显著优于",
    "失效",
    "相反结论",
    "冲突",
)


def normalize_proposal(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize diverse case/proposal JSON layouts into a canonical proposal structure."""
    prop = raw.get("proposal") if isinstance(raw.get("proposal"), dict) else raw

    title = as_text(
        prop.get("title")
        or prop.get("topic")
        or raw.get("title")
        or raw.get("topic")
        or raw.get("research_question")
    )
    domain = as_text(prop.get("domain") or prop.get("field") or raw.get("domain") or raw.get("field"))
    research_object = as_text(
        prop.get("research_object")
        or prop.get("target_system")
        or prop.get("study_object")
        or title
    )

    kv_raw = prop.get("key_variables") or prop.get("variables") or {}
    if isinstance(kv_raw, dict):
        key_variables = {
            "independent": as_list(kv_raw.get("independent") or kv_raw.get("inputs") or kv_raw.get("interventions")),
            "dependent": as_list(kv_raw.get("dependent") or kv_raw.get("outcomes") or kv_raw.get("targets")),
            "confounders_or_controls": as_list(
                kv_raw.get("confounders") or kv_raw.get("controls") or kv_raw.get("confounders_or_controls")
            ),
        }
    else:
        key_variables = {
            "independent": as_list(kv_raw),
            "dependent": [],
            "confounders_or_controls": [],
        }

    baseline_comparators = as_list(
        prop.get("baseline_comparators")
        or prop.get("baselines")
        or prop.get("comparators")
    )
    expected_claim = as_text(
        prop.get("expected_claim")
        or prop.get("hypothesis")
        or prop.get("expected_conclusion")
        or prop.get("research_question")
    )
    falsification_conditions = as_list(
        prop.get("falsification_conditions")
        or prop.get("falsification")
        or prop.get("refutation_criteria")
        or prop.get("failure_criteria")
    )

    method = as_text(prop.get("method") or prop.get("proposed_method") or prop.get("approach"))
    data_corpus = as_text(prop.get("data_corpus") or prop.get("data") or prop.get("dataset"))
    metrics = as_text(prop.get("metrics") or prop.get("evaluation_metrics") or prop.get("evaluation"))

    raw_claims = prop.get("claimed_innovations") or prop.get("innovations") or prop.get("contributions") or []
    claims: List[Dict[str, Any]] = []
    if isinstance(raw_claims, str) and raw_claims.strip():
        raw_claims = [raw_claims.strip()]
    if isinstance(raw_claims, list):
        for idx, item in enumerate(raw_claims, start=1):
            if isinstance(item, dict):
                stmt = as_text(item.get("statement") or item.get("claim") or item.get("description"))
                ctype = as_text(item.get("claimed_type") or item.get("type") or "unspecified").lower()
                if ctype not in VALID_INNOVATION_TYPES:
                    ctype = "unspecified"
                cid = as_text(item.get("claim_id") or item.get("id") or f"C{idx}")
                kws = as_list(item.get("keywords"))
            else:
                stmt = as_text(item)
                ctype = "unspecified"
                cid = f"C{idx}"
                kws = []
            if stmt:
                claims.append(
                    {
                        "claim_id": cid,
                        "statement": stmt,
                        "claimed_type": ctype,
                        "keywords": kws,
                    }
                )

    spec_checks = {
        "has_research_object": bool(research_object),
        "has_key_variables": bool(key_variables["independent"] or key_variables["dependent"]),
        "has_baselines": bool(baseline_comparators),
        "has_expected_claim": bool(expected_claim),
        "has_falsification_conditions": bool(falsification_conditions),
        "has_method": bool(method),
        "has_data_or_metrics": bool(data_corpus or metrics),
        "has_claimed_innovations": bool(claims),
    }
    missing_spec = [k.replace("has_", "") for k, present in spec_checks.items() if not present]

    return {
        "title": title,
        "domain": domain,
        "research_object": research_object,
        "key_variables": key_variables,
        "baseline_comparators": baseline_comparators,
        "expected_claim": expected_claim,
        "falsification_conditions": falsification_conditions,
        "method": method,
        "data_corpus": data_corpus,
        "metrics": metrics,
        "claimed_innovations": claims,
        "specification_checks": spec_checks,
        "missing_specification_fields": missing_spec,
    }


def normalize_record(raw: Any, idx: int) -> Optional[Dict[str, Any]]:
    """Normalize a single prior-art record into the standard evidence schema."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        return {
            "source_id": f"SRC-{idx:02d}",
            "title": text[:80],
            "year": None,
            "venue_or_type": "text_record",
            "task": text,
            "method": text,
            "data_corpus": "",
            "metrics": "",
            "conclusion": text,
            "stance_toward_claim": "neutral",
            "comparability_caveat": "Unstructured text snippet; component alignment inferred from full text.",
            "locator": f"record_{idx}",
            "quote_snippet": text[:280],
            "inclusion_status": "included",
            "inclusion_reason": "Provided in case source records.",
            "keywords": [],
        }

    if not isinstance(raw, dict):
        return None

    source_id = as_text(raw.get("source_id") or raw.get("id") or f"SRC-{idx:02d}")
    title = as_text(raw.get("title") or raw.get("name") or source_id)
    year_val = raw.get("year")
    year = int(year_val) if isinstance(year_val, (int, float)) and str(year_val).isdigit() else None
    if year is None and isinstance(year_val, str) and year_val.strip().isdigit():
        year = int(year_val.strip())

    abstract_or_text = as_text(raw.get("abstract_or_text") or raw.get("abstract") or raw.get("text") or raw.get("summary"))
    task = as_text(raw.get("task") or raw.get("problem") or title)
    method = as_text(raw.get("method") or raw.get("approach") or abstract_or_text)
    data_corpus = as_text(raw.get("data_corpus") or raw.get("data") or raw.get("dataset"))
    metrics = as_text(raw.get("metrics") or raw.get("evaluation_metric") or raw.get("evaluation"))
    conclusion = as_text(raw.get("conclusion") or raw.get("findings") or abstract_or_text)
    locator = as_text(raw.get("locator") or raw.get("location") or raw.get("section") or f"{source_id}:record")
    snippet = as_text(raw.get("quote_snippet") or raw.get("quote") or conclusion or abstract_or_text)[:300]

    stance = as_text(raw.get("stance_toward_claim") or raw.get("stance") or "neutral").lower()
    if stance not in {"supports", "conflicts", "overlaps", "boundary_or_partial", "non_comparable", "neutral"}:
        stance = "neutral"

    combined_low = " ".join([title, conclusion, abstract_or_text]).lower()
    if stance == "neutral" and any(hint in combined_low for hint in CONFLICT_HINTS):
        stance = "conflicts"

    inc_status = as_text(raw.get("inclusion_status") or "included").lower()
    if inc_status not in {"included", "excluded"}:
        inc_status = "included"

    return {
        "source_id": source_id,
        "title": title,
        "year": year,
        "venue_or_type": as_text(raw.get("venue_or_type") or raw.get("venue") or raw.get("source_type") or "literature"),
        "task": task,
        "method": method,
        "data_corpus": data_corpus,
        "metrics": metrics,
        "conclusion": conclusion,
        "stance_toward_claim": stance,
        "comparability_caveat": as_text(
            raw.get("comparability_caveat") or raw.get("caveat") or raw.get("limitations") or "Verify dataset and metric alignment."
        ),
        "locator": locator,
        "quote_snippet": snippet,
        "inclusion_status": inc_status,
        "inclusion_reason": as_text(raw.get("inclusion_reason") or "Matches domain/topic screening scope."),
        "keywords": as_list(raw.get("keywords")),
        "full_text": " ".join(x for x in [title, task, method, data_corpus, metrics, conclusion, abstract_or_text] if x),
    }


def load_corpus_from_raw(raw_case: Dict[str, Any], corpus_path: Optional[Path] = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Extract and normalize prior-art records from case JSON or an external corpus path."""
    warnings: List[str] = []
    raw_records: Any = None

    if corpus_path is not None:
        if corpus_path.is_dir():
            loaded: List[Any] = []
            for p in sorted(corpus_path.rglob("*")):
                if p.is_file() and p.suffix.lower() in {".md", ".txt", ".json"}:
                    if p.suffix.lower() == ".json":
                        obj, err = read_json_file(p)
                        if err:
                            warnings.append(err)
                        elif isinstance(obj, list):
                            loaded.extend(obj)
                        elif isinstance(obj, dict):
                            loaded.append(obj)
                    else:
                        txt, err = read_utf8_text(p)
                        if err:
                            warnings.append(err)
                        elif txt:
                            loaded.append({"source_id": p.stem, "title": p.stem, "abstract_or_text": txt, "locator": p.name})
            raw_records = loaded
        else:
            obj, err = read_json_file(corpus_path)
            if err:
                warnings.append(err)
                raw_records = []
            elif isinstance(obj, list):
                raw_records = obj
            elif isinstance(obj, dict):
                raw_records = obj.get("records") or obj.get("prior_art") or obj.get("sources") or obj.get("corpus") or []
    else:
        for key in ("prior_art", "corpus", "literature", "records", "sources"):
            val = raw_case.get(key)
            if isinstance(val, list):
                raw_records = val
                break
            if isinstance(val, dict) and isinstance(val.get("records"), list):
                raw_records = val["records"]
                break

    if not isinstance(raw_records, list):
        raw_records = []

    records: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_records, start=1):
        rec = normalize_record(item, idx)
        if rec is not None:
            records.append(rec)
    return records, warnings


def analyze_prior_art(
    raw_case: Dict[str, Any],
    corpus_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run deterministic component-level prior-art overlap and novelty-gap analysis."""
    proposal = normalize_proposal(raw_case)
    records, load_warnings = load_corpus_from_raw(raw_case, corpus_path=corpus_path)

    included = [r for r in records if r["inclusion_status"] == "included"]
    excluded = [r for r in records if r["inclusion_status"] == "excluded"]

    search_proto = raw_case.get("search_protocol") if isinstance(raw_case.get("search_protocol"), dict) else {}
    declared_completeness = as_text(
        search_proto.get("corpus_completeness") or raw_case.get("corpus_completeness") or ""
    ).lower()

    if len(included) == 0:
        corpus_completeness = "empty"
    elif declared_completeness in {"comprehensive_verified", "complete_scoped", "partial", "severely_incomplete"}:
        corpus_completeness = declared_completeness
    elif len(included) < 3:
        corpus_completeness = "severely_incomplete"
    else:
        corpus_completeness = "partial_scoped"

    years = [r["year"] for r in included if isinstance(r["year"], int)]
    time_span = {"min_year": min(years), "max_year": max(years)} if years else None

    prop_full = " ".join(
        x for x in [
            proposal["title"],
            proposal["domain"],
            proposal["research_object"],
            proposal["method"],
            proposal["data_corpus"],
            proposal["metrics"],
            proposal["expected_claim"],
        ]
        if x
    )

    comparison_matrix: List[Dict[str, Any]] = []
    conflicting_evidence: List[Dict[str, Any]] = []

    for rec in included:
        task_sim = similarity_score(proposal["title"] + " " + proposal["research_object"], rec["task"])
        method_sim = similarity_score(proposal["method"] or prop_full, rec["method"] or rec["full_text"])
        data_sim = similarity_score(proposal["data_corpus"] or proposal["domain"], rec["data_corpus"] or rec["full_text"])
        metric_sim = similarity_score(proposal["metrics"], rec["metrics"] or rec["full_text"])
        full_sim = similarity_score(prop_full, rec["full_text"])

        overall_sim = round(
            0.35 * method_sim + 0.30 * task_sim + 0.15 * data_sim + 0.10 * metric_sim + 0.10 * full_sim,
            4,
        )
        overlap_terms = shared_terms(prop_full, rec["full_text"], limit=8)

        row = {
            "source_id": rec["source_id"],
            "title": rec["title"],
            "year": rec["year"],
            "venue_or_type": rec["venue_or_type"],
            "task": rec["task"],
            "method": rec["method"],
            "data_corpus": rec["data_corpus"],
            "metrics": rec["metrics"],
            "conclusion": rec["conclusion"],
            "stance_toward_claim": rec["stance_toward_claim"],
            "comparability_caveat": rec["comparability_caveat"],
            "locator": rec["locator"],
            "quote_snippet": rec["quote_snippet"],
            "similarity": {
                "overall": overall_sim,
                "task": task_sim,
                "method": method_sim,
                "data": data_sim,
                "metric": metric_sim,
                "full_text": full_sim,
            },
            "shared_terms": overlap_terms,
        }
        comparison_matrix.append(row)

        if rec["stance_toward_claim"] == "conflicts":
            conflicting_evidence.append(
                {
                    "source_id": rec["source_id"],
                    "title": rec["title"],
                    "locator": rec["locator"],
                    "conflict_summary": rec["conclusion"] or rec["quote_snippet"],
                    "comparability_caveat": rec["comparability_caveat"],
                    "epistemic_tag": "fact",
                }
            )

    comparison_matrix.sort(key=lambda r: (-r["similarity"]["overall"], r["source_id"]))
    closest_prior_works = comparison_matrix[:3]

    # Evaluate each claimed innovation against included prior works
    claim_assessments: List[Dict[str, Any]] = []
    claims_to_eval = proposal["claimed_innovations"]
    if not claims_to_eval and (proposal["expected_claim"] or proposal["method"]):
        claims_to_eval = [
            {
                "claim_id": "C1",
                "statement": proposal["expected_claim"] or proposal["method"],
                "claimed_type": "unspecified",
                "keywords": [],
            }
        ]

    for claim in claims_to_eval:
        c_text = " ".join([claim["statement"], " ".join(claim["keywords"]), proposal["method"]])
        best_match: Optional[Dict[str, Any]] = None
        best_score = 0.0
        best_method_sim = 0.0
        best_data_sim = 0.0

        for row in comparison_matrix:
            rec_obj = next(r for r in included if r["source_id"] == row["source_id"])
            stmt_sim = similarity_score(c_text, rec_obj["full_text"])
            m_sim = max(row["similarity"]["method"], similarity_score(claim["statement"], rec_obj["method"]))
            d_sim = row["similarity"]["data"]
            combined = round(0.50 * stmt_sim + 0.35 * m_sim + 0.15 * row["similarity"]["overall"], 4)
            if rec_obj["stance_toward_claim"] == "overlaps":
                combined = max(combined, 0.62)
            if combined > best_score:
                best_score = combined
                best_method_sim = m_sim
                best_data_sim = d_sim
                best_match = row

        inferred_type = claim["claimed_type"]
        transfer_warning: Optional[str] = None
        if best_match is not None and best_method_sim >= 0.42 and best_data_sim < 0.30:
            if inferred_type in {"method_innovation", "unspecified"}:
                transfer_warning = (
                    f"Core method shows high overlap (method_sim={best_method_sim}) with {best_match['source_id']}, "
                    "while dataset/domain differs; assess as domain_or_scenario_transfer rather than pure method innovation."
                )
                inferred_type = "domain_or_scenario_transfer"

        if corpus_completeness in {"empty", "severely_incomplete"} and best_score < 0.35:
            coverage_status = "unverifiable_due_to_corpus_gap"
            epistemic_tag = "unverified_or_unknown"
        elif best_score >= 0.58:
            coverage_status = "already_covered"
            epistemic_tag = "fact"
        elif best_score >= 0.30 or (best_match and best_match["stance_toward_claim"] == "boundary_or_partial"):
            coverage_status = "partially_covered"
            epistemic_tag = "reasonable_inference"
        else:
            coverage_status = "novel_gap"
            epistemic_tag = "reasonable_inference"

        anchors: List[Dict[str, Any]] = []
        if best_match is not None:
            anchors.append(
                {
                    "source_id": best_match["source_id"],
                    "locator": best_match["locator"],
                    "snippet": best_match["quote_snippet"],
                    "overlap_score": best_score,
                    "epistemic_tag": "fact",
                }
            )

        claim_assessments.append(
            {
                "claim_id": claim["claim_id"],
                "statement": claim["statement"],
                "claimed_type": claim["claimed_type"],
                "assessed_type": inferred_type,
                "coverage_status": coverage_status,
                "max_overlap_score": best_score,
                "closest_prior_work_ids": [best_match["source_id"]] if best_match else [],
                "evidence_anchors": anchors,
                "transfer_warning": transfer_warning,
                "epistemic_tag": epistemic_tag,
                "rationale": (
                    f"Best match {best_match['source_id']} (overlap={best_score}, method_sim={best_method_sim})."
                    if best_match
                    else "No prior-art records available to compare against."
                ),
            }
        )

    absence_warning = corpus_completeness != "comprehensive_verified"

    return {
        "status": "ok",
        "proposal": proposal,
        "search_protocol": {
            "query_terms": as_list(search_proto.get("query_terms")),
            "date_range": as_text(search_proto.get("date_range") or "unspecified"),
            "inclusion_criteria": as_list(search_proto.get("inclusion_criteria")),
            "exclusion_criteria": as_list(search_proto.get("exclusion_criteria")),
            "sources_searched": as_list(search_proto.get("sources_searched")),
        },
        "corpus_boundary": {
            "total_records": len(records),
            "included_records": len(included),
            "excluded_records": len(excluded),
            "corpus_completeness": corpus_completeness,
            "time_span": time_span,
            "absence_is_not_novelty_warning": absence_warning,
            "boundary_note": (
                "No included prior-art records; absence of hits does NOT prove global novelty."
                if len(included) == 0
                else (
                    "Corpus is bounded/partial; gaps reflect absence within examined records, not global field novelty."
                    if absence_warning
                    else "Corpus verified within defined search scope."
                )
            ),
        },
        "closest_prior_works": closest_prior_works,
        "comparison_matrix": comparison_matrix,
        "excluded_records": [
            {
                "source_id": r["source_id"],
                "title": r["title"],
                "locator": r["locator"],
                "inclusion_reason": r["inclusion_reason"],
            }
            for r in excluded
        ],
        "claim_assessments": claim_assessments,
        "conflicting_evidence": conflicting_evidence,
        "warnings": load_warnings,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze prior-art overlap and novelty gaps for a research topic.")
    parser.add_argument("--case", required=True, help="Path to input case JSON")
    parser.add_argument("--corpus", default=None, help="Optional external prior-art JSON or directory")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args(argv)

    raw_case, err = read_json_file(Path(args.case))
    if err or not isinstance(raw_case, dict):
        payload = {"status": "error", "error": err or "Case JSON root must be an object."}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    corpus_path = Path(args.corpus) if args.corpus else None
    result = analyze_prior_art(raw_case, corpus_path=corpus_path)
    if args.out:
        write_json_file(Path(args.out), result)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
