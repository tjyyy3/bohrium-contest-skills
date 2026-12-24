#!/usr/bin/env python3
"""Step 2 (Assistive): Deterministic candidate & signal mining from corpus_index.json.

Mines:
- Explicit abbreviation definitions: Full Term (ABBR)
- Quantitative measurements and experimental condition cues
- Attribution cues per paragraph (author_direct_finding vs cited_prior_work vs speculation)
- Cross-paper lexical/abbreviation overlap candidates AND generic-term/homonym collision warnings

Outputs candidates.json to accelerate Agent semantic extraction and prevent missed signals.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Set

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    dedupe_preserve_order,
    is_generic_guard_term,
    load_ontology,
    normalize_term,
    read_json,
    utc_now_iso,
    write_json,
)

ABBR_PATTERN = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9\-/]*(?:\s+[A-Za-z0-9][A-Za-z0-9\-/]*){0,8})\s*\(([A-Z][A-Za-z0-9\-]{1,10})\)"
)

STOP_LEADING = {
    "the", "a", "an", "of", "in", "for", "with", "and", "or", "by", "on", "to",
    "using", "evaluate", "evaluates", "evaluated", "achieved", "achieve", "achieves",
    "modeled", "characterized", "electrochemical", "alkaline", "aqueous", "competing",
    "thermally", "oxidized", "whereas", "increasing", "reduces", "improves", "toward",
}


def _refine_full_form(raw_phrase: str, abbr: str) -> str:
    """Trim leading non-acronym context words using Schwartz-Hearst + chemical-token initial matching."""
    words = raw_phrase.strip().split()
    if not words:
        return raw_phrase.strip()

    # Extract significant initials from abbreviation: uppercase letters (so 'OD-Cu' -> ['o','d','c'], 'CO2RR' -> ['c','o','r','r'])
    upper_initials = [c.lower() for c in abbr if c.isupper()]
    abbr_letters = upper_initials if len(upper_initials) >= 2 else [c.lower() for c in abbr if c.isalpha()]
    first_char = abbr_letters[0] if abbr_letters else ""

    # 1. Exact subword-initial match (handles 'OD-Cu' <-> 'oxide-derived copper', 'DFT' <-> 'Density Functional Theory', 'MEC')
    best_idx = None
    max_words = min(len(words), max(len(abbr_letters) + 2, 5))
    for start in range(len(words) - 1, max(-1, len(words) - max_words - 1), -1):
        subwords = [sw.lower() for w in words[start:] for sw in re.split(r"[-/]+", w) if sw]
        sub_initials = [sw[0] for sw in subwords if sw[0].isalnum()]
        if sub_initials == abbr_letters:
            best_idx = start
            break

    # 2. Ordered character subsequence fallback (handles 'CO2RR' <-> 'carbon dioxide reduction reaction')
    if best_idx is None:
        for start in range(len(words) - 1, max(-1, len(words) - max_words - 1), -1):
            w_clean = re.sub(r"^[^A-Za-z0-9]+", "", words[start]).lower()
            if first_char and w_clean.startswith(first_char):
                span_text = " ".join(words[start:]).lower()
                pos = 0
                matched_all = True
                for ch in abbr_letters:
                    nxt = span_text.find(ch, pos)
                    if nxt == -1:
                        matched_all = False
                        break
                    pos = nxt + 1
                if matched_all:
                    best_idx = start
                    break

    if best_idx is not None:
        words = words[best_idx:]
    else:
        while len(words) > 1 and words[0].lower() in STOP_LEADING:
            words.pop(0)
    return " ".join(words).strip()

QUANT_PATTERN = re.compile(
    r"(?P<val>(?:[<>≈~±]?\s*)?-?\d+(?:\.\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?\s*"
    r"(?:%|wt%|at%|mol%|mV|V|mA\s*cm-2|mA/cm2|A\s*g-1|°C|K|eV|nm|μm|um|mm|cm|h|hr|min|s|ms|M|mM|μM|uM|mg|g|kg|m2\s*g-1|m2/g|ppm|ppb|kPa|MPa|bar|Hz|kHz|MHz|GPa))"
)


def detect_attribution_signals(text: str, ontology: Dict[str, Any]) -> Dict[str, Any]:
    cite_hits = [p for p in ontology.get("citation_signal_patterns", []) if re.search(p, text, flags=re.IGNORECASE)]
    spec_hits = [p for p in ontology.get("speculation_signal_patterns", []) if re.search(p, text, flags=re.IGNORECASE)]
    suggested = "author_direct_finding"
    if cite_hits and not re.search(r"\b(we\s+(?:show|demonstrate|observe|measure|synthesize|find|report|evaluate)|our\s+(?:results|catalyst|model|study|measurements))\b", text, re.IGNORECASE):
        suggested = "cited_prior_work"
    elif spec_hits:
        suggested = "speculation_or_hypothesis"
    elif cite_hits:
        suggested = "mixed_author_and_cited_check_sentence_level"
    return {
        "suggested_paragraph_attribution": suggested,
        "citation_cue_count": len(cite_hits),
        "speculation_cue_count": len(spec_hits),
    }


def extract_candidates(corpus_index_path: Path, output_path: Path) -> Dict[str, Any]:
    ontology = load_ontology()
    corpus = read_json(corpus_index_path)
    paragraphs = corpus.get("paragraphs", [])

    abbreviations: List[Dict[str, Any]] = []
    abbr_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    quantitative_mentions: List[Dict[str, Any]] = []
    paragraph_attribution_hints: List[Dict[str, Any]] = []
    term_sources: Dict[str, Set[str]] = defaultdict(set)
    term_surface: Dict[str, List[str]] = defaultdict(list)

    for para in paragraphs:
        sid = para["source_id"]
        pid = para["paragraph_id"]
        text = para.get("text", "")
        loc_type = para.get("locator_type", "section_paragraph")

        attr_sig = detect_attribution_signals(text, ontology)
        paragraph_attribution_hints.append(
            {
                "source_id": sid,
                "paragraph_id": pid,
                "section": para.get("section", ""),
                "locator_type": loc_type,
                **attr_sig,
            }
        )

        # Abbreviations
        for m in ABBR_PATTERN.finditer(text):
            raw_full = m.group(1).strip()
            abbr = m.group(2).strip()
            full_form = _refine_full_form(raw_full, abbr)
            quote = f"{full_form} ({abbr})"
            if quote not in text:
                quote = m.group(0).strip()
            rec = {
                "abbreviation": abbr,
                "full_form": full_form,
                "normalized_full_form": normalize_term(full_form),
                "source_id": sid,
                "paragraph_id": pid,
                "locator_type": loc_type,
                "quote": quote,
            }
            abbreviations.append(rec)
            abbr_map[abbr].append(rec)
            term_sources[normalize_term(abbr)].add(sid)
            term_surface[normalize_term(abbr)].append(abbr)
            term_sources[normalize_term(full_form)].add(sid)
            term_surface[normalize_term(full_form)].append(full_form)

        # Quantitative mentions
        for m in QUANT_PATTERN.finditer(text):
            start = max(0, m.start() - 40)
            end = min(len(text), m.end() + 40)
            snippet = text[start:end].strip()
            quantitative_mentions.append(
                {
                    "value": m.group("val").strip(),
                    "source_id": sid,
                    "paragraph_id": pid,
                    "locator_type": loc_type,
                    "context_quote": snippet,
                }
            )

        # Track capitalized / scientific multi-word phrases and chemical/method tokens
        for m in re.finditer(r"\b(?:[A-Z][A-Za-z0-9\-/]{2,}(?:\s+[A-Z][A-Za-z0-9\-/]{1,})?)\b", text):
            surf = m.group(0).strip()
            norm = normalize_term(surf)
            if len(norm) >= 3 and norm not in {"the", "this", "that", "these", "however", "table", "figure", "section"}:
                term_sources[norm].add(sid)
                term_surface[norm].append(surf)

    # Detect homonym conflicts on identical abbreviations with DIFFERENT expansions!
    homonym_alerts: List[Dict[str, Any]] = []
    abbreviation_merge_candidates: List[Dict[str, Any]] = []
    for abbr, recs in sorted(abbr_map.items()):
        distinct_expansions = sorted({r["normalized_full_form"] for r in recs})
        distinct_sources = sorted({r["source_id"] for r in recs})
        if len(distinct_expansions) > 1:
            homonym_alerts.append(
                {
                    "abbreviation": abbr,
                    "alert_type": "homonym_different_expansions",
                    "distinct_expansions": distinct_expansions,
                    "sources": distinct_sources,
                    "occurrences": recs,
                    "recommended_action": "DO NOT MERGE; create distinct nodes and record in alignment_decisions.not_merged.",
                }
            )
        elif len(distinct_sources) >= 2:
            abbreviation_merge_candidates.append(
                {
                    "abbreviation": abbr,
                    "agreed_full_form": recs[0]["full_form"],
                    "sources": distinct_sources,
                    "is_generic_guard_term": is_generic_guard_term(abbr, ontology) or is_generic_guard_term(recs[0]["full_form"], ontology),
                    "occurrences": recs,
                }
            )

    # Detect cross-paper overlapping terms & generic term guards
    cross_paper_overlaps: List[Dict[str, Any]] = []
    for norm, sids in sorted(term_sources.items()):
        if len(sids) >= 2:
            is_guard = is_generic_guard_term(norm, ontology)
            cross_paper_overlaps.append(
                {
                    "normalized_term": norm,
                    "surface_forms": dedupe_preserve_order(term_surface[norm])[:8],
                    "sources": sorted(sids),
                    "generic_term_guard_triggered": is_guard,
                    "guidance": (
                        "Generic method/material/metric term: may share canonical_concept ONLY, "
                        "but paper-specific physical samples/models/conditions MUST remain separate study_instance nodes."
                        if is_guard
                        else "Verify semantic identity and experimental scope before merging."
                    ),
                }
            )

    output = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "case_id": corpus.get("case_id", "unknown"),
        "distinct_source_count": corpus.get("distinct_source_count", 0),
        "abbreviations": abbreviations,
        "homonym_alerts": homonym_alerts,
        "abbreviation_merge_candidates": abbreviation_merge_candidates,
        "cross_paper_overlaps": cross_paper_overlaps,
        "quantitative_mentions": quantitative_mentions,
        "paragraph_attribution_hints": paragraph_attribution_hints,
        "formula_cross_checks_count": len(corpus.get("formula_cross_checks", [])),
    }
    write_json(output_path, output)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Mine deterministic candidate entities, abbreviations, and attribution cues.")
    parser.add_argument("--corpus-index", required=True, help="Path to corpus_index.json from ingest_corpus.py.")
    parser.add_argument("--output", required=True, help="Path to write candidates.json.")
    args = parser.parse_args()

    res = extract_candidates(Path(args.corpus_index), Path(args.output))
    print(
        json.dumps(
            {
                "case_id": res["case_id"],
                "abbreviations": len(res["abbreviations"]),
                "homonym_alerts": len(res["homonym_alerts"]),
                "cross_paper_overlaps": len(res["cross_paper_overlaps"]),
                "quantitative_mentions": len(res["quantitative_mentions"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
