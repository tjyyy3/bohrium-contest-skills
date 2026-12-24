"""Stage 4: Multi-axis deterministic fidelity auditor and Human Review Checklist generator."""

from __future__ import annotations

import argparse
import collections
import json
import re
from typing import Any

from common import (
    MASK_TOKEN_RE,
    UNCERTAINTY_TAGS,
    cjk_char_count,
    extract_protected_inventory,
    latin_word_count,
    read_json_utf8,
    write_json_utf8,
    write_text_utf8,
)
from glossary_engine import audit_glossary_consistency

# Logic / epistemic cue dictionaries for EN -> ZH audit
EN_NEGATION_RE = re.compile(
    r"\b(?:not|never|neither|nor|without|cannot|can't|failed\s+to|unable\s+to|lack\s+of|absence\s+of|"
    r"no\s+(?:significant|evidence|difference|effect|correlation|improvement|change|longer|more|statistically)|"
    r"non-significant|insignificant|unlikely|negligible)\b",
    re.IGNORECASE,
)
ZH_NEGATION_RE = re.compile(r"(?:不|未|无|非|没|绝不|既不|缺乏|缺少|未能|无法|并非|不再|几乎没有|可忽略|显著性差异不存在)")

EN_QUALIFIER_RULES = [
    (re.compile(r"\b(?:only\s+if|only\s+when|solely|exclusively)\b", re.IGNORECASE), re.compile(r"(?:仅当|只有|仅在|仅|只|专门|唯独)"), "restrictive_only"),
    (re.compile(r"\bunless\b", re.IGNORECASE), re.compile(r"(?:除非|如果不|若非)"), "conditional_unless"),
    (re.compile(r"\bat\s+least\b", re.IGNORECASE), re.compile(r"(?:至少|不少于|不低于|≥|>=)"), "bound_at_least"),
    (re.compile(r"\bat\s+most\b", re.IGNORECASE), re.compile(r"(?:至多|最多|不超过|不高于|≤|<=)"), "bound_at_most"),
    (re.compile(r"\brespectively\b", re.IGNORECASE), re.compile(r"(?:分别|依次|对应)"), "ordering_respectively"),
]

EN_CONCESSIVE_RE = re.compile(r"\b(?:although|though|however|whereas|nevertheless|nonetheless|despite|in\s+contrast)\b", re.IGNORECASE)
ZH_CONCESSIVE_RE = re.compile(r"(?:尽管|虽然|虽|然而|但是|但|而|相比之下|与之相反|不过|即便|即使)")

EN_HEDGING_RE = re.compile(r"\b(?:may|might|could|suggests?|appears?\s+to|potentially|tentatively|plausibly|likely)\b", re.IGNORECASE)
ZH_OVERCLAIM_RE = re.compile(r"(?:绝对证明|必然证明|彻底证实|毫无疑问地证明|完全证实)")
ZH_HEDGING_RE = re.compile(r"(?:可能|或许|也许|表明|提示|暗示|似乎|有望|潜在|倾向于|大致|推测|初步)")


def _extract_cite_numbers_or_keys(citations: list[str]) -> list[str]:
    """Normalize citations so '[1, 2]' and '[1,2]' compare identically."""
    out: list[str] = []
    for c in citations:
        norm = re.sub(r"\s+", "", c).replace("–", "-").replace("—", "-")
        out.append(norm)
    return out


def _multiset_missing(src_items: list[str], tgt_items: list[str]) -> list[str]:
    """Return items present in source multiset more times than in target multiset."""
    sc = collections.Counter(src_items)
    tc = collections.Counter(tgt_items)
    missing: list[str] = []
    for item, cnt in sc.items():
        diff = cnt - tc.get(item, 0)
        if diff > 0:
            missing.extend([item] * diff)
    return missing


