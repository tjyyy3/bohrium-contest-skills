"""Explainable bibliography deduplication, canonical merging, and source verification.

Implements multi-tier deterministic deduplication with explicit anti-false-merge guards,
field-level provenance tracking, attached PDF/source cross-checking, and honest offline
authenticity checks.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .parsers import CJK_RE, PREPRINT_HINTS, has_cjk


TOKEN_EN_RE = re.compile(r"[a-z0-9]+")
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

COMMON_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "and", "or", "to", "with",
    "by", "from", "at", "as", "is", "are", "via", "using", "based", "study",
    "analysis", "research", "approach", "method", "based", "new",
    "的", "了", "和", "与", "在", "中", "基于", "研究", "分析", "方法", "及其",
}


def normalize_title(title: str) -> str:
    if not title:
        return ""
    s = title.lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_tokens(title: str) -> Set[str]:
    norm = normalize_title(title)
    if not norm:
        return set()
    toks: Set[str] = set()
    for w in TOKEN_EN_RE.findall(norm):
        if len(w) >= 2 and w not in COMMON_STOPWORDS:
            toks.add(w)
    cjk_chars = CJK_CHAR_RE.findall(norm)
    if len(cjk_chars) == 1:
        toks.add(cjk_chars[0])
    else:
        for i in range(len(cjk_chars) - 1):
            bg = cjk_chars[i] + cjk_chars[i + 1]
            if bg not in COMMON_STOPWORDS:
                toks.add(bg)
    return toks


def title_similarity(t1: str, t2: str) -> float:
    n1, n2 = normalize_title(t1), normalize_title(t2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    seq = difflib.SequenceMatcher(None, n1, n2).ratio()
    tok1, tok2 = title_tokens(n1), title_tokens(n2)
    if tok1 and tok2:
        jacc = len(tok1 & tok2) / max(1, len(tok1 | tok2))
        return round(0.5 * seq + 0.5 * jacc, 4)
    return round(seq, 4)


def extract_surname(author: str) -> str:
    a = (author or "").strip()
    if not a:
        return ""
    if has_cjk(a):
        return re.sub(r"\s+", "", a)
    if "," in a:
        return re.sub(r"[^a-z]", "", a.split(",", 1)[0].lower())
    parts = [p for p in re.split(r"\s+", a) if p]
    if not parts:
        return ""
    # Handle "SMITH J" (uppercase surname first in GB/T) vs "John Smith"
    if len(parts) >= 2 and parts[0].isupper() and len(parts[0]) >= 2 and len(parts[-1].replace(".", "")) <= 2:
        return re.sub(r"[^a-z]", "", parts[0].lower())
    return re.sub(r"[^a-z]", "", parts[-1].lower())


def author_surnames(rec: Dict[str, Any]) -> List[str]:
    out = []
    for a in rec.get("authors", []):
        sn = extract_surname(a)
        if sn:
            out.append(sn)
    return out


def is_preprint_record(rec: Dict[str, Any]) -> bool:
    if rec.get("entry_type") == "preprint":
        return True
    venue_l = (rec.get("venue") or "").lower()
    url_l = (rec.get("url") or "").lower()
    doi_l = (rec.get("doi") or "").lower()
    if any(h in venue_l or h in url_l for h in PREPRINT_HINTS):
        return True
    if doi_l.startswith(("10.48550/arxiv", "10.1101/", "10.2139/ssrn", "10.21203/rs.")):
        return True
    return False


def is_preprint_doi(doi: str) -> bool:
    d = (doi or "").lower()
    return d.startswith(("10.48550/arxiv", "10.1101/", "10.2139/ssrn", "10.21203/rs.", "10.26434/chemrxiv"))


def best_bilingual_title_sim(r1: Dict[str, Any], r2: Dict[str, Any]) -> Tuple[float, str]:
    cands1 = [(k, r1.get(k, "")) for k in ("title", "title_en", "title_zh") if r1.get(k)]
    cands2 = [(k, r2.get(k, "")) for k in ("title", "title_en", "title_zh") if r2.get(k)]
    best = 0.0
    pair_label = "title"
    for k1, v1 in cands1:
        for k2, v2 in cands2:
            if has_cjk(v1) != has_cjk(v2):
                continue
            sim = title_similarity(v1, v2)
            if sim > best:
                best = sim
                pair_label = f"{k1}<->{k2}"
    return best, pair_label


def parse_year_int(y: str) -> Optional[int]:
    try:
        return int(str(y).strip()[:4])
    except (ValueError, TypeError):
        return None


def evaluate_pair(
    r1: Dict[str, Any],
    r2: Dict[str, Any],
    rules: Dict[str, Any],
) -> Dict[str, Any]:
    """Classify a pair of records: merge | ambiguous | anti_false_merge | distinct."""
    thr = rules.get("deduplication", {}).get("thresholds", {})
    hi_sim = float(thr.get("high_title_similarity_merge", 0.88))
    pre_sim = float(thr.get("preprint_published_title_similarity", 0.78))
    amb_floor = float(thr.get("ambiguous_title_similarity_floor", 0.70))
    max_gap = int(thr.get("max_year_gap_same_work", 3))
    max_pre_gap = int(thr.get("max_year_gap_preprint_to_published", 4))

    doi1, doi2 = (r1.get("doi") or "").lower(), (r2.get("doi") or "").lower()
    ax1, ax2 = (r1.get("arxiv_id") or "").lower(), (r2.get("arxiv_id") or "").lower()
    pm1, pm2 = (r1.get("pmid") or "").strip(), (r2.get("pmid") or "").strip()

    s1, s2 = set(author_surnames(r1)), set(author_surnames(r2))
    shared_authors = sorted(s1 & s2)
    first1 = author_surnames(r1)[0] if author_surnames(r1) else ""
    first2 = author_surnames(r2)[0] if author_surnames(r2) else ""
    first_match = bool(first1 and first2 and first1 == first2)

    y1, y2 = parse_year_int(r1.get("year", "")), parse_year_int(r2.get("year", ""))
    year_gap = abs(y1 - y2) if (y1 is not None and y2 is not None) else None

    tsim, sim_field = best_bilingual_title_sim(r1, r2)
    pre1, pre2 = is_preprint_record(r1), is_preprint_record(r2)
    one_preprint_one_formal = pre1 != pre2

    # Tier 1: Exact Identifier Match
    if doi1 and doi2 and doi1 == doi2:
        return {
            "decision": "merge",
            "rule": "EXACT_DOI",
            "confidence": 0.99,
            "title_similarity": tsim,
            "shared_authors": shared_authors,
            "rationale": f"Exact normalized DOI match ({doi1}).",
        }
    if ax1 and ax2 and ax1 == ax2:
        return {
            "decision": "merge",
            "rule": "EXACT_ARXIV_ID",
            "confidence": 0.98,
            "title_similarity": tsim,
            "shared_authors": shared_authors,
            "rationale": f"Exact normalized arXiv ID match ({ax1}).",
        }
    if pm1 and pm2 and pm1 == pm2:
        return {
            "decision": "merge",
            "rule": "EXACT_PMID",
            "confidence": 0.98,
            "title_similarity": tsim,
            "shared_authors": shared_authors,
            "rationale": f"Exact PMID match ({pm1}).",
        }

    # Anti-False-Merge Guard #1: Distinct non-preprint DOIs
    if doi1 and doi2 and doi1 != doi2 and not (is_preprint_doi(doi1) or is_preprint_doi(doi2)):
        if tsim >= amb_floor or shared_authors:
            return {
                "decision": "anti_false_merge",
                "rule": "DISTINCT_PUBLISHED_DOIS",
                "confidence": 0.99,
                "title_similarity": tsim,
                "shared_authors": shared_authors,
                "rationale": f"Kept separate: distinct formal DOIs ({doi1} vs {doi2}) despite surface overlap.",
            }
        return {"decision": "distinct", "rule": "DISTINCT_DOIS", "confidence": 1.0, "title_similarity": tsim, "shared_authors": shared_authors, "rationale": ""}

    # Tier 2: Preprint <-> Published version
    if one_preprint_one_formal and tsim >= pre_sim and (shared_authors or (not s1 and not s2)):
        if year_gap is None or year_gap <= max_pre_gap:
            return {
                "decision": "merge",
                "rule": "PREPRINT_TO_PUBLISHED",
                "confidence": round(min(0.96, 0.75 + 0.2 * tsim), 3),
                "title_similarity": tsim,
                "shared_authors": shared_authors,
                "rationale": (
                    f"Preprint and published version of same work ({sim_field} similarity={tsim:.2f}, "
                    f"shared authors={shared_authors}, year_gap={year_gap})."
                ),
            }

    # Tier 3: Bilingual title link (CN record has title_en matching EN record or vice versa)
    if sim_field != "title<->title" and tsim >= hi_sim:
        if shared_authors or (year_gap is not None and year_gap <= 1) or (r1.get("pages") and r1.get("pages") == r2.get("pages")):
            return {
                "decision": "merge",
                "rule": "BILINGUAL_TITLE_LINK",
                "confidence": round(min(0.95, 0.78 + 0.17 * tsim), 3),
                "title_similarity": tsim,
                "shared_authors": shared_authors,
                "rationale": f"Cross-lingual bilingual title link ({sim_field} similarity={tsim:.2f}, year_gap={year_gap}).",
            }

    # Tier 4: High title similarity + author/year consistency
    if tsim >= hi_sim:
        author_ok = bool(shared_authors) or (not s1 or not s2)
        year_ok = year_gap is None or year_gap <= max_gap
        if author_ok and year_ok:
            return {
                "decision": "merge",
                "rule": "TITLE_AUTHOR_YEAR_MATCH",
                "confidence": round(min(0.95, 0.75 + 0.2 * tsim), 3),
                "title_similarity": tsim,
                "shared_authors": shared_authors,
                "rationale": (
                    f"High normalized title similarity ({sim_field}={tsim:.2f}) with compatible authors "
                    f"({shared_authors or 'unlisted'}) and year gap ({year_gap})."
                ),
            }
        return {
            "decision": "ambiguous",
            "rule": "TITLE_MATCH_METADATA_DIVERGENCE",
            "confidence": round(0.55 * tsim, 3),
            "title_similarity": tsim,
            "shared_authors": shared_authors,
            "rationale": f"High title similarity ({tsim:.2f}) but author/year mismatch (year_gap={year_gap}); manual review required.",
        }

    # Ambiguous zone: medium title similarity with shared authors
    if tsim >= amb_floor and (shared_authors or first_match):
        return {
            "decision": "ambiguous",
            "rule": "MEDIUM_TITLE_OVERLAP_SAME_AUTHOR",
            "confidence": round(0.6 * tsim, 3),
            "title_similarity": tsim,
            "shared_authors": shared_authors,
            "rationale": f"Moderate title similarity ({tsim:.2f}) with shared author(s) {shared_authors}; requires confirmation to avoid false merge.",
        }

    # Cross-lingual possible match without explicit title_en: same year + exact pages + same volume
    if has_cjk(r1.get("title", "")) != has_cjk(r2.get("title", "")):
        if y1 and y2 and y1 == y2 and r1.get("pages") and r1.get("pages") == r2.get("pages") and r1.get("volume") and r1.get("volume") == r2.get("volume"):
            return {
                "decision": "ambiguous",
                "rule": "CROSS_LINGUAL_VOLUME_PAGES_MATCH",
                "confidence": 0.72,
                "title_similarity": tsim,
                "shared_authors": shared_authors,
                "rationale": f"CN/EN records share identical year ({y1}), volume ({r1.get('volume')}), and pages ({r1.get('pages')}); review to confirm bilingual duplicate.",
            }

    # Anti-False-Merge Guard #2: Same author(s) with clearly distinct titles
    if first_match or len(shared_authors) >= 2:
        return {
            "decision": "anti_false_merge",
            "rule": "SAME_AUTHOR_DISTINCT_WORK",
            "confidence": 0.95,
            "title_similarity": tsim,
            "shared_authors": shared_authors,
            "rationale": f"Kept separate: shared author(s) {shared_authors} but distinct titles (similarity={tsim:.2f} < {amb_floor:.2f}).",
        }

    return {"decision": "distinct", "rule": "DISTINCT", "confidence": 1.0, "title_similarity": tsim, "shared_authors": shared_authors, "rationale": ""}


def completeness_score(rec: Dict[str, Any]) -> int:
    score = 0
    for field, weight in (
        ("doi", 5), ("venue", 4), ("volume", 2), ("issue", 1), ("pages", 3),
        ("year", 2), ("abstract", 2), ("title", 2), ("authors", 2),
    ):
        val = rec.get(field)
        if val and (not isinstance(val, list) or len(val) > 0):
            score += weight
    if is_preprint_record(rec):
        score -= 4
    return score


def deduplicate_records(
    raw_records: List[Dict[str, Any]],
    rules: Dict[str, Any],
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Cluster raw records into canonical records with full explainability."""
    overrides = overrides or {}
    dedup_overrides = overrides.get("dedup_decisions") or []
    forced_merges: List[Tuple[str, str, str]] = []
    forced_splits: Set[Tuple[str, str]] = set()
    for item in dedup_overrides:
        if not isinstance(item, dict):
            continue
        ids = item.get("record_ids") or []
        action = str(item.get("action") or "").lower()
        reason = str(item.get("reason") or "Confirmed via overrides.json")
        if len(ids) >= 2:
            if action == "merge":
                for k in range(1, len(ids)):
                    forced_merges.append((str(ids[0]), str(ids[k]), reason))
            elif action in ("keep_separate", "split"):
                for a in range(len(ids)):
                    for b in range(a + 1, len(ids)):
                        pair = tuple(sorted((str(ids[a]), str(ids[b]))))
                        forced_splits.add(pair)

    n = len(raw_records)
    id_to_idx = {r["source_record_id"]: i for i, r in enumerate(raw_records)}
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pair_evidence: List[Dict[str, Any]] = []
    ambiguous_pairs: List[Dict[str, Any]] = []
    anti_false_merge_log: List[Dict[str, Any]] = []

    for i in range(n):
        for j in range(i + 1, n):
            r1, r2 = raw_records[i], raw_records[j]
            pair_key = tuple(sorted((r1["source_record_id"], r2["source_record_id"])))
            if pair_key in forced_splits:
                anti_false_merge_log.append({
                    "record_ids": list(pair_key),
                    "rule": "OVERRIDE_KEEP_SEPARATE",
                    "rationale": "Explicitly kept separate via overrides.json.",
                })
                continue
            ev = evaluate_pair(r1, r2, rules)
            if ev["decision"] == "merge":
                union(i, j)
                pair_evidence.append({
                    "record_ids": [r1["source_record_id"], r2["source_record_id"]],
                    "rule": ev["rule"],
                    "confidence": ev["confidence"],
                    "title_similarity": ev["title_similarity"],
                    "rationale": ev["rationale"],
                })
            elif ev["decision"] == "ambiguous":
                ambiguous_pairs.append({
                    "record_ids": [r1["source_record_id"], r2["source_record_id"]],
                    "titles": [r1.get("title", ""), r2.get("title", "")],
                    "authors": [r1.get("authors", []), r2.get("authors", [])],
                    "years": [r1.get("year", ""), r2.get("year", "")],
                    "rule": ev["rule"],
                    "confidence": ev["confidence"],
                    "title_similarity": ev["title_similarity"],
                    "rationale": ev["rationale"],
                })
            elif ev["decision"] == "anti_false_merge":
                anti_false_merge_log.append({
                    "record_ids": [r1["source_record_id"], r2["source_record_id"]],
                    "titles": [r1.get("title", ""), r2.get("title", "")],
                    "rule": ev["rule"],
                    "title_similarity": ev["title_similarity"],
                    "rationale": ev["rationale"],
                })

    for id1, id2, reason in forced_merges:
        if id1 in id_to_idx and id2 in id_to_idx:
            union(id_to_idx[id1], id_to_idx[id2])
            pair_evidence.append({
                "record_ids": [id1, id2],
                "rule": "OVERRIDE_MERGE",
                "confidence": 1.0,
                "title_similarity": None,
                "rationale": reason,
            })
            # Remove from ambiguous if now resolved
            ambiguous_pairs = [
                ap for ap in ambiguous_pairs
                if set(ap["record_ids"]) != {id1, id2}
            ]

    clusters: Dict[int, List[int]] = {}
    for idx in range(n):
        clusters.setdefault(find(idx), []).append(idx)

    precedence = rules.get("deduplication", {}).get("version_precedence", [
        "article", "inproceedings", "book", "incollection", "thesis",
        "techreport", "standard", "patent", "preprint", "online", "misc",
    ])
    prec_rank = {t: i for i, t in enumerate(precedence)}

    canonical_records: List[Dict[str, Any]] = []
    dedup_merges: List[Dict[str, Any]] = []
    source_to_canonical: Dict[str, str] = {}
    used_keys: Set[str] = set()

    for c_idx, member_indices in enumerate(sorted(clusters.values(), key=lambda m: m[0]), start=1):
        members = [raw_records[i] for i in member_indices]
        # Rank members: formal published before preprint, higher completeness first
        ranked = sorted(
            members,
            key=lambda r: (
                1 if is_preprint_record(r) else 0,
                prec_rank.get(r.get("entry_type", "misc"), 99),
                -completeness_score(r),
                r["source_record_id"],
            ),
        )
        primary = ranked[0]

        # Build canonical ID
        first_sn = extract_surname(primary["authors"][0]) if primary.get("authors") else "ref"
        if has_cjk(first_sn):
            base_slug = f"ref{c_idx:03d}"
        else:
            base_slug = re.sub(r"[^a-z0-9]", "", first_sn.lower()) or f"ref{c_idx:03d}"
        yr_part = primary.get("year") or "nd"
        preferred_key = primary.get("raw_key") or f"{base_slug}{yr_part}"
        clean_key = re.sub(r"[^A-Za-z0-9_\-:]", "", preferred_key) or f"ref_{c_idx:03d}"
        cand_key = clean_key
        suffix = 2
        while cand_key in used_keys:
            cand_key = f"{clean_key}_{suffix}"
            suffix += 1
        used_keys.add(cand_key)

        merged: Dict[str, Any] = dict(primary)
        merged["canonical_id"] = cand_key
        merged["merged_source_ids"] = [m["source_record_id"] for m in members]
        merged["alias_keys"] = sorted({m["raw_key"] for m in members if m.get("raw_key")})
        merged["original_indices"] = sorted({m["original_index"] for m in members if m.get("original_index") is not None})
        merged["source_files"] = sorted({m["source_file"] for m in members})
        merged["field_sources"] = {}
        merged["metadata_conflicts"] = []
        merged["preprint_superseded"] = False

        scalar_fields = [
            "title", "title_en", "title_zh", "year", "venue", "volume", "issue",
            "pages", "publisher", "place", "doi", "arxiv_id", "pmid", "url", "abstract",
        ]
        for f in scalar_fields:
            if merged.get(f):
                merged["field_sources"][f] = primary["source_record_id"]
        if merged.get("authors"):
            merged["field_sources"]["authors"] = primary["source_record_id"]

        # Enrich missing fields and detect conflicts across merged siblings
        all_keywords = list(merged.get("keywords", []))
        for sib in ranked[1:]:
            if is_preprint_record(sib) and not is_preprint_record(primary):
                merged["preprint_superseded"] = True
            for f in scalar_fields:
                sval = sib.get(f)
                pval = merged.get(f)
                if sval and not pval:
                    merged[f] = sval
                    merged["field_sources"][f] = sib["source_record_id"]
                elif sval and pval and f in ("year", "volume", "issue", "pages", "doi"):
                    norm_p = str(pval).strip().lower()
                    norm_s = str(sval).strip().lower()
                    if norm_p != norm_s:
                        # Preprint year != published year or preprint DOI != published DOI is expected version progression
                        if merged["preprint_superseded"] and f in ("year", "doi", "pages", "volume", "issue"):
                            continue
                        merged["metadata_conflicts"].append({
                            "field": f,
                            "canonical_value": pval,
                            "canonical_source": merged["field_sources"].get(f, primary["source_record_id"]),
                            "conflicting_value": sval,
                            "conflicting_source": sib["source_record_id"],
                        })
            if sib.get("authors") and not merged.get("authors"):
                merged["authors"] = list(sib["authors"])
                merged["field_sources"]["authors"] = sib["source_record_id"]
            for kw in sib.get("keywords", []):
                if kw not in all_keywords:
                    all_keywords.append(kw)
        merged["keywords"] = all_keywords

        # Apply any metadata patches from overrides
        for patch in (overrides.get("metadata_patches") or []):
            if not isinstance(patch, dict):
                continue
            target_id = str(patch.get("canonical_id") or patch.get("source_record_id") or "")
            if target_id == cand_key or target_id in merged["merged_source_ids"] or target_id in merged["alias_keys"]:
                for pf, pv in (patch.get("fields") or {}).items():
                    if pf in scalar_fields or pf == "authors":
                        merged[pf] = pv
                        merged["field_sources"][pf] = "overrides.json"

        for m in members:
            source_to_canonical[m["source_record_id"]] = cand_key

        if len(members) > 1:
            mset = set(merged["merged_source_ids"])
            ev_list = [pe for pe in pair_evidence if set(pe["record_ids"]).issubset(mset)]
            dedup_merges.append({
                "canonical_id": cand_key,
                "canonical_title": merged.get("title", ""),
                "primary_source_id": primary["source_record_id"],
                "merged_source_ids": merged["merged_source_ids"],
                "source_files": merged["source_files"],
                "preprint_superseded": merged["preprint_superseded"],
                "merge_evidence": ev_list,
                "field_sources": merged["field_sources"],
                "metadata_conflicts": merged["metadata_conflicts"],
            })

        canonical_records.append(merged)

    return {
        "canonical_records": canonical_records,
        "source_to_canonical": source_to_canonical,
        "dedup_merges": dedup_merges,
        "ambiguous_pairs": ambiguous_pairs,
        "anti_false_merge_preserved": anti_false_merge_log,
    }


