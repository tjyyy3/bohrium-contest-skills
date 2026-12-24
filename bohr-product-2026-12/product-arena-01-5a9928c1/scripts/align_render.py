"""Stage 3: Protected-token restoration, paragraph/sentence alignment, and bilingual Markdown/JSON rendering."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from common import (
    MASK_TOKEN_RE,
    UNCERTAINTY_TAGS,
    read_json_utf8,
    restore_protected_tokens,
    split_sentences,
    write_json_utf8,
    write_text_utf8,
)


def _normalize_translation_map(raw_translations: Any) -> dict[str, dict[str, Any]]:
    """Accept dict {seg_id: str|dict} or list [{'seg_id': ..., 'target_text': ...}]."""
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw_translations, dict):
        if "translations" in raw_translations and isinstance(raw_translations["translations"], (list, dict)):
            return _normalize_translation_map(raw_translations["translations"])
        for k, v in raw_translations.items():
            if isinstance(v, str):
                out[str(k)] = {"seg_id": str(k), "target_text": v, "rationale": "", "uncertainty": []}
            elif isinstance(v, dict):
                out[str(k)] = {
                    "seg_id": str(k),
                    "target_text": str(v.get("target_text", v.get("translation", ""))),
                    "rationale": str(v.get("rationale", "")),
                    "uncertainty": list(v.get("uncertainty", [])),
                    "terms_used": list(v.get("terms_used", [])),
                }
    elif isinstance(raw_translations, list):
        for item in raw_translations:
            if not isinstance(item, dict) or "seg_id" not in item:
                continue
            sid = str(item["seg_id"])
            out[sid] = {
                "seg_id": sid,
                "target_text": str(item.get("target_text", item.get("translation", ""))),
                "rationale": str(item.get("rationale", "")),
                "uncertainty": list(item.get("uncertainty", [])),
                "terms_used": list(item.get("terms_used", [])),
            }
    return out


def align_translations(
    segmented_doc: dict[str, Any],
    raw_translations: Any,
    glossary_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Combine source segments with translations, restore protected tokens, and build sentence pairs."""
    tmap = _normalize_translation_map(raw_translations)
    locked_entries = [
        e for e in (glossary_data or {}).get("entries", [])
        if e.get("status") == "locked" and e.get("target_term")
    ]
    seg_to_terms: dict[str, list[dict[str, str]]] = {}
    for ent in locked_entries:
        for sid in ent.get("segment_ids", []):
            seg_to_terms.setdefault(sid, []).append(
                {
                    "source_term": ent["source_term"],
                    "target_term": ent["target_term"],
                    "rationale": ent.get("rationale", ""),
                }
            )

    aligned_segments: list[dict[str, Any]] = []
    restoration_warnings: list[dict[str, Any]] = []
    missing_seg_ids: list[str] = []

    for seg in segmented_doc.get("segments", []):
        sid = seg["seg_id"]
        in_scope = bool(seg.get("in_scope", True))
        t_rec = tmap.get(sid)

        if not in_scope:
            aligned_segments.append(
                {
                    "seg_id": sid,
                    "in_scope": False,
                    "block_type": seg["block_type"],
                    "section": seg["section"],
                    "pages": seg["pages"],
                    "cross_page_merged": seg.get("cross_page_merged", False),
                    "source_text": seg["source_text"],
                    "target_text": "",
                    "sentence_pairs": [],
                    "applied_terms": [],
                    "rationale": "Out of requested translation scope.",
                    "uncertainty": [],
                    "flags": list(seg.get("flags", [])),
                }
            )
            continue

        if t_rec is None:
            if seg["block_type"] == "unreadable_page":
                target_text = "[UNREADABLE_SCAN] 本页缺少可解析文本层且 OCR 未成功，需人工查看原页图像。"
                rationale = "Preserved unreadable page placeholder honestly without fabrication."
                seg_unc = [f"[UNREADABLE_SCAN] Page {seg['pages']} unreadable."]
            else:
                target_text = ""
                rationale = ""
                seg_unc = [f"Missing translation for in-scope segment {sid}."]
                missing_seg_ids.append(sid)
        else:
            raw_target = t_rec["target_text"]
            token_map = seg.get("token_map", {})
            # Restore protected tokens if masked tokens were used in target_text
            if token_map and MASK_TOKEN_RE.search(raw_target):
                restored, missing_tokens = restore_protected_tokens(raw_target, token_map)
                target_text = restored
                if missing_tokens:
                    restoration_warnings.append(
                        {
                            "seg_id": sid,
                            "missing_tokens": missing_tokens,
                            "original_values": {k: token_map[k] for k in missing_tokens},
                        }
                    )
            else:
                target_text = raw_target
            rationale = t_rec.get("rationale", "")
            seg_unc = list(t_rec.get("uncertainty", []))

        # Detect any inline canonical uncertainty tags written into target_text
        for tag in UNCERTAINTY_TAGS:
            if tag in target_text and not any(tag in u for u in seg_unc):
                seg_unc.append(f"{tag} flagged in {sid}")

        # Build sentence-level alignment pairs
        src_sents = [s["text"] for s in seg.get("sentences", [])]
        tgt_sents = split_sentences(target_text) if target_text.strip() else []
        sentence_pairs: list[dict[str, Any]] = []
        if src_sents and len(src_sents) == len(tgt_sents):
            for idx, (ss, ts) in enumerate(zip(src_sents, tgt_sents), start=1):
                sentence_pairs.append(
                    {
                        "pair_id": f"{sid}_S{idx:02d}",
                        "source": ss,
                        "target": ts,
                        "alignment_mode": "1-to-1",
                    }
                )
        elif src_sents or tgt_sents:
            # Preserve exact sentence lists without fabricating artificial 1-to-1 splits
            sentence_pairs.append(
                {
                    "pair_id": f"{sid}_BLOCK",
                    "source_sentences": src_sents,
                    "target_sentences": tgt_sents,
                    "alignment_mode": "paragraph_grouped",
                }
            )

        applied_terms = seg_to_terms.get(sid, [])
        if not rationale:
            if applied_terms:
                term_summary = "; ".join(f"{t['source_term']}->{t['target_term']}" for t in applied_terms[:5])
                rationale = f"Aligned to {seg['section']} (p.{','.join(map(str, seg['pages']))}); locked terms: {term_summary}."
            else:
                rationale = f"Direct provenance-preserving translation of {seg['block_type']} in {seg['section']} (p.{','.join(map(str, seg['pages']))})."

        aligned_segments.append(
            {
                "seg_id": sid,
                "in_scope": True,
                "block_type": seg["block_type"],
                "section": seg["section"],
                "pages": seg["pages"],
                "cross_page_merged": seg.get("cross_page_merged", False),
                "ocr_used": seg.get("ocr_used", False),
                "source_text": seg["source_text"],
                "target_text": target_text,
                "protected_inventory": seg.get("protected_inventory", {}),
                "sentence_pairs": sentence_pairs,
                "applied_terms": applied_terms,
                "rationale": rationale,
                "uncertainty": seg_unc,
                "flags": list(seg.get("flags", [])),
            }
        )

    # Detect extra unknown seg_ids in raw_translations
    known_ids = {s["seg_id"] for s in segmented_doc.get("segments", [])}
    extra_seg_ids = sorted(sid for sid in tmap if sid not in known_ids)

    return {
        "schema_version": "1.0",
        "source_path": segmented_doc.get("source_path"),
        "source_format": segmented_doc.get("source_format"),
        "extraction_method": segmented_doc.get("extraction_method"),
        "pages_total": segmented_doc.get("pages_total", 0),
        "ocr_pages": segmented_doc.get("ocr_pages", []),
        "unreadable_pages": segmented_doc.get("unreadable_pages", []),
        "segments_total": len(aligned_segments),
        "segments_in_scope": sum(1 for s in aligned_segments if s["in_scope"]),
        "segments_translated": sum(1 for s in aligned_segments if s["in_scope"] and s["target_text"].strip()),
        "missing_seg_ids": missing_seg_ids,
        "extra_seg_ids": extra_seg_ids,
        "restoration_warnings": restoration_warnings,
        "aligned_segments": aligned_segments,
    }


