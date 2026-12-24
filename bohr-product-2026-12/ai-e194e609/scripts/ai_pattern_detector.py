"""Detect AI-style writing defects and extract protection anchors for scientific passages."""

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

from common import (
    detect_language,
    extract_citations,
    extract_numbers,
    load_json_utf8,
    load_rules,
    split_sentences,
    write_json_utf8,
)


def _match_pattern_group(text: str, patterns: list[str], ignore_case: bool) -> list[dict[str, Any]]:
    flags = re.IGNORECASE if ignore_case else 0
    hits: list[dict[str, Any]] = []
    for pat in patterns:
        for m in re.finditer(pat, text, flags):
            hits.append({"pattern": pat, "matched": m.group(0), "start": m.start(), "end": m.end()})
    return hits


def _analyze_repetition(text: str, lang: str, protected_numbers: set[str]) -> dict[str, Any]:
    """Separate likely harmful phrase repetition from necessary technical/numeric recurrence."""
    sentences = split_sentences(text)
    harmful: list[str] = []
    necessary: list[str] = []

    if lang == "zh":
        # Extract sliding 4-char CJK n-grams within contiguous Chinese segments so repeated
        # boilerplate/trend phrases are caught regardless of surrounding punctuation or words.
        spans = re.findall(r"[\u4e00-\u9fff]{4,}", text)
        ngrams: list[str] = []
        for sp in spans:
            for i in range(len(sp) - 3):
                ngrams.append(sp[i : i + 4])
        counts = Counter(ngrams)
        filler_cues = ("趋势", "显著", "重要", "提升", "方面", "角度", "总体", "意义", "支撑", "体现", "推动", "加强")
        for phr, cnt in counts.items():
            if cnt >= 2:
                if any(k in phr for k in filler_cues):
                    harmful.append(f"{phr} (x{cnt})")
                else:
                    necessary.append(f"{phr} (x{cnt})")
    else:
        words = re.findall(r"\b[A-Za-z][A-Za-z\-]{4,}\b", text.lower())
        counts = Counter(words)
        filler_words = {"significant", "significantly", "important", "importantly", "notably", "overall", "trend", "trajectory", "highlight", "highlights", "demonstrate", "demonstrates"}
        for w, cnt in counts.items():
            if cnt >= 2:
                if w in filler_words:
                    harmful.append(f"{w} (x{cnt})")
                elif cnt >= 3:
                    necessary.append(f"{w} (x{cnt})")

    if len(sentences) >= 2:
        # Adjacent sentence numeric restatement check (e.g., repeating exact same number as filler).
        s_nums = [set(extract_numbers(s)) for s in sentences]
        for idx in range(len(s_nums) - 1):
            overlap = s_nums[idx] & s_nums[idx + 1]
            if overlap:
                necessary.append(f"numeric_recurrence:{sorted(overlap)}")

    return {
        "harmful_repetition": sorted(set(harmful)),
        "necessary_technical_recurrence": sorted(set(necessary)),
    }


def extract_protection_anchors(
    text: str,
    rules: dict[str, Any],
    language: str = "auto",
) -> dict[str, Any]:
    """Extract factual, numeric, citation, status, modality, negation, and direction anchors."""
    lang = detect_language(text, language)
    ignore_case = lang == "en"
    anchor_cfg = rules.get("protection_anchors", {}).get(lang, {})

    sentences = split_sentences(text)
    numbers = extract_numbers(text)
    citations = extract_citations(text)
    citation_sentences: list[dict[str, Any]] = []
    for idx, sent in enumerate(sentences, start=1):
        cites = extract_citations(sent)
        if cites:
            citation_sentences.append({"sentence_index": idx, "citations": cites, "sentence": sent})

    anchors: dict[str, Any] = {
        "language": lang,
        "sentence_count": len(sentences),
        "numbers": numbers,
        "citations": citations,
        "citation_sentences": citation_sentences,
    }
    for key in (
        "planned_or_hypothetical",
        "completed_or_empirical",
        "hedged_modality",
        "strong_causal_or_universal",
        "negation_and_conditions",
        "direction_up",
        "direction_down",
    ):
        hits = _match_pattern_group(text, anchor_cfg.get(key, []), ignore_case=ignore_case)
        anchors[key] = [h["matched"] for h in hits]
    return anchors