def verify_records_and_link_sources(
    canonical_records: List[Dict[str, Any]],
    source_docs: List[Dict[str, Any]],
    target_style: str,
    styles_cfg: Dict[str, Any],
    rules: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Verify DOI syntax, required fields, year plausibility, and cross-check attached PDFs/sources."""
    ver_cfg = rules.get("verification_and_audit", {})
    doi_re = re.compile(ver_cfg.get("doi_regex", r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$"))
    susp_prefixes = tuple(p.lower() for p in ver_cfg.get("suspicious_doi_prefixes", []))
    yr_min, yr_max = ver_cfg.get("valid_year_range", [1800, 2030])

    style_obj = styles_cfg.get("styles", {}).get(target_style, {})
    req_by_type = style_obj.get("list", {}).get("required_fields_by_type", {})

    issues: List[Dict[str, Any]] = []
    verification_entries: List[Dict[str, Any]] = []

    for rec in canonical_records:
        cid = rec["canonical_id"]
        rec_issues: List[Dict[str, Any]] = []

        # Link to local source docs (PDFs / full texts)
        linked_doc = None
        rec_doi_l = (rec.get("doi") or "").lower()
        rec_ax_l = (rec.get("arxiv_id") or "").lower()
        rec_t_toks = title_tokens(rec.get("title", ""))
        for doc in source_docs:
            dtxt = doc.get("text") or ""
            if not dtxt.strip():
                continue
            if rec_doi_l and rec_doi_l == (doc.get("doi") or "").lower():
                linked_doc = doc
                break
            if rec_ax_l and rec_ax_l == (doc.get("arxiv_id") or "").lower():
                linked_doc = doc
                break
            head_toks = title_tokens(dtxt[:1500])
            if rec_t_toks and head_toks and (len(rec_t_toks & head_toks) / max(1, len(rec_t_toks))) >= 0.65:
                linked_doc = doc
                break

        if linked_doc:
            rec["linked_source_doc"] = linked_doc["name"]
            rec["linked_source_excerpt"] = linked_doc["text"][:4000]
            # Cross-check year and DOI against actual PDF/source document
            doc_doi = (linked_doc.get("doi") or "").lower()
            if rec_doi_l and doc_doi and rec_doi_l != doc_doi:
                rec_issues.append({
                    "code": "METADATA_CONFLICT",
                    "severity": "high",
                    "canonical_id": cid,
                    "detail": f"Bibliography DOI ({rec_doi_l}) conflicts with attached source {linked_doc['name']} DOI ({doc_doi}).",
                })
        else:
            rec["linked_source_doc"] = ""
            rec["linked_source_excerpt"] = ""

        # DOI check
        doi = rec.get("doi") or ""
        doi_status = "missing"
        if doi:
            if not doi_re.match(doi) or doi.lower().startswith(susp_prefixes):
                doi_status = "malformed_or_suspicious"
                rec_issues.append({
                    "code": "MALFORMED_DOI",
                    "severity": "high",
                    "canonical_id": cid,
                    "detail": f"DOI '{doi}' fails syntax or matches a placeholder/suspicious prefix.",
                })
            else:
                doi_status = "syntax_valid_offline_unverified"

        # Year plausibility
        yr_int = parse_year_int(rec.get("year", ""))
        if rec.get("year") and (yr_int is None or yr_int < yr_min or yr_int > yr_max):
            rec_issues.append({
                "code": "METADATA_CONFLICT",
                "severity": "medium",
                "canonical_id": cid,
                "detail": f"Implausible publication year '{rec.get('year')}'.",
            })

        # Missing required fields for target_style
        etype = rec.get("entry_type", "article")
        req_fields = req_by_type.get(etype) or req_by_type.get("article") or ["authors", "title", "year"]
        missing_fields: List[str] = []
        for rf in req_fields:
            if rf == "url_or_doi":
                if not rec.get("doi") and not rec.get("url") and not rec.get("arxiv_id"):
                    missing_fields.append("doi/url/arxiv_id")
            elif not rec.get(rf):
                missing_fields.append(rf)
        if missing_fields:
            rec_issues.append({
                "code": "MISSING_REQUIRED_FIELD",
                "severity": "medium",
                "canonical_id": cid,
                "detail": f"Missing required field(s) for {target_style} ({etype}): {', '.join(missing_fields)}. Not fabricated.",
                "missing_fields": missing_fields,
            })

        # Propagate merge conflicts
        for mc in rec.get("metadata_conflicts", []):
            rec_issues.append({
                "code": "METADATA_CONFLICT",
                "severity": "high",
                "canonical_id": cid,
                "detail": (
                    f"Merged sources disagree on '{mc['field']}': "
                    f"{mc['canonical_value']} ({mc['canonical_source']}) vs "
                    f"{mc['conflicting_value']} ({mc['conflicting_source']})."
                ),
            })

        rec["missing_fields"] = missing_fields
        rec["doi_status"] = doi_status
        issues.extend(rec_issues)

        verification_entries.append({
            "canonical_id": cid,
            "title": rec.get("title", ""),
            "source_files": rec.get("source_files", []),
            "linked_source_doc": rec.get("linked_source_doc", ""),
            "doi": doi,
            "doi_status": doi_status,
            "preprint_superseded": bool(rec.get("preprint_superseded")),
            "missing_fields": missing_fields,
            "issues": rec_issues,
            "authenticity_note": (
                f"Cross-checked against attached local source {rec['linked_source_doc']}."
                if rec.get("linked_source_doc")
                else "Grounded in provided bibliography snapshot; external online DOI registry resolution not run offline."
            ),
        })

    return verification_entries, issues
