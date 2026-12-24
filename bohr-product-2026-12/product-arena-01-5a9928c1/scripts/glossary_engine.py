"""Stage 2: Domain terminology extraction, glossary locking, chunk packetization, and consistency audit."""

from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path
from typing import Any

from common import read_json_utf8, write_json_utf8

# Acronym definition pattern: "density functional theory (DFT)"
ACRONYM_DEF_RE = re.compile(
    r"\b(?P<full>[A-Za-z][A-Za-z0-9\-]*(?:\s+[A-Za-z][A-Za-z0-9\-]*){1,6})\s*\((?P<abbr>[A-Z][A-Z0-9\-]{1,10})\)"
)

# Standalone technical acronyms (e.g., DFT, XRD, CRISPR, RMSE, LoRA, Attention-like)
STANDALONE_ACRONYM_RE = re.compile(r"\b(?:[A-Z]{2,}[A-Z0-9\-]{0,8}|[A-Z][a-z]+[A-Z][A-Za-z0-9\-]*)\b")

# Hyphenated or multi-word technical noun-phrase candidates
HYPHEN_TERM_RE = re.compile(r"\b[A-Za-z]{2,}(?:-[A-Za-z0-9]{2,}){1,3}\b")
BIGRAM_TRIGRAM_RE = re.compile(r"\b[a-zA-Z]{3,}(?:\s+[a-zA-Z]{3,}){1,2}\b")

# Symbol definition clauses: "where $T_c$ denotes the critical temperature"
SYMBOL_DEF_RE = re.compile(
    r"(?:where|here)\s+(?P<sym>\$[^$\n]{1,30}\$|[A-Za-z]_[A-Za-z0-9\{\}]+)\s+"
    r"(?:denotes?|represents?|is\s+defined\s+as|stands\s+for)\s+(?:the\s+)?(?P<meaning>[A-Za-z][A-Za-z0-9\-\s]{3,50}?)(?=[.,;)\n])",
    re.IGNORECASE,
)

GENERIC_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are", "have",
    "has", "had", "not", "but", "our", "their", "these", "those", "which", "when", "where",
    "while", "into", "over", "under", "between", "through", "during", "before", "after",
    "such", "more", "most", "less", "than", "also", "only", "both", "each", "other", "some",
    "many", "much", "very", "well", "used", "using", "based", "shown", "show", "shows",
    "study", "paper", "work", "method", "methods", "results", "result", "figure", "table",
    "section", "however", "therefore", "although", "whereas", "because", "since", "thus",
    "furthermore", "moreover", "addition", "contrast", "respectively", "significantly",
    "can", "may", "might", "could", "would", "should", "will", "been", "being", "about",
    "here", "there", "they", "them", "its", "all", "any", "per", "via", "due", "given",
    "first", "second", "third", "two", "three", "four", "five", "new", "high", "low",
    "large", "small", "different", "similar", "same", "compared", "compare", "observed",
    "found", "obtained", "performed", "measured", "calculated", "reported", "proposed",
    "present", "previous", "recent", "current", "existing", "following", "above", "below",
}

NON_TERM_ACRONYMS = {
    "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
    "USA", "UK", "EU", "UN", "PDF", "URL", "DOI", "HTTP", "HTTPS",
    "FIG", "TAB", "EQ", "SEC", "REF", "ET", "AL", "VS", "EG", "IE",
}


def _strip_math_and_citations(text: str) -> str:
    s = re.sub(r"\$\$.+?\$\$|\$[^$\n]+\$|\\\(.+?\\\)|\\\[.+?\\\]", " ", text, flags=re.DOTALL)
    s = re.sub(r"\\cite[a-zA-Z*]*\{[^}]+\}|\[\d+(?:\s*[-–—,]\s*\d+)*\]", " ", s)
    return s