def _audit_single_segment(seg: dict[str, Any], target_language: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Run deterministic fidelity checks on one aligned segment."""
    issues: list[dict[str, Any]] = []
    counters = {
        "num_total": 0,
        "num_matched": 0,
        "formula_total": 0,
        "formula_matched": 0,
        "cite_total": 0,
        "cite_matched": 0,
        "logic_total": 0,
        "logic_matched": 0,
    }
    sid = seg["seg_id"]
    src = seg.get("source_text", "")
    tgt = seg.get("target_text", "")
    btype = seg.get("block_type", "paragraph")

    if btype == "unreadable_page":
        if "[UNREADABLE_SCAN]" not in tgt:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "code": "UNREADABLE_NOT_TAGGED",
                    "seg_id": sid,
                    "message": "Unreadable scanned page was not explicitly marked with [UNREADABLE_SCAN].",
                    "suggestion": "Insert [UNREADABLE_SCAN] marker instead of fabricating or leaving silent gap.",
                }
            )
        return issues, counters

    # 1. Empty / missing translation
    if not tgt.strip():
        issues.append(
            {
                "severity": "CRITICAL",
                "code": "SEGMENT_UNTRANSLATED",
                "seg_id": sid,
                "message": f"In-scope segment {sid} ({btype}) has an empty translation.",
                "suggestion": f"Translate segment {sid} completely and align it back to source.",
            }
        )
        return issues, counters

    # 2. Unrestored internal mask tokens
    leaked_masks = MASK_TOKEN_RE.findall(tgt)
    if leaked_masks:
        issues.append(
            {
                "severity": "CRITICAL",
                "code": "UNRESTORED_MASK_TOKEN",
                "seg_id": sid,
                "message": f"Internal placeholder token(s) leaked into final translation: {leaked_masks}",
                "suggestion": "Run align_render.py token restoration or replace placeholders with exact source math/citations.",
            }
        )

    # Extract inventories from both source and target
    src_inv = seg.get("protected_inventory") or extract_protected_inventory(src)
    tgt_inv = extract_protected_inventory(tgt)

    # 3. Formula & symbol parity
    src_formulas = [re.sub(r"\s+", "", f) for f in (src_inv.get("display_math", []) + src_inv.get("inline_math", []))]
    tgt_formulas = [re.sub(r"\s+", "", f) for f in (tgt_inv.get("display_math", []) + tgt_inv.get("inline_math", []))]
    counters["formula_total"] += len(src_formulas)
    missing_formulas = _multiset_missing(src_formulas, tgt_formulas)
    counters["formula_matched"] += len(src_formulas) - len(missing_formulas)
    if missing_formulas:
        issues.append(
            {
                "severity": "CRITICAL",
                "code": "FORMULA_MISMATCH",
                "seg_id": sid,
                "missing": missing_formulas,
                "message": f"Formula(s) missing or altered in translation: {missing_formulas}",
                "suggestion": "Restore exact LaTeX/math expression verbatim from source segment.",
            }
        )

    # Special scientific symbols (e.g., ±, ≤, ≥, °C)
    missing_syms = [s for s in src_inv.get("symbols", []) if s not in tgt]
    # Allow °C <-> ℃ equivalence
    missing_syms = [s for s in missing_syms if not (s == "°C" and "℃" in tgt) and not (s == "℃" and "°C" in tgt)]
    if missing_syms:
        issues.append(
            {
                "severity": "MAJOR",
                "code": "SYMBOL_MISSING",
                "seg_id": sid,
                "missing": missing_syms,
                "message": f"Scientific symbol(s) present in source but absent in translation: {missing_syms}",
                "suggestion": "Verify whether symbol was converted to prose or accidentally dropped.",
            }
        )

    # 4. Citation & cross-reference parity
    src_cites = _extract_cite_numbers_or_keys(src_inv.get("citations", []))
    tgt_cites = _extract_cite_numbers_or_keys(tgt_inv.get("citations", []))
    counters["cite_total"] += len(src_cites)
    missing_cites = _multiset_missing(src_cites, tgt_cites)
    counters["cite_matched"] += len(src_cites) - len(missing_cites)
    if missing_cites:
        issues.append(
            {
                "severity": "CRITICAL",
                "code": "CITATION_MISSING_OR_ALTERED",
                "seg_id": sid,
                "missing": missing_cites,
                "message": f"Citation marker(s) missing or modified in translation: {missing_cites}",
                "suggestion": "Preserve exact citation numbers/keys verbatim from source.",
            }
        )

    for xref in src_inv.get("cross_refs", []):
        ref_num = xref["num"]
        counters["cite_total"] += 1
        if re.search(rf"(?<![0-9A-Za-z]){re.escape(ref_num)}(?![0-9A-Za-z])", tgt):
            counters["cite_matched"] += 1
        else:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "code": "CROSS_REF_NUMBER_MISSING",
                    "seg_id": sid,
                    "missing": [xref["raw"]],
                    "message": f"Cross-reference '{xref['raw']}' (index {ref_num}) not found in translation.",
                    "suggestion": f"Ensure localized reference retains exact index '{ref_num}' (e.g., 图 {ref_num} / 表 {ref_num} / 式 ({ref_num})).",
                }
            )

    # 5. Numeric & unit parity
    src_nums = src_inv.get("numbers", [])
    tgt_nums = tgt_inv.get("numbers", [])
    counters["num_total"] += len(src_nums)
    missing_nums = _multiset_missing(src_nums, tgt_nums)
    counters["num_matched"] += len(src_nums) - len(missing_nums)
    if missing_nums:
        issues.append(
            {
                "severity": "CRITICAL",
                "code": "NUMERIC_MISMATCH",
                "seg_id": sid,
                "missing": missing_nums,
                "message": f"Numeric value(s) missing or altered in translation: {missing_nums}",
                "suggestion": "Verify every figure, decimal, exponent, sign, and percentage matches the source verbatim.",
            }
        )

    missing_units = [u for u in src_inv.get("units", []) if u not in tgt]
    # Tolerate μ vs u and °C vs ℃ normalization
    filtered_missing_units = []
    for u in missing_units:
        alt1 = u.replace("μ", "u")
        alt2 = u.replace("u", "μ")
        if u == "°C" and "℃" in tgt:
            continue
        if u == "℃" and "°C" in tgt:
            continue
        if alt1 in tgt or alt2 in tgt:
            continue
        filtered_missing_units.append(u)
    if filtered_missing_units:
        issues.append(
            {
                "severity": "MAJOR",
                "code": "UNIT_MISSING_OR_ALTERED",
                "seg_id": sid,
                "missing": filtered_missing_units,
                "message": f"Measurement unit(s) missing or altered: {filtered_missing_units}",
                "suggestion": "Preserve exact SI/domain measurement units without changing magnitude prefixes.",
            }
        )

    # 6. Length / truncation & untranslated prose checks (skip references, equation blocks, headings)
    if btype in {"paragraph", "abstract", "figure_caption", "table_caption"} and target_language == "zh":
        # Remove formulas/URLs/citations before measuring prose ratio
        prose_src = re.sub(r"\$\$.+?\$\$|\$[^$\n]+\$|https?://\S+|\[\d+(?:[-–—,]\d+)*\]", "", src)
        prose_tgt = re.sub(r"\$\$.+?\$\$|\$[^$\n]+\$|https?://\S+|\[\d+(?:[-–—,]\d+)*\]", "", tgt)
        src_lat = latin_word_count(prose_src)
        tgt_cjk = cjk_char_count(prose_tgt)
        tgt_lat = latin_word_count(prose_tgt)

        if src_lat >= 20:
            # Typical EN->ZH yields roughly 1.2 to 2.8 CJK chars per English word
            if tgt_cjk == 0 and tgt_lat >= 15 and "[MIXED_LANGUAGE_KEEP]" not in tgt:
                issues.append(
                    {
                        "severity": "CRITICAL",
                        "code": "UNTRANSLATED_ENGLISH_PROSE",
                        "seg_id": sid,
                        "message": f"Target segment appears untranslated (0 CJK chars vs {src_lat} source English words).",
                        "suggestion": "Translate English prose into target Chinese while retaining locked technical terms and formulas.",
                    }
                )
            elif tgt_cjk < src_lat * 0.55:
                issues.append(
                    {
                        "severity": "MAJOR",
                        "code": "SUSPECTED_TRUNCATION_OR_SUMMARY",
                        "seg_id": sid,
                        "message": f"Translation appears overly compressed ({tgt_cjk} CJK chars for {src_lat} English words); check for omitted clauses or gist-only summarizing.",
                        "suggestion": "Verify sentence-by-sentence completeness against source text.",
                    }
                )
            elif tgt_lat > src_lat * 0.7 and tgt_cjk < src_lat * 1.1:
                issues.append(
                    {
                        "severity": "MINOR",
                        "code": "HIGH_UNTRANSLATED_LATIN_RATIO",
                        "seg_id": sid,
                        "message": f"High proportion of English words ({tgt_lat}) remains in Chinese translation.",
                        "suggestion": "Confirm whether retained English tokens are intentional acronyms/proper nouns/code.",
                    }
                )

        # 7. Negation, qualifier, concessive, and hedging logic-cue audit (EN -> ZH)
        if EN_NEGATION_RE.search(prose_src):
            counters["logic_total"] += 1
            if ZH_NEGATION_RE.search(prose_tgt):
                counters["logic_matched"] += 1
            else:
                issues.append(
                    {
                        "severity": "CRITICAL",
                        "code": "NEGATION_CUE_MISSING",
                        "seg_id": sid,
                        "message": "Source contains an explicit negation cue (e.g. not/no significant/without/failed to), but no Chinese negation cue was detected in translation.",
                        "suggestion": "Inspect immediately for polarity inversion (positive vs. negative claim).",
                    }
                )

        for en_pat, zh_pat, qname in EN_QUALIFIER_RULES:
            if en_pat.search(prose_src):
                counters["logic_total"] += 1
                if zh_pat.search(prose_tgt):
                    counters["logic_matched"] += 1
                else:
                    issues.append(
                        {
                            "severity": "MAJOR",
                            "code": f"QUALIFIER_MISSING_{qname.upper()}",
                            "seg_id": sid,
                            "message": f"Source contains restrictive/ordering qualifier ({qname}), but expected Chinese counterpart was not detected.",
                            "suggestion": "Verify boundary condition, scope restriction, or 'respectively' ordering is preserved.",
                        }
                    )

        if EN_CONCESSIVE_RE.search(prose_src):
            counters["logic_total"] += 1
            if ZH_CONCESSIVE_RE.search(prose_tgt):
                counters["logic_matched"] += 1
            else:
                issues.append(
                    {
                        "severity": "MINOR",
                        "code": "CONCESSIVE_CUE_MISSING",
                        "seg_id": sid,
                        "message": "Source contains concessive/contrastive discourse marker (although/however/whereas/despite), but standard Chinese contrast cue was not detected.",
                        "suggestion": "Verify logical contrast between clauses is faithfully preserved.",
                    }
                )

        if EN_HEDGING_RE.search(prose_src) and ZH_OVERCLAIM_RE.search(prose_tgt) and not ZH_HEDGING_RE.search(prose_tgt):
            counters["logic_total"] += 1
            issues.append(
                {
                    "severity": "MAJOR",
                    "code": "EPISTEMIC_OVERCLAIM",
                    "seg_id": sid,
                    "message": "Source uses cautious hedging (may/might/suggests/likely), but translation uses absolute certainty phrasing.",
                    "suggestion": "Calibrate modality back to cautious academic hedging (可能/提示/表明).",
                }
            )

    return issues, counters


def run_qa_audit(
    alignment: dict[str, Any],
    glossary_data: dict[str, Any] | None = None,
    target_language: str = "zh",
) -> dict[str, Any]:
    """Run full multi-axis fidelity audit across all aligned segments."""
    segments = alignment.get("aligned_segments", [])
    in_scope = [s for s in segments if s.get("in_scope", True)]
    issues: list[dict[str, Any]] = []

    # Check duplicate seg_ids or missing/extra IDs
    seen_ids: set[str] = set()
    for seg in segments:
        sid = seg["seg_id"]
        if sid in seen_ids:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "code": "DUPLICATE_SEGMENT_ID",
                    "seg_id": sid,
                    "message": f"Duplicate segment ID detected: {sid}",
                    "suggestion": "Deduplicate segments so IDs map 1-to-1 with source.",
                }
            )
        seen_ids.add(sid)

    for extra_id in alignment.get("extra_seg_ids", []):
        issues.append(
            {
                "severity": "MAJOR",
                "code": "UNKNOWN_EXTRA_SEGMENT",
                "seg_id": extra_id,
                "message": f"Translation payload contains unknown seg_id not present in source: {extra_id}",
                "suggestion": "Remove fabricated/misaligned segment ID.",
            }
        )

    for rw in alignment.get("restoration_warnings", []):
        issues.append(
            {
                "severity": "CRITICAL",
                "code": "PROTECTED_TOKEN_DROPPED",
                "seg_id": rw["seg_id"],
                "missing": rw["missing_tokens"],
                "message": f"Masked protected token(s) dropped during translation: {rw['missing_tokens']}",
                "suggestion": f"Re-insert original token(s): {rw['original_values']}",
            }
        )

    totals = collections.Counter()
    translated_ok = 0
    for seg in in_scope:
        if seg.get("target_text", "").strip():
            translated_ok += 1
        seg_issues, seg_counts = _audit_single_segment(seg, target_language=target_language)
        issues.extend(seg_issues)
        for k, v in seg_counts.items():
            totals[k] += v

    # Glossary consistency audit
    gloss_audit = audit_glossary_consistency(in_scope, glossary_data or {"entries": []})
    for gv in gloss_audit.get("violations", []):
        issues.append(gv)

    # Compute normalized rates
    completeness_rate = round(translated_ok / len(in_scope), 4) if in_scope else 0.0
    numeric_rate = round(totals["num_matched"] / totals["num_total"], 4) if totals["num_total"] else 1.0
    formula_rate = round(totals["formula_matched"] / totals["formula_total"], 4) if totals["formula_total"] else 1.0
    cite_rate = round(totals["cite_matched"] / totals["cite_total"], 4) if totals["cite_total"] else 1.0
    logic_rate = round(totals["logic_matched"] / totals["logic_total"], 4) if totals["logic_total"] else 1.0
    glossary_rate = gloss_audit.get("glossary_consistency_rate", 1.0)

    sev_counts = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0}
    for iss in issues:
        s = iss.get("severity", "MINOR")
        sev_counts[s] = sev_counts.get(s, 0) + 1

    if not in_scope:
        verdict = "CANNOT_DETERMINE"
    elif sev_counts["CRITICAL"] > 0:
        verdict = "FAIL_CRITICAL"
    elif sev_counts["MAJOR"] > 0:
        verdict = "NEEDS_REVIEW"
    else:
        verdict = "PASS"

    return {
        "schema_version": "1.0",
        "overall_verdict": verdict,
        "counts": sev_counts,
        "total_issues": len(issues),
        "metrics": {
            "completeness_rate": completeness_rate,
            "glossary_consistency_rate": glossary_rate,
            "numeric_fidelity_rate": numeric_rate,
            "formula_fidelity_rate": formula_rate,
            "citation_fidelity_rate": cite_rate,
            "logic_cue_retention_rate": logic_rate,
        },
        "raw_tallies": {
            "in_scope_segments": len(in_scope),
            "translated_segments": translated_ok,
            "numbers_checked": totals["num_total"],
            "numbers_matched": totals["num_matched"],
            "formulas_checked": totals["formula_total"],
            "formulas_matched": totals["formula_matched"],
            "citations_and_refs_checked": totals["cite_total"],
            "citations_and_refs_matched": totals["cite_matched"],
            "logic_cues_checked": totals["logic_total"],
            "logic_cues_matched": totals["logic_matched"],
            "glossary_checks": gloss_audit.get("total_term_checks", 0),
            "glossary_matched": gloss_audit.get("matched_term_checks", 0),
        },
        "glossary_audit": gloss_audit,
        "issues": issues,
    }


def render_review_checklist(qa_report: dict[str, Any], alignment: dict[str, Any]) -> str:
    """Render a prioritized Human Review Checklist in Markdown."""
    seg_lookup = {s["seg_id"]: s for s in alignment.get("aligned_segments", [])}
    m = qa_report.get("metrics", {})
    c = qa_report.get("counts", {})

    lines = [
        "# 译文质量核验与人工确认清单 (Translation QA & Human Review Checklist)",
        "",
        f"- **Overall Verdict**: `{qa_report.get('overall_verdict')}`",
        f"- **Issues**: CRITICAL=`{c.get('CRITICAL', 0)}`, MAJOR=`{c.get('MAJOR', 0)}`, MINOR=`{c.get('MINOR', 0)}`",
        f"- **Completeness**: `{m.get('completeness_rate', 0):.1%}` | **Glossary Consistency**: `{m.get('glossary_consistency_rate', 0):.1%}` | "
        f"**Numeric Fidelity**: `{m.get('numeric_fidelity_rate', 0):.1%}` | **Formula Fidelity**: `{m.get('formula_fidelity_rate', 0):.1%}` | "
        f"**Citation/Ref Fidelity**: `{m.get('citation_fidelity_rate', 0):.1%}` | **Logic Cue Retention**: `{m.get('logic_cue_retention_rate', 0):.1%}`",
        "",
    ]

    issues = qa_report.get("issues", [])
    if not issues:
        lines.append("All deterministic QA checks passed with zero issues.")
        lines.append("")
    else:
        for sev in ("CRITICAL", "MAJOR", "MINOR"):
            group = [i for i in issues if i.get("severity") == sev]
            if not group:
                continue
            lines.append(f"## {sev} ({len(group)})")
            lines.append("")
            for idx, iss in enumerate(group, start=1):
                sid = iss.get("seg_id", "N/A")
                seg = seg_lookup.get(sid, {})
                pages = seg.get("pages", [])
                msg = iss.get("message") or f"Expected '{iss.get('expected_target', '')}' for '{iss.get('source_term', '')}'"
                lines.append(f"{idx}. **[`{iss.get('code')}`] `{sid}` (p.{','.join(map(str, pages)) if pages else '?'})**: {msg}")
                if seg.get("source_text"):
                    lines.append(f"   - Source: `{seg['source_text'][:160]}`")
                if seg.get("target_text"):
                    lines.append(f"   - Target: `{seg['target_text'][:160]}`")
                if iss.get("suggestion"):
                    lines.append(f"   - Action: {iss['suggestion']}")
            lines.append("")

    # Also list any explicit uncertainty markers present in segments
    flagged_segs = [s for s in alignment.get("aligned_segments", []) if s.get("uncertainty") or s.get("flags")]
    if flagged_segs:
        lines.append("## Explicit Uncertainty & Degraded-Input Tags (需人工复核标注)")
        lines.append("")
        for seg in flagged_segs:
            tags = sorted(set(seg.get("flags", [])))
            notes = seg.get("uncertainty", [])
            lines.append(f"- `{seg['seg_id']}` (p.{','.join(map(str, seg.get('pages', [])))}): flags=`{tags}` notes=`{notes}`")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run multi-axis fidelity QA audit on aligned translations.")
    parser.add_argument("--alignment", required=True)
    parser.add_argument("--glossary", help="Optional locked glossary JSON.")
    parser.add_argument("--target-lang", default="zh")
    parser.add_argument("--out-report", required=True)
    parser.add_argument("--out-checklist", required=True)
    args = parser.parse_args()

    alignment = read_json_utf8(args.alignment)
    glossary = read_json_utf8(args.glossary) if args.glossary else None
    report = run_qa_audit(alignment, glossary, target_language=args.target_lang)
    checklist = render_review_checklist(report, alignment)
    write_json_utf8(args.out_report, report)
    write_text_utf8(args.out_checklist, checklist)
    print(
        json.dumps(
            {
                "overall_verdict": report["overall_verdict"],
                "counts": report["counts"],
                "metrics": report["metrics"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
