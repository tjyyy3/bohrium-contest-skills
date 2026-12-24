"""Claim-to-source verification, contradiction audit, and synthesis weaving checker."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from common import (
    append_trace,
    dump_json,
    extract_numbers,
    has_negation_cue,
    load_json,
    normalize_ws,
)

POSITIVE_DIRS = {"positive", "increase", "increases", "higher", "improved", "effective", "supports", "beneficial"}
NEGATIVE_DIRS = {"negative", "decrease", "decreases", "lower", "worse", "ineffective", "no_effect", "null", "refutes", "harmful"}
BOILERPLATE_CONFLICT_RE = re.compile(r"^(?:尚存争议|存在争议|结果不一|debated|mixed results|inconclusive)\.?$", re.IGNORECASE)
ALLOWED_RESOLUTION_TYPES = {"condition_explained", "methodological_confound", "unresolved_genuine_conflict"}


def _punct_norm(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (text or "").lower()).strip()


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？.!?])\s+|\n+", text or "") if s.strip()]


def verify_all(
    corpus_index: dict[str, Any],
    compiled_plan: dict[str, Any],
    compiled_matrix: dict[str, Any],
    synthesis_draft: dict[str, Any] | None = None,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Run full verification across sources, quotes, contradictions, coverage, and synthesis."""
    issues: list[dict[str, Any]] = []

    def _add_issue(severity: str, code: str, message: str, target: str = "") -> None:
        issues.append({"severity": severity, "code": code, "message": message, "target": target})

    corpus_sources = {s["source_id"]: s for s in corpus_index.get("sources", []) if isinstance(s, dict)}
    evidence_matrix = compiled_matrix.get("evidence_matrix", [])

    verified_evidence_ids: set[str] = set()
    quarantined_evidence_ids: set[str] = set()
    evidence_by_id: dict[str, dict[str, Any]] = {}
    per_evidence_verdicts: list[dict[str, Any]] = []

    for row in evidence_matrix:
        eid = str(row.get("evidence_id") or "")
        sid = str(row.get("source_id") or "")
        loc_type = str(row.get("locator_type") or "")
        loc_val = str(row.get("locator_value") or "")
        quote = str(row.get("quote") or "")
        claim_text = str(row.get("claim_text") or "")
        epistemic = str(row.get("epistemic_level") or "material_fact")
        comp = row.get("comparison_fields") or {}
        evidence_by_id[eid] = row

        verdict = "VERIFIED"
        reason = "Exact source, locator, and quote verified."

        src = corpus_sources.get(sid)
        if src is None:
            verdict = "MISSING_SOURCE"
            reason = f"source_id {sid!r} does not exist in corpus_index."
            _add_issue("CRITICAL", "MISSING_SOURCE", reason, eid)
        elif loc_type == "pdf_page" and not src.get("pdf_page_available", False):
            verdict = "FABRICATED_PDF_PAGE"
            reason = f"Source {sid} has pdf_page_available=false; locator_type='pdf_page' ({loc_val}) is invalid."
            _add_issue("CRITICAL", "FABRICATED_PDF_PAGE", reason, eid)
        else:
            loc_map = src.get("locators") or {}
            if loc_val not in loc_map:
                verdict = "LOCATOR_MISMATCH"
                reason = f"Locator {loc_val!r} not found in source {sid} locators {list(loc_map.keys())[:10]}."
                _add_issue("CRITICAL", "LOCATOR_MISMATCH", reason, eid)
            else:
                src_text = loc_map[loc_val]
                if not quote.strip():
                    verdict = "UNVERIFIED_QUOTE"
                    reason = f"Empty verbatim quote on {eid}."
                    _add_issue("CRITICAL", "UNVERIFIED_QUOTE", reason, eid)
                elif normalize_ws(quote) in normalize_ws(src_text):
                    verdict = "VERIFIED"
                elif _punct_norm(quote) and _punct_norm(quote) in _punct_norm(src_text):
                    verdict = "MINOR_DRIFT"
                    reason = "Quote matched after punctuation normalization only."
                    _add_issue("MINOR", "QUOTE_PUNCT_DRIFT", reason, eid)
                else:
                    verdict = "UNVERIFIED_QUOTE"
                    reason = f"Quote does not appear in {sid}:{loc_val}."
                    _add_issue("CRITICAL", "UNVERIFIED_QUOTE", reason, eid)

                # Numeric & negation check for material_fact claims
                if verdict in ("VERIFIED", "MINOR_DRIFT") and epistemic == "material_fact":
                    val_nums = set(extract_numbers(str(comp.get("value_or_outcome") or "")))
                    quote_nums = set(extract_numbers(src_text))
                    missing_nums = [n for n in sorted(val_nums) if n not in quote_nums]
                    if missing_nums:
                        _add_issue(
                            "MAJOR",
                            "NUMERIC_UNGROUNDED",
                            f"Value numbers {missing_nums} in {eid} not found in cited passage {sid}:{loc_val}.",
                            eid,
                        )
                    if claim_text and (has_negation_cue(quote) != has_negation_cue(claim_text)):
                        _add_issue(
                            "MAJOR",
                            "NEGATION_POLARITY_ALERT",
                            f"Negation polarity differs between verbatim quote and claim_text in {eid}.",
                            eid,
                        )

        if row.get("source_tier") == "unverified":
            _add_issue("MAJOR", "UNVERIFIED_SOURCE_TIER", f"{eid} has source_tier='unverified'.", eid)

        if verdict in ("VERIFIED", "MINOR_DRIFT"):
            verified_evidence_ids.add(eid)
        else:
            quarantined_evidence_ids.add(eid)

        per_evidence_verdicts.append({"evidence_id": eid, "source_id": sid, "verdict": verdict, "reason": reason})

    # Contradiction detection on verified evidence across sub-questions on the same metric
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in evidence_matrix:
        if row.get("evidence_id") not in verified_evidence_ids:
            continue
        metric = normalize_ws(str((row.get("comparison_fields") or {}).get("metric") or "general")).lower()
        grouped[metric].append(row)

    detected_conflicts: list[dict[str, Any]] = []
    conflicts_declared = compiled_matrix.get("conflicts") or []

    for metric, items in sorted(grouped.items()):
        pos_items = [r for r in items if str((r.get("comparison_fields") or {}).get("direction") or "").lower() in POSITIVE_DIRS]
        neg_items = [r for r in items if str((r.get("comparison_fields") or {}).get("direction") or "").lower() in NEGATIVE_DIRS]
        pos_sources = {r["source_id"] for r in pos_items}
        neg_sources = {r["source_id"] for r in neg_items}
        if pos_sources and neg_sources:
            all_conf_sources = sorted(pos_sources | neg_sources)
            if len(all_conf_sources) >= 2:
                sq_ids = sorted({str(r.get("sq_id") or "") for r in (pos_items + neg_items) if r.get("sq_id")})
                detected_conflicts.append(
                    {
                        "sq_id": sq_ids[0] if len(sq_ids) == 1 else ",".join(sq_ids),
                        "sq_ids": sq_ids,
                        "metric": metric,
                        "positive_sources": sorted(pos_sources),
                        "negative_sources": sorted(neg_sources),
                    }
                )

    addressed_conflicts = 0
    for dc in detected_conflicts:
        needed_sources = set(dc["positive_sources"]) | set(dc["negative_sources"])
        matched = None
        for c in conflicts_declared:
            if not isinstance(c, dict):
                continue
            c_sources = {str(x) for x in (c.get("source_ids") or [])}
            c_metric = normalize_ws(str(c.get("metric") or "")).lower()
            if len(c_sources & needed_sources) >= 2 and (not c_metric or c_metric == dc["metric"]):
                matched = c
                break
        if matched is None:
            _add_issue(
                "CRITICAL",
                "UNADDRESSED_CONFLICT",
                f"Contradiction detected on ({dc['sq_id']}, {dc['metric']}) between {dc['positive_sources']} and {dc['negative_sources']}, but no matching conflict entry was recorded.",
                f"{dc['sq_id']}::{dc['metric']}",
            )
        else:
            cond = normalize_ws(str(matched.get("condition_analysis") or ""))
            scope_b = normalize_ws(str(matched.get("scope_boundary") or ""))
            rtype = str(matched.get("resolution_type") or "")
            if rtype not in ALLOWED_RESOLUTION_TYPES:
                _add_issue(
                    "MAJOR",
                    "INVALID_CONFLICT_RESOLUTION_TYPE",
                    f"Conflict on {dc['sq_id']}::{dc['metric']} has invalid resolution_type {rtype!r}.",
                    f"{dc['sq_id']}::{dc['metric']}",
                )
            elif BOILERPLATE_CONFLICT_RE.match(cond) or len(cond) < 15 or not scope_b:
                _add_issue(
                    "CRITICAL",
                    "BOILERPLATE_CONFLICT_DISMISSAL",
                    f"Conflict on {dc['sq_id']}::{dc['metric']} lacks substantive condition_analysis or scope_boundary.",
                    f"{dc['sq_id']}::{dc['metric']}",
                )
            else:
                addressed_conflicts += 1

    # Sub-question coverage and explicit gap check
    unc = compiled_matrix.get("uncertainty_and_gaps") or {}
    gap_sqs = {str(g.get("sq_id")) for g in (unc.get("retrieval_gaps") or []) if isinstance(g, dict) and g.get("sq_id")}
    cd_sqs = {str(g.get("sq_id")) for g in (unc.get("cannot_determine") or []) if isinstance(g, dict) and g.get("sq_id")}

    verified_sq_counts: dict[str, int] = defaultdict(int)
    for eid in verified_evidence_ids:
        sq_id = str(evidence_by_id[eid].get("sq_id") or "")
        if sq_id:
            verified_sq_counts[sq_id] += 1

    sub_questions = compiled_plan.get("sub_questions", [])
    covered_sqs = 0
    for sq in sub_questions:
        sq_id = str(sq.get("sq_id") or "")
        if verified_sq_counts.get(sq_id, 0) > 0:
            covered_sqs += 1
        elif sq_id in gap_sqs or sq_id in cd_sqs:
            # Honestly documented as gap/cannot_determine
            pass
        else:
            _add_issue(
                "MAJOR",
                "SILENT_COVERAGE_GAP",
                f"Sub-question {sq_id} has 0 verified evidence items and no entry in retrieval_gaps or cannot_determine.",
                sq_id,
            )

    # Check unscreened corpus sources
    unscreened = compiled_matrix.get("unscreened_sources") or []
    if unscreened:
        _add_issue(
            "MINOR",
            "UNSCREENED_SOURCES",
            f"Corpus contains unscreened sources not logged in screening_log: {unscreened}",
            ",".join(unscreened),
        )

    # Synthesis & RQ-answer verification
    included_sources = {
        r["source_id"] for r in evidence_matrix if r.get("evidence_id") in verified_evidence_ids
    }
    in_sentence_comparisons = 0
    if synthesis_draft is not None:
        branches = synthesis_draft.get("taxonomy_branches") or []
        if not branches and len(verified_evidence_ids) > 0:
            _add_issue("MAJOR", "MISSING_TAXONOMY", "synthesis_draft has no taxonomy_branches despite verified evidence.")

        known_source_tokens = set(corpus_sources.keys())
        for b_idx, br in enumerate(branches):
            if not isinstance(br, dict):
                continue
            theme = str(br.get("theme") or f"branch_{b_idx}")
            narrative = str(br.get("narrative") or "")
            assigned_eids = [str(x) for x in (br.get("evidence_ids") or [])]
            for eid in assigned_eids:
                if eid not in verified_evidence_ids:
                    _add_issue(
                        "CRITICAL",
                        "SYNTHESIS_USES_UNVERIFIED_EVIDENCE",
                        f"Branch {theme!r} cites unverified/missing evidence_id {eid!r}.",
                        theme,
                    )
            for sent in _split_sentences(narrative):
                cited_in_sent = {sid for sid in known_source_tokens if re.search(rf"\b{re.escape(sid)}\b", sent)}
                if len(cited_in_sent) >= 2:
                    in_sentence_comparisons += 1

        if len(included_sources) >= 2 and in_sentence_comparisons == 0:
            _add_issue(
                "MAJOR",
                "NO_IN_SENTENCE_CROSS_COMPARISON",
                "Synthesis contains >= 2 verified sources but zero sentences comparing >= 2 source_ids together.",
                "synthesis.taxonomy_branches",
            )

        # Verify RQ answers
        rq_list = (compiled_plan.get("research_brief") or {}).get("research_questions") or []
        expected_rqs = {str(r.get("rq_id")) for r in rq_list if isinstance(r, dict) and r.get("rq_id")}
        rq_answers = synthesis_draft.get("rq_answers") or []
        answered_rqs: set[str] = set()

        for ans in rq_answers:
            if not isinstance(ans, dict):
                continue
            rq_id = str(ans.get("rq_id") or "")
            answered_rqs.add(rq_id)
            astat = str(ans.get("answer_status") or "")
            sup_eids = [str(x) for x in (ans.get("supporting_evidence_ids") or [])]
            bad_eids = [x for x in sup_eids if x not in verified_evidence_ids]
            if bad_eids:
                _add_issue(
                    "CRITICAL",
                    "RQ_ANSWER_UNVERIFIED_EVIDENCE",
                    f"{rq_id} cites unverified evidence_ids: {bad_eids}.",
                    rq_id,
                )
            if astat == "answered" and not sup_eids:
                _add_issue(
                    "CRITICAL",
                    "UNSUPPORTED_RQ_ANSWER",
                    f"{rq_id} is marked 'answered' with zero supporting_evidence_ids.",
                    rq_id,
                )
            # Check if parent RQ had retrieval gaps or unresolved conflicts yet claimed full 'answered'
            child_sqs = [sq["sq_id"] for sq in sub_questions if sq.get("parent_rq") == rq_id]
            if astat == "answered" and any(sq_id in gap_sqs or sq_id in cd_sqs for sq_id in child_sqs):
                _add_issue(
                    "MAJOR",
                    "OVERCLAIMED_RQ_STATUS",
                    f"{rq_id} is marked 'answered' despite child sub-questions having retrieval_gaps or cannot_determine.",
                    rq_id,
                )

        missing_rqs = sorted(expected_rqs - answered_rqs)
        if missing_rqs:
            _add_issue("CRITICAL", "MISSING_RQ_ANSWERS", f"Missing rq_answers for: {missing_rqs}")

    critical_count = sum(1 for i in issues if i["severity"] == "CRITICAL")
    major_count = sum(1 for i in issues if i["severity"] == "MAJOR")
    minor_count = sum(1 for i in issues if i["severity"] == "MINOR")

    total_ev = len(evidence_matrix)
    trace_rate = (len(verified_evidence_ids) / total_ev) if total_ev > 0 else 0.0
    sq_cov_rate = (covered_sqs / len(sub_questions)) if sub_questions else 0.0
    conflict_res_rate = (addressed_conflicts / len(detected_conflicts)) if detected_conflicts else 1.0

    # Determine honest recommended status
    if corpus_index.get("status") == "failed" or len(corpus_sources) == 0:
        rec_status = "failed"
    elif critical_count > 0:
        rec_status = "partial"
    else:
        rq_statuses = [str(a.get("answer_status") or "") for a in (synthesis_draft or {}).get("rq_answers", []) if isinstance(a, dict)]
        if rq_statuses and all(s == "cannot_determine" for s in rq_statuses):
            rec_status = "cannot_determine"
        elif (
            major_count > 0
            or len(gap_sqs) > 0
            or len(cd_sqs) > 0
            or corpus_index.get("status") == "partial"
            or any(s in ("partially_answered", "cannot_determine") for s in rq_statuses)
        ):
            rec_status = "partial"
        else:
            rec_status = "ok"

    report = {
        "passed": critical_count == 0 and major_count == 0,
        "recommended_status": rec_status,
        "critical_count": critical_count,
        "major_count": major_count,
        "minor_count": minor_count,
        "total_evidence": total_ev,
        "verified_evidence_count": len(verified_evidence_ids),
        "quarantined_evidence_count": len(quarantined_evidence_ids),
        "verified_evidence_ids": sorted(verified_evidence_ids),
        "quarantined_evidence_ids": sorted(quarantined_evidence_ids),
        "citation_trace_rate": round(trace_rate, 6),
        "sq_coverage_rate": round(sq_cov_rate, 6),
        "detected_conflicts_count": len(detected_conflicts),
        "addressed_conflicts_count": addressed_conflicts,
        "conflict_resolution_rate": round(conflict_res_rate, 6),
        "in_sentence_comparisons": in_sentence_comparisons,
        "detected_conflicts": detected_conflicts,
        "per_evidence_verdicts": per_evidence_verdicts,
        "issues": issues,
    }

    if work_dir is not None:
        dump_json(work_dir / "verification_report.json", report)
        append_trace(
            work_dir / "trace.jsonl",
            "verify",
            "verify_all",
            {"total_evidence": total_ev, "sub_questions": len(sub_questions)},
            "ok" if report["passed"] else "warning",
            f"Verification finished: passed={report['passed']}, critical={critical_count}, "
            f"major={major_count}, minor={minor_count}, recommended_status={rec_status}.",
            artifacts=[str(work_dir / "verification_report.json")],
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify claim-to-source grounding and contradiction handling.")
    parser.add_argument("--corpus-index", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--matrix", required=True)
    parser.add_argument("--synthesis", default="")
    parser.add_argument("--work-dir", required=True)
    args = parser.parse_args()

    corpus = load_json(Path(args.corpus_index))
    plan = load_json(Path(args.plan))
    matrix = load_json(Path(args.matrix))
    synth = load_json(Path(args.synthesis)) if args.synthesis else None
    rep = verify_all(corpus, plan, matrix, synth, Path(args.work_dir))
    print(json.dumps({
        "passed": rep["passed"],
        "recommended_status": rep["recommended_status"],
        "critical": rep["critical_count"],
        "major": rep["major_count"],
        "minor": rep["minor_count"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
