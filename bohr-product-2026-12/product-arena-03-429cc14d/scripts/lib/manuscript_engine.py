"""Manuscript citation engine: claim-level placement, cascading renumbering,
bidirectional text-list cross-reference sync, and sentence-level claim-source audit.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .dedup_and_verify import (
    author_surnames,
    extract_surname,
    normalize_title,
    title_tokens,
)
from .formatter import (
    format_in_text_author_year,
    format_reference_entry,
)
from .parsers import CJK_RE, has_cjk, parse_plain_ref_lines


REF_HEADER_RE = re.compile(
    r"^(?:#{1,6}\s*(?:References|Bibliography|Works\s+Cited|参考文献|引用文献)\s*$"
    r"|\*\*(?:References|参考文献)\*\*\s*$"
    r"|(?:References|Bibliography|参考文献)\s*[:：]?\s*$"
    r"|\\section\*?\{(?:References|Bibliography|参考文献)\}\s*$"
    r"|\\begin\{thebibliography\}.*)$",
    re.IGNORECASE | re.MULTILINE,
)

CAPTION_LINE_RE = re.compile(
    r"^(?:\*\*|__)?(?:Fig(?:ure)?\.?\s*\d+|Table\s*\d+|图\s*\d+|表\s*\d+|\\caption\{)",
    re.IGNORECASE,
)

APPENDIX_HEADER_RE = re.compile(
    r"^(?:#{1,6}\s*(?:Appendix|Supplementary|附录|补充材料)|\\appendix\b)",
    re.IGNORECASE,
)

PLACEHOLDER_CITE_RE = re.compile(
    r"\[(?:CITATION\s*NEEDED|CITE(?:\s*HERE)?|REF(?:ERENCE)?\s*NEEDED|待补引|待引用|需补引|\?+|TBD)\]",
    re.IGNORECASE,
)

LATEX_CITE_RE = re.compile(
    r"(\\(?:cite|citep|citet|parencite|textcite|autocite|cites)\*?(?:\[[^\]]*\])*\{)([^}]+)(\})"
)

PANDOC_CITE_RE = re.compile(r"\[((?:@[A-Za-z0-9_:\-\.]+(?:\s*;\s*)?)+)\]")

# Numeric brackets: [1], [1, 2], [1-3], [1,3–5], ^[1]^, <sup>[1]</sup>
# Excludes markdown links [1](url), footnote defs [^1]:, and GB/T doc tags [J]/[C]
NUMERIC_CITE_RE = re.compile(
    r"(?:(?P<sup_open>\^|<sup>)\s*)?\[(?P<nums>\d+(?:\s*[-–—,，]\s*\d+)*)\](?:\s*(?P<sup_close>\^|</sup>))?(?!\s*[\(:：])"
)

FOOTNOTE_CITE_RE = re.compile(r"\[\^(\d+)\](?!:)")

AUTHOR_YEAR_PAREN_RE = re.compile(
    r"(?P<open>[\(（])"
    r"(?P<body>(?:[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|&|and)\s+[A-Z][A-Za-z'\-]+|\s+et\s+al\.?)?"
    r"|[\u4e00-\u9fff]{2,4}(?:等|和[\u4e00-\u9fff]{2,4})?)"
    r"\s*[,，]\s*(?:1[89]\d{2}|20[0-3]\d)[a-z]?"
    r"(?:\s*[;；]\s*"
    r"(?:[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|&|and)\s+[A-Z][A-Za-z'\-]+|\s+et\s+al\.?)?"
    r"|[\u4e00-\u9fff]{2,4}(?:等|和[\u4e00-\u9fff]{2,4})?)"
    r"\s*[,，]\s*(?:1[89]\d{2}|20[0-3]\d)[a-z]?)*)"
    r"(?P<close>[\)）])"
)

CLAIM_CUE_RE = re.compile(
    r"(?:\b(?:previous\s+stud(?:y|ies)|prior\s+work|recent\s+(?:work|studies|research)|"
    r"reported\s+that|demonstrated\s+that|showed\s+that|proposed\s+by|according\s+to|"
    r"outperforms?|achieves?|reduces?|improves?|benchmark|meta-analysis|survey)\b"
    r"|研究表明|已有(?:研究|工作|文献)|先前(?:研究|工作)|文献(?:指出|报道|表明)|"
    r"据报道|首次提出|显著(?:提高|降低|优于|改善)|准确率|提升(?:了)?\s*\d|\d+(?:\.\d+)?\s*%)",
    re.IGNORECASE,
)

NUMBER_TOKEN_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|fold|x|倍|ms|s|nm|μm|mm|kg|mg|K|°C|eV|GPa|MPa)?\b", re.IGNORECASE)

POS_POLARITY_RE = re.compile(r"\b(increase[sd]?|improve[sd]?|higher|outperform[sd]?|enhance[sd]?|significant(?:ly)?\s+gain)\b|提高|增加|增强|优于|显著改善", re.IGNORECASE)
NEG_POLARITY_RE = re.compile(r"\b(decrease[sd]?|degrade[sd]?|lower|worse|no\s+significant|fail(?:s|ed)?\s+to|inhibit[sd]?)\b|降低|减少|下降|无显著|抑制|劣于", re.IGNORECASE)


def split_manuscript_and_inline_refs(text: str) -> Tuple[str, str, str, int]:
    """Split manuscript into (body_text, ref_header, inline_ref_text, ref_start_line)."""
    if not text:
        return "", "", "", 1
    m = REF_HEADER_RE.search(text)
    if not m:
        return text, "", "", text.count("\n") + 1
    start = m.start()
    body = text[:start].rstrip()
    header_line = m.group(0).strip()
    rest = text[m.end() :]
    ref_start_line = text.count("\n", 0, m.end()) + 1
    # Check if an Appendix follows References
    app_m = APPENDIX_HEADER_RE.search(rest)
    if app_m:
        inline_refs = rest[: app_m.start()].strip()
        # Keep appendix inside body so appendix citations get renumbered & audited
        appendix_tail = rest[app_m.start() :].strip()
        body = body + "\n\n" + appendix_tail
        return body, header_line, inline_refs, ref_start_line
    return body, header_line, rest.strip(), ref_start_line


def extract_inline_references(manuscript_text: str, source_name: str) -> Tuple[List[Dict[str, Any]], str, str]:
    """Extract inline bibliography entries from the manuscript before deduplication."""
    body, header, inline_ref_text, start_line = split_manuscript_and_inline_refs(manuscript_text)
    if not inline_ref_text.strip():
        return [], body, header
    # Handle LaTeX \bibitem{key} ...
    if "\\bibitem" in inline_ref_text:
        recs: List[Dict[str, Any]] = []
        bibitems = re.split(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", inline_ref_text)
        idx = 1
        for k in range(1, len(bibitems) - 1, 2):
            bkey = bibitems[k].strip()
            bbody = re.sub(r"\\end\{thebibliography\}.*$", "", bibitems[k + 1], flags=re.S).strip()
            parsed, _ = parse_plain_ref_lines(f"[{idx}] {bbody}", f"{source_name}#inline_refs", base_line=start_line + idx)
            if parsed:
                parsed[0]["raw_key"] = bkey
                parsed[0]["original_index"] = idx
                recs.append(parsed[0])
            idx += 1
        return recs, body, header

    recs, _ = parse_plain_ref_lines(inline_ref_text, f"{source_name}#inline_refs", base_line=start_line)
    return recs, body, header


def expand_numeric_spec(spec: str) -> List[int]:
    nums: List[int] = []
    for part in re.split(r"[,，]", spec):
        part = part.strip()
        if not part:
            continue
        rm = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", part)
        if rm:
            a, b = int(rm.group(1)), int(rm.group(2))
            if a <= b and (b - a) <= 50:
                nums.extend(range(a, b + 1))
            else:
                nums.extend([a, b])
        elif part.isdigit():
            nums.append(int(part))
    return nums


def format_numeric_group(
    nums: List[int],
    style: str,
    styles_cfg: Dict[str, Any],
    use_superscript: bool,
) -> str:
    unique_sorted = sorted(set(nums))
    if not unique_sorted:
        return ""
    style_obj = styles_cfg.get("styles", {}).get(style, {})
    it = style_obj.get("in_text", {})
    range_sep = it.get("range_separator", "-")
    multi_sep = it.get("multi_separator", ",")
    min_run = int(it.get("compress_ranges_min", 3))

    groups: List[str] = []
    i = 0
    while i < len(unique_sorted):
        start = unique_sorted[i]
        end = start
        while i + 1 < len(unique_sorted) and unique_sorted[i + 1] == end + 1:
            end = unique_sorted[i + 1]
            i += 1
        if (end - start + 1) >= min_run:
            groups.append(f"{start}{range_sep}{end}")
        elif end > start:
            groups.append(f"{start}{multi_sep}{end}")
        else:
            groups.append(str(start))
        i += 1
    inner = multi_sep.join(groups)
    if style == "Vancouver" and not use_superscript:
        return f"({inner})"
    if use_superscript:
        return f"^[{inner}]^"
    return f"[{inner}]"


def build_lookup_indices(canonical_records: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_id: Dict[str, Dict[str, Any]] = {}
    by_alias_key: Dict[str, str] = {}
    by_orig_index: Dict[int, str] = {}
    by_author_year: Dict[Tuple[str, str], List[str]] = {}

    for rec in canonical_records:
        cid = rec["canonical_id"]
        by_id[cid] = rec
        by_alias_key[cid.lower()] = cid
        for ak in rec.get("alias_keys", []):
            by_alias_key[ak.lower()] = cid
        for sid in rec.get("merged_source_ids", []):
            by_alias_key[sid.lower()] = cid
        for oidx in rec.get("original_indices", []):
            by_orig_index[oidx] = cid
        yr = (rec.get("year") or "").strip()[:4]
        surnames = author_surnames(rec)
        if surnames and yr:
            by_author_year.setdefault((surnames[0], yr), []).append(cid)

    # Also allow fallback 1-based positional index if library has no original_index
    positional_index = {i: rec["canonical_id"] for i, rec in enumerate(canonical_records, start=1)}
    return {
        "by_id": by_id,
        "by_alias_key": by_alias_key,
        "by_orig_index": by_orig_index,
        "by_author_year": by_author_year,
        "positional_index": positional_index,
    }


def lexical_overlap_score(sentence: str, rec: Dict[str, Any]) -> Tuple[float, List[str]]:
    sent_toks = title_tokens(sentence)
    rec_text = " ".join([
        rec.get("title", ""),
        rec.get("title_en", ""),
        rec.get("title_zh", ""),
        " ".join(rec.get("keywords", [])),
        rec.get("abstract", ""),
        rec.get("linked_source_excerpt", "")[:2500],
    ])
    rec_toks = title_tokens(rec_text)
    overlap = sorted(sent_toks & rec_toks) if (sent_toks and rec_toks) else []

    title_toks = title_tokens(" ".join([rec.get("title", ""), rec.get("title_en", ""), rec.get("title_zh", "")]))
    title_overlap = (sent_toks & title_toks) if (sent_toks and title_toks) else set()

    recall_sent = (len(overlap) / max(1, min(len(sent_toks), 14))) if sent_toks else 0.0
    title_boost = (len(title_overlap) / max(1, min(len(title_toks), 8))) if title_toks else 0.0

    # Author surname or year mention bonus (works across CN/EN manuscripts)
    sent_l = sentence.lower()
    surnames = author_surnames(rec)
    author_bonus = 0.25 if any(sn and len(sn) >= 2 and sn in sent_l for sn in surnames[:2]) else 0.0
    year_bonus = 0.10 if rec.get("year") and rec["year"] in sentence else 0.0

    # Shared specific quantitative figures bonus (percentages/decimals like 18.5%, 3.2-fold)
    sent_nums = set(re.findall(r"\d+(?:\.\d+)?%?", sentence))
    rec_nums = set(re.findall(r"\d+(?:\.\d+)?%?", rec_text))
    num_overlap = {n for n in (sent_nums & rec_nums) if len(n) >= 2 and not re.fullmatch(r"19\d\d|20\d\d", n)}
    specific_num_overlap = {n for n in num_overlap if ("." in n or "%" in n)}
    num_bonus = min(0.28, 0.22 * len(specific_num_overlap) + 0.08 * len(num_overlap - specific_num_overlap))

    if not overlap and author_bonus == 0.0 and num_bonus == 0.0:
        return 0.0, []

    score = min(1.0, 0.45 * recall_sent + 0.35 * title_boost + author_bonus + year_bonus + num_bonus)
    evidence_terms = list(overlap[:8]) + [f"num:{x}" for x in sorted(specific_num_overlap)[:3]]
    return round(score, 4), evidence_terms


def split_sentences_with_spans(line: str) -> List[Tuple[int, int, str]]:
    """Split a paragraph line into sentences preserving exact character spans."""
    if not line.strip():
        return []
    # Protect common academic abbreviations from splitting
    protected = line
    abbr_pattern = re.compile(r"\b(?:et al|Fig|Figs|Eq|Eqs|Dr|Prof|Vol|No|pp|vs|e\.g|i\.e|Ref|Refs|Tab)\.", re.IGNORECASE)
    spans: List[Tuple[int, int, str]] = []
    start = 0
    n = len(line)
    i = 0
    while i < n:
        ch = line[i]
        is_end = False
        if ch in "。！？":
            is_end = True
        elif ch in ".!?" and (i + 1 == n or line[i + 1].isspace()):
            # Check not decimal number or abbreviation
            prev_chunk = line[max(0, i - 10) : i + 1]
            if not abbr_pattern.search(prev_chunk) and not (i > 0 and line[i - 1].isdigit() and i + 1 < n and line[i + 1].isdigit()):
                is_end = True
        if is_end:
            end = i + 1
            # Consume trailing closing quotes/brackets
            while end < n and line[end] in "\"'”’）)":
                end += 1
            seg = line[start:end]
            if seg.strip():
                spans.append((start, end, seg))
            start = end
            while start < n and line[start] == " ":
                start += 1
            i = start
            continue
        i += 1
    if start < n and line[start:].strip():
        spans.append((start, n, line[start:]))
    return spans


def classify_line_zone(line: str, in_appendix: bool) -> Tuple[str, bool]:
    stripped = line.strip()
    if APPENDIX_HEADER_RE.match(stripped):
        return "appendix_heading", True
    if stripped.startswith("#") or stripped.startswith("\\section") or stripped.startswith("\\subsection"):
        return ("appendix_heading" if in_appendix else "heading"), in_appendix
    if CAPTION_LINE_RE.match(stripped):
        return "caption", in_appendix
    return ("appendix" if in_appendix else "main_body"), in_appendix


def insert_marker_in_sentence(sentence: str, marker: str) -> str:
    """Insert citation marker right before terminal sentence punctuation (never paragraph end)."""
    m = re.search(r"([.。!?！？;；]+[\"'”’）\)]*\s*)$", sentence)
    if m:
        pos = m.start()
        prefix = sentence[:pos].rstrip()
        sep = "" if has_cjk(prefix[-3:]) or marker.startswith("^") else " "
        return f"{prefix}{sep}{marker}{sentence[pos:]}"
    return f"{sentence.rstrip()} {marker}"


def resolve_author_year_body(
    body: str,
    sentence: str,
    lookups: Dict[str, Any],
) -> Tuple[List[str], List[str]]:
    """Resolve '(Smith et al., 2023; Wang, 2024)' -> (canonical_ids, unresolved_tokens)."""
    cids: List[str] = []
    unresolved: List[str] = []
    parts = [p.strip() for p in re.split(r"[;；]", body) if p.strip()]
    for part in parts:
        ym = re.search(r"(1[89]\d{2}|20[0-3]\d)", part)
        if not ym:
            unresolved.append(part)
            continue
        yr = ym.group(1)
        auth_part = part[: ym.start()].strip(" ,，")
        auth_part = re.sub(r"\s*(?:et\s+al\.?|等).*$", "", auth_part, flags=re.I).strip()
        auth_part = re.split(r"\s+(?:&|and)\s+|和", auth_part)[0].strip()
        sn = extract_surname(auth_part)
        cands = lookups["by_author_year"].get((sn, yr), [])
        if len(cands) == 1:
            cids.append(cands[0])
        elif len(cands) > 1:
            # Disambiguate by lexical match against sentence
            scored = sorted(
                [(lexical_overlap_score(sentence, lookups["by_id"][c])[0], c) for c in cands],
                reverse=True,
            )
            cids.append(scored[0][1])
        else:
            unresolved.append(part)
    return cids, unresolved


def audit_claim_alignment(
    sentence: str,
    rec: Dict[str, Any],
    rules: Dict[str, Any],
    override_verdict: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if override_verdict:
        return {
            "verdict": override_verdict.get("verdict", "supported"),
            "alignment_score": override_verdict.get("alignment_score", 1.0),
            "matched_terms": override_verdict.get("matched_terms", []),
            "source_snippet": override_verdict.get("source_snippet", (rec.get("abstract") or rec.get("title") or "")[:240]),
            "rationale": override_verdict.get("rationale", "Verified via semantic review override."),
        }

    cm = rules.get("verification_and_audit", {}).get("claim_matching", {})
    supp_thr = float(cm.get("support_threshold", 0.24))
    weak_thr = float(cm.get("weak_match_threshold", 0.10))

    has_substance = bool(rec.get("abstract") or rec.get("linked_source_excerpt"))
    score, matched_terms = lexical_overlap_score(sentence, rec)
    source_text = rec.get("linked_source_excerpt") or rec.get("abstract") or rec.get("title") or ""
    snippet = source_text[:240].replace("\n", " ").strip()

    # Check potential polarity contradiction when abstract/full-text exists (works cross-lingually CN<->EN)
    if has_substance:
        s_pos, s_neg = bool(POS_POLARITY_RE.search(sentence)), bool(NEG_POLARITY_RE.search(sentence))
        r_pos, r_neg = bool(POS_POLARITY_RE.search(source_text)), bool(NEG_POLARITY_RE.search(source_text))
        if (s_pos and not s_neg and r_neg and not r_pos) or (s_neg and not s_pos and r_pos and not r_neg):
            return {
                "verdict": "potential_mismatch",
                "alignment_score": score,
                "matched_terms": matched_terms,
                "source_snippet": snippet,
                "rationale": (
                    f"Sentence polarity appears opposite to cited source text (overlap terms: {', '.join(matched_terms[:5]) or 'cross-lingual'}). "
                    "Requires manual verification against full text."
                ),
            }

    if not has_substance:
        verdict = "likely_supported" if score >= supp_thr else "unverifiable_metadata_only"
        rationale = (
            f"Title/author overlap score={score:.2f} (terms: {', '.join(matched_terms[:5])}), "
            "but abstract/full text was not provided in input materials."
        )
        return {
            "verdict": verdict,
            "alignment_score": score,
            "matched_terms": matched_terms,
            "source_snippet": snippet,
            "rationale": rationale,
        }

    if score >= supp_thr:
        return {
            "verdict": "supported",
            "alignment_score": score,
            "matched_terms": matched_terms,
            "source_snippet": snippet,
            "rationale": f"Sentence aligns with cited title/abstract/source (score={score:.2f}; terms: {', '.join(matched_terms[:6])}).",
        }
    if score >= weak_thr:
        return {
            "verdict": "weak_match_needs_review",
            "alignment_score": score,
            "matched_terms": matched_terms,
            "source_snippet": snippet,
            "rationale": f"Low lexical alignment (score={score:.2f}) with cited abstract/source; confirm exact claim support.",
        }
    return {
        "verdict": "potential_mismatch",
        "alignment_score": score,
        "matched_terms": matched_terms,
        "source_snippet": snippet,
        "rationale": f"Very low topical overlap (score={score:.2f}) between in-text claim and cited record; possible mis-citation.",
    }


def process_manuscript(
    manuscript: Optional[Dict[str, Any]],
    canonical_records: List[Dict[str, Any]],
    target_style: str,
    citation_mode: str,
    use_superscript: bool,
    styles_cfg: Dict[str, Any],
    rules: Dict[str, Any],
    overrides: Optional[Dict[str, Any]] = None,
    allow_auto_insert: bool = True,
) -> Dict[str, Any]:
    """Execute claim-level insertion, cascading renumbering, cross-ref sync, and claim audit."""
    overrides = overrides or {}
    lookups = build_lookup_indices(canonical_records)

    if manuscript is None or not manuscript.get("text", "").strip():
        # No manuscript provided — format the full deduplicated bibliography cleanly
        ordered_entries = []
        for idx, rec in enumerate(canonical_records, start=1):
            num = idx if citation_mode in ("numeric", "footnote") else None
            ordered_entries.append({
                "number": num,
                "canonical_id": rec["canonical_id"],
                "formatted": format_reference_entry(rec, target_style, styles_cfg, index_num=num),
                "year_suffix": "",
                "cited_count": 0,
            })
        return {
            "revised_manuscript": "",
            "original_body": "",
            "reference_entries": ordered_entries,
            "citation_occurrences": [],
            "insertion_actions": [],
            "renumbering_map": [],
            "ghost_citations": [],
            "orphan_references": [],
            "claim_audit": [],
            "numbering_defects_detected": [],
            "review_candidates": [],
            "edit_diff": "",
            "zones_covered": [],
        }

    is_latex = manuscript.get("ext", "").lower() == ".tex"
    orig_text = manuscript["text"]
    body_text, orig_ref_header, _, _ = split_manuscript_and_inline_refs(orig_text)

    if isinstance(overrides.get("manuscript_override"), str) and overrides["manuscript_override"].strip():
        body_text, _, _, _ = split_manuscript_and_inline_refs(overrides["manuscript_override"])

    lines = body_text.splitlines()
    # Map explicit overrides for citation insertions by line or sentence substring
    override_insertions = overrides.get("citation_insertions") or []
    override_claim_verdicts = {}
    for cv in (overrides.get("claim_verdicts") or []):
        if isinstance(cv, dict) and cv.get("occurrence_id"):
            override_claim_verdicts[str(cv["occurrence_id"])] = cv

    # Pass 1: Scan lines, detect existing citations, handle placeholders & claim-level insertions
    parsed_lines: List[Dict[str, Any]] = []
    in_appendix = False
    zones_seen: Set[str] = set()
    insertion_actions: List[Dict[str, Any]] = []
    review_candidates: List[Dict[str, Any]] = []
    numbering_defects: List[Dict[str, Any]] = []
    seen_orig_numbers: List[int] = []
    cm_cfg = rules.get("verification_and_audit", {}).get("claim_matching", {})
    auto_thr = float(cm_cfg.get("auto_insert_threshold", 0.42))
    rev_thr = float(cm_cfg.get("review_queue_threshold", 0.20))

    for line_idx, raw_line in enumerate(lines, start=1):
        zone, in_appendix = classify_line_zone(raw_line, in_appendix)
        zones_seen.add(zone)
        working_line = raw_line

        # Apply manual override insertions targeting this line or substring
        for ins in override_insertions:
            if not isinstance(ins, dict):
                continue
            target_line = ins.get("line")
            target_sub = ins.get("sentence_contains") or ""
            target_cids = ins.get("canonical_ids") or ([ins["canonical_id"]] if ins.get("canonical_id") else [])
            if not target_cids:
                continue
            matched_here = (target_line == line_idx) or (target_sub and target_sub in working_line)
            if matched_here and not ins.get("_applied"):
                valid_cids = [lookups["by_alias_key"].get(str(c).lower(), str(c)) for c in target_cids]
                placeholder_token = "{{CITE:" + ",".join(valid_cids) + "}}"
                if PLACEHOLDER_CITE_RE.search(working_line):
                    working_line = PLACEHOLDER_CITE_RE.sub(placeholder_token, working_line, count=1)
                else:
                    working_line = insert_marker_in_sentence(working_line, placeholder_token)
                ins["_applied"] = True
                insertion_actions.append({
                    "line": line_idx,
                    "zone": zone,
                    "canonical_ids": valid_cids,
                    "trigger": "overrides.json",
                    "confidence": 1.0,
                    "evidence": ins.get("rationale", "Explicitly inserted via overrides.json."),
                    "sentence_preview": raw_line.strip()[:160],
                })

        # Automatic claim-level placement (ONLY in main_body / appendix prose — NEVER in headings or captions!)
        if allow_auto_insert and zone in ("main_body", "appendix") and canonical_records:
            sents = split_sentences_with_spans(working_line)
            rebuilt_parts: List[str] = []
            cursor = 0
            for s_start, s_end, sent in sents:
                rebuilt_parts.append(working_line[cursor:s_start])
                cursor = s_end
                has_placeholder = bool(PLACEHOLDER_CITE_RE.search(sent))
                has_existing = bool(
                    LATEX_CITE_RE.search(sent)
                    or PANDOC_CITE_RE.search(sent)
                    or NUMERIC_CITE_RE.search(sent)
                    or AUTHOR_YEAR_PAREN_RE.search(sent)
                    or FOOTNOTE_CITE_RE.search(sent)
                    or "{{CITE:" in sent
                )
                if has_placeholder or (not has_existing and CLAIM_CUE_RE.search(sent)):
                    scored = []
                    for rec in canonical_records:
                        sc, terms = lexical_overlap_score(sent, rec)
                        if sc > 0:
                            scored.append((sc, rec["canonical_id"], terms, rec.get("title", "")))
                    scored.sort(reverse=True)
                    if has_placeholder:
                        if scored and scored[0][0] >= 0.22:
                            chosen = [scored[0][1]]
                            # Support single-sentence multi-citation if second record is also strong and distinct
                            if len(scored) >= 2 and scored[1][0] >= max(auto_thr, scored[0][0] * 0.80):
                                chosen.append(scored[1][1])
                            tok = "{{CITE:" + ",".join(chosen) + "}}"
                            sent = PLACEHOLDER_CITE_RE.sub(tok, sent, count=1)
                            insertion_actions.append({
                                "line": line_idx,
                                "zone": zone,
                                "canonical_ids": chosen,
                                "trigger": "explicit_placeholder",
                                "confidence": scored[0][0],
                                "evidence": f"Matched terms: {', '.join(scored[0][2][:6])}",
                                "sentence_preview": sent.strip()[:160],
                            })
                        else:
                            review_candidates.append({
                                "type": "CITATION_NEEDED",
                                "line": line_idx,
                                "zone": zone,
                                "sentence": sent.strip(),
                                "candidates": [
                                    {"canonical_id": cid, "score": sc, "title": t, "terms": tm[:5]}
                                    for sc, cid, tm, t in scored[:3]
                                ],
                                "reason": "Explicit citation placeholder could not be matched with sufficient confidence; manual confirmation required.",
                            })
                    else:
                        if scored and scored[0][0] >= auto_thr:
                            chosen = [scored[0][1]]
                            if len(scored) >= 2 and scored[1][0] >= max(auto_thr, scored[0][0] * 0.85):
                                chosen.append(scored[1][1])
                            tok = "{{CITE:" + ",".join(chosen) + "}}"
                            sent = insert_marker_in_sentence(sent, tok)
                            insertion_actions.append({
                                "line": line_idx,
                                "zone": zone,
                                "canonical_ids": chosen,
                                "trigger": "uncited_claim_high_confidence",
                                "confidence": scored[0][0],
                                "evidence": f"Claim matched canonical record terms: {', '.join(scored[0][2][:6])}",
                                "sentence_preview": sent.strip()[:160],
                            })
                        elif scored and scored[0][0] >= rev_thr:
                            review_candidates.append({
                                "type": "CITATION_NEEDED",
                                "line": line_idx,
                                "zone": zone,
                                "sentence": sent.strip(),
                                "candidates": [
                                    {"canonical_id": cid, "score": sc, "title": t, "terms": tm[:5]}
                                    for sc, cid, tm, t in scored[:3]
                                ],
                                "reason": "Uncited factual claim has medium-confidence candidate source(s); verify before inserting.",
                            })
                rebuilt_parts.append(sent)
            rebuilt_parts.append(working_line[cursor:])
            working_line = "".join(rebuilt_parts)

        # Find all citation spans on working_line
        tokens: List[Dict[str, Any]] = []

        def add_span(start: int, end: int, kind: str, raw_tok: str, cids: List[str], unresolved: List[str], orig_nums: Optional[List[int]] = None, latex_cmd: str = "") -> None:
            # Avoid overlapping spans
            for existing in tokens:
                if not (end <= existing["start"] or start >= existing["end"]):
                    return
            tokens.append({
                "start": start,
                "end": end,
                "kind": kind,
                "raw": raw_tok,
                "canonical_ids": cids,
                "unresolved": unresolved,
                "orig_nums": orig_nums or [],
                "latex_cmd": latex_cmd,
            })

        # 1. Internal inserted tokens {{CITE:id1,id2}}
        for m in re.finditer(r"\{\{CITE:([^}]+)\}\}", working_line):
            ids = [x.strip() for x in m.group(1).split(",") if x.strip()]
            add_span(m.start(), m.end(), "inserted", m.group(0), ids, [])

        # 2. LaTeX \cite{...}
        for m in LATEX_CITE_RE.finditer(working_line):
            raw_keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
            cids, unres = [], []
            for rk in raw_keys:
                cid = lookups["by_alias_key"].get(rk.lower())
                if cid:
                    cids.append(cid)
                else:
                    unres.append(rk)
            add_span(m.start(), m.end(), "latex", m.group(0), cids, unres, latex_cmd=m.group(1))

        # 3. Pandoc [@key1; @key2]
        for m in PANDOC_CITE_RE.finditer(working_line):
            raw_keys = [k.strip().lstrip("@") for k in m.group(1).split(";") if k.strip()]
            cids, unres = [], []
            for rk in raw_keys:
                cid = lookups["by_alias_key"].get(rk.lower())
                if cid:
                    cids.append(cid)
                else:
                    unres.append(rk)
            add_span(m.start(), m.end(), "pandoc", m.group(0), cids, unres)

        # 4. Footnotes [^1]
        for m in FOOTNOTE_CITE_RE.finditer(working_line):
            num = int(m.group(1))
            cid = lookups["by_orig_index"].get(num) or lookups["positional_index"].get(num)
            add_span(m.start(), m.end(), "footnote", m.group(0), [cid] if cid else [], [] if cid else [m.group(0)], orig_nums=[num])

        # 5. Numeric brackets [1], [1, 3-5], ^[1]^
        for m in NUMERIC_CITE_RE.finditer(working_line):
            nums = expand_numeric_spec(m.group("nums"))
            cids, unres = [], []
            for num in nums:
                seen_orig_numbers.append(num)
                cid = lookups["by_orig_index"].get(num)
                if not cid and not lookups["by_orig_index"]:
                    cid = lookups["positional_index"].get(num)
                if cid:
                    cids.append(cid)
                else:
                    unres.append(f"[{num}]")
            add_span(m.start(), m.end(), "numeric", m.group(0), cids, unres, orig_nums=nums)

        # 6. Author-Year parenthetical
        for m in AUTHOR_YEAR_PAREN_RE.finditer(working_line):
            cids, unres = resolve_author_year_body(m.group("body"), working_line, lookups)
            add_span(m.start(), m.end(), "author_year", m.group(0), cids, unres)

        tokens.sort(key=lambda t: t["start"])
        parsed_lines.append({
            "line_no": line_idx,
            "zone": zone,
            "text": working_line,
            "tokens": tokens,
        })

    # Detect original numbering defects before renumbering
    if seen_orig_numbers:
        first_order = []
        for n in seen_orig_numbers:
            if n not in first_order:
                first_order.append(n)
        expected_seq = list(range(1, max(first_order) + 1))
        missing_nums = sorted(set(expected_seq) - set(first_order))
        if missing_nums:
            numbering_defects.append({
                "code": "NUMBERING_GAP",
                "detail": f"Original manuscript skipped citation number(s): {missing_nums}.",
            })
        if first_order != sorted(first_order):
            numbering_defects.append({
                "code": "NUMBERING_OUT_OF_ORDER",
                "detail": f"Original first-appearance order was non-sequential: {first_order[:15]}.",
            })

    # Pass 2: Determine canonical order & numbering / author-year disambiguation
    cited_order: List[str] = []
    cite_counts: Dict[str, int] = {}
    for pl in parsed_lines:
        for tok in pl["tokens"]:
            for cid in tok["canonical_ids"]:
                if cid in lookups["by_id"]:
                    cite_counts[cid] = cite_counts.get(cid, 0) + 1
                    if cid not in cited_order:
                        cited_order.append(cid)

    cid_to_new_num: Dict[str, int] = {}
    cid_to_year_suffix: Dict[str, str] = {}

    if citation_mode in ("numeric", "footnote"):
        ordered_cids = list(cited_order)
        for idx, cid in enumerate(ordered_cids, start=1):
            cid_to_new_num[cid] = idx
    else:
        # Author-year: sort alphabetically by first author surname, year, title
        ordered_cids = sorted(
            cited_order,
            key=lambda c: (
                extract_surname(lookups["by_id"][c]["authors"][0]) if lookups["by_id"][c].get("authors") else "zzz",
                lookups["by_id"][c].get("year") or "9999",
                normalize_title(lookups["by_id"][c].get("title", "")),
            ),
        )
        # Disambiguate same (in-text author display, year) -> 2023a, 2023b
        ay_groups: Dict[str, List[str]] = {}
        for cid in ordered_cids:
            base_label = format_in_text_author_year(lookups["by_id"][cid], target_style, year_suffix="")
            ay_groups.setdefault(base_label, []).append(cid)
        for grp in ay_groups.values():
            if len(grp) > 1:
                for idx, cid in enumerate(grp):
                    cid_to_year_suffix[cid] = chr(ord("a") + idx)

    # Pass 3: Rewrite lines cleanly, build citation occurrences, renumbering map, ghost list, claim audit
    rewritten_lines: List[str] = []
    citation_occurrences: List[Dict[str, Any]] = []
    renumbering_map: List[Dict[str, Any]] = []
    ghost_citations: List[Dict[str, Any]] = []
    claim_audit: List[Dict[str, Any]] = []
    occ_counter = 0

    for pl in parsed_lines:
        txt = pl["text"]
        line_no = pl["line_no"]
        zone = pl["zone"]
        sents = split_sentences_with_spans(txt)

        def sentence_for_pos(pos: int) -> str:
            for s_st, s_en, seg in sents:
                if s_st <= pos <= s_en:
                    return seg.strip()
            return txt.strip()

        out_chunks: List[str] = []
        cursor = 0
        for tok in pl["tokens"]:
            out_chunks.append(txt[cursor : tok["start"]])
            cursor = tok["end"]
            occ_counter += 1
            occ_id = f"occ_{occ_counter:04d}"
            sent_text = sentence_for_pos(tok["start"])

            valid_cids = []
            for c in tok["canonical_ids"]:
                if c in lookups["by_id"] and c not in valid_cids:
                    valid_cids.append(c)
            unresolved = list(tok["unresolved"])

            # Render synchronized marker
            if is_latex and tok["kind"] == "latex":
                keys = valid_cids + unresolved
                new_marker = f"{tok['latex_cmd']}{','.join(keys)}}}"
            elif citation_mode == "footnote":
                parts = [f"[^{cid_to_new_num[c]}]" for c in valid_cids]
                if unresolved:
                    parts.append(f"[UNRESOLVED:{','.join(unresolved)}]")
                new_marker = "".join(parts)
            elif citation_mode == "numeric":
                nums = [cid_to_new_num[c] for c in valid_cids]
                rendered = format_numeric_group(nums, target_style, styles_cfg, use_superscript) if nums else ""
                if unresolved:
                    u_str = f"[UNRESOLVED:{','.join(unresolved)}]"
                    new_marker = f"{rendered}{u_str}" if rendered else u_str
                else:
                    new_marker = rendered
            else:
                ay_parts = [
                    format_in_text_author_year(lookups["by_id"][c], target_style, cid_to_year_suffix.get(c, ""))
                    for c in valid_cids
                ]
                if unresolved:
                    ay_parts.extend([f"UNRESOLVED:{u}" for u in unresolved])
                if target_style == "GB/T 7714-2015" and valid_cids and all(lookups["by_id"][c].get("language") == "zh" for c in valid_cids):
                    new_marker = "（" + "；".join(ay_parts) + "）"
                else:
                    new_marker = "(" + "; ".join(ay_parts) + ")"

            out_chunks.append(new_marker)

            occ_rec = {
                "occurrence_id": occ_id,
                "line": line_no,
                "zone": zone,
                "original_marker": tok["raw"],
                "new_marker": new_marker,
                "canonical_ids": valid_cids,
                "unresolved_tokens": unresolved,
            }
            citation_occurrences.append(occ_rec)

            if tok["raw"] != new_marker:
                renumbering_map.append({
                    "occurrence_id": occ_id,
                    "line": line_no,
                    "zone": zone,
                    "original_marker": tok["raw"],
                    "new_marker": new_marker,
                    "canonical_ids": valid_cids,
                })

            for u in unresolved:
                ghost_citations.append({
                    "code": "GHOST_CITATION",
                    "occurrence_id": occ_id,
                    "line": line_no,
                    "zone": zone,
                    "token": u,
                    "sentence": sent_text[:220],
                    "detail": f"In-text citation '{u}' at line {line_no} does not match any record in the provided bibliography.",
                })

            for cid in valid_cids:
                rec = lookups["by_id"][cid]
                ov = override_claim_verdicts.get(occ_id)
                audit_res = audit_claim_alignment(sent_text, rec, rules, override_verdict=ov)
                claim_audit.append({
                    "occurrence_id": occ_id,
                    "line": line_no,
                    "zone": zone,
                    "citation_marker": new_marker,
                    "canonical_id": cid,
                    "cited_title": rec.get("title", ""),
                    "claim_sentence": sent_text[:260],
                    **audit_res,
                })

        out_chunks.append(txt[cursor:])
        rewritten_lines.append("".join(out_chunks))

    revised_body = "\n".join(rewritten_lines).rstrip()

    # Build synchronized reference list
    reference_entries: List[Dict[str, Any]] = []
    formatted_lines: List[str] = []
    for cid in ordered_cids:
        rec = lookups["by_id"][cid]
        num = cid_to_new_num.get(cid)
        ysuf = cid_to_year_suffix.get(cid, "")
        formatted = format_reference_entry(rec, target_style, styles_cfg, index_num=num, year_suffix=ysuf)
        reference_entries.append({
            "number": num,
            "canonical_id": cid,
            "year_suffix": ysuf,
            "cited_count": cite_counts.get(cid, 0),
            "formatted": formatted,
            "source_files": rec.get("source_files", []),
            "doi": rec.get("doi", ""),
            "missing_fields": rec.get("missing_fields", []),
        })
        formatted_lines.append(formatted)

    # Orphan references (in canonical library, never cited)
    cited_set = set(ordered_cids)
    orphan_references: List[Dict[str, Any]] = []
    for rec in canonical_records:
        if rec["canonical_id"] not in cited_set:
            orphan_references.append({
                "code": "ORPHAN_REFERENCE",
                "canonical_id": rec["canonical_id"],
                "title": rec.get("title", ""),
                "source_files": rec.get("source_files", []),
                "detail": f"Reference '{rec['canonical_id']}' ({rec.get('title', '')[:80]}) is in the bibliography but never cited in the manuscript.",
            })

    # Reconstruct complete editable revised manuscript with synchronized reference list
    if is_latex:
        if "\\begin{thebibliography}" in orig_text:
            bib_block = ["\\begin{thebibliography}{99}"]
            for entry in reference_entries:
                bib_block.append(f"\\bibitem{{{entry['canonical_id']}}} {entry['formatted']}")
            bib_block.append("\\end{thebibliography}")
            revised_manuscript = revised_body + "\n\n" + "\n".join(bib_block) + "\n"
        else:
            revised_manuscript = revised_body + "\n"
    else:
        default_hdr = "## 参考文献" if (has_cjk(revised_body) or target_style == "GB/T 7714-2015") else "## References"
        hdr = orig_ref_header if (orig_ref_header and not orig_ref_header.startswith("\\")) else default_hdr
        if formatted_lines:
            revised_manuscript = revised_body + f"\n\n{hdr}\n\n" + "\n".join(formatted_lines) + "\n"
        else:
            revised_manuscript = revised_body + "\n"

    diff_lines = list(
        difflib.unified_diff(
            orig_text.splitlines(),
            revised_manuscript.splitlines(),
            fromfile=f"original/{manuscript['name']}",
            tofile=f"revised/{manuscript['name']}",
            lineterm="",
        )
    )

    return {
        "revised_manuscript": revised_manuscript,
        "original_body": body_text,
        "reference_entries": reference_entries,
        "citation_occurrences": citation_occurrences,
        "insertion_actions": insertion_actions,
        "renumbering_map": renumbering_map,
        "ghost_citations": ghost_citations,
        "orphan_references": orphan_references,
        "claim_audit": claim_audit,
        "numbering_defects_detected": numbering_defects,
        "review_candidates": review_candidates,
        "edit_diff": "\n".join(diff_lines) + ("\n" if diff_lines else ""),
        "zones_covered": sorted(zones_seen),
    }
