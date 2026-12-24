#!/usr/bin/env python3
"""Nanopublication builder, verifier, quality auditor, and Harbor result assembler.

Normalizes agent-authored draft nanopublications against references/relation_vocabulary.json,
verifies verbatim evidence_quote substrings against prepared_case.json units, runs deterministic
atomicity/sufficiency/polarity/attribution/conflict audits, dynamically populates all
output_contract fields in /app/output/result.json, and calls validate_output.py.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    VALID_CONFIDENCE,
    VALID_EVIDENCE_TYPES,
    VALID_STATUSES,
    extract_contract_fields,
    extract_numbers,
    load_json,
    load_vocabulary,
    normalize_alnum_space,
    normalize_predicate,
    normalize_ws,
    save_json,
    stable_hash,
    tokenize_terms,
)
from validate_output import validate_result  # noqa: E402

NEGATION_RE = re.compile(
    r"\b(?:not|no|never|neither|nor|none|without|lack(?:s|ed|ing)?|fail(?:s|ed)?\s+to|"
    r"did\s+not|does\s+not|do\s+not|cannot|unable\s+to|no\s+significant)\b|(?:未|无|不|没有|未能)",
    re.IGNORECASE,
)
CITATION_MARKER_RE = re.compile(
    r"\b(?:et\s+al\.|previously\s+(?:reported|shown|found)|prior\s+(?:work|stud(?:y|ies))|"
    r"earlier\s+(?:report|stud(?:y|ies)))\b",
    re.IGNORECASE,
)
HEDGING_MARKER_RE = re.compile(
    r"\b(?:may|might|could|speculate|hypothesize|tentative|possibly)\b|(?:可能|推测|假设|或许)",
    re.IGNORECASE,
)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\u4e00-\u9fff])")


def _extract_raw_items(draft: Any) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Accept flexible draft_nanopubs.json layouts without blocking the agent."""
    if not isinstance(draft, dict):
        if isinstance(draft, list):
            return [x for x in draft if isinstance(x, dict)], {}
        return [], {}
    items: List[Dict[str, Any]] = []
    for key in ("nanopublications", "assertions", "claims", "items"):
        val = draft.get(key)
        if isinstance(val, list):
            items = [x for x in val if isinstance(x, dict)]
            break
    return items, draft


def _verify_quote_against_units(
    quote: str,
    target_source_id: Optional[str],
    target_pid: Optional[str],
    units: List[Dict[str, Any]],
) -> Tuple[str, Optional[Dict[str, Any]], Optional[List[int]]]:
    """Verify quote verbatim in (source_id, paragraph_id), recovering exact unit if shifted."""
    q_clean = normalize_ws(quote)
    if not q_clean or q_clean == "not_reported":
        return "skipped_non_text", None, None

    def match_in_unit(u: Dict[str, Any]) -> Tuple[Optional[str], Optional[List[int]]]:
        utext = u.get("text", "")
        idx = utext.find(quote.strip())
        if idx >= 0:
            return "exact_match", [idx, idx + len(quote.strip())]
        u_ws = normalize_ws(utext)
        idx_ws = u_ws.find(q_clean)
        if idx_ws >= 0:
            return "normalized_match", [idx_ws, idx_ws + len(q_clean)]
        u_al = normalize_alnum_space(utext)
        q_al = normalize_alnum_space(quote)
        idx_al = u_al.find(q_al)
        if idx_al >= 0:
            return "normalized_match", [idx_al, idx_al + len(q_al)]
        return None, None

    # 1. Exact target (source_id, paragraph_id)
    for u in units:
        if target_source_id and u.get("source_id") != target_source_id:
            continue
        if target_pid and u.get("paragraph_id") != target_pid and u.get("unit_id") != target_pid:
            continue
        kind, span = match_in_unit(u)
        if kind:
            return kind, u, span

    # 2. Same source_id, any unit (recover shifted locator)
    if target_source_id:
        for u in units:
            if u.get("source_id") != target_source_id:
                continue
            kind, span = match_in_unit(u)
            if kind:
                return "anchor_recovered", u, span

    # 3. Any source
    for u in units:
        kind, span = match_in_unit(u)
        if kind:
            return "anchor_recovered", u, span

    return "not_found", None, None


