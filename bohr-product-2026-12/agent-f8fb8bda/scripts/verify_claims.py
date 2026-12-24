"""Deterministic claim-to-source verification, contradiction & methodological conflict audit, and MECE checker."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common import (
    append_trace,
    dump_json,
    extract_numbers,
    has_negation_cue,
    has_strong_null_cue,
    load_json,
    normalize_metric_key,
    normalize_ws,
    number_token_grounded,
)

POSITIVE_DIRS = {
    "positive", "increase", "increases", "higher", "improved", "effective", "supports", "beneficial",
    "正向", "提升", "提高", "有效", "支持", "显著提升",
}
NEGATIVE_DIRS = {
    "negative", "decrease", "decreases", "lower", "worse", "ineffective", "no_effect", "null", "refutes", "harmful",
    "负向", "下降", "降低", "无效", "无显著", "反驳", "恶化",
}

BOILERPLATE_CONFLICT_PHRASE_RE = re.compile(
    r"(?:尚存争议|存在争议|结果不一|有待进一步研究|mixed results|inconclusive|remains debated|further study is needed)",
    re.IGNORECASE,
)
BOILERPLATE_GAP_RE = re.compile(
    r"^(?:more research is needed|future studies (?:are needed|should use larger samples)|"
    r"未来需要更多研究|尚需进一步研究|有待后续研究)\.?$",
    re.IGNORECASE,
)

ALLOWED_RESOLUTION_TYPES = {"condition_explained", "methodological_confound", "unresolved_genuine_conflict"}
ALLOWED_GAP_TYPES = {"corpus_absence", "protocol_non_comparability", "unmeasured_regime", "source_degradation"}
ALLOWED_REPLAN_TRIGGERS = {"coverage_gap", "conflict_detected", "terminology_shift", "source_degradation", "scope_refinement"}
ALLOWED_ANSWER_STATUSES = {"answered", "partially_answered", "cannot_determine"}


def _punct_norm(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (text or "").lower()).strip()


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？.!?])\s+|\n+", text or "") if s.strip()]


def _token_in_text_cjk_safe(token: str, text: str) -> bool:
    """Match an ID token inside English or Chinese prose without breaking on CJK word boundaries."""
    if not token or not text:
        return False
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text))


def _is_boilerplate_conflict(cond: str, scope_b: str, cited_sources: list[str]) -> bool:
    """Detect empty or generic conflict dismissals lacking concrete condition analysis."""
    if len(cond) < 20 or len(scope_b) < 8:
        return True
    if BOILERPLATE_CONFLICT_PHRASE_RE.search(cond):
        # Boilerplate phrasing is only acceptable if accompanied by explicit multi-source or quantitative condition analysis
        mentioned_sources = sum(1 for sid in cited_sources if _token_in_text_cjk_safe(sid, cond))
        has_numbers = bool(extract_numbers(cond))
        if mentioned_sources < 2 and not has_numbers and len(cond) < 60:
            return True
    return False


def verify_all(
    corpus_index: dict[str, Any],
    compiled_plan: dict[str, Any],
    compiled_matrix: dict[str, Any],
    synthesis_draft: dict[str, Any] | None = None,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic verification across sources, quotes, conflicts, coverage, replanning, and synthesis."""
    issues: list[dict[str, Any]] = []

    def _add_issue(severity: str, code: str, message: str, target: str = "") -> None:
        issues.append({"severity": severity, "code": code, "message": message, "target": target})

    # Propagate plan-level DAG errors into verification
    for perr in compiled_plan.get("errors") or []:
        _add_issue("CRITICAL", "INVALID_RESEARCH_PLAN", str(perr), "research_plan")

    corpus_sources = {s["source_id"]: s for s in corpus_index.get("sources", []) if isinstance(s, dict)}
    sub_questions = compiled_plan.get("sub_questions", [])
    valid_sq_ids = {str(sq.get("sq_id") or "") for sq in sub_questions if sq.get("sq_id")}
    evidence_matrix = compiled_matrix.get("evidence_matrix", [])

    screening_decisions = {
        str(item.get("source_id")): str(item.get("decision") or "").lower()
        for item in (compiled_matrix.get("screening_log") or [])
        if isinstance(item, dict) and item.get("source_id")
    }

    verified_evidence_ids: set[str] = set()
    quarantined_evidence_ids: set[str] = set()
    evidence_by_id: dict[str, dict[str, Any]] = {}
    per_evidence_verdicts: list[dict[str, Any]] = []

    for row in evidence_matrix:
        eid = str(row.get("evidence_id") or "")
        sid = str(row.get("source_id") or "")
        sq_id = str(row.get("sq_id") or "")
        loc_type = str(row.get("locator_type") or "")
        loc_val = str(row.get("locator_value") or "")
        quote = str(row.get("quote") or "")
        claim_text = str(row.get("claim_text") or "")
        epistemic = str(row.get("epistemic_level") or "material_fact")
        comp = row.get("comparison_fields") or {}
        direction = str(comp.get("direction") or "neutral").lower()
        evidence_by_id[eid] = row

        verdict = "VERIFIED"
        reason = "Exact source, locator, and quote verified."

        src = corpus_sources.get(sid)
        if src is None:
            verdict = "MISSING_SOURCE"
            reason = f"source_id {sid!r} does not exist in corpus_index."
            _add_issue("CRITICAL", "MISSING_SOURCE", reason, eid)
        elif screening_decisions.get(sid) == "excluded":
            verdict = "EXCLUDED_SOURCE_CITED"
            reason = f"source_id {sid!r} was marked 'excluded' in screening_log but cited in evidence_matrix."
            _add_issue("CRITICAL", "EXCLUDED_SOURCE_CITED", reason, eid)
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

                # Numeric & negation fidelity for material_fact claims
                if verdict in ("VERIFIED", "MINOR_DRIFT") and epistemic == "material_fact":
                    src_nums = extract_numbers(src_text)
                    val_nums = extract_numbers(str(comp.get("value_or_outcome") or ""))
                    claim_nums = extract_numbers(claim_text)
                    missing_nums = sorted(
                        {n for n in (val_nums + claim_nums) if not number_token_grounded(n, src_nums)}
                    )
                    if missing_nums:
                        _add_issue(
                            "MAJOR",
                            "NUMERIC_UNGROUNDED",
                            f"Standalone numeric token(s) {missing_nums} in {eid} not found in cited passage {sid}:{loc_val}.",
                            eid,
                        )
                    if claim_text:
                        q_neg = has_negation_cue(quote)
                        c_neg = has_negation_cue(claim_text)
                        if not q_neg and c_neg:
                            _add_issue(
                                "MAJOR",
                                "NEGATION_POLARITY_ALERT",
                                f"claim_text introduces negation absent from verbatim quote in {eid}.",
                                eid,
                            )
                        elif q_neg and not c_neg:
                            if has_strong_null_cue(quote) and direction in POSITIVE_DIRS:
                                _add_issue(
                                    "MAJOR",
                                    "NEGATION_POLARITY_ALERT",
                                    f"Verbatim quote states null/negative finding in {eid} but claim_text/direction asserts positive outcome.",
                                    eid,
                                )
                            else:
                                _add_issue(
                                    "MINOR",
                                    "NEGATION_REVIEW_NOTE",
                                    f"Verbatim quote contains negation cue not repeated in claim_text in {eid}; verify polarity fidelity.",
                                    eid,
                                )

        if valid_sq_ids and sq_id not in valid_sq_ids:
            _add_issue("MAJOR", "UNKNOWN_SQ_ID", f"{eid} references undeclared sq_id {sq_id!r}.", eid)

        if row.get("source_tier") == "unverified":
            _add_issue("MAJOR", "UNVERIFIED_SOURCE_TIER", f"{eid} has source_tier='unverified'.", eid)

        if verdict in ("VERIFIED", "MINOR_DRIFT"):
            verified_evidence_ids.add(eid)
        else:
            quarantined_evidence_ids.add(eid)

        per_evidence_verdicts.append({"evidence_id": eid, "source_id": sid, "verdict": verdict, "reason": reason})

    # Contradiction detection on verified evidence across sub-questions on normalized metrics
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in evidence_matrix:
        if row.get("evidence_id") not in verified_evidence_ids:
            continue
        metric = normalize_metric_key(str((row.get("comparison_fields") or {}).get("metric") or "general"))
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

    unc = compiled_matrix.get("uncertainty_and_gaps") or {}
    cannot_determine_items = unc.get("cannot_determine") or []

    def _unresolved_conflict_logged(c_sq_val: str, c_metric_val: str, c_srcs: list[str]) -> bool:
        for item in cannot_determine_items:
            if isinstance(item, dict) and c_sq_val and str(item.get("sq_id") or "") == c_sq_val:
                return True
            item_txt = json.dumps(item, ensure_ascii=False) if isinstance(item, dict) else str(item)
            if c_sq_val and _token_in_text_cjk_safe(c_sq_val, item_txt):
                return True
            if c_metric_val and c_metric_val != "general" and c_metric_val in normalize_metric_key(item_txt):
                return True
            matched_srcs = sum(1 for s in c_srcs if _token_in_text_cjk_safe(s, item_txt))
            if matched_srcs >= 2:
                return True
        return False

    unresolved_conflict_sqs: set[str] = set()
    conflict_sqs_explained: set[str] = set()

    # Audit every declared conflict entry (including methodological confounds & magnitude conflicts)
    valid_declared_indices: set[int] = set()
    for c_idx, c in enumerate(conflicts_declared):
        if not isinstance(c, dict):
            _add_issue("MAJOR", "INVALID_CONFLICT_ENTRY", f"conflicts[{c_idx}] must be an object.", f"conflicts[{c_idx}]")
            continue
        c_sq = str(c.get("sq_id") or "")
        c_metric = normalize_metric_key(str(c.get("metric") or ""))
        c_sources = [str(x) for x in (c.get("source_ids") or []) if str(x).strip()]
        c_eids = [str(x) for x in (c.get("evidence_ids") or []) if str(x).strip()]
        rtype = str(c.get("resolution_type") or "")
        cond = normalize_ws(str(c.get("condition_analysis") or ""))
        scope_b = normalize_ws(str(c.get("scope_boundary") or ""))
        target = f"{c_sq or f'conflicts[{c_idx}]'}::{c_metric}"

        bad_srcs = [s for s in c_sources if s not in corpus_sources]
        bad_eids = [e for e in c_eids if e not in verified_evidence_ids]
        if bad_srcs or bad_eids:
            _add_issue(
                "CRITICAL",
                "CONFLICT_UNVERIFIED_REF",
                f"Conflict {target} cites unknown/unverified refs: bad_sources={bad_srcs}, bad_evidence_ids={bad_eids}.",
                target,
            )
            continue

        if rtype not in ALLOWED_RESOLUTION_TYPES:
            _add_issue(
                "MAJOR",
                "INVALID_CONFLICT_RESOLUTION_TYPE",
                f"Conflict {target} has invalid resolution_type {rtype!r}.",
                target,
            )
            continue

        if _is_boilerplate_conflict(cond, scope_b, c_sources):
            _add_issue(
                "CRITICAL",
                "BOILERPLATE_CONFLICT_DISMISSAL",
                f"Conflict {target} lacks substantive condition_analysis or scope_boundary.",
                target,
            )
            continue

        valid_declared_indices.add(c_idx)
        if rtype == "unresolved_genuine_conflict":
            if c_sq:
                unresolved_conflict_sqs.add(c_sq)
            # Must also be explicitly documented in cannot_determine (same item matching sq_id, metric, or >=2 sources)
            if not _unresolved_conflict_logged(c_sq, c_metric, c_sources):
                _add_issue(
                    "MAJOR",
                    "UNLOGGED_UNRESOLVED_CONFLICT",
                    f"Unresolved genuine conflict {target} must also be recorded in uncertainty_and_gaps.cannot_determine.",
                    target,
                )
        else:
            if c_sq:
                conflict_sqs_explained.add(c_sq)

    addressed_conflicts = 0
    for dc in detected_conflicts:
        needed_sources = set(dc["positive_sources"]) | set(dc["negative_sources"])
        matched_idx = None
        for c_idx, c in enumerate(conflicts_declared):
            if not isinstance(c, dict):
                continue
            c_sources = {str(x) for x in (c.get("source_ids") or [])}
            c_metric = normalize_metric_key(str(c.get("metric") or "")) if c.get("metric") else ""
            if len(c_sources & needed_sources) >= 2 and (not c_metric or c_metric == dc["metric"]):
                matched_idx = c_idx
                break
        if matched_idx is None:
            _add_issue(
                "CRITICAL",
                "UNADDRESSED_CONFLICT",
                f"Contradiction detected on ({dc['sq_id']}, {dc['metric']}) between {dc['positive_sources']} and {dc['negative_sources']}, but no matching conflict entry was recorded.",
                f"{dc['sq_id']}::{dc['metric']}",
            )
        elif matched_idx in valid_declared_indices:
            addressed_conflicts += 1
            if str(conflicts_declared[matched_idx].get("resolution_type") or "") == "unresolved_genuine_conflict":
                unresolved_conflict_sqs.update(dc["sq_ids"])
            else:
                conflict_sqs_explained.update(dc["sq_ids"])

    # Validate retrieval_gaps quality (no boilerplate)
    retrieval_gaps = unc.get("retrieval_gaps") or []
    gap_sqs: set[str] = set()
    for g_idx, g in enumerate(retrieval_gaps):
        if not isinstance(g, dict):
            continue
        gsq = str(g.get("sq_id") or "")
        if gsq:
            gap_sqs.add(gsq)
        gtype = str(g.get("gap_type") or "")
        gdesc = normalize_ws(str(g.get("description") or ""))
        if gtype and gtype not in ALLOWED_GAP_TYPES:
            _add_issue("MAJOR", "INVALID_GAP_TYPE", f"retrieval_gaps[{g_idx}] has invalid gap_type {gtype!r}.", gsq or f"gap_{g_idx}")
        if not gdesc or len(gdesc) < 12 or BOILERPLATE_GAP_RE.match(gdesc):
            _add_issue("MAJOR", "BOILERPLATE_GAP", f"retrieval_gaps[{g_idx}] uses generic boilerplate or empty description.", gsq or f"gap_{g_idx}")

    cd_sqs = {str(g.get("sq_id")) for g in cannot_determine_items if isinstance(g, dict) and g.get("sq_id")}

    # Validate replanning_log entries
    replanning_log = compiled_matrix.get("replanning_log") or []
    for rp_idx, rp in enumerate(replanning_log):
        if not isinstance(rp, dict):
            _add_issue("MINOR", "INVALID_REPLAN_ENTRY", f"replanning_log[{rp_idx}] must be an object.")
            continue
        trig_type = str(rp.get("trigger_type") or "")
        if trig_type and trig_type not in ALLOWED_REPLAN_TRIGGERS:
            _add_issue("MINOR", "INVALID_REPLAN_TRIGGER", f"replanning_log[{rp_idx}] has unknown trigger_type {trig_type!r}.")
        trig_sq = str(rp.get("trigger_sq_id") or "")
        if trig_sq and valid_sq_ids and trig_sq not in valid_sq_ids:
            _add_issue("MINOR", "UNKNOWN_REPLAN_SQ", f"replanning_log[{rp_idx}] references unknown trigger_sq_id {trig_sq!r}.")

    # Sub-question coverage & verified coverage_matrix update
    verified_sq_counts: dict[str, int] = defaultdict(int)
    verified_sq_eids: dict[str, list[str]] = defaultdict(list)
    verified_sq_sources: dict[str, set[str]] = defaultdict(set)
    for eid in sorted(verified_evidence_ids):
        row = evidence_by_id[eid]
        sq_id = str(row.get("sq_id") or "")
        if sq_id:
            verified_sq_counts[sq_id] += 1
            verified_sq_eids[sq_id].append(eid)
            verified_sq_sources[sq_id].add(str(row.get("source_id") or ""))

    covered_sqs = 0
    verified_coverage_matrix: list[dict[str, Any]] = []
    raw_cov_by_sq = {str(c.get("sq_id")): dict(c) for c in (compiled_matrix.get("coverage_matrix") or []) if isinstance(c, dict)}

    for sq in sub_questions:
        sq_id = str(sq.get("sq_id") or "")
        v_cnt = verified_sq_counts.get(sq_id, 0)
        cov_row = raw_cov_by_sq.get(sq_id, {"sq_id": sq_id, "parent_rq": str(sq.get("parent_rq") or "")})
        cov_row["verified_evidence_ids"] = verified_sq_eids.get(sq_id, [])
        cov_row["verified_evidence_count"] = v_cnt
        cov_row["verified_source_count"] = len(verified_sq_sources.get(sq_id, set()))

        if v_cnt > 0:
            covered_sqs += 1
            if sq_id in unresolved_conflict_sqs:
                cov_row["coverage_status"] = "conflicted_unresolved"
            elif sq_id in conflict_sqs_explained:
                cov_row["coverage_status"] = "conflicted_explained"
            else:
                cov_row["coverage_status"] = "covered"
        elif sq_id in gap_sqs or sq_id in cd_sqs:
            cov_row["coverage_status"] = "gap_documented"
        else:
            cov_row["coverage_status"] = "uncovered"
            _add_issue(
                "MAJOR",
                "SILENT_COVERAGE_GAP",
                f"Sub-question {sq_id} has 0 verified evidence items and no entry in retrieval_gaps or cannot_determine.",
                sq_id,
            )
        verified_coverage_matrix.append(cov_row)

    # Check unscreened corpus sources
    unscreened = compiled_matrix.get("unscreened_sources") or []
    if unscreened:
        _add_issue(
            "MINOR",
            "UNSCREENED_SOURCES",
            f"Corpus contains unscreened sources not logged in screening_log: {unscreened}",
            ",".join(unscreened),
        )

    # Synthesis & RQ-answer verification (CJK-safe cross-source comparison!)
    included_sources = {r["source_id"] for r in evidence_matrix if r.get("evidence_id") in verified_evidence_ids}
    eid_to_sid = {eid: str(evidence_by_id[eid].get("source_id") or "") for eid in verified_evidence_ids}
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
                cited_sources = {sid for sid in known_source_tokens if _token_in_text_cjk_safe(sid, sent)}
                for eid, sid in eid_to_sid.items():
                    if _token_in_text_cjk_safe(eid, sent) and sid:
                        cited_sources.add(sid)
                if len(cited_sources) >= 2:
                    in_sentence_comparisons += 1

        if len(included_sources) >= 2 and in_sentence_comparisons == 0:
            _add_issue(
                "MAJOR",
                "NO_IN_SENTENCE_CROSS_COMPARISON",
                "Synthesis contains >= 2 verified sources but zero sentences comparing >= 2 distinct sources together.",
                "synthesis.taxonomy_branches",
            )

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
            if astat not in ALLOWED_ANSWER_STATUSES:
                _add_issue("MAJOR", "INVALID_RQ_ANSWER_STATUS", f"{rq_id} has invalid answer_status {astat!r}.", rq_id)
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
            child_sqs = [str(sq["sq_id"]) for sq in sub_questions if sq.get("parent_rq") == rq_id]
            if astat == "answered" and any(sq_id in gap_sqs or sq_id in cd_sqs for sq_id in child_sqs):
                _add_issue(
                    "MAJOR",
                    "OVERCLAIMED_RQ_STATUS",
                    f"{rq_id} is marked 'answered' despite child sub-questions having retrieval_gaps or cannot_determine.",
                    rq_id,
                )
            if astat == "answered" and any(sq_id in unresolved_conflict_sqs for sq_id in child_sqs):
                _add_issue(
                    "MAJOR",
                    "OVERCLAIMED_UNRESOLVED_CONFLICT",
                    f"{rq_id} is marked 'answered' despite an unresolved_genuine_conflict on child sub-question(s).",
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

    # Honest recommended_status calibration
    rq_statuses = [
        str(a.get("answer_status") or "")
        for a in (synthesis_draft or {}).get("rq_answers", [])
        if isinstance(a, dict)
    ]
    if corpus_index.get("status") == "failed" or len(corpus_sources) == 0:
        rec_status = "failed"
    elif critical_count > 0:
        rec_status = "partial"
    elif (rq_statuses and all(s == "cannot_determine" for s in rq_statuses)) or len(verified_evidence_ids) == 0:
        rec_status = "cannot_determine"
    elif (
        major_count > 0
        or len(gap_sqs) > 0
        or len(cd_sqs) > 0
        or len(unresolved_conflict_sqs) > 0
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
        "unresolved_genuine_conflicts_count": len(unresolved_conflict_sqs),
        "conflict_resolution_rate": round(conflict_res_rate, 6),
        "in_sentence_comparisons": in_sentence_comparisons,
        "detected_conflicts": detected_conflicts,
        "verified_coverage_matrix": verified_coverage_matrix,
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
    print(
        json.dumps(
            {
                "passed": rep["passed"],
                "recommended_status": rep["recommended_status"],
                "critical": rep["critical_count"],
                "major": rep["major_count"],
                "minor": rep["minor_count"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