def diagnose_passage(
    target: dict[str, Any],
    rules: dict[str, Any],
    genre: str = "general_academic",
    language: str = "auto",
    force_no_op: bool = False,
    locked: bool = False,
) -> dict[str, Any]:
    """Diagnose AI-style issues and protection constraints for one numbered passage."""
    text = str(target.get("original_text") or "")
    lang = detect_language(text, language)
    ignore_case = lang == "en"

    ai_cfg = rules.get("ai_patterns", {}).get(lang, {})
    detected: dict[str, list[dict[str, Any]]] = {}
    total_hits = 0
    for cat in ("boilerplate_openers", "empty_elevation", "mechanical_connectors", "vague_abstract_fillers"):
        hits = _match_pattern_group(text, ai_cfg.get(cat, []), ignore_case=ignore_case)
        if hits:
            detected[cat] = hits
            total_hits += len(hits)

    anchors = extract_protection_anchors(text, rules, language=lang)
    repetition = _analyze_repetition(text, lang, set(anchors["numbers"]))
    highlights = target.get("highlights") or []
    comments = target.get("comments") or []
    edit_instr = str(target.get("edit_instruction") or "")

    # Evaluate No-Op / Light-Touch candidate status (e.g., C01 E01).
    instr_allows_keep = any(k in edit_instr for k in ("可保留", "原样保留", "keep verbatim", "preserve if clear"))
    no_op_candidate = bool(
        locked
        or force_no_op
        or (total_hits == 0 and not repetition["harmful_repetition"] and (instr_allows_keep or (not highlights and not comments)))
    )

    genre_info = rules.get("genres", {}).get(genre, rules.get("genres", {}).get("general_academic", {}))
    recommended_tactics: list[str] = []
    if locked:
        recommended_tactics.append("LOCKED_PRESERVE_VERBATIM")
    elif no_op_candidate:
        recommended_tactics.append("KEEP_VERBATIM_OR_LIGHT_TOUCH_WITH_RATIONALE")
    else:
        if "boilerplate_openers" in detected:
            recommended_tactics.append("STRIP_BOILERPLATE_PROMOTE_PROPOSITION")
        if "empty_elevation" in detected or "vague_abstract_fillers" in detected:
            recommended_tactics.append("REPLACE_ABSTRACT_HYPE_WITH_CONCRETE_CLAIM")
        if "mechanical_connectors" in detected:
            recommended_tactics.append("REORDER_CLAUSES_REMOVE_FORMULAIC_PARALLELISM")
        if repetition["harmful_repetition"]:
            recommended_tactics.append("COMPRESS_REDUNDANT_RESTATEMENT_KEEP_TERMS")
        if not recommended_tactics:
            recommended_tactics.append("TIGHTEN_SYNTAX_AND_REGISTER_ALIGNMENT")

    return {
        "target_id": target.get("target_id", ""),
        "language": lang,
        "genre": genre,
        "genre_tone": genre_info.get("tone", ""),
        "locked": locked,
        "no_op_candidate": no_op_candidate,
        "ai_feature_count": total_hits + len(repetition["harmful_repetition"]),
        "detected_ai_patterns": detected,
        "repetition_analysis": repetition,
        "highlights_from_doc": highlights,
        "comments_from_doc": comments,
        "edit_instruction": edit_instr,
        "protection_anchors": anchors,
        "recommended_tactics": recommended_tactics,
    }


def diagnose_case(
    extracted: dict[str, Any],
    rules: dict[str, Any] | None = None,
    genre: str = "general_academic",
    language: str = "auto",
    no_op_ids: set[str] | None = None,
    locked_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Run diagnosis across all extracted target passages."""
    cfg = rules or load_rules()
    no_op_set = {x.upper() for x in (no_op_ids or set())}
    locked_set = {x.upper() for x in (locked_ids or set())}
    doc_meta = extracted.get("document_meta", {})
    eff_genre = genre if genre != "general_academic" else str(doc_meta.get("genre") or genre)
    eff_lang = language if language != "auto" else str(doc_meta.get("language") or language)

    diagnoses = [
        diagnose_passage(
            target=t,
            rules=cfg,
            genre=eff_genre,
            language=eff_lang,
            force_no_op=(str(t.get("target_id", "")).upper() in no_op_set),
            locked=(str(t.get("target_id", "")).upper() in locked_set),
        )
        for t in (extracted.get("targets") or [])
    ]
    return {
        "case_id": extracted.get("case_id", "UNKNOWN"),
        "genre": eff_genre,
        "language": eff_lang,
        "target_count": len(diagnoses),
        "diagnoses": diagnoses,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose AI-style issues and protection anchors.")
    parser.add_argument("--input", required=True, help="Path to extracted_case.json or structured case JSON.")
    parser.add_argument("--out", default=None, help="Optional output diagnosis JSON path.")
    parser.add_argument("--rules", default=None, help="Optional custom rewrite_rules.json path.")
    parser.add_argument("--genre", default="general_academic", help="Genre profile.")
    parser.add_argument("--language", default="auto", choices=["auto", "zh", "en"], help="Language override.")
    parser.add_argument("--no-op-ids", default="", help="Comma-separated target IDs eligible for verbatim keep (e.g. E01).")
    parser.add_argument("--locked-ids", default="", help="Comma-separated target IDs strictly locked.")
    args = parser.parse_args(argv)

    try:
        data = load_json_utf8(Path(args.input))
        rules = load_rules(Path(args.rules) if args.rules else None)
        if "targets" not in data:
            raise ValueError("Input JSON must contain 'targets' (run docx_extract.py first).")
        no_op_ids = {x.strip() for x in args.no_op_ids.split(",") if x.strip()}
        locked_ids = {x.strip() for x in args.locked_ids.split(",") if x.strip()}
        result = diagnose_case(
            data,
            rules=rules,
            genre=args.genre,
            language=args.language,
            no_op_ids=no_op_ids,
            locked_ids=locked_ids,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.out:
        write_json_utf8(Path(args.out), result)
    else:
        import json
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