def _audit_single_nanopub(
    np_obj: Dict[str, Any],
    vocab: Dict[str, Any],
    quote_status: str,
    locator_shifted: bool,
) -> Dict[str, Any]:
    """Run deterministic atomicity, sufficiency, polarity, attribution, and provenance checks."""
    errors: List[str] = []
    warnings: List[str] = []
    assertion = np_obj["assertion"]
    prov = np_obj["provenance"]
    pubinfo = np_obj["pubinfo"]

    stmt = assertion["statement"]
    quote = prov["evidence_quote"]
    ev_type = prov["evidence_type"]
    pred = assertion["predicate"]
    pred_info = vocab.get("predicates", {}).get(pred, {})
    rules = vocab.get("atomicity_rules", {})

    # 1. Grounding check
    if ev_type != "unreported_or_unverifiable" and quote_status == "not_found":
        errors.append("evidence_not_found")
    if locator_shifted:
        warnings.append("locator_realigned_to_matched_unit")

    # 2. Atomicity check
    max_stmt = int(rules.get("max_recommended_statement_chars", 260))
    sents = [s for s in SENTENCE_SPLIT_RE.split(stmt) if s.strip()]
    if len(sents) > 1:
        warnings.append("multi_sentence_assertion_split_recommended")
    if len(stmt) > max_stmt:
        warnings.append("overbroad_assertion_length")
    for cue in rules.get("compound_split_cues", []):
        if cue.lower() in stmt.lower():
            warnings.append("compound_clause_cue_detected")
            break

    # 3. Minimal sufficiency & numeric consistency
    max_quote = int(rules.get("max_recommended_quote_chars", 650))
    if len(quote) > max_quote:
        warnings.append("evidence_quote_too_broad")
    if quote_status not in ("not_found", "skipped_non_text") and ev_type != "unreported_or_unverifiable":
        a_terms = set(tokenize_terms(f"{assertion['subject']} {assertion['object']} {stmt}"))
        q_terms = set(tokenize_terms(quote))
        overlap = len(a_terms & q_terms)
        if a_terms and overlap == 0:
            warnings.append("low_lexical_overlap_between_assertion_and_quote")
        a_nums = extract_numbers(f"{stmt} {assertion.get('quantitative_value', '')}")
        q_nums = set(extract_numbers(quote))
        missing_nums = [n for n in a_nums if n not in q_nums and n.rstrip("%") not in q_nums]
        if missing_nums and ev_type in ("direct_finding", "table_or_figure_data"):
            warnings.append(f"numeric_values_not_in_quote:{','.join(missing_nums[:4])}")

    # 4. Polarity & negation consistency
    if quote_status not in ("not_found", "skipped_non_text"):
        q_neg = bool(NEGATION_RE.search(quote))
        s_neg = bool(NEGATION_RE.search(stmt))
        pred_pol = pred_info.get("polarity", "neutral")
        if q_neg and not s_neg and pred_pol == "positive":
            errors.append("polarity_conflict_negated_quote_with_positive_assertion")

    # 5. Attribution & confidence honesty
    if ev_type == "direct_finding" and CITATION_MARKER_RE.search(quote):
        warnings.append("possible_cited_prior_work_mislabeled_as_direct")
    if ev_type == "direct_finding" and prov["confidence"] == "high" and HEDGING_MARKER_RE.search(quote):
        warnings.append("hedged_evidence_marked_high_confidence")

    # 6. Provenance completeness
    if pubinfo.get("title") == "not_reported" and pubinfo.get("doi") == "not_reported":
        warnings.append("minimal_bibliographic_metadata")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def _detect_cross_assertion_conflicts(nanopubs: List[Dict[str, Any]], vocab: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Identify opposing predicates on matched (subject, object) pairs without collapsing claims."""
    preds_map = vocab.get("predicates", {})
    by_pair: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for np_obj in nanopubs:
        a = np_obj["assertion"]
        key = (normalize_alnum_space(a["subject"]), normalize_alnum_space(a["object"]))
        by_pair.setdefault(key, []).append(np_obj)

    conflicts: List[Dict[str, Any]] = []
    for (subj, obj), group in by_pair.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                p1 = group[i]["assertion"]["predicate"]
                p2 = group[j]["assertion"]["predicate"]
                opp1 = preds_map.get(p1, {}).get("opposite")
                if opp1 == p2 or (p1 == "supports" and p2 == "contradicts") or (p2 == "supports" and p1 == "contradicts"):
                    conflicts.append(
                        {
                            "conflict_type": "opposing_predicates",
                            "subject": group[i]["assertion"]["subject"],
                            "object": group[i]["assertion"]["object"],
                            "nanopub_a": group[i]["nanopub_id"],
                            "predicate_a": p1,
                            "source_a": group[i]["pubinfo"]["source_id"],
                            "nanopub_b": group[j]["nanopub_id"],
                            "predicate_b": p2,
                            "source_b": group[j]["pubinfo"]["source_id"],
                            "resolution": "Preserved both assertions separately with source/condition provenance.",
                        }
                    )
    return conflicts


def build_nanopublications(
    case_path: Path,
    prepared_path: Path,
    draft_path: Optional[Path],
    out_dir: Path,
    overrides_path: Optional[Path] = None,
    skill_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build verified Nanopublications, run quality audit, assemble result.json, and validate."""
    out_dir.mkdir(parents=True, exist_ok=True)
    case_data = load_json(case_path) if case_path.exists() else {}
    if not isinstance(case_data, dict):
        case_data = {}
    prepared = load_json(prepared_path) if prepared_path.exists() else {}
    vocab = load_vocabulary(skill_root)

    case_id = str(case_data.get("case_id") or case_data.get("id") or prepared.get("case_id") or "unknown_case")
    sources_list = prepared.get("sources", [])
    sources_by_id = {s["source_id"]: s for s in sources_list if isinstance(s, dict) and "source_id" in s}
    units = prepared.get("units", [])

    draft_raw: Any = {}
    if draft_path and draft_path.exists():
        draft_raw = load_json(draft_path)
    raw_items, draft_meta = _extract_raw_items(draft_raw)

    overrides: Dict[str, Any] = {}
    if overrides_path and overrides_path.exists():
        ov = load_json(overrides_path)
        if isinstance(ov, dict):
            overrides = ov

    nanopubs: List[Dict[str, Any]] = []
    seen_dedup: Dict[str, int] = {}
    uncertainty: List[Dict[str, Any]] = list(prepared.get("uncertainty", []))
    for extra_u in (draft_meta.get("uncertainty") or []):
        if isinstance(extra_u, dict):
            uncertainty.append(extra_u)

    for idx, item in enumerate(raw_items, start=1):
        a_in = item.get("assertion") if isinstance(item.get("assertion"), dict) else item
        p_in = item.get("provenance") if isinstance(item.get("provenance"), dict) else item
        loc_in = p_in.get("locator") if isinstance(p_in.get("locator"), dict) else (item.get("locator") if isinstance(item.get("locator"), dict) else {})
        pub_in = item.get("pubinfo") if isinstance(item.get("pubinfo"), dict) else {}

        stmt = normalize_ws(str(a_in.get("statement") or a_in.get("claim") or a_in.get("text") or ""))
        subj = normalize_ws(str(a_in.get("subject") or "not_reported"))
        raw_pred = str(a_in.get("predicate") or a_in.get("relation") or "has_property")
        canon_pred, orig_pred = normalize_predicate(raw_pred, vocab)
        obj = normalize_ws(str(a_in.get("object") or "not_reported"))
        cond = normalize_ws(str(a_in.get("conditions") or a_in.get("condition") or "not_reported"))
        scope = normalize_ws(str(a_in.get("scope") or "unspecified_in_source"))
        qval = a_in.get("quantitative_value")

        ev_type = str(p_in.get("evidence_type") or "direct_finding")
        if ev_type not in VALID_EVIDENCE_TYPES:
            ev_type = "direct_finding"
        quote = str(p_in.get("evidence_quote") or p_in.get("quote") or item.get("quote") or "not_reported")

        req_sid = loc_in.get("source_id") or p_in.get("source_id") or pub_in.get("source_id")
        if not req_sid and len(sources_list) == 1:
            req_sid = sources_list[0]["source_id"]
        req_pid = loc_in.get("paragraph_id") or loc_in.get("unit_id") or p_in.get("paragraph_id")

        q_status, matched_unit, span = _verify_quote_against_units(quote, req_sid, req_pid, units)
        locator_shifted = False
        if matched_unit is not None:
            true_sid = matched_unit["source_id"]
            true_pid = matched_unit["paragraph_id"]
            locator_shifted = bool((req_sid and true_sid != req_sid) or (req_pid and true_pid != req_pid))
            locator = {
                "source_id": true_sid,
                "page": matched_unit.get("page"),
                "paragraph_id": true_pid,
                "section": matched_unit.get("section") or loc_in.get("section") or "not_reported",
                "table_or_figure": loc_in.get("table_or_figure") or matched_unit.get("table_or_figure"),
                "char_span": span,
            }
            if q_status in ("normalized_match", "anchor_recovered") and span:
                # Preserve exact verbatim slice when matched in unit text
                utext = matched_unit["text"]
                if q_status == "normalized_match" and span[1] <= len(utext) and normalize_ws(utext[span[0]:span[1]]) == normalize_ws(quote):
                    quote = utext[span[0]:span[1]]
        else:
            locator = {
                "source_id": str(req_sid or "not_reported"),
                "page": loc_in.get("page"),
                "paragraph_id": str(req_pid or "not_reported"),
                "section": str(loc_in.get("section") or "not_reported"),
                "table_or_figure": loc_in.get("table_or_figure"),
                "char_span": None,
            }

        conf = str(p_in.get("confidence") or ("undetermined" if q_status == "not_found" or ev_type == "unreported_or_unverifiable" else "medium"))
        if conf not in VALID_CONFIDENCE:
            conf = "medium"
        if q_status == "not_found" and ev_type != "unreported_or_unverifiable":
            conf = "undetermined"
        conf_basis = normalize_ws(
            str(
                p_in.get("confidence_basis")
                or f"evidence_type={ev_type}; quote_verification={q_status}"
            )
        )

        # Authenticated per-source metadata (never copied across distinct sources)
        src_meta = sources_by_id.get(locator["source_id"], {}).get("metadata", {})
        pubinfo = {
            "source_id": locator["source_id"],
            "title": pub_in.get("title") if pub_in.get("title") and pub_in.get("title") != "not_reported" else src_meta.get("title", "not_reported"),
            "authors": pub_in.get("authors") if isinstance(pub_in.get("authors"), list) and pub_in.get("authors") else src_meta.get("authors", ["not_reported"]),
            "year": pub_in.get("year") if pub_in.get("year") and pub_in.get("year") != "not_reported" else src_meta.get("year", "not_reported"),
            "doi": pub_in.get("doi") if pub_in.get("doi") and pub_in.get("doi") != "not_reported" else src_meta.get("doi", "not_reported"),
            "version": pub_in.get("version") if pub_in.get("version") and pub_in.get("version") != "not_reported" else src_meta.get("version", "not_reported"),
            "created_by": "nanopub-evidence-grounder",
        }

        dedup_key = f"{normalize_alnum_space(subj)}|{canon_pred}|{normalize_alnum_space(obj)}|{normalize_alnum_space(cond)}|{locator['source_id']}"
        if dedup_key in seen_dedup:
            # Merge duplicate locator reference onto first occurrence and skip duplicate
            first_idx = seen_dedup[dedup_key]
            nanopubs[first_idx]["audit"]["warnings"].append(f"merged_duplicate_item_{idx}")
            continue

        assert_id = "assert:" + stable_hash(f"{stmt}|{subj}|{canon_pred}|{obj}|{cond}")
        np_id = "np:" + stable_hash(f"{assert_id}|{locator['source_id']}|{locator['paragraph_id']}")

        np_obj: Dict[str, Any] = {
            "nanopub_id": np_id,
            "assertion": {
                "assertion_id": assert_id,
                "statement": stmt or "not_reported",
                "subject": subj,
                "predicate": canon_pred,
                "predicate_raw": orig_pred,
                "object": obj,
                "conditions": cond,
                "scope": scope,
                "quantitative_value": qval if qval is not None else "not_reported",
            },
            "provenance": {
                "evidence_type": ev_type,
                "evidence_quote": quote,
                "quote_verification": q_status,
                "locator": locator,
                "confidence": conf,
                "confidence_basis": conf_basis,
            },
            "pubinfo": pubinfo,
        }
        audit_info = _audit_single_nanopub(np_obj, vocab, q_status, locator_shifted)
        np_obj["audit"] = audit_info

        if not audit_info["passed"]:
            uncertainty.append(
                {
                    "code": audit_info["errors"][0],
                    "location": f"{np_id} ({locator['source_id']}:{locator['paragraph_id']})",
                    "reason": f"Assertion failed strict audit: {', '.join(audit_info['errors'])}.",
                    "takeover_action": "Verify or replace evidence_quote directly from prepared_text.md.",
                }
            )

        seen_dedup[dedup_key] = len(nanopubs)
        nanopubs.append(np_obj)

    conflicts = _detect_cross_assertion_conflicts(nanopubs, vocab)
    for extra_c in (draft_meta.get("conflicts") or []):
        if isinstance(extra_c, dict):
            conflicts.append(extra_c)

    verified_count = sum(1 for n in nanopubs if n["audit"]["passed"] and n["provenance"]["quote_verification"] != "not_found")
    error_count = sum(len(n["audit"]["errors"]) for n in nanopubs)
    warning_count = sum(len(n["audit"]["warnings"]) for n in nanopubs)

    quality_audit = {
        "total_nanopublications": len(nanopubs),
        "verified_passed_count": verified_count,
        "error_count": error_count,
        "warning_count": warning_count,
        "conflict_count": len(conflicts),
        "atomicity_warnings": sum(
            1
            for n in nanopubs
            for w in n["audit"]["warnings"]
            if "split" in w or "overbroad" in w or "compound" in w
        ),
        "attribution_warnings": sum(
            1 for n in nanopubs for w in n["audit"]["warnings"] if "cited" in w or "hedged" in w
        ),
    }

    # Honest status derivation
    prep_status = prepared.get("status", "ready")
    req_status = overrides.get("status") or draft_meta.get("status")
    if prep_status in ("failed", "refused") and not nanopubs:
        status = prep_status
        status_reason = f"Input preparation reported {prep_status}; no fabricated assertions emitted."
    elif req_status in VALID_STATUSES:
        status = req_status
        status_reason = str(
            overrides.get("status_reason")
            or draft_meta.get("status_reason")
            or f"Processed {len(nanopubs)} nanopublications ({verified_count} passed strict grounding)."
        )
        if status == "completed" and (error_count > 0 or prep_status == "partial" or any(s.get("source_status") in ("scanned_no_text_layer", "failed", "refused") for s in sources_list)):
            status = "partial"
            status_reason += " Downgraded from completed to partial due to grounding errors or incomplete source layers."
    else:
        if not nanopubs:
            status = "cannot_determine"
            status_reason = "No verified nanopublications were produced from the available inputs."
        elif error_count > 0 or prep_status == "partial":
            status = "partial"
            status_reason = f"Produced {len(nanopubs)} nanopublications with {error_count} audit errors and {len(uncertainty)} uncertainty items."
        else:
            status = "completed"
            status_reason = f"Produced and verified {len(nanopubs)} atomic nanopublications across {len(sources_list)} source(s)."

    answers = overrides.get("answers") or draft_meta.get("answers") or []
    summary = (
        overrides.get("summary")
        or draft_meta.get("summary")
        or f"Extracted {len(nanopubs)} atomic nanopublications ({verified_count} passed strict verbatim verification, {len(conflicts)} conflict(s), {len(uncertainty)} uncertainty note(s))."
    )
    now_iso = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    change_records = [
        {
            "timestamp": now_iso,
            "stage": "prepare_and_build_nanopubs",
            "action": f"Built {len(nanopubs)} nanopublications, verified quotes, ran quality audit, assembled result.json.",
        }
    ]

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "nanopublications": nanopubs,
        "answers": answers,
        "conflicts": conflicts,
        "quality_audit": quality_audit,
        "sources": sources_list,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "summary": summary,
    }

    # Apply explicit custom fields from draft_meta (non-core) and overrides
    protected_core = {
        "case_id",
        "nanopublications",
        "assertions",
        "claims",
        "items",
        "status",
        "status_reason",
        "uncertainty",
        "conflicts",
        "sources",
        "quality_audit",
        "change_records",
    }
    for k, v in draft_meta.items():
        if k not in protected_core and v is not None:
            result[k] = v
    for k, v in overrides.items():
        if k not in ("case_id", "status", "status_reason") and v is not None:
            result[k] = v

    # Dynamically guarantee EVERY output_contract key in case.json exists and is non-null
    contract_fields = extract_contract_fields(case_data)
    alias_fallbacks: Dict[str, Any] = {
        "assertions": nanopubs,
        "claims": nanopubs,
        "results": nanopubs,
        "evidence": [
            {
                "nanopub_id": n["nanopub_id"],
                "evidence_quote": n["provenance"]["evidence_quote"],
                "locator": n["provenance"]["locator"],
            }
            for n in nanopubs
        ],
        "provenance": [n["provenance"] for n in nanopubs],
        "metadata": [s.get("metadata", {}) for s in sources_list],
        "audit": quality_audit,
        "qa_results": answers,
        "answer": answers if answers else summary,
        "notes": summary,
    }
    for key in contract_fields:
        if key not in result or result[key] is None:
            if key in alias_fallbacks:
                result[key] = alias_fallbacks[key]
            else:
                result[key] = "not_reported"

    # Write machine-readable deliverables
    save_json(out_dir / "nanopublications.json", {"case_id": case_id, "nanopublications": nanopubs, "conflicts": conflicts})
    save_json(out_dir / "result.json", result)

    # Write concise human-reviewable audit report
    md_lines = [
        f"# Nanopublication Audit Report: {case_id}",
        f"- **Status**: `{status}` — {status_reason}",
        f"- **Nanopublications**: {len(nanopubs)} total, {verified_count} verified",
        f"- **Audit**: {error_count} error(s), {warning_count} warning(s), {len(conflicts)} conflict(s)",
        "",
        "## Nanopublications",
    ]
    for n in nanopubs:
        a = n["assertion"]
        p = n["provenance"]
        loc = p["locator"]
        md_lines.append(
            f"- **{n['nanopub_id']}** (`{p['quote_verification']}`, passed={n['audit']['passed']}): "
            f"[{a['subject']}] --*{a['predicate']}*--> [{a['object']}] (conditions: {a['conditions']}) | "
            f"loc=`{loc['source_id']}:{loc['paragraph_id']}` page={loc.get('page')}"
        )
    (out_dir / "audit_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Run independent validator
    val_report = validate_result(case_path, out_dir / "result.json")
    save_json(out_dir / "validation_report.json", val_report)
    return val_report


def main() -> int:
    parser = argparse.ArgumentParser(description="Build, verify, audit, and export Nanopublication result.json.")
    parser.add_argument("--case", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--prepared", default="/app/work/prepared_case.json", help="Path to prepared_case.json")
    parser.add_argument("--draft", default=None, help="Optional path to agent-authored draft_nanopubs.json")
    parser.add_argument("--overrides", default=None, help="Optional path to overrides JSON")
    parser.add_argument("--out-dir", default="/app/output", help="Output directory for result.json and artifacts")
    args = parser.parse_args()

    report = build_nanopublications(
        case_path=Path(args.case),
        prepared_path=Path(args.prepared),
        draft_path=Path(args.draft) if args.draft else None,
        out_dir=Path(args.out_dir),
        overrides_path=Path(args.overrides) if args.overrides else None,
    )
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report.get("valid") else 1


if __name__ == "__main__":
    raise SystemExit(main())
