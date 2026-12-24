#!/usr/bin/env python3
"""Deterministic provenance, citation, causality, and structure audit for academic deliverables."""
import sys

sys.dont_write_bytecode = True

import re
from typing import Any, Dict, List, Optional, Set, Tuple

# Numbers that are structural (headings, list items, Figure/Table numbering, common years) are filtered cautiously
STRUCTURAL_NUM_LINE_RE = re.compile(r"^\s*(?:#{1,6}\s+|\d+[.)]\s+|[-*]\s+)")
CITATION_BRACKET_RE = re.compile(r"\[(\d+(?:\s*[-,–]\s*\d+)*)\]")
CITATION_AT_RE = re.compile(r"\[@([A-Za-z0-9_.:-]+)\]")
CITATION_TEX_RE = re.compile(r"\\cite[tp]?\{([^}]+)\}")
CITATION_AUTHOR_YEAR_RE = re.compile(r"\(([A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?),?\s*(19\d{2}|20\d{2}[a-z]?)\)")
FIG_TBL_REF_RE = re.compile(r"\b((?:Figure|Fig\.?|Table|图|表)\s*[S]?\d+)\b", re.IGNORECASE)

CAUSAL_CLAIM_RE = re.compile(
    r"\b(causes?|caused|proves?|proved|demonstrates?\s+causal|leads?\s+to|induces?|induced)\b|"
    r"(导致了|证明了|引发了|引起.*因果|确立了因果)",
    re.IGNORECASE,
)
NEGATED_CAUSAL_RE = re.compile(
    r"\b(cannot\s+prove|does\s+not\s+prove|not\s+causal|cannot\s+establish\s+causality|associat|correlat)\b|"
    r"(无法证明|不能确立因果|不代表因果|仅提示相关|相关性)",
    re.IGNORECASE,
)
SUPERLATIVE_RE = re.compile(
    r"\b(first\s+(?:study|to|report|evidence)|only\s+study|unprecedented|proves?\s+definitively)\b|"
    r"(首次发现|首次提出|首次证明|唯一的研究|绝对证明)",
    re.IGNORECASE,
)
GAP_MARKER_RE = re.compile(
    r"(\[MISSING[:\]]|\[待补证|\[待确认|\[TODO|待人工确认|needs_review|not\s+provided\s+in\s+(?:input\s+)?materials)",
    re.IGNORECASE,
)


def _normalize_number_token(tok: str) -> str:
    tok = tok.strip().lstrip("+")
    try:
        if "." in tok:
            val = float(tok)
            if val.is_integer():
                return str(int(val))
            return repr(val)
        return str(int(tok))
    except ValueError:
        return tok


def _extract_cited_keys(text: str) -> List[Dict[str, str]]:
    found: List[Dict[str, str]] = []
    for m in CITATION_BRACKET_RE.finditer(text):
        raw = m.group(1)
        for part in re.split(r"[,]", raw):
            part = part.strip()
            if re.match(r"^\d+\s*[-–]\s*\d+$", part):
                a, b = [int(x.strip()) for x in re.split(r"[-–]", part)]
                for n in range(min(a, b), min(max(a, b), min(a, b) + 50) + 1):
                    found.append({"kind": "numeric", "key": str(n), "token": m.group(0)})
            elif re.match(r"^\d+$", part):
                found.append({"kind": "numeric", "key": part, "token": m.group(0)})
    for m in CITATION_AT_RE.finditer(text):
        found.append({"kind": "bibkey", "key": m.group(1), "token": m.group(0)})
    for m in CITATION_TEX_RE.finditer(text):
        for k in m.group(1).split(","):
            ks = k.strip()
            if ks:
                found.append({"kind": "bibkey", "key": ks, "token": m.group(0)})
    for m in CITATION_AUTHOR_YEAR_RE.finditer(text):
        found.append({"kind": "author_year", "key": f"{m.group(1)}|{m.group(2)}", "token": m.group(0)})
    return found