def _matches_acronym_initials(full_phrase: str, abbr: str) -> bool:
    """Heuristic check that 'full_phrase (ABBR)' plausibly defines ABBR."""
    words = [w for w in re.split(r"[\s\-]+", full_phrase.strip()) if w]
    if len(words) < 2:
        return False
    abbr_letters = re.sub(r"[^A-Za-z]", "", abbr).upper()
    if len(abbr_letters) < 2:
        return False
    # Check whether the leading letters of the trailing words match abbr_letters
    initials = "".join(w[0].upper() for w in words if w.lower() not in {"of", "the", "and", "in", "for", "on", "to", "a", "an"})
    return abbr_letters in initials or initials.endswith(abbr_letters) or abbr_letters[0] == words[0][0].upper()


def _trim_phrase_to_acronym(full_phrase: str, abbr: str) -> str:
    """Trim leading non-acronym words from 'the density functional theory' -> 'density functional theory'."""
    words = full_phrase.strip().split()
    abbr_first = abbr[0].upper()
    for i in range(len(words) - 1, -1, -1):
        if words[i][0].upper() == abbr_first and words[i].lower() not in {"the", "a", "an", "of", "in", "for", "and", "or", "with", "by", "on", "to"}:
            candidate = " ".join(words[i:])
            if _matches_acronym_initials(candidate, abbr):
                return candidate
    # Drop leading determiners/prepositions
    while words and words[0].lower() in {"the", "a", "an", "of", "in", "for", "and", "or", "with", "by", "on", "to", "our", "their", "this", "these"}:
        words.pop(0)
    return " ".join(words)