def render_bilingual_markdown(
    alignment: dict[str, Any],
    glossary_data: dict[str, Any] | None = None,
    qa_report: dict[str, Any] | None = None,
    title: str = "双语对照译文与溯源记录 (Bilingual Aligned Translation)",
) -> str:
    """Render a clean, human-verifiable bilingual Markdown document with provenance anchors."""
    lines: list[str] = [f"# {title}", ""]
    lines.append(f"- **Source**: `{alignment.get('source_path', 'unknown')}` (`{alignment.get('source_format', 'unknown')}` / `{alignment.get('extraction_method', 'unknown')}`)")
    lines.append(
        f"- **Coverage**: {alignment.get('segments_translated', 0)}/{alignment.get('segments_in_scope', 0)} in-scope segments translated "
        f"(total extracted: {alignment.get('segments_total', 0)}, pages: {alignment.get('pages_total', 0)})"
    )
    if alignment.get("ocr_pages"):
        lines.append(f"- **OCR Pages**: {alignment['ocr_pages']} (`[OCR_LOW_CONF]` applies)")
    if alignment.get("unreadable_pages"):
        lines.append(f"- **Unreadable Pages**: {alignment['unreadable_pages']} (`[UNREADABLE_SCAN]`)")
    if qa_report:
        m = qa_report.get("metrics", {})
        lines.append(
            f"- **QA Verdict**: `{qa_report.get('overall_verdict', 'UNKNOWN')}` | "
            f"Completeness `{m.get('completeness_rate', 0):.1%}` | "
            f"Glossary `{m.get('glossary_consistency_rate', 0):.1%}` | "
            f"Numbers `{m.get('numeric_fidelity_rate', 0):.1%}` | "
            f"Formulas `{m.get('formula_fidelity_rate', 0):.1%}` | "
            f"Citations `{m.get('citation_fidelity_rate', 0):.1%}`"
        )
    lines.append("")

    # Locked glossary summary table
    locked = [
        e for e in (glossary_data or {}).get("entries", [])
        if e.get("status") == "locked" and e.get("target_term")
    ]
    if locked:
        lines.append("## Locked Glossary (全篇锁定术语表)")
        lines.append("")
        lines.append("| Source Term | Acronym | Locked Target | Priority | Occurrences |")
        lines.append("|---|---|---|---|---|")
        for e in locked:
            lines.append(
                f"| {e['source_term']} | {e.get('acronym', '')} | {e['target_term']} | "
                f"{e.get('priority', '')} | {e.get('occurrence_count', len(e.get('segment_ids', [])))} |"
            )
        lines.append("")

    lines.append("## Bilingual Aligned Segments (段落级双语对照)")
    lines.append("")

    last_section = None
    for seg in alignment.get("aligned_segments", []):
        if not seg.get("in_scope", True):
            continue
        sec = seg.get("section", "Document")
        if sec != last_section:
            lines.append(f"### {sec}")
            lines.append("")
            last_section = sec

        pages_str = ",".join(str(p) for p in seg.get("pages", []))
        merge_tag = " | cross-page merged" if seg.get("cross_page_merged") else ""
        flag_tag = f" | flags: {' '.join(seg['flags'])}" if seg.get("flags") else ""
        lines.append(f"#### `{seg['seg_id']}` | `{seg['block_type']}` | p.{pages_str}{merge_tag}{flag_tag}")
        lines.append("")
        lines.append("**Source (原文)**:")
        lines.append("")
        lines.append(seg["source_text"] if seg["source_text"] else "_[Empty / Unreadable Source]_")
        lines.append("")
        lines.append("**Translation (译文)**:")
        lines.append("")
        lines.append(seg["target_text"] if seg["target_text"] else "_[UNTRANSLATED]_")
        lines.append("")
        if seg.get("applied_terms"):
            terms_fmt = ", ".join(f"`{t['source_term']}` -> `{t['target_term']}`" for t in seg["applied_terms"])
            lines.append(f"- **Locked Terms**: {terms_fmt}")
        lines.append(f"- **Provenance & Rationale**: {seg.get('rationale', '')}")
        if seg.get("uncertainty"):
            lines.append(f"- **Uncertainty / Review Notes**: {'; '.join(seg['uncertainty'])}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_result_json(
    case_id: str,
    alignment: dict[str, Any],
    glossary_data: dict[str, Any],
    qa_report: dict[str, Any],
    source_meta: list[dict[str, Any]],
    artifacts: dict[str, str],
    change_records: list[dict[str, Any]] | None = None,
    extra_contract_fields: dict[str, Any] | None = None,
    source_language: str = "en",
    target_language: str = "zh",
) -> dict[str, Any]:
    """Assemble Harbor-compatible result.json with honest status, provenance, and uncertainty."""
    uncertainties: list[dict[str, Any]] = []
    for seg in alignment.get("aligned_segments", []):
        if seg.get("uncertainty"):
            uncertainties.append(
                {
                    "seg_id": seg["seg_id"],
                    "pages": seg.get("pages", []),
                    "section": seg.get("section", ""),
                    "notes": seg["uncertainty"],
                }
            )
    for w in alignment.get("restoration_warnings", []):
        uncertainties.append(
            {
                "seg_id": w["seg_id"],
                "type": "token_restoration_missing",
                "details": w,
            }
        )
    for issue in qa_report.get("issues", []):
        if issue.get("severity") in {"CRITICAL", "MAJOR"}:
            uncertainties.append(
                {
                    "seg_id": issue.get("seg_id", ""),
                    "severity": issue.get("severity"),
                    "code": issue.get("code"),
                    "message": issue.get("message") or issue.get("suggestion", ""),
                }
            )

    in_scope = alignment.get("segments_in_scope", 0)
    translated = alignment.get("segments_translated", 0)
    crit_count = qa_report.get("counts", {}).get("CRITICAL", 0)
    maj_count = qa_report.get("counts", {}).get("MAJOR", 0)
    unreadable = alignment.get("unreadable_pages", [])

    if in_scope == 0:
        status = "cannot_determine"
        status_reason = "No readable in-scope source segments were extracted from the input."
    elif unreadable or translated < in_scope:
        status = "partial"
        status_reason = f"Translated {translated}/{in_scope} segments; unreadable_pages={unreadable}, critical_issues={crit_count}."
    elif crit_count > 0:
        status = "needs_review"
        status_reason = f"All {in_scope} segments translated, but QA audit flagged {crit_count} CRITICAL and {maj_count} MAJOR issues requiring review."
    elif maj_count > 0 or alignment.get("ocr_pages"):
        status = "partial" if alignment.get("ocr_pages") else "needs_review"
        status_reason = f"Completed with {maj_count} MAJOR QA flags and OCR pages={alignment.get('ocr_pages', [])}."
    else:
        status = "success"
        status_reason = f"All {in_scope} in-scope segments translated, restored, aligned, and passed deterministic QA checks."

    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "source_language": source_language,
        "target_language": target_language,
        "sources": source_meta,
        "summary": {
            "segments_total": alignment.get("segments_total", 0),
            "segments_in_scope": in_scope,
            "segments_translated": translated,
            "glossary_locked_count": glossary_data.get("locked_count", 0),
            "qa_verdict": qa_report.get("overall_verdict", "UNKNOWN"),
            "qa_issue_counts": qa_report.get("counts", {}),
            "metrics": qa_report.get("metrics", {}),
        },
        "glossary": glossary_data.get("entries", []),
        "aligned_segments": alignment.get("aligned_segments", []),
        "artifacts": artifacts,
        "uncertainty": uncertainties,
        "change_records": change_records or [],
    }
    if extra_contract_fields:
        for k, v in extra_contract_fields.items():
            result[k] = v
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore protected tokens, align segments, and render bilingual Markdown.")
    parser.add_argument("--segments", required=True)
    parser.add_argument("--translations", required=True)
    parser.add_argument("--glossary", help="Optional locked glossary JSON.")
    parser.add_argument("--out-alignment", required=True)
    parser.add_argument("--out-markdown", required=True)
    args = parser.parse_args()

    seg_doc = read_json_utf8(args.segments)
    raw_t = read_json_utf8(args.translations)
    gloss = read_json_utf8(args.glossary) if args.glossary else None

    alignment = align_translations(seg_doc, raw_t, gloss)
    write_json_utf8(args.out_alignment, alignment)
    md = render_bilingual_markdown(alignment, gloss)
    write_text_utf8(args.out_markdown, md)

    print(
        json.dumps(
            {
                "status": "ok",
                "segments_translated": alignment["segments_translated"],
                "segments_in_scope": alignment["segments_in_scope"],
                "missing_seg_ids": alignment["missing_seg_ids"],
                "restoration_warnings": len(alignment["restoration_warnings"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
