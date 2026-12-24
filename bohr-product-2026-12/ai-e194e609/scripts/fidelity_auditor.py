"""Deterministic fidelity diff auditor for scientific manuscript rewriting.

Reports verifiable anchor-level facts (numbers, citations, status markers,
hedging/causality, negations/exceptions, directionality, AI-pattern deltas,
and read-only scope integrity). Does NOT claim regex alone proves semantic equivalence;
instead surfaces exact flags for agent/human confirmation.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from ai_pattern_detector import diagnose_passage, extract_protection_anchors
from common import (
    detect_language,
    load_json_utf8,
    load_rules,
    sha256_text,
    split_sentences,
    write_json_utf8,
)


def _flag(severity: str, code: str, message: str) -> dict[str, str]:
    return {"severity": severity, "code": code, "message": message}


def _has_placeholders(text: str, rules: dict[str, Any]) -> list[str]:
    hits: list[str] = []
    for pat in rules.get("placeholder_patterns", []):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            hits.append(m.group(0))
    return hits


def _clause_before_citation(text: str, cite: str) -> str:
    """Return the local clause immediately preceding a citation token."""
    idx = text.find(cite)
    if idx < 0:
        return ""
    prefix = text[:idx]
    clause = re.split(r"[。！？!?；;\n]|(?<!\d)\.(?!\d)", prefix)[-1]
    return clause.strip()


def _clause_overlap(orig_clause: str, repl_clause: str) -> bool:
    """Check whether two local clauses share meaningful lexical content."""
    if not orig_clause or not repl_clause:
        return False
    orig_cjk = {orig_clause[i : i + 2] for i in range(max(0, len(orig_clause) - 1)) if re.fullmatch(r"[\u4e00-\u9fff]{2}", orig_clause[i : i + 2])}
    repl_cjk = {repl_clause[i : i + 2] for i in range(max(0, len(repl_clause) - 1)) if re.fullmatch(r"[\u4e00-\u9fff]{2}", repl_clause[i : i + 2])}
    if orig_cjk and repl_cjk:
        return len(orig_cjk & repl_cjk) >= 2
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "during", "were", "was", "are"}
    orig_en = {w for w in re.findall(r"[a-z]{3,}", orig_clause.lower()) if w not in stop}
    repl_en = {w for w in re.findall(r"[a-z]{3,}", repl_clause.lower()) if w not in stop}
    return len(orig_en & repl_en) >= 2


def _check_citation_placement(orig: str, repl: str, orig_cites: list[str], repl_cites: list[str]) -> list[dict[str, str]]:
    """Verify citation counts match and flag potential cross-sentence attribution shifts."""
    flags: list[dict[str, str]] = []
    if Counter(orig_cites) != Counter(repl_cites):
        missing = list((Counter(orig_cites) - Counter(repl_cites)).elements())
        added = list((Counter(repl_cites) - Counter(orig_cites)).elements())
        parts: list[str] = []
        if missing:
            parts.append(f"missing={missing}")
        if added:
            parts.append(f"added={added}")
        flags.append(_flag("critical", "CITATION_MISMATCH", f"Citations changed ({', '.join(parts)})."))
        return flags

    if not orig_cites:
        return flags

    if len(orig_cites) > 1 and orig_cites != repl_cites:
        flags.append(
            _flag(
                "critical",
                "CITATION_ORDER_CHANGED",
                "Relative order of multiple citations changed; verify each citation remains attached to its claim.",
            )
        )
        return flags

    orig_sents = split_sentences(orig)
    repl_sents = split_sentences(repl)
    if len(orig_sents) == len(repl_sents) and len(orig_sents) > 1:
        orig_map = [Counter(extract_protection_anchors_cites(s)) for s in orig_sents]
        repl_map = [Counter(extract_protection_anchors_cites(s)) for s in repl_sents]
        if orig_map != repl_map:
            flags.append(
                _flag(
                    "critical",
                    "CITATION_SHIFTED_SENTENCE",
                    "Citation moved to a different sentence position despite identical sentence count; verify claim attribution.",
                )
            )
    elif len(orig_sents) != len(repl_sents) and len(orig_sents) > 1:
        if len(repl_sents) == 1 and len(orig_cites) == 1:
            cite = orig_cites[0]
            if _clause_overlap(_clause_before_citation(orig, cite), _clause_before_citation(repl, cite)):
                flags.append(
                    _flag(
                        "info",
                        "CITATION_CLAUSE_PRESERVED",
                        f"Sentences compressed ({len(orig_sents)} -> 1); citation {cite} remains attached to overlapping local clause.",
                    )
                )
                return flags
        flags.append(
            _flag(
                "warning",
                "CITATION_ATTRIBUTION_REVIEW",
                f"Sentence count changed ({len(orig_sents)} -> {len(repl_sents)}) with {len(orig_cites)} citation(s); verify each citation stays attached to its original claim.",
            )
        )
    return flags


def extract_protection_anchors_cites(sentence: str) -> list[str]:
    from common import extract_citations
    return extract_citations(sentence)


def audit_passage(
    target: dict[str, Any],
    rewrite_entry: dict[str, Any] | None,
    rules: dict[str, Any],
    language: str = "auto",
    locked: bool = False,
) -> dict[str, Any]:
    """Audit one target passage and return the standardized passage deliverable + checklist."""
    tid = str(target.get("target_id") or "")
    orig = str(target.get("original_text") or "")
    lang = detect_language(orig, language)

    if rewrite_entry is None or not str(rewrite_entry.get("replacement_text") or "").strip():
        return {
            "target_id": tid,
            "original_text": orig,
            "replacement_text": "",
            "action": "skipped_missing",
            "edit_rationale": "Missing replacement text for this target.",
            "ai_features_addressed": [],
            "fidelity_checklist": {
                "research_status_preserved": False,
                "numbers_and_units_preserved": False,
                "citations_and_attribution_preserved": False,
                "conditions_negations_exceptions_preserved": False,
                "claim_strength_and_causality_preserved": False,
                "terminology_and_direction_preserved": False,
                "scope_and_locks_respected": False,
                "protected_anchors": extract_protection_anchors(orig, rules, language=lang),
                "audit_flags": [_flag("critical", "MISSING_REPLACEMENT", f"Target {tid} has empty or missing replacement_text.")],
                "review_status": "failed",
                "notes": "Missing replacement text.",
            },
        }

    repl = str(rewrite_entry.get("replacement_text") or "").strip()
    action = str(rewrite_entry.get("action") or ("preserved_verbatim" if repl == orig.strip() else "rewritten"))
    rationale = str(rewrite_entry.get("edit_rationale") or "").strip()
    addressed = list(rewrite_entry.get("ai_features_addressed") or [])

    orig_anchors = extract_protection_anchors(orig, rules, language=lang)
    repl_anchors = extract_protection_anchors(repl, rules, language=lang)
    orig_diag = diagnose_passage(target, rules=rules, language=lang, locked=locked)
    repl_diag = diagnose_passage({"target_id": tid, "original_text": repl}, rules=rules, language=lang, locked=False)

    flags: list[dict[str, str]] = []

    # 1. Placeholder / meta-text check
    placeholders = _has_placeholders(repl, rules)
    if placeholders:
        flags.append(_flag("critical", "PLACEHOLDER_IN_OUTPUT", f"Placeholder or meta tag detected in replacement_text: {placeholders}"))

    # 2. Locked passage check
    scope_ok = True
    if locked and repl != orig.strip():
        scope_ok = False
        flags.append(_flag("critical", "LOCKED_TARGET_MODIFIED", f"Target {tid} is marked locked but was modified."))

    # 3. Numbers & units check
    nums_ok = True
    if Counter(orig_anchors["numbers"]) != Counter(repl_anchors["numbers"]):
        nums_ok = False
        missing_n = list((Counter(orig_anchors["numbers"]) - Counter(repl_anchors["numbers"])).elements())
        added_n = list((Counter(repl_anchors["numbers"]) - Counter(orig_anchors["numbers"])).elements())
        flags.append(
            _flag(
                "critical",
                "NUMBER_MISMATCH",
                f"Numeric tokens differ (missing={missing_n}, added={added_n}).",
            )
        )

    # 4. Citations & attribution check
    cite_flags = _check_citation_placement(orig, repl, orig_anchors["citations"], repl_anchors["citations"])
    flags.extend(cite_flags)
    cites_ok = not any(f["severity"] == "critical" for f in cite_flags)

    # 5. Research status guard (planned/hypothetical/constructed example -> completed)
    status_ok = True
    orig_planned = orig_anchors["planned_or_hypothetical"]
    repl_planned = repl_anchors["planned_or_hypothetical"]
    orig_completed = orig_anchors["completed_or_empirical"]
    repl_completed = repl_anchors["completed_or_empirical"]
    new_completed = set(x.lower() for x in repl_completed) - set(x.lower() for x in orig_completed)
    if orig_planned and (not repl_planned or new_completed):
        status_ok = False
        flags.append(
            _flag(
                "critical",
                "RESEARCH_STATUS_SHIFT",
                f"Original contains planned/hypothetical markers {orig_planned}; rewrite has planned={repl_planned}, newly_completed={sorted(new_completed)}.",
            )
        )

    # 6. Causality & overclaiming guard
    strength_ok = True
    orig_strong = {x.lower() for x in orig_anchors["strong_causal_or_universal"]}
    repl_strong = {x.lower() for x in repl_anchors["strong_causal_or_universal"]}
    added_strong = sorted(repl_strong - orig_strong)
    if added_strong:
        strength_ok = False
        flags.append(
            _flag(
                "critical",
                "CAUSAL_OR_OVERCLAIM_UPGRADE",
                f"Rewrite introduced stronger causal/universal marker(s) absent from original: {added_strong}.",
            )
        )
    if orig_anchors["hedged_modality"] and not repl_anchors["hedged_modality"]:
        flags.append(
            _flag(
                "warning",
                "HEDGING_REMOVAL_REVIEW",
                f"Original hedging markers {orig_anchors['hedged_modality']} are no longer matched; verify claim strength was not elevated.",
            )
        )

    # 7. Negations, exceptions & conditional scope guard
    cond_ok = True
    orig_neg = orig_anchors["negation_and_conditions"]
    repl_neg = repl_anchors["negation_and_conditions"]
    exception_tokens = {"except", "unless", "only when", "only if", "例外", "仅在", "除非"}
    orig_exc = [x for x in orig_neg if any(tok in x.lower() for tok in exception_tokens) or "除" in x]
    repl_exc = [x for x in repl_neg if any(tok in x.lower() for tok in exception_tokens) or "除" in x]
    if orig_exc and not repl_exc:
        cond_ok = False
        flags.append(
            _flag(
                "critical",
                "EXCEPTION_MARKER_DROPPED",
                f"Original exception/condition marker(s) {orig_exc} missing in rewrite.",
            )
        )
    elif orig_neg and not repl_neg:
        cond_ok = False
        flags.append(
            _flag(
                "critical",
                "NEGATION_OR_CONDITION_DROPPED",
                f"Original negation/conditional markers {orig_neg} disappeared in rewrite.",
            )
        )

    # 8. Comparison direction guard
    dir_ok = True
    orig_up = bool(orig_anchors["direction_up"])
    orig_dn = bool(orig_anchors["direction_down"])
    repl_up = bool(repl_anchors["direction_up"])
    repl_dn = bool(repl_anchors["direction_down"])
    if (orig_up and not repl_up) or (orig_dn and not repl_dn):
        dir_ok = False
        flags.append(
            _flag(
                "critical",
                "DIRECTION_POLARITY_LOST_OR_FLIPPED",
                f"Comparison direction mismatch: orig(up={orig_anchors['direction_up']}, down={orig_anchors['direction_down']}) vs repl(up={repl_anchors['direction_up']}, down={repl_anchors['direction_down']}).",
            )
        )

    # 9. AI-pattern delta check
    if action == "preserved_verbatim":
        if not rationale:
            flags.append(_flag("warning", "MISSING_KEEP_RATIONALE", "Preserved verbatim without explicit edit_rationale."))
        if not addressed:
            addressed = ["none_clear_as_written"]
    else:
        if repl_diag["ai_feature_count"] > orig_diag["ai_feature_count"]:
            flags.append(
                _flag(
                    "warning",
                    "AI_FEATURES_INCREASED",
                    f"Detected AI-style feature count increased ({orig_diag['ai_feature_count']} -> {repl_diag['ai_feature_count']}).",
                )
            )
        elif orig_diag["ai_feature_count"] > 0 and repl_diag["ai_feature_count"] == orig_diag["ai_feature_count"]:
            flags.append(
                _flag(
                    "warning",
                    "AI_FEATURES_UNCHANGED",
                    f"Detected AI-style features remain ({repl_diag['ai_feature_count']}); verify target defects were resolved.",
                )
            )

    has_critical = any(f["severity"] == "critical" for f in flags)
    has_warning = any(f["severity"] == "warning" for f in flags)
    review_status = "failed" if has_critical else ("needs_review" if has_warning else "verified")

    return {
        "target_id": tid,
        "original_text": orig,
        "replacement_text": repl,
        "action": action,
        "edit_rationale": rationale or ("Preserved verbatim; original statement is clear and concise." if action == "preserved_verbatim" else "Rewritten to remove AI-style phrasing while preserving factual anchors."),
        "ai_features_addressed": addressed,
        "fidelity_checklist": {
            "research_status_preserved": status_ok,
            "numbers_and_units_preserved": nums_ok,
            "citations_and_attribution_preserved": cites_ok,
            "conditions_negations_exceptions_preserved": cond_ok,
            "claim_strength_and_causality_preserved": strength_ok,
            "terminology_and_direction_preserved": dir_ok,
            "scope_and_locks_respected": scope_ok,
            "ai_features_before": orig_diag["ai_feature_count"],
            "ai_features_after": repl_diag["ai_feature_count"],
            "protected_anchors": orig_anchors,
            "audit_flags": flags,
            "review_status": review_status,
            "notes": str(rewrite_entry.get("notes") or ("; ".join(f["message"] for f in flags) if flags else "All deterministic anchor checks passed.")),
        },
    }


def verify_readonly_scope(
    extracted: dict[str, Any],
    edited_readonly: list[dict[str, Any]] | None,
) -> tuple[bool, list[str]]:
    """Verify read-only context paragraphs/rows remain byte-for-byte unchanged."""
    base_ctx = extracted.get("readonly_context") or []
    if edited_readonly is None:
        return True, []
    if len(base_ctx) != len(edited_readonly):
        return False, [f"Read-only block count changed: expected {len(base_ctx)}, got {len(edited_readonly)}."]
    mismatches: list[str] = []
    for base_item, new_item in zip(base_ctx, edited_readonly):
        loc = base_item.get("location", "unknown")
        base_sha = base_item.get("sha256") or sha256_text(str(base_item.get("text") or ""))
        new_sha = new_item.get("sha256") or sha256_text(str(new_item.get("text") or ""))
        if base_sha != new_sha:
            mismatches.append(f"Read-only context modified at {loc} (sha {base_sha[:10]} -> {new_sha[:10]}).")
    return len(mismatches) == 0, mismatches


def build_audited_result(
    extracted: dict[str, Any],
    rewrites_payload: dict[str, Any],
    rules: dict[str, Any] | None = None,
    language: str = "auto",
    locked_ids: set[str] | None = None,
    expected_targets: list[str] | None = None,
) -> dict[str, Any]:
    """Audit all rewrites against extracted case and emit unified result.json envelope."""
    cfg = rules or load_rules()
    case_id = str(rewrites_payload.get("case_id") or extracted.get("case_id") or "UNKNOWN")
    locked_set = {x.upper() for x in (locked_ids or set())}

    # Index rewrites by target_id whether supplied as dict or list.
    raw_rewrites = rewrites_payload.get("rewrites")
    if raw_rewrites is None and isinstance(rewrites_payload.get("result"), dict):
        raw_rewrites = rewrites_payload["result"].get("passages")
    rewrite_map: dict[str, dict[str, Any]] = {}
    if isinstance(raw_rewrites, dict):
        for k, v in raw_rewrites.items():
            rewrite_map[str(k).upper()] = v if isinstance(v, dict) else {"replacement_text": str(v)}
    elif isinstance(raw_rewrites, list):
        for item in raw_rewrites:
            if isinstance(item, dict) and item.get("target_id"):
                rewrite_map[str(item["target_id"]).upper()] = item

    targets = extracted.get("targets") or []
    doc_meta = extracted.get("document_meta") or {}
    extraction_status = str(extracted.get("extraction_status") or "ok")

    passages: list[dict[str, Any]] = []
    uncertainties: list[str] = list(extracted.get("warnings") or [])
    uncertainties.extend(rewrites_payload.get("uncertainties") or [])

    for t in targets:
        tid = str(t.get("target_id") or "").upper()
        audited = audit_passage(
            target=t,
            rewrite_entry=rewrite_map.get(tid),
            rules=cfg,
            language=language,
            locked=(tid in locked_set),
        )
        passages.append(audited)
        for fl in audited["fidelity_checklist"]["audit_flags"]:
            if fl["severity"] in ("critical", "warning"):
                uncertainties.append(f"[{tid}:{fl['code']}] {fl['message']}")

    # Check expected targets (e.g., E01..E08) if provided.
    present_ids = {p["target_id"].upper() for p in passages}
    missing_expected: list[str] = []
    if expected_targets:
        missing_expected = [tid for tid in expected_targets if tid.upper() not in present_ids]
        if missing_expected:
            uncertainties.append(f"Missing expected target passage(s): {missing_expected}")

    # Check read-only context integrity if edited_readonly_context supplied.
    scope_ok, scope_mismatches = verify_readonly_scope(extracted, rewrites_payload.get("edited_readonly_context"))
    if not scope_ok:
        uncertainties.extend(scope_mismatches)

    # Compute overall status honestly.
    n_total = len(passages)
    n_failed = sum(1 for p in passages if p["fidelity_checklist"]["review_status"] == "failed")
    n_review = sum(1 for p in passages if p["fidelity_checklist"]["review_status"] == "needs_review")
    n_verified = sum(1 for p in passages if p["fidelity_checklist"]["review_status"] == "verified")

    if extraction_status == "missing_material":
        status = "unable_to_determine"
    elif n_total == 0:
        status = "unable_to_determine" if extraction_status == "empty_targets" else "failed"
    elif not scope_ok or n_failed == n_total:
        status = "failed"
    elif n_failed > 0 or missing_expected or n_review > 0 or extraction_status == "partial":
        status = "partial"
    else:
        status = "success"

    # Deduplicate uncertainties while preserving order.
    dedup_uncertainties = list(dict.fromkeys(u for u in uncertainties if str(u).strip()))

    readonly_hashes = [
        {"location": c.get("location"), "sha256": c.get("sha256")}
        for c in (extracted.get("readonly_context") or [])
    ]

    return {
        "case_id": case_id,
        "result": {
            "case_id": case_id,
            "passages": passages,
            "scope_compliance": {
                "target_ids_processed": [p["target_id"] for p in passages],
                "missing_expected_targets": missing_expected,
                "readonly_blocks_checked": len(readonly_hashes),
                "all_locked_unchanged": scope_ok,
                "scope_violations": scope_mismatches,
            },
            "summary": {
                "total_targets": n_total,
                "verified": n_verified,
                "needs_review": n_review,
                "failed": n_failed,
                "rewritten_count": sum(1 for p in passages if p["action"] == "rewritten"),
                "preserved_verbatim_count": sum(1 for p in passages if p["action"] == "preserved_verbatim"),
                "skipped_missing_count": sum(1 for p in passages if p["action"] == "skipped_missing"),
            },
        },
        "evidence": {
            "input_file": doc_meta.get("material_path") or doc_meta.get("input_json") or "",
            "input_sha256": doc_meta.get("actual_sha256"),
            "input_sha256_verified": doc_meta.get("sha256_verified"),
            "extraction_source": extracted.get("extraction_source", ""),
            "readonly_context_sha256": sha256_text(str(readonly_hashes)),
            "audit_summary": {
                "total_flags": sum(len(p["fidelity_checklist"]["audit_flags"]) for p in passages),
                "critical_flags": sum(
                    1
                    for p in passages
                    for f in p["fidelity_checklist"]["audit_flags"]
                    if f["severity"] == "critical"
                ),
                "warning_flags": sum(
                    1
                    for p in passages
                    for f in p["fidelity_checklist"]["audit_flags"]
                    if f["severity"] == "warning"
                ),
            },
        },
        "status": status,
        "uncertainties": dedup_uncertainties,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic fidelity audit on rewritten passages.")
    parser.add_argument("--extracted", required=True, help="Path to extracted_case.json.")
    parser.add_argument("--rewrites", required=True, help="Path to rewrites JSON (mapping E01..En -> replacement_text).")
    parser.add_argument("--out", required=True, help="Output result.json path.")
    parser.add_argument("--rules", default=None, help="Optional custom rewrite_rules.json path.")
    parser.add_argument("--language", default="auto", choices=["auto", "zh", "en"], help="Language override.")
    parser.add_argument("--locked-ids", default="", help="Comma-separated target IDs strictly locked.")
    parser.add_argument("--expected-targets", default="", help="Comma-separated expected target IDs (e.g. E01,E02,...,E08).")
    args = parser.parse_args(argv)

    try:
        extracted = load_json_utf8(Path(args.extracted))
        rewrites = load_json_utf8(Path(args.rewrites))
        rules = load_rules(Path(args.rules) if args.rules else None)
        locked_ids = {x.strip() for x in args.locked_ids.split(",") if x.strip()}
        expected = [x.strip() for x in args.expected_targets.split(",") if x.strip()] or None
        result = build_audited_result(
            extracted=extracted,
            rewrites_payload=rewrites,
            rules=rules,
            language=args.language,
            locked_ids=locked_ids,
            expected_targets=expected,
        )
        write_json_utf8(Path(args.out), result)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