def extract_candidate_terms(segments: list[dict[str, Any]], max_candidates: int = 60) -> list[dict[str, Any]]:
    """Mine high-value domain terms (acronyms, compounds, repeated n-grams, symbol definitions)."""
    acronym_defs: dict[str, dict[str, Any]] = {}
    acronym_counts: collections.Counter[str] = collections.Counter()
    acronym_segs: dict[str, list[str]] = collections.defaultdict(list)
    hyphen_counts: collections.Counter[str] = collections.Counter()
    hyphen_segs: dict[str, list[str]] = collections.defaultdict(list)
    ngram_counts: collections.Counter[str] = collections.Counter()
    ngram_segs: dict[str, list[str]] = collections.defaultdict(list)
    symbol_defs: list[dict[str, Any]] = []

    for seg in segments:
        if seg.get("block_type") in {"reference", "unreadable_page", "equation_block"}:
            continue
        raw = seg.get("source_text", "")
        if not raw:
            continue
        seg_id = seg["seg_id"]

        # 1. Symbol definitions (kept on raw text before math stripping)
        for m in SYMBOL_DEF_RE.finditer(raw):
            sym = m.group("sym").strip()
            meaning = re.sub(r"\s+", " ", m.group("meaning").strip())
            if len(meaning.split()) >= 1:
                symbol_defs.append(
                    {
                        "source_term": meaning,
                        "symbol": sym,
                        "first_seg_id": seg_id,
                    }
                )

        clean = _strip_math_and_citations(raw)

        # 2. Explicit acronym definitions: "full name (ACRONYM)"
        for m in ACRONYM_DEF_RE.finditer(clean):
            abbr = m.group("abbr").strip()
            if abbr.upper() in NON_TERM_ACRONYMS:
                continue
            full = _trim_phrase_to_acronym(m.group("full"), abbr)
            if len(full) >= 5 and _matches_acronym_initials(full, abbr):
                key = abbr
                if key not in acronym_defs:
                    acronym_defs[key] = {
                        "source_term": full,
                        "acronym": abbr,
                        "first_seg_id": seg_id,
                    }

        # 3. Standalone acronyms
        for m in STANDALONE_ACRONYM_RE.finditer(clean):
            acr = m.group(0)
            if acr.upper() in NON_TERM_ACRONYMS or len(acr) < 2:
                continue
            acronym_counts[acr] += 1
            if seg_id not in acronym_segs[acr]:
                acronym_segs[acr].append(seg_id)

        # 4. Hyphenated technical terms
        for m in HYPHEN_TERM_RE.finditer(clean):
            term = m.group(0).lower()
            parts = term.split("-")
            if all(p in GENERIC_STOPWORDS for p in parts):
                continue
            hyphen_counts[term] += 1
            if seg_id not in hyphen_segs[term]:
                hyphen_segs[term].append(seg_id)

        # 5. Repeated technical bigrams/trigrams
        tokens = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", clean)
        lower_tokens = [t.lower() for t in tokens]
        for n in (2, 3):
            for i in range(len(lower_tokens) - n + 1):
                span = lower_tokens[i : i + n]
                if span[0] in GENERIC_STOPWORDS or span[-1] in GENERIC_STOPWORDS:
                    continue
                if sum(1 for w in span if w not in GENERIC_STOPWORDS) < 2:
                    continue
                phrase = " ".join(span)
                ngram_counts[phrase] += 1
                if seg_id not in ngram_segs[phrase]:
                    ngram_segs[phrase].append(seg_id)

    candidates: list[dict[str, Any]] = []
    seen_lower: set[str] = set()

    # Priority A: Acronym definitions
    for abbr, info in acronym_defs.items():
        src_l = info["source_term"].lower()
        seen_lower.add(src_l)
        seen_lower.add(abbr.lower())
        candidates.append(
            {
                "source_term": info["source_term"],
                "acronym": abbr,
                "target_term": "",
                "aliases": [],
                "forbidden_variants": [],
                "category": "acronym_definition",
                "priority": "extracted",
                "status": "candidate",
                "frequency": max(1, acronym_counts.get(abbr, 1)),
                "segment_ids": acronym_segs.get(abbr, [info["first_seg_id"]]),
                "rationale": f"Defined explicitly as '{info['source_term']} ({abbr})' in {info['first_seg_id']}.",
            }
        )

    # Priority B: Symbol definitions
    for sd in symbol_defs:
        src_l = sd["source_term"].lower()
        if src_l in seen_lower:
            continue
        seen_lower.add(src_l)
        candidates.append(
            {
                "source_term": sd["source_term"],
                "symbol": sd["symbol"],
                "target_term": "",
                "aliases": [],
                "forbidden_variants": [],
                "category": "symbol_definition",
                "priority": "extracted",
                "status": "candidate",
                "frequency": 1,
                "segment_ids": [sd["first_seg_id"]],
                "rationale": f"Associated with mathematical symbol {sd['symbol']} in {sd['first_seg_id']}.",
            }
        )

    # Priority C: Standalone repeated acronyms
    for acr, cnt in acronym_counts.most_common():
        if cnt < 2 or acr.lower() in seen_lower:
            continue
        seen_lower.add(acr.lower())
        candidates.append(
            {
                "source_term": acr,
                "acronym": acr,
                "target_term": "",
                "aliases": [],
                "forbidden_variants": [],
                "category": "acronym",
                "priority": "extracted",
                "status": "candidate",
                "frequency": cnt,
                "segment_ids": acronym_segs[acr],
                "rationale": f"Acronym recurring {cnt} times across segments.",
            }
        )

    # Priority D: Repeated hyphenated compounds
    for term, cnt in hyphen_counts.most_common():
        if cnt < 2 or term in seen_lower:
            continue
        seen_lower.add(term)
        candidates.append(
            {
                "source_term": term,
                "target_term": "",
                "aliases": [],
                "forbidden_variants": [],
                "category": "compound_term",
                "priority": "extracted",
                "status": "candidate",
                "frequency": cnt,
                "segment_ids": hyphen_segs[term],
                "rationale": f"Hyphenated domain compound recurring {cnt} times.",
            }
        )

    # Priority E: Repeated technical n-grams (>=2 occurrences)
    for phrase, cnt in ngram_counts.most_common():
        if cnt < 2 or phrase in seen_lower:
            continue
        # Skip sub-phrase already covered by a higher-priority term
        if any(phrase in existing for existing in seen_lower if len(existing) > len(phrase)):
            continue
        seen_lower.add(phrase)
        candidates.append(
            {
                "source_term": phrase,
                "target_term": "",
                "aliases": [],
                "forbidden_variants": [],
                "category": "technical_phrase",
                "priority": "extracted",
                "status": "candidate",
                "frequency": cnt,
                "segment_ids": ngram_segs[phrase],
                "rationale": f"Repeated technical phrase ({cnt} occurrences).",
            }
        )
        if len(candidates) >= max_candidates:
            break

    return candidates[:max_candidates]