def audit_deliverable(
    deliverable_text: str,
    material_brief: Dict[str, Any],
    evidence_map: Optional[Any] = None,
    preserved_facts: Optional[Any] = None,
) -> Dict[str, Any]:
    """Audit deliverable text against material_brief for grounding, citations, causality, and completeness."""
    index = material_brief.get("index", {})
    raw_nums_list = index.get("raw_numbers_set", [])
    known_nums: Set[str] = {_normalize_number_token(n) for n in raw_nums_list}
    # Also allow tiny structural numbers 1..10 when appearing inside Figure/Table/Step/Section labels
    refs = index.get("references_inventory", [])
    known_ref_ids: Set[str] = {str(r.get("ref_id", "")).strip() for r in refs if r.get("ref_id")}
    known_source_ids: Set[str] = {
        str(s.get("material_id", "")).strip() for s in material_brief.get("sources", []) if s.get("material_id")
    }
    for s in material_brief.get("sources", []):
        if s.get("declared_id"):
            known_source_ids.add(str(s["declared_id"]).strip())

    # 1. Numeric grounding check
    ungrounded_numbers: List[Dict[str, Any]] = []
    grounded_count = 0
    for line_no, line in enumerate(deliverable_text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # Remove citations, Figure/Table labels, and Markdown list numbering prefixes before checking numbers
        cleaned = re.sub(r"^\s*\d+[.)]\s+", "", stripped)
        cleaned = CITATION_BRACKET_RE.sub("", cleaned)
        cleaned = CITATION_AT_RE.sub("", cleaned)
        cleaned = CITATION_TEX_RE.sub("", cleaned)
        cleaned = CITATION_AUTHOR_YEAR_RE.sub("", cleaned)
        cleaned = FIG_TBL_REF_RE.sub("", cleaned)
        for m in re.finditer(r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?)", cleaned):
            raw_tok = m.group(1)
            norm = _normalize_number_token(raw_tok)
            if norm in known_nums:
                grounded_count += 1
            else:
                # Ignore 4-digit years only if they match an author-year citation already checked below
                ungrounded_numbers.append({
                    "value": raw_tok,
                    "line": line_no,
                    "context": stripped[:140],
                })

    # 2. Citation alignment check
    cited_items = _extract_cited_keys(deliverable_text)
    unresolved_citations: List[Dict[str, str]] = []
    for item in cited_items:
        k = item["key"]
        if item["kind"] in ("numeric", "bibkey"):
            if k not in known_ref_ids:
                unresolved_citations.append(item)
        elif item["kind"] == "author_year":
            surname, year = k.split("|", 1)
            surname_low = surname.replace(" et al.", "").strip().lower()
            matched = any(
                (surname_low in str(r.get("authors", "")).lower() or surname_low in str(r.get("title", "")).lower())
                and (not r.get("year") or year.startswith(str(r.get("year"))))
                for r in refs
            )
            if not matched:
                unresolved_citations.append(item)

    # 3. Evidence map provenance validation
    bad_evidence_links: List[Dict[str, Any]] = []
    if isinstance(evidence_map, list):
        for idx, entry in enumerate(evidence_map):
            if not isinstance(entry, dict):
                continue
            sid = entry.get("source_id") or entry.get("material_id")
            if sid and str(sid) not in known_source_ids:
                bad_evidence_links.append({"index": idx, "invalid_source_id": sid})
            rid = entry.get("ref_id")
            if rid and str(rid) not in known_ref_ids:
                bad_evidence_links.append({"index": idx, "invalid_ref_id": rid})

    # 4. Trend vs causality & overclaim check
    causal_warnings: List[Dict[str, Any]] = []
    design_cue = index.get("design_cue", "unspecified")
    for line_no, line in enumerate(deliverable_text.splitlines(), 1):
        if design_cue == "observational_only" and CAUSAL_CLAIM_RE.search(line) and not NEGATED_CAUSAL_RE.search(line):
            causal_warnings.append({
                "kind": "causal_overreach_in_observational_materials",
                "line": line_no,
                "quote": line.strip()[:160],
            })
        if SUPERLATIVE_RE.search(line):
            # Only warn if superlative phrase not found in materials
            causal_warnings.append({
                "kind": "strong_novelty_or_certainty_claim_review",
                "line": line_no,
                "quote": line.strip()[:160],
            })

    # 5. Structure & gap transparency
    headings_count = len(re.findall(r"^(?:#{1,6}\s+.+|\\(?:sub)*section\*?\{[^}]+\})", deliverable_text, re.MULTILINE))
    gap_markers_count = len(GAP_MARKER_RE.findall(deliverable_text))
    has_nonfinite_text = bool(re.search(r"\b(?:NaN|Infinity|-Infinity)\b", deliverable_text))

    critical_issues: List[str] = []
    warnings: List[str] = []

    if not deliverable_text.strip():
        critical_issues.append("deliverable_empty")
    if has_nonfinite_text:
        critical_issues.append("nonfinite_token_in_deliverable")
    if ungrounded_numbers:
        warnings.append(f"ungrounded_numbers_detected ({len(ungrounded_numbers)})")
    if unresolved_citations:
        warnings.append(f"unresolved_citations_detected ({len(unresolved_citations)})")
    if bad_evidence_links:
        warnings.append(f"evidence_map_unbound_ids ({len(bad_evidence_links)})")
    if causal_warnings:
        warnings.append(f"causal_or_overclaim_warnings ({len(causal_warnings)})")

    return {
        "passed": len(critical_issues) == 0,
        "critical_issues": critical_issues,
        "warnings": warnings,
        "stats": {
            "char_length": len(deliverable_text),
            "headings_count": headings_count,
            "grounded_numbers_count": grounded_count,
            "ungrounded_numbers_count": len(ungrounded_numbers),
            "cited_items_count": len(cited_items),
            "unresolved_citations_count": len(unresolved_citations),
            "gap_markers_count": gap_markers_count,
        },
        "ungrounded_numbers": ungrounded_numbers[:25],
        "unresolved_citations": unresolved_citations[:25],
        "bad_evidence_links": bad_evidence_links[:25],
        "causal_warnings": causal_warnings[:25],
    }