def _term_pattern(term: str, case_sensitive: bool = False) -> re.Pattern[str]:
    """Build a word-boundary regex for matching English/symbol terms cleanly."""
    escaped = re.escape(term.strip())
    # Allow optional simple English plural -s/-es for lowercase multi-word phrases
    if re.search(r"[a-z]$", term.strip()) and len(term.strip()) >= 4 and not case_sensitive:
        escaped = escaped + r"(?:s|es)?"
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", flags)


def _normalize_entry(entry: dict[str, Any], default_priority: str) -> dict[str, Any]:
    return {
        "source_term": str(entry.get("source_term", "")).strip(),
        "acronym": str(entry.get("acronym", "")).strip(),
        "target_term": str(entry.get("target_term", "")).strip(),
        "aliases": [str(a).strip() for a in entry.get("aliases", []) if str(a).strip()],
        "forbidden_variants": [str(f).strip() for f in entry.get("forbidden_variants", []) if str(f).strip()],
        "category": str(entry.get("category", "domain")).strip(),
        "priority": str(entry.get("priority", default_priority)).strip(),
        "status": str(entry.get("status", "locked" if entry.get("target_term") else "candidate")).strip(),
        "rationale": str(entry.get("rationale", "")).strip(),
        "segment_ids": list(entry.get("segment_ids", [])),
    }


def merge_glossaries(
    segments: list[dict[str, Any]],
    case_glossary: list[dict[str, Any]] | None = None,
    user_glossary: list[dict[str, Any]] | None = None,
    starter_glossary: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Merge glossaries by strict priority (case > user > extracted > starter) and map occurrences."""
    extracted = extract_candidate_terms(segments)
    full_source_text = "\n".join(s.get("source_text", "") for s in segments if s.get("in_scope", True))

    merged_by_key: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []

    def _add_layer(entries: list[dict[str, Any]] | None, priority: str, require_in_source: bool = False) -> None:
        for raw in entries or []:
            ent = _normalize_entry(raw, priority)
            if not ent["source_term"]:
                continue
            key = ent["source_term"].lower()
            is_acr = ent["source_term"].isupper() and len(ent["source_term"]) <= 10
            if require_in_source:
                pat = _term_pattern(ent["source_term"], case_sensitive=is_acr)
                if not pat.search(full_source_text):
                    continue
            if key in merged_by_key:
                existing = merged_by_key[key]
                # Preserve acronym/rationale metadata from extracted layer without overwriting higher-priority target_term
                if not existing.get("acronym") and ent.get("acronym"):
                    existing["acronym"] = ent["acronym"]
                if ent["target_term"] and existing["target_term"] and ent["target_term"] != existing["target_term"]:
                    conflicts.append(
                        {
                            "source_term": ent["source_term"],
                            "kept_priority": existing["priority"],
                            "kept_target": existing["target_term"],
                            "overridden_priority": priority,
                            "overridden_target": ent["target_term"],
                        }
                    )
            else:
                merged_by_key[key] = ent

    _add_layer(case_glossary, "case", require_in_source=False)
    _add_layer(user_glossary, "user", require_in_source=False)
    _add_layer(extracted, "extracted", require_in_source=False)
    _add_layer(starter_glossary, "starter", require_in_source=True)

    # Recompute exact segment occurrence lists across in-scope segments
    entries_list: list[dict[str, Any]] = []
    for ent in merged_by_key.values():
        is_acr = ent["source_term"].isupper() and len(ent["source_term"]) <= 10
        pat_main = _term_pattern(ent["source_term"], case_sensitive=is_acr)
        pat_acr = _term_pattern(ent["acronym"], case_sensitive=True) if ent.get("acronym") else None
        occ_segs: list[str] = []
        for seg in segments:
            if not seg.get("in_scope", True) or seg.get("block_type") == "reference":
                continue
            stext = seg.get("source_text", "")
            if pat_main.search(stext) or (pat_acr and pat_acr.search(stext)):
                occ_segs.append(seg["seg_id"])
        ent["segment_ids"] = occ_segs
        ent["occurrence_count"] = len(occ_segs)
        entries_list.append(ent)

    priority_rank = {"case": 0, "user": 1, "extracted": 2, "starter": 3}
    entries_list.sort(key=lambda e: (priority_rank.get(e["priority"], 9), -e["occurrence_count"], e["source_term"].lower()))

    return {
        "schema_version": "1.0",
        "total_entries": len(entries_list),
        "locked_count": sum(1 for e in entries_list if e["status"] == "locked" and e["target_term"]),
        "candidate_count": sum(1 for e in entries_list if e["status"] != "locked" or not e["target_term"]),
        "conflicts": conflicts,
        "entries": entries_list,
    }


def build_translation_packets(
    segments: list[dict[str, Any]],
    glossary_data: dict[str, Any],
    max_chars: int = 2200,
    overlap_sentences: int = 2,
) -> list[dict[str, Any]]:
    """Partition in-scope segments into context-carrying translation packets with active glossary slices."""
    in_scope = [s for s in segments if s.get("in_scope", True)]
    locked_entries = [
        e for e in glossary_data.get("entries", [])
        if e.get("status") == "locked" and e.get("target_term")
    ]

    packets: list[dict[str, Any]] = []
    cur_segs: list[dict[str, Any]] = []
    cur_chars = 0
    cur_section = None

    def flush_packet() -> None:
        nonlocal cur_segs, cur_chars
        if not cur_segs:
            return
        pkt_idx = len(packets) + 1
        seg_id_set = {s["seg_id"] for s in cur_segs}
        active_terms = [
            {
                "source_term": e["source_term"],
                "acronym": e.get("acronym", ""),
                "target_term": e["target_term"],
                "aliases": e.get("aliases", []),
                "forbidden_variants": e.get("forbidden_variants", []),
            }
            for e in locked_entries
            if seg_id_set.intersection(e.get("segment_ids", []))
        ]
        prev_context: list[str] = []
        if packets:
            prev_last = packets[-1]["segments"][-1]
            prev_sents = [x["text"] for x in prev_last.get("sentences", [])]
            prev_context = prev_sents[-overlap_sentences:] if prev_sents else [prev_last.get("source_text", "")[-240:]]

        packets.append(
            {
                "packet_id": f"PKT_{pkt_idx:03d}",
                "section_context": sorted({s["section"] for s in cur_segs}),
                "prev_context_tail": prev_context,
                "active_glossary": active_terms,
                "segment_count": len(cur_segs),
                "total_source_chars": cur_chars,
                "segments": [
                    {
                        "seg_id": s["seg_id"],
                        "block_type": s["block_type"],
                        "section": s["section"],
                        "pages": s["pages"],
                        "cross_page_merged": s.get("cross_page_merged", False),
                        "flags": s.get("flags", []),
                        "source_text": s["source_text"],
                        "masked_text": s.get("masked_text", s["source_text"]),
                        "token_map": s.get("token_map", {}),
                        "sentences": s.get("sentences", []),
                    }
                    for s in cur_segs
                ],
            }
        )
        cur_segs = []
        cur_chars = 0

    for seg in in_scope:
        seg_len = len(seg.get("source_text", ""))
        section_changed = cur_section is not None and seg["section"] != cur_section and cur_chars >= int(max_chars * 0.45)
        if cur_segs and (cur_chars + seg_len > max_chars or section_changed):
            flush_packet()
        cur_segs.append(seg)
        cur_chars += seg_len
        cur_section = seg["section"]
    flush_packet()
    return packets


def audit_glossary_consistency(
    aligned_segments: list[dict[str, Any]],
    glossary_data: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically verify locked glossary adherence across Title, Abstract, Body, Captions, and Conclusion."""
    entries = glossary_data.get("entries", [])
    locked = [e for e in entries if e.get("status") == "locked" and e.get("target_term")]

    total_checks = 0
    matched_checks = 0
    violations: list[dict[str, Any]] = []
    per_term_stats: list[dict[str, Any]] = []

    for ent in locked:
        src_term = ent["source_term"]
        acr = ent.get("acronym", "")
        tgt_term = ent["target_term"]
        aliases = ent.get("aliases", [])
        forbidden = ent.get("forbidden_variants", [])
        is_acr = src_term.isupper() and len(src_term) <= 10

        pat_main = _term_pattern(src_term, case_sensitive=is_acr)
        pat_acr = _term_pattern(acr, case_sensitive=True) if acr else None
        accepted_targets = [tgt_term] + list(aliases)
        if acr:
            accepted_targets.append(acr)

        term_total = 0
        term_matched = 0
        sections_seen: dict[str, list[str]] = collections.defaultdict(list)

        for seg in aligned_segments:
            if not seg.get("in_scope", True) or seg.get("block_type") in {"reference", "unreadable_page", "equation_block"}:
                continue
            src = seg.get("source_text", "")
            tgt = seg.get("target_text", "")
            if not src:
                continue
            matched_full = bool(pat_main.search(src))
            matched_acr = bool(pat_acr and pat_acr.search(src))
            if not (matched_full or matched_acr):
                continue

            term_total += 1
            total_checks += 1
            sec_label = f"{seg.get('block_type', 'paragraph')}:{seg.get('section', '')}"

            # Check forbidden variants first
            hit_forbidden = [fv for fv in forbidden if fv and fv in tgt]
            if hit_forbidden:
                violations.append(
                    {
                        "severity": "MAJOR",
                        "code": "GLOSSARY_FORBIDDEN_VARIANT",
                        "seg_id": seg["seg_id"],
                        "section": sec_label,
                        "source_term": src_term,
                        "expected_target": tgt_term,
                        "forbidden_found": hit_forbidden,
                        "target_excerpt": tgt[:180],
                        "suggestion": f"Replace forbidden variant {hit_forbidden} with locked term '{tgt_term}'.",
                    }
                )
                continue

            # If full term appeared in source, require canonical target_term or allowed alias
            if matched_full:
                allowed = [tgt_term] + list(aliases)
                found_variant = next((v for v in allowed if v in tgt), None)
            else:
                # Only acronym appeared in source: accept acronym itself OR locked target term
                found_variant = next((v for v in accepted_targets if v in tgt), None)

            if found_variant is not None:
                term_matched += 1
                matched_checks += 1
                sections_seen[found_variant].append(seg["seg_id"])
            else:
                violations.append(
                    {
                        "severity": "MAJOR",
                        "code": "GLOSSARY_TERM_DRIFT",
                        "seg_id": seg["seg_id"],
                        "section": sec_label,
                        "source_term": src_term if matched_full else acr,
                        "expected_target": tgt_term,
                        "allowed_aliases": aliases,
                        "target_excerpt": tgt[:180],
                        "suggestion": f"Align translation of '{src_term}' in {seg['seg_id']} to locked term '{tgt_term}'.",
                    }
                )

        # Cross-section alias drift notice (if both primary and alias were mixed across the same paper)
        if len(sections_seen) > 1 and tgt_term in sections_seen:
            used_aliases = {k: v for k, v in sections_seen.items() if k != tgt_term}
            # Ignore acronym-only co-usage when full target_term is used elsewhere
            non_acr_aliases = {k: v for k, v in used_aliases.items() if k != acr}
            if non_acr_aliases:
                violations.append(
                    {
                        "severity": "MINOR",
                        "code": "GLOSSARY_ALIAS_MIXING",
                        "seg_id": next(iter(non_acr_aliases.values()))[0],
                        "section": "cross-document",
                        "source_term": src_term,
                        "expected_target": tgt_term,
                        "variants_used": {k: len(v) for k, v in sections_seen.items()},
                        "suggestion": f"Unify alias variants {list(non_acr_aliases.keys())} to primary locked term '{tgt_term}' for strict consistency.",
                    }
                )

        if term_total > 0:
            per_term_stats.append(
                {
                    "source_term": src_term,
                    "target_term": tgt_term,
                    "occurrences": term_total,
                    "matched": term_matched,
                    "consistency_rate": round(term_matched / term_total, 4),
                }
            )

    rate = round(matched_checks / total_checks, 4) if total_checks > 0 else 1.0
    return {
        "locked_terms_count": len(locked),
        "total_term_checks": total_checks,
        "matched_term_checks": matched_checks,
        "glossary_consistency_rate": rate,
        "violations": violations,
        "per_term_stats": per_term_stats,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract, merge, packetize, and audit scientific translation glossaries.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ext = sub.add_parser("extract", help="Extract candidate terms and merge with optional case/user/starter glossaries.")
    p_ext.add_argument("--segments", required=True)
    p_ext.add_argument("--out", required=True)
    p_ext.add_argument("--case-glossary", help="Optional JSON glossary from case.json.")
    p_ext.add_argument("--user-glossary", help="Optional user JSON glossary.")
    p_ext.add_argument("--starter-glossary", help="Optional starter JSON glossary.")

    p_pkt = sub.add_parser("packetize", help="Build context-carrying translation packets with active glossary slices.")
    p_pkt.add_argument("--segments", required=True)
    p_pkt.add_argument("--glossary", required=True)
    p_pkt.add_argument("--out", required=True)
    p_pkt.add_argument("--max-chars", type=int, default=2200)

    args = parser.parse_args()
    seg_doc = read_json_utf8(args.segments)
    segments = seg_doc.get("segments", [])

    if args.cmd == "extract":
        def _load_entries(path: str | None) -> list[dict[str, Any]]:
            if not path:
                return []
            raw = read_json_utf8(path)
            if isinstance(raw, dict):
                return raw.get("entries", [])
            if isinstance(raw, list):
                return raw
            return []

        merged = merge_glossaries(
            segments=segments,
            case_glossary=_load_entries(args.case_glossary),
            user_glossary=_load_entries(args.user_glossary),
            starter_glossary=_load_entries(args.starter_glossary),
        )
        write_json_utf8(args.out, merged)
        print(
            json.dumps(
                {
                    "status": "ok",
                    "out": args.out,
                    "total_entries": merged["total_entries"],
                    "locked_count": merged["locked_count"],
                    "candidate_count": merged["candidate_count"],
                },
                ensure_ascii=False,
            )
        )
        return 0

    glossary_data = read_json_utf8(args.glossary)
    packets = build_translation_packets(segments, glossary_data, max_chars=args.max_chars)
    write_json_utf8(args.out, {"schema_version": "1.0", "packet_count": len(packets), "packets": packets})
    print(json.dumps({"status": "ok", "out": args.out, "packet_count": len(packets)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
