#!/usr/bin/env python3
"""Multi-facet classification, controlled tagging, naming, deduplication,
version lineage resolution, and Harbor-compatible deliverable synthesis.
"""

from __future__ import annotations

import copy
import csv
import datetime as dt
import difflib
import io
import json
import math
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

from text_extractors import YEAR_RE, snippet


CORE_METADATA_FIELDS = ("title", "authors", "year", "venue_or_journal", "doi")

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "and", "or", "to", "with", "by",
    "from", "via", "using", "toward", "towards", "based", "study", "analysis",
    "new", "novel", "at", "as", "into", "over", "under", "between", "through",
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_title(title: str | None) -> str:
    if not title:
        return ""
    s = unicodedata.normalize("NFKC", title).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def first_author_surname(authors: list[str] | None) -> str | None:
    if not authors:
        return None
    first = authors[0].strip()
    if not first:
        return None
    # Handle "Last, First"
    if "," in first:
        return first.split(",", 1)[0].strip()
    # Handle Chinese names (no spaces)
    if re.search(r"[\u4e00-\u9fff]", first) and " " not in first:
        return first
    parts = first.split()
    return parts[-1].strip() if parts else first


def normalize_arxiv_base(arxiv_id: str | None) -> str | None:
    if not arxiv_id:
        return None
    return re.sub(r"v\d+$", "", arxiv_id.strip().lower())


def parse_arxiv_version(arxiv_id: str | None) -> int | None:
    if not arxiv_id:
        return None
    m = re.search(r"v(\d+)$", arxiv_id.strip().lower())
    return int(m.group(1)) if m else None


def sanitize_slug(text: str, max_chars: int, allow_cjk: bool = True) -> str:
    s = unicodedata.normalize("NFKC", text).strip()
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", s)
    if allow_cjk:
        s = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", s)
    else:
        s = re.sub(r"[^A-Za-z0-9_-]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_-.")
    if len(s) > max_chars:
        s = s[:max_chars].rstrip("_-.")
    return s


def make_short_title(title: str | None, max_chars: int, allow_cjk: bool = True) -> str | None:
    if not title:
        return None
    cleaned = unicodedata.normalize("NFKC", title).strip()
    if re.search(r"[\u4e00-\u9fff]", cleaned):
        slug = sanitize_slug(cleaned, max_chars=max_chars, allow_cjk=allow_cjk)
        return slug or None
    words = re.findall(r"[A-Za-z0-9]+", cleaned)
    kept = [w for w in words if w.lower() not in STOPWORDS] or words
    out_words: list[str] = []
    cur_len = 0
    for w in kept:
        w_cap = w if w.isupper() and len(w) <= 6 else w.capitalize()
        add_len = len(w_cap) + (1 if out_words else 0)
        if cur_len + add_len > max_chars and out_words:
            break
        out_words.append(w_cap)
        cur_len += add_len
    slug = sanitize_slug("_".join(out_words), max_chars=max_chars, allow_cjk=allow_cjk)
    return slug or None


def make_venue_abbr(venue: str | None) -> str | None:
    if not venue:
        return None
    words = [w for w in re.findall(r"[A-Za-z0-9]+", venue) if w.lower() not in {"of", "the", "and", "in", "on", "for"}]
    if not words:
        return sanitize_slug(venue, 16)
    if len(words) == 1:
        return words[0][:12]
    abbr = "".join(w[0].upper() for w in words[:5])
    return abbr


def detect_document_type_and_version(rec: dict[str, Any]) -> tuple[str, str, str | None, list[dict[str, str]]]:
    """Infer (document_type, version_stage, version_tag, evidence_list) from actual content."""
    ft = rec["file_type"]
    ext = rec["extension"]
    fname = rec["filename"]
    relpath = rec["source_relpath"]
    text = rec.get("extracted_text", "")
    low_txt = text[:8000].lower()
    low_name = fname.lower()
    meta = rec.get("raw_metadata", {})
    evidence: list[dict[str, str]] = []

    # 0. Physical failure states take strict precedence
    if rec["permissions_and_provenance"].get("access_error"):
        evidence.append({"signal": "access_error", "source": relpath, "quote": str(rec["permissions_and_provenance"]["access_error"])})
        return "unreadable", "unknown", None, evidence
    if ft.get("is_empty"):
        evidence.append({"signal": "zero_bytes", "source": relpath, "quote": "0 bytes"})
        return "corrupted_file", "unknown", None, evidence
    if ft.get("is_encrypted"):
        evidence.append({"signal": "pdf_encrypt", "source": relpath, "quote": "PDF contains /Encrypt dictionary"})
        return "encrypted_pdf", "unknown", None, evidence
    if ft.get("is_corrupted"):
        warn = "; ".join(rec.get("warnings", [])[:2]) or "Corrupted/malformed file structure"
        evidence.append({"signal": "corrupted_structure", "source": relpath, "quote": snippet(warn, 160)})
        return "corrupted_file", "unknown", None, evidence
    if ft.get("ocr_needed"):
        evidence.append({"signal": "no_text_layer", "source": relpath, "quote": f"pages={ft.get('page_count')}, extracted_chars={rec.get('text_length', 0)}"})
        return "scanned_pdf_no_text", "unknown", None, evidence
    if ft.get("detected_magic") in {"unknown_binary", "zip_archive", "gzip_archive", "png_image", "jpeg_image", "gif_image"}:
        evidence.append({"signal": "binary_magic", "source": relpath, "quote": f"magic={ft.get('detected_magic')}"})
        return "other", "unknown", None, evidence

    # 1. Bibliography files
    if ext in {".bib", ".ris"}:
        evidence.append({"signal": "bibliography_format", "source": relpath, "quote": f"ext={ext}, parsed_entries={len(rec.get('structured_records', []))}"})
        return "bibliography", "bibliography", None, evidence

    # 2. Administrative / version notes
    if rec.get("admin_directives") and (
        len(rec["admin_directives"]) >= 1
        and (
            any(k in low_txt[:600] for k in ("version note", "changelog", "alias", "supersedes", "replaces", "library repair", "版本说明", "更名记录", "修订记录"))
            or any(k in low_name for k in ("version_note", "changelog", "readme", "manifest", "admin", "alias"))
        )
    ):
        evidence.append({"signal": "admin_directives", "source": relpath, "quote": rec["admin_directives"][0]["quote"]})
        return "admin_note", "admin_note", None, evidence

    # 3. Supplementary materials (check BEFORE published/preprint so SI with parent DOI is NOT misclassified as duplicate main paper!)
    si_patterns = [
        r"\bsupplementary\s+(?:information|material|materials|data|tables?|figures?|note)\b",
        r"\bsupporting\s+information\b",
        r"\btable\s+s\d+\b",
        r"\bfigure\s+s\d+\b",
        r"\bsupplemental\s+material\b",
        r"补充材料|支持信息|附表\s*s\d+",
    ]
    si_hit = None
    for pat in si_patterns:
        m = re.search(pat, low_txt[:2500])
        if m:
            si_hit = m.group(0)
            break
    if si_hit or re.search(r"(?:^|[_\-\s])(si|supp|supplementary|appendix)(?:[_\-\s.]|$)", low_name):
        q = si_hit if si_hit else f"filename marker in {fname}"
        evidence.append({"signal": "supplementary_marker", "source": relpath, "quote": q})
        return "supplementary", "supplementary", "SI", evidence

    # 4. Tabular / JSON datasets
    if ext in {".csv", ".tsv"}:
        cols = rec.get("csv_columns", [])
        evidence.append({"signal": "tabular_dataset", "source": relpath, "quote": f"columns={cols[:8]}, rows={rec.get('csv_row_count')}"})
        return "dataset", "dataset", None, evidence
    if ext == ".json":
        keys = set(rec.get("json_top_keys", []))
        if not ({"title", "authors"} & keys or {"title", "author"} & keys):
            evidence.append({"signal": "json_data", "source": relpath, "quote": f"top_keys={sorted(keys)[:8]}"})
            return "dataset", "dataset", None, evidence

    # 5. Slides
    if ext == ".pptx":
        evidence.append({"signal": "slides_format", "source": relpath, "quote": "OpenXML presentation"})
        return "slides", "unknown", None, evidence

    # 6. Thesis / Dissertation
    if re.search(r"\b(?:ph\.?d\.?\s+thesis|doctoral\s+dissertation|master'?s\s+thesis|学位论文|博士论文|硕士论文)\b", low_txt[:2500]):
        evidence.append({"signal": "thesis_marker", "source": relpath, "quote": "Thesis/dissertation phrase detected in header text"})
        return "thesis", "published_vor", "Thesis", evidence

    # 7. Determine scholarly version stage from actual text evidence
    version_stage = "unknown"
    version_tag: str | None = None
    doc_type = "report_or_note"

    # Check erratum/corrigendum
    if re.search(r"\b(?:erratum|corrigendum|correction\s+to)\b", low_txt[:1500]):
        version_stage = "erratum_corrigendum"
        version_tag = "Erratum"
        doc_type = "journal_article"
        evidence.append({"signal": "erratum_marker", "source": relpath, "quote": "Erratum/Corrigendum found in opening text"})
        return doc_type, version_stage, version_tag, evidence

    # Check preprint markers in content
    arxiv_id = meta.get("arxiv_id")
    preprint_match = re.search(
        r"\b(arxiv:\s*\d{4}\.\d{4,5}(?:v\d+)?|biorxiv|medrxiv|chemrxiv|ssrn|preprint\s+(?:not\s+peer[- ]reviewed|version|draft)|预印本)\b",
        low_txt[:3000],
    )
    published_match = re.search(
        r"\b(version\s+of\s+record|published\s+(?:online|in)|journal\s+of|nature\s+[a-z]+|proceedings\s+of|volume\s+\d+|vol\.\s*\d+|pp\.\s*\d+|issn\s*\d{4}|©\s*20\d\d|all\s+rights\s+reserved|formal\s+published)\b",
        low_txt[:3500],
    )
    revised_match = re.search(
        r"\b(revised\s+manuscript|revision\s+\d+|minor\s+revision|major\s+revision|r[1-3]\s+revision|author'?s?\s+revised|修订版|修改稿)\b",
        low_txt[:2500],
    )
    accepted_match = re.search(
        r"\b(accepted\s+manuscript|author\s+accepted|in\s+press|camera[- ]ready|已录用)\b",
        low_txt[:2500],
    )
    conf_match = re.search(
        r"\b(proceedings\s+of|conference\s+on|neurips|icml|iclr|cvpr|acl|emnlp|icra|iros|aaai|sigcomm|sc\d\d)\b",
        low_txt[:3500],
    )

    doi = meta.get("doi")
    is_preprint_doi = bool(doi and (doi.startswith("10.48550/") or doi.startswith("10.1101/") or doi.startswith("10.26434/")))

    if doi and not is_preprint_doi and (published_match or meta.get("venue_or_journal")):
        version_stage = "published_vor"
        version_tag = "VoR"
        doc_type = "conference_paper" if conf_match else "journal_article"
        evidence.append({"signal": "published_doi_and_venue", "source": relpath, "quote": f"DOI={doi}; venue={meta.get('venue_or_journal') or (published_match.group(0) if published_match else 'publisher_doi')}"})
    elif accepted_match:
        version_stage = "accepted_manuscript"
        version_tag = "AM"
        doc_type = "conference_paper" if conf_match else "journal_article"
        evidence.append({"signal": "accepted_manuscript_marker", "source": relpath, "quote": accepted_match.group(0)})
    elif revised_match:
        version_stage = "revised_manuscript"
        rm = re.search(r"(?:r|v|rev(?:ision)?\s*)(\d+)", revised_match.group(0), re.IGNORECASE)
        version_tag = f"Rev{rm.group(1)}" if rm else "Rev"
        doc_type = "conference_paper" if conf_match else "journal_article"
        evidence.append({"signal": "revised_manuscript_marker", "source": relpath, "quote": revised_match.group(0)})
    elif preprint_match or arxiv_id or is_preprint_doi:
        version_stage = "preprint"
        av = parse_arxiv_version(arxiv_id)
        version_tag = f"v{av}" if av is not None else "Preprint"
        doc_type = "preprint"
        q = preprint_match.group(0) if preprint_match else (f"arXiv:{arxiv_id}" if arxiv_id else f"DOI:{doi}")
        evidence.append({"signal": "preprint_marker", "source": relpath, "quote": q})
    elif published_match or (doi and not is_preprint_doi):
        version_stage = "published_vor"
        version_tag = "VoR"
        doc_type = "conference_paper" if conf_match else "journal_article"
        evidence.append({"signal": "published_marker", "source": relpath, "quote": published_match.group(0) if published_match else f"DOI:{doi}"})
    elif re.search(r"\b(draft|working\s+paper|manuscript\s+in\s+preparation|草稿)\b", low_txt[:2000]):
        version_stage = "working_draft"
        version_tag = "Draft"
        doc_type = "report_or_note"
        evidence.append({"signal": "draft_marker", "source": relpath, "quote": "Draft / working paper marker in text"})
    else:
        # Check if scholarly article structure exists (abstract + references/methods)
        if re.search(r"\b(abstract|introduction|methods|results|references)\b", low_txt[:5000]) and meta.get("title"):
            doc_type = "conference_paper" if conf_match else "journal_article"
            version_stage = "unknown"
            evidence.append({"signal": "scholarly_structure", "source": relpath, "quote": "Academic sections present without explicit VoR/preprint stamp"})
        else:
            doc_type = "report_or_note"
            version_stage = "unknown"
            evidence.append({"signal": "general_document", "source": relpath, "quote": f"Text document ({ext})"})

    # Check filename-only revision suffix only as weak secondary tag when stage already known
    if version_tag is None:
        vm = re.search(r"[_\-\s](v\d+|r\d+)(?:[_\-\s.]|$)", low_name)
        if vm:
            version_tag = vm.group(1)

    return doc_type, version_stage, version_tag, evidence


def match_term_in_text(term: str, text_lower: str) -> re.Match[str] | None:
    t = term.lower().strip()
    if not t:
        return None
    if re.search(r"[\u4e00-\u9fff]", t):
        pos = text_lower.find(t)
        if pos != -1:
            return re.search(re.escape(t), text_lower)
        return None
    # Use word boundaries for short ASCII acronyms (e.g. "dft", "gnn", "mof", "llm")
    if len(t) <= 5 and t.isalnum():
        return re.search(r"\b" + re.escape(t) + r"\b", text_lower)
    if len(t) >= 6 and re.fullmatch(r"[a-z0-9 -]+", t):
        return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"s?(?![a-z0-9])", text_lower)
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text_lower)


def classify_document(rec: dict[str, Any], taxonomy: dict[str, Any], doc_type: str) -> dict[str, Any]:
    """Multi-facet topic classification with calibrated confidence, ambiguity, and provenance."""
    weights = taxonomy["scoring_weights"]
    th = taxonomy["thresholds"]
    fallback = taxonomy["fallback_categories"]
    meta = rec["raw_metadata"]
    relpath = rec["source_relpath"]

    # Special routing for quarantine / admin / bibliography
    if doc_type in {"corrupted_file", "encrypted_pdf", "scanned_pdf_no_text", "unreadable"}:
        return {
            "primary_category": fallback["needs_review"]["id"],
            "primary_label": fallback["needs_review"]["label"],
            "primary_folder": fallback["needs_review"]["folder"],
            "secondary_categories": [],
            "confidence": 0.0,
            "confidence_band": "unclassifiable",
            "ambiguous_boundary": False,
            "out_of_scope": False,
            "filename_content_conflict": False,
            "rationale": f"Routed to quarantine because file state is '{doc_type}'; content cannot be reliably verified.",
            "evidence": [],
            "topic_scores": {},
        }

    if doc_type in {"admin_note", "bibliography"}:
        return {
            "primary_category": fallback["admin_and_index"]["id"],
            "primary_label": fallback["admin_and_index"]["label"],
            "primary_folder": fallback["admin_and_index"]["folder"],
            "secondary_categories": [],
            "confidence": 0.95,
            "confidence_band": "high",
            "ambiguous_boundary": False,
            "out_of_scope": False,
            "filename_content_conflict": False,
            "rationale": f"Classified as '{doc_type}' based on structural format and governance/reference content.",
            "evidence": [{"field": "structure", "source_file": relpath, "matched_term": doc_type, "quote": snippet(rec.get("extracted_text", ""), 140)}],
            "topic_scores": {},
        }

    # Build field texts (content strictly separated from filename hint!)
    field_texts = {
        "title": (meta.get("title") or "").lower(),
        "keywords": " ".join(meta.get("keywords") or []).lower(),
        "abstract": (meta.get("abstract_excerpt") or "").lower(),
        "headings": " ".join(rec.get("headings") or []).lower(),
        "venue": (meta.get("venue_or_journal") or "").lower(),
        "body": (rec.get("extracted_text") or "")[:12000].lower(),
        "filename_hint": Path(rec["filename"]).stem.replace("_", " ").replace("-", " ").lower(),
    }

    topic_scores: dict[str, float] = {}
    content_only_scores: dict[str, float] = {}
    filename_only_scores: dict[str, float] = {}
    topic_evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for topic in taxonomy["topics"]:
        tid = topic["id"]
        score = 0.0
        content_score = 0.0
        fname_score = 0.0
        seen_terms: set[tuple[str, str]] = set()

        for kw in topic.get("keywords", []):
            for fname_field, ftext in field_texts.items():
                if not ftext:
                    continue
                m = match_term_in_text(kw, ftext)
                if m and (fname_field, kw) not in seen_terms:
                    seen_terms.add((fname_field, kw))
                    w = float(weights.get(fname_field, 1.0))
                    score += w
                    if fname_field == "filename_hint":
                        fname_score += w
                    else:
                        content_score += w
                    start = max(0, m.start() - 40)
                    end = min(len(ftext), m.end() + 60)
                    topic_evidence[tid].append(
                        {
                            "field": fname_field,
                            "source_file": relpath,
                            "matched_term": kw,
                            "weight": w,
                            "quote": snippet(ftext[start:end], 140),
                        }
                    )

        # Venue hints
        if field_texts["venue"] or field_texts["body"]:
            for vh in topic.get("venue_hints", []):
                target_field = "venue" if match_term_in_text(vh, field_texts["venue"]) else ("body" if match_term_in_text(vh, field_texts["body"][:2500]) else None)
                if target_field:
                    w = float(weights.get("venue", 1.8)) if target_field == "venue" else 1.2
                    score += w
                    content_score += w
                    topic_evidence[tid].append(
                        {
                            "field": target_field,
                            "source_file": relpath,
                            "matched_term": vh,
                            "weight": w,
                            "quote": snippet(field_texts[target_field][:250], 140),
                        }
                    )

        # Crucial anti-hallucination guard: filename alone CANNOT win classification!
        if content_score == 0.0 and fname_score > 0.0:
            score = min(score, 0.5)

        if score > 0.0:
            topic_scores[tid] = round(score, 4)
            content_only_scores[tid] = round(content_score, 4)
            filename_only_scores[tid] = round(fname_score, 4)

    ranked = sorted(topic_scores.items(), key=lambda kv: (-kv[1], kv[0]))
    topic_by_id = {t["id"]: t for t in taxonomy["topics"]}

    # Detect misleading filename vs actual content conflict
    filename_content_conflict = False
    if ranked:
        top_content_tid = max(content_only_scores.items(), key=lambda kv: (kv[1], kv[0]))[0]
        top_fname_pairs = [(k, v) for k, v in filename_only_scores.items() if v > 0]
        if top_fname_pairs and content_only_scores.get(top_content_tid, 0.0) >= th["primary_min_score"]:
            top_fname_tid = max(top_fname_pairs, key=lambda kv: (kv[1], kv[0]))[0]
            if top_fname_tid != top_content_tid and content_only_scores.get(top_fname_tid, 0.0) == 0.0:
                filename_content_conflict = True

    # Check out-of-scope / insufficient content evidence
    if not ranked or content_only_scores.get(ranked[0][0], 0.0) < th["primary_min_score"]:
        return {
            "primary_category": fallback["unclassified"]["id"],
            "primary_label": fallback["unclassified"]["label"],
            "primary_folder": fallback["unclassified"]["folder"],
            "secondary_categories": [],
            "confidence": 0.15 if ranked else 0.0,
            "confidence_band": "unclassifiable",
            "ambiguous_boundary": False,
            "out_of_scope": True,
            "filename_content_conflict": filename_content_conflict,
            "rationale": "Insufficient content-grounded evidence for any configured domain; routed to Unclassified instead of guessing.",
            "evidence": topic_evidence.get(ranked[0][0], [])[:3] if ranked else [],
            "topic_scores": topic_scores,
        }

    primary_id, top1_score = ranked[0]
    primary_topic = topic_by_id[primary_id]
    top2_score = ranked[1][1] if len(ranked) > 1 else 0.0

    # Multi-label secondary categories
    secondary_categories: list[dict[str, Any]] = []
    for tid, sc in ranked[1 : 1 + th["max_secondary_categories"]]:
        if content_only_scores.get(tid, 0.0) >= th["secondary_min_score"] and (sc / top1_score) >= th["secondary_min_ratio"]:
            secondary_categories.append(
                {
                    "id": tid,
                    "label": topic_by_id[tid]["label"],
                    "score": sc,
                    "evidence": topic_evidence[tid][:3],
                }
            )

    # Ambiguity & calibrated confidence
    margin_ratio = (top1_score - top2_score) / top1_score if top1_score > 0 else 0.0
    ambiguous = bool(len(ranked) > 1 and content_only_scores.get(ranked[1][0], 0.0) >= th["secondary_min_score"] and margin_ratio <= th["ambiguity_max_margin_ratio"])

    # Calibrated logistic-style confidence combining evidence strength and margin
    strength_term = 1.0 - math.exp(-top1_score / 6.0)
    margin_term = 0.55 + 0.45 * min(1.0, margin_ratio / 0.5)
    conf = round(max(0.15, min(0.98, strength_term * margin_term * (0.78 if ambiguous else 1.0))), 4)
    if conf >= 0.78 and not ambiguous:
        band = "high"
    elif conf >= 0.52:
        band = "medium"
    else:
        band = "low"

    top_ev = sorted(topic_evidence[primary_id], key=lambda e: -e["weight"])[:5]
    ev_terms = ", ".join(dict.fromkeys(e["matched_term"] for e in top_ev))
    rationale_parts = [f"Assigned '{primary_topic['label']}' (score={top1_score}) based on content evidence: {ev_terms}."]
    if secondary_categories:
        sec_str = ", ".join(f"{s['label']} ({s['score']})" for s in secondary_categories)
        rationale_parts.append(f"Multi-label secondary facet(s): {sec_str}.")
    if ambiguous:
        rationale_parts.append(f"Boundary ambiguity flagged: top-2 margin ratio is {margin_ratio:.2f} <= {th['ambiguity_max_margin_ratio']}.")
    if filename_content_conflict:
        rationale_parts.append("Filename keyword hint conflicted with actual content; classification strictly followed document body/metadata.")

    return {
        "primary_category": primary_id,
        "primary_label": primary_topic["label"],
        "primary_folder": primary_topic["folder"],
        "secondary_categories": secondary_categories,
        "confidence": conf,
        "confidence_band": band,
        "ambiguous_boundary": ambiguous,
        "out_of_scope": False,
        "filename_content_conflict": filename_content_conflict,
        "rationale": " ".join(rationale_parts),
        "evidence": top_ev,
        "topic_scores": topic_scores,
    }


def generate_controlled_tags(
    rec: dict[str, Any],
    taxonomy: dict[str, Any],
    classification: dict[str, Any],
    doc_type: str,
    version_stage: str,
) -> list[dict[str, Any]]:
    """Generate normalized, deduplicated, provenance-backed controlled tags."""
    th = taxonomy["thresholds"]
    relpath = rec["source_relpath"]
    text_lower = ((rec["raw_metadata"].get("title") or "") + "\n" + (rec.get("extracted_text") or "")[:12000]).lower()
    fname_lower = rec["filename"].lower()

    tags: list[dict[str, Any]] = []
    seen_canonical: set[str] = set()

    def add_tag(canonical: str, facet: str, parent: str, source_field: str, matched: str, quote: str) -> None:
        if canonical in seen_canonical:
            return
        seen_canonical.add(canonical)
        tags.append(
            {
                "tag": canonical,
                "facet": facet,
                "parent": parent,
                "source_field": source_field,
                "matched_term": matched,
                "evidence_quote": snippet(quote, 120),
                "source_file": relpath,
            }
        )

    # Structural tags
    add_tag(f"doctype:{doc_type}", "document_type", "doctype:root", "structure", doc_type, f"document_type={doc_type}")
    add_tag(f"stage:{version_stage}", "version_stage", "stage:root", "structure", version_stage, f"version_stage={version_stage}")

    if classification["primary_category"] not in {"unclassified", "needs_review"}:
        top_ev = classification["evidence"][0] if classification["evidence"] else {}
        add_tag(
            f"topic:{classification['primary_category']}",
            "topic",
            "topic:root",
            top_ev.get("field", "content"),
            top_ev.get("matched_term", classification["primary_category"]),
            top_ev.get("quote", classification["rationale"]),
        )
    for sec in classification.get("secondary_categories", []):
        sev = sec["evidence"][0] if sec.get("evidence") else {}
        add_tag(
            f"topic:{sec['id']}",
            "topic",
            "topic:root",
            sev.get("field", "content"),
            sev.get("matched_term", sec["id"]),
            sev.get("quote", sec["label"]),
        )

    # Faceted controlled vocabulary matching (method, research_object, material_or_data)
    for facet_name, vocab_items in taxonomy.get("faceted_tag_vocabulary", {}).items():
        facet_count = 0
        for item in vocab_items:
            if facet_count >= th["max_tags_per_facet"] or len(tags) >= th["max_total_tags"]:
                break
            for syn in item["synonyms"]:
                target_blob = fname_lower if syn.startswith(".") else text_lower
                m = match_term_in_text(syn, target_blob) if not syn.startswith(".") else (re.search(re.escape(syn) + r"$", fname_lower))
                if m:
                    start = max(0, m.start() - 35)
                    end = min(len(target_blob), m.end() + 55)
                    add_tag(
                        item["canonical"],
                        facet_name,
                        item["parent"],
                        "filename_ext" if syn.startswith(".") else "content",
                        syn,
                        target_blob[start:end],
                    )
                    facet_count += 1
                    break

    return tags[: th["max_total_tags"]]


def resolve_deduplication_and_versions(
    items: list[dict[str, Any]],
    taxonomy: dict[str, Any],
    all_admin_directives: list[dict[str, Any]],
    extracted_text_by_id: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Group exact duplicates, version lineages, companion SI/datasets, and same-name conflicts."""
    priority_map = taxonomy.get("version_stage_priority", {})

    # 1. Exact SHA-256 duplicate clusters
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        if it["deduplication"]["sha256"]:
            by_hash[it["deduplication"]["sha256"]].append(it)

    exact_cluster_idx = 0
    for hval, group in sorted(by_hash.items()):
        if len(group) <= 1:
            group[0]["deduplication"]["exact_duplicate_cluster_id"] = None
            group[0]["deduplication"]["duplicate_status"] = "unique"
            continue
        exact_cluster_idx += 1
        cid = f"EXACT-{exact_cluster_idx:03d}"
        # Choose canonical copy deterministically: avoid names with copy/dup/(1), prefer shorter cleaner path
        def canon_sort_key(x: dict[str, Any]) -> tuple[int, int, str]:
            nm = x["filename"].lower()
            penalty = 1 if re.search(r"(?:copy|dup|backup|\(\d+\)|_2\.)", nm) else 0
            return (penalty, len(x["source_relpath"]), x["source_relpath"])

        ordered = sorted(group, key=canon_sort_key)
        canonical = ordered[0]
        canonical["deduplication"]["exact_duplicate_cluster_id"] = cid
        canonical["deduplication"]["duplicate_status"] = "canonical_kept"
        canonical["deduplication"]["matched_signals"].append(f"sha256_exact_cluster:{cid} (canonical of {len(ordered)} identical copies)")
        for dup in ordered[1:]:
            dup["deduplication"]["exact_duplicate_cluster_id"] = cid
            dup["deduplication"]["duplicate_status"] = "exact_duplicate_archived"
            dup["deduplication"]["canonical_file_id"] = canonical["file_id"]
            dup["deduplication"]["matched_signals"].append(f"sha256_identical_to:{canonical['source_relpath']}")
            dup["version_lineage"]["retention_decision"] = "archive_exact_duplicate"
            dup["version_lineage"]["decision_rationale"] = (
                f"Byte-for-byte identical (SHA-256={hval[:12]}...) to retained canonical copy '{canonical['source_relpath']}'; archived non-destructively."
            )

    # 2. Build Union-Find work groups across DOI, arXiv base, title similarity, and admin directives
    parent = {it["file_id"]: it["file_id"] for it in items}
    link_reasons: dict[tuple[str, str], list[str]] = defaultdict(list)

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str, reason: str) -> None:
        ra, rb = find(a), find(b)
        pair = (min(a, b), max(a, b))
        if reason not in link_reasons[pair]:
            link_reasons[pair].append(reason)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    by_rel: dict[str, dict[str, Any]] = {}
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_rel[it["source_relpath"].lower()] = it
        by_name[it["filename"].lower()].append(it)

    # Link exact duplicates into same work group
    for hval, group in by_hash.items():
        if len(group) > 1:
            for other in group[1:]:
                union(group[0]["file_id"], other["file_id"], f"exact_sha256:{hval[:12]}")

    # Link by normalized DOI
    by_doi: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_arxiv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        if it["file_type"]["document_type"] in {"bibliography", "admin_note"}:
            continue
        doi = it["metadata"].get("doi")
        if doi:
            by_doi[doi.lower()].append(it)
        ax = normalize_arxiv_base(it["metadata"].get("arxiv_id"))
        if ax:
            by_arxiv[ax].append(it)

    for dval, grp in by_doi.items():
        for other in grp[1:]:
            union(grp[0]["file_id"], other["file_id"], f"shared_doi:{dval}")
    for ax, grp in by_arxiv.items():
        for other in grp[1:]:
            union(grp[0]["file_id"], other["file_id"], f"shared_arxiv_base:{ax}")

    # Link by normalized title similarity (+ author/year consistency)
    scholarly = [
        it for it in items
        if it["file_type"]["document_type"] not in {"bibliography", "admin_note", "corrupted_file", "encrypted_pdf", "scanned_pdf_no_text", "unreadable"}
        and it["metadata"].get("title")
        and len(normalize_title(it["metadata"].get("title"))) >= 16
    ]
    for i in range(len(scholarly)):
        a = scholarly[i]
        ta = normalize_title(a["metadata"]["title"])
        aa = (first_author_surname(a["metadata"].get("authors")) or "").lower()
        for j in range(i + 1, len(scholarly)):
            b = scholarly[j]
            tb = normalize_title(b["metadata"]["title"])
            ab = (first_author_surname(b["metadata"].get("authors")) or "").lower()
            ratio = difflib.SequenceMatcher(None, ta, tb).ratio()
            # Also handle SI title like "Supplementary Information for <Paper Title>"
            contained = (len(ta) >= 20 and ta in tb) or (len(tb) >= 20 and tb in ta)
            if ratio >= 0.88 or contained:
                if aa and ab and aa != ab and not contained and ratio < 0.95:
                    continue
                union(a["file_id"], b["file_id"], f"title_similarity:{ratio:.2f}")

    # Link supplementary/dataset companions whose extracted text explicitly cites a batch paper's full title
    if extracted_text_by_id:
        companions = [
            it for it in items
            if it["version_lineage"]["version_stage"] in {"supplementary", "dataset"}
        ]
        for comp in companions:
            comp_norm_txt = normalize_title(extracted_text_by_id.get(comp["file_id"], "")[:6000])
            if len(comp_norm_txt) < 20:
                continue
            for paper in scholarly:
                if paper["file_id"] == comp["file_id"]:
                    continue
                pt = normalize_title(paper["metadata"].get("title"))
                if len(pt) >= 24 and pt in comp_norm_txt:
                    union(comp["file_id"], paper["file_id"], "companion_mentions_parent_title")

    # Link via explicit administrative version notes (only when referenced files exist in input!)
    for d in all_admin_directives:
        if d["relation"] in {"supersedes", "alias_of", "supplement_of"} and len(d["referenced_files"]) >= 2:
            resolved_groups: list[dict[str, Any]] = []
            for ref in d["referenced_files"]:
                ref_low = ref.lower()
                if ref_low in by_rel:
                    resolved_groups.append(by_rel[ref_low])
                else:
                    bmatches = by_name.get(Path(ref_low).name, [])
                    if len(bmatches) == 1:
                        resolved_groups.append(bmatches[0])
            if len(resolved_groups) >= 2:
                anchor = resolved_groups[0]
                for target in resolved_groups[1:]:
                    union(
                        anchor["file_id"],
                        target["file_id"],
                        f"admin_note:{d['source_file']}:L{d['line']}:{d['relation']}",
                    )

    # Assemble work groups
    groups_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        groups_map[find(it["file_id"])].append(it)

    work_groups: list[dict[str, Any]] = []
    conflict_resolutions: list[dict[str, Any]] = []

    wg_idx = 0
    for root_id in sorted(groups_map.keys()):
        members = sorted(groups_map[root_id], key=lambda x: x["source_relpath"])
        if len(members) == 1:
            m = members[0]
            m["version_lineage"]["work_group_id"] = None
            if m["version_lineage"]["retention_decision"] == "pending":
                if m["classification"]["primary_category"] in {"needs_review", "unclassified"}:
                    m["version_lineage"]["retention_decision"] = "quarantine_review"
                    m["version_lineage"]["decision_rationale"] = "Single file routed to review/quarantine due to unreadable state or insufficient domain evidence."
                else:
                    m["version_lineage"]["retention_decision"] = "retain_primary"
                    m["version_lineage"]["decision_rationale"] = "Unique file with no duplicate or conflicting version detected."
            continue

        wg_idx += 1
        wg_id = f"WORK-{wg_idx:03d}"

        # Identify primary manuscript/work candidate among non-companion, non-exact-duplicate members
        def authority_key(x: dict[str, Any]) -> tuple[int, int, int, int, str]:
            is_dup = 1 if x["deduplication"]["duplicate_status"] == "exact_duplicate_archived" else 0
            st = x["version_lineage"]["version_stage"]
            is_companion = 1 if st in {"supplementary", "dataset"} else 0
            prio = int(priority_map.get(st, 10))
            av = parse_arxiv_version(x["metadata"].get("arxiv_id")) or 0
            yr = int(x["metadata"].get("year") or 0)
            return (is_dup, is_companion, -prio, -yr, -av, x["source_relpath"])

        ordered = sorted(members, key=authority_key)
        primary = ordered[0]

        group_reasons: list[str] = []
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                pair = (min(members[i]["file_id"], members[j]["file_id"]), max(members[i]["file_id"], members[j]["file_id"]))
                group_reasons.extend(link_reasons.get(pair, []))
        group_reasons = list(dict.fromkeys(group_reasons))

        for m in members:
            m["version_lineage"]["work_group_id"] = wg_id
            m["version_lineage"]["canonical_primary_file_id"] = primary["file_id"]
            if m["file_id"] == primary["file_id"]:
                m["version_lineage"]["retention_decision"] = "retain_primary"
                m["version_lineage"]["decision_rationale"] = (
                    f"Selected as primary authoritative version ({m['version_lineage']['version_stage']}) for work group {wg_id}."
                )
            elif m["deduplication"]["duplicate_status"] == "exact_duplicate_archived":
                pass  # Already marked archive_exact_duplicate
            elif m["version_lineage"]["version_stage"] in {"supplementary", "dataset", "erratum_corrigendum"}:
                m["deduplication"]["duplicate_status"] = "linked_companion"
                m["version_lineage"]["retention_decision"] = "keep_linked_companion"
                m["version_lineage"]["decision_rationale"] = (
                    f"Retained as linked companion ({m['version_lineage']['version_stage']}) to primary work '{primary['source_relpath']}' in {wg_id}; NOT treated as a duplicate."
                )
            else:
                m["deduplication"]["duplicate_status"] = "version_variant"
                m["version_lineage"]["retention_decision"] = "archive_superseded_version"
                m["version_lineage"]["decision_rationale"] = (
                    f"Identified as earlier/alternate version ({m['version_lineage']['version_stage']}, tag={m['version_lineage']['version_tag']}) "
                    f"superseded by primary '{primary['source_relpath']}' ({primary['version_lineage']['version_stage']}); preserved non-destructively in archive."
                )

        wg_summary = {
            "work_group_id": wg_id,
            "canonical_primary_file_id": primary["file_id"],
            "canonical_primary_relpath": primary["source_relpath"],
            "primary_title": primary["metadata"].get("title"),
            "link_evidence": group_reasons,
            "members": [
                {
                    "file_id": m["file_id"],
                    "source_relpath": m["source_relpath"],
                    "sha256": m["deduplication"]["sha256"],
                    "document_type": m["file_type"]["document_type"],
                    "version_stage": m["version_lineage"]["version_stage"],
                    "version_tag": m["version_lineage"]["version_tag"],
                    "duplicate_status": m["deduplication"]["duplicate_status"],
                    "retention_decision": m["version_lineage"]["retention_decision"],
                }
                for m in ordered
            ],
        }
        work_groups.append(wg_summary)

        conflict_resolutions.append(
            {
                "conflict_type": "work_group_version_or_duplicate",
                "work_group_id": wg_id,
                "involved_files": [m["source_relpath"] for m in ordered],
                "link_evidence": group_reasons,
                "resolution_summary": (
                    f"Retained '{primary['source_relpath']}' ({primary['version_lineage']['version_stage']}) as primary; "
                    + "; ".join(
                        f"'{m['source_relpath']}' -> {m['version_lineage']['retention_decision']} ({m['version_lineage']['version_stage']})"
                        for m in ordered[1:]
                    )
                ),
            }
        )

    # 3. Also detect same-basename collisions across different folders (even when UNRELATED works!)
    by_basename: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_basename[it["filename"].lower()].append(it)

    for bname, grp in sorted(by_basename.items()):
        if len(grp) <= 1:
            continue
        hashes = {g["deduplication"]["sha256"] for g in grp}
        wgs = {g["version_lineage"]["work_group_id"] for g in grp}
        if len(hashes) == 1:
            ctype = "same_filename_exact_duplicate"
            expl = "Same filename in multiple locations with identical SHA-256 hash; canonical copy retained and duplicate archived."
        elif len(wgs) == 1 and None not in wgs:
            ctype = "same_filename_different_version"
            expl = "Same filename in multiple locations representing different versions/companions of the same work; disambiguated by stage suffix and non-destructive placement."
        else:
            ctype = "same_filename_distinct_works"
            expl = "Same filename across different directories representing distinct documents (different hashes and content); preserved separately with unique metadata-derived target paths to prevent overwrite."
        conflict_resolutions.append(
            {
                "conflict_type": ctype,
                "filename": bname,
                "involved_files": [g["source_relpath"] for g in sorted(grp, key=lambda x: x["source_relpath"])],
                "resolution_summary": expl,
            }
        )

    return work_groups, conflict_resolutions


def assign_target_paths(
    items: list[dict[str, Any]],
    taxonomy: dict[str, Any],
    naming_cfg: dict[str, Any],
    template_name: str = "author_year_title",
    hierarchy_name: str = "by_topic_type",
) -> None:
    """Assign deterministic, sanitized, collision-free target directories and filenames."""
    san = naming_cfg["sanitization"]
    fb = naming_cfg["fallbacks"]
    stage_suffixes = naming_cfg["stage_suffixes"]
    doc_folders = naming_cfg["doc_type_folders"]
    template = naming_cfg["templates"].get(template_name, naming_cfg["default_template"])
    hierarchy_tpl = naming_cfg["hierarchy_presets"].get(hierarchy_name, naming_cfg["hierarchy_presets"]["by_topic_type"])
    reserved = set(san.get("windows_reserved_names", []))

    used_targets: set[str] = set()

    for it in sorted(items, key=lambda x: x["source_relpath"]):
        meta = it["metadata"]
        doc_type = it["file_type"]["document_type"]
        stage = it["version_lineage"]["version_stage"]
        retention = it["version_lineage"]["retention_decision"]
        cls = it["classification"]
        ext = it["extension"] or ""
        sha_short = (it["deduplication"]["sha256"] or "nohash")[: naming_cfg["collision_policy"]["fallback_hash_len"]]

        degradations: list[str] = []

        # Compute target directory
        if retention == "archive_exact_duplicate":
            target_dir = f"{taxonomy['fallback_categories']['duplicates_archive']['folder']}/Exact_Duplicates"
        elif retention == "archive_superseded_version":
            target_dir = f"{taxonomy['fallback_categories']['duplicates_archive']['folder']}/Superseded_Versions"
        elif cls["primary_category"] in {"needs_review", "unclassified"}:
            doc_sub = doc_folders.get(doc_type, "Needs_Review")
            target_dir = f"{cls['primary_folder']}/{doc_sub}"
        elif cls["primary_category"] == "admin_and_index":
            target_dir = f"{cls['primary_folder']}/{doc_folders.get(doc_type, 'Admin')}"
        else:
            yr_bucket = str(meta["year"]) if meta.get("year") else "Undated"
            target_dir = hierarchy_tpl.format(
                topic_folder=cls["primary_folder"],
                doc_type_folder=doc_folders.get(doc_type, "Other_Materials"),
                year_bucket=yr_bucket,
            )

        # Compute target filename stem
        if doc_type in {"corrupted_file", "encrypted_pdf", "scanned_pdf_no_text", "unreadable", "admin_note", "bibliography"}:
            orig_stem = sanitize_slug(Path(it["filename"]).stem, max_chars=70, allow_cjk=san["allow_cjk"]) or "file"
            stem = f"{orig_stem}_{sha_short}" if doc_type != "admin_note" and doc_type != "bibliography" else orig_stem
            degradations.append(f"preserved_original_stem_for_{doc_type}")
        else:
            author_s = first_author_surname(meta.get("authors"))
            if author_s:
                author_slug = sanitize_slug(author_s, max_chars=san["max_author_chars"], allow_cjk=san["allow_cjk"])
            else:
                author_slug = fb["missing_author"]
                degradations.append("missing_author->UnknownAuthor")

            if meta.get("year"):
                year_slug = str(meta["year"])
            else:
                year_slug = fb["missing_year"]
                degradations.append("missing_year->Undated")

            title_slug = make_short_title(meta.get("title"), max_chars=san["max_title_slug_chars"], allow_cjk=san["allow_cjk"])
            if not title_slug:
                orig_s = sanitize_slug(Path(it["filename"]).stem, max_chars=36, allow_cjk=san["allow_cjk"])
                title_slug = f"{fb['missing_title']}_{orig_s}" if orig_s else f"{fb['missing_title']}_{sha_short}"
                degradations.append("missing_title->Untitled_fallback")

            venue_slug = make_venue_abbr(meta.get("venue_or_journal")) or fb["missing_venue"]
            doi_slug = sanitize_slug(meta["doi"].replace("/", "_"), max_chars=32, allow_cjk=False) if meta.get("doi") else fb["missing_doi"]

            st_suffix = stage_suffixes.get(stage, "")
            vtag = it["version_lineage"].get("version_tag")
            if stage in {"preprint", "revised_manuscript"} and vtag and vtag.lower() not in st_suffix.lower():
                st_suffix = f"{st_suffix}_{sanitize_slug(vtag, 12, allow_cjk=False)}"

            stem = template.format(
                first_author=author_slug,
                year=year_slug,
                short_title=title_slug,
                stage_suffix=st_suffix,
                venue_abbr=venue_slug,
                doi_slug=doi_slug,
            )
            stem = sanitize_slug(stem, max_chars=san["max_filename_chars"] - len(ext) - 10, allow_cjk=san["allow_cjk"])

        if not stem or stem.upper() in reserved:
            stem = f"doc_{sha_short}"
            degradations.append("reserved_or_empty_stem->doc_hash")

        candidate_name = f"{stem}{ext}"
        candidate_rel = f"{target_dir}/{candidate_name}"

        # Deterministic collision avoidance (NEVER overwrite!)
        if candidate_rel.lower() in used_targets:
            candidate_name = f"{stem}_{sha_short}{ext}"
            candidate_rel = f"{target_dir}/{candidate_name}"
            degradations.append(f"collision_avoided->appended_{sha_short}")
            counter = 2
            while candidate_rel.lower() in used_targets:
                candidate_name = f"{stem}_{sha_short}_{counter}{ext}"
                candidate_rel = f"{target_dir}/{candidate_name}"
                counter += 1

        used_targets.add(candidate_rel.lower())

        it["directory_placement"] = {
            "target_dir": target_dir,
            "target_filename": candidate_name,
            "target_relpath": candidate_rel,
            "naming_template": template_name,
            "hierarchy_preset": hierarchy_name,
            "degradation_rules_applied": degradations,
            "renamed": candidate_name != it["filename"],
            "moved": candidate_rel != it["source_relpath"],
        }


def apply_overrides(items: list[dict[str, Any]], overrides: dict[str, Any] | None) -> None:
    """Apply optional explicit human/agent-audited overrides (e.g. from admin notes or case rules)."""
    if not overrides:
        return
    file_overrides = overrides.get("files", {})
    for it in items:
        ov = file_overrides.get(it["source_relpath"]) or file_overrides.get(it["filename"])
        if not ov:
            continue
        ov_source = ov.get("provenance_source", "user_or_admin_override")
        ov_quote = ov.get("provenance_quote", "Explicit override supplied via --overrides")
        for field, val in ov.get("metadata", {}).items():
            if val is not None:
                it["metadata"][field] = val
                it["metadata_provenance"][field] = {
                    "source_file": ov_source,
                    "method": "explicit_override",
                    "locator": f"override:{it['source_relpath']}:{field}",
                    "quote": snippet(str(ov_quote), 180),
                }
        if "version_stage" in ov:
            it["version_lineage"]["version_stage"] = ov["version_stage"]
            it["version_lineage"]["evidence"].append(
                {"signal": "explicit_override", "source": ov_source, "quote": snippet(str(ov_quote), 160)}
            )
        if "version_tag" in ov:
            it["version_lineage"]["version_tag"] = ov["version_tag"]
        if "primary_category" in ov:
            it["classification"]["primary_category"] = ov["primary_category"]
            if "primary_label" in ov:
                it["classification"]["primary_label"] = ov["primary_label"]
            if "primary_folder" in ov:
                it["classification"]["primary_folder"] = ov["primary_folder"]
            it["classification"]["rationale"] += f" [Override applied from {ov_source}: {ov_quote}]"
        # Recompute missing_fields
        it["missing_fields"] = [f for f in CORE_METADATA_FIELDS if it["metadata"].get(f) is None]


def build_catalog_and_plan(
    inventory: dict[str, Any],
    taxonomy: dict[str, Any],
    naming_cfg: dict[str, Any],
    template_name: str = "author_year_title",
    hierarchy_name: str = "by_topic_type",
    overrides: dict[str, Any] | None = None,
    case_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run full classification, tagging, deduplication, version lineage, and naming pipeline."""
    records = inventory.get("records", [])
    all_admin_directives: list[dict[str, Any]] = []
    for r in records:
        all_admin_directives.extend(r.get("admin_directives", []))

    catalog: list[dict[str, Any]] = []
    failures_and_recovery: list[dict[str, Any]] = []

    for idx, rec in enumerate(records, start=1):
        file_id = f"DOC-{idx:04d}"
        doc_type, v_stage, v_tag, v_evidence = detect_document_type_and_version(rec)
        cls = classify_document(rec, taxonomy, doc_type)
        tags = generate_controlled_tags(rec, taxonomy, cls, doc_type, v_stage)

        meta = copy.deepcopy(rec.get("raw_metadata", {}))
        prov = copy.deepcopy(rec.get("raw_provenance", {}))
        # Ensure all core fields exist explicitly (None when absent)
        for cf in CORE_METADATA_FIELDS:
            meta.setdefault(cf, None)
        missing_fields = [cf for cf in CORE_METADATA_FIELDS if meta.get(cf) is None]

        # Determine per-file status & uncertainty reasons
        uncertainties: list[str] = []
        file_status = "processed"
        recovery_action: str | None = None

        if rec["permissions_and_provenance"].get("access_error"):
            file_status = "failed_permission"
            uncertainties.append(f"Permission/access error: {rec['permissions_and_provenance']['access_error']}")
            recovery_action = "Grant read permissions on source file and re-run with --resume."
        elif doc_type == "corrupted_file":
            file_status = "quarantined_corrupted"
            uncertainties.append("File is empty, truncated, corrupted, or spoofed format.")
            recovery_action = "Verify original download integrity and replace corrupted source file."
        elif doc_type == "encrypted_pdf":
            file_status = "quarantined_encrypted"
            uncertainties.append("PDF is password-encrypted; text and metadata cannot be inspected.")
            recovery_action = "Decrypt PDF with authorized password (e.g., qpdf --decrypt) and re-run."
        elif doc_type == "scanned_pdf_no_text":
            file_status = "quarantined_ocr_needed"
            uncertainties.append("PDF has no embedded text layer; OCR required for content-grounded classification.")
            recovery_action = "Run OCR (re-run with --enable-ocr using pdftoppm+tesseract) and re-classify."
        elif cls["out_of_scope"]:
            file_status = "needs_review_unclassified"
            uncertainties.append("No configured taxonomy domain met minimum content-grounded score.")
            recovery_action = "Inspect document and either extend config/taxonomy.json or supply --overrides."
        elif cls["ambiguous_boundary"]:
            file_status = "needs_review_ambiguous"
            uncertainties.append("Close classification scores across top-2 domains; secondary facet attached.")
            recovery_action = "Confirm primary domain preference or keep multi-label assignment."

        if cls.get("filename_content_conflict"):
            uncertainties.append("Filename hint disagreed with actual content; content evidence took precedence.")
        if rec["file_type"].get("encoding_warnings"):
            uncertainties.extend(rec["file_type"]["encoding_warnings"])
        if missing_fields and doc_type in {"journal_article", "conference_paper", "preprint", "thesis"}:
            uncertainties.append(f"Missing core metadata fields (honestly left null): {', '.join(missing_fields)}")

        if file_status != "processed":
            failures_and_recovery.append(
                {
                    "file_id": file_id,
                    "source_relpath": rec["source_relpath"],
                    "status": file_status,
                    "reason": "; ".join(uncertainties) or doc_type,
                    "recovery_action": recovery_action or "Manual inspection recommended.",
                }
            )

        ft_entry = copy.deepcopy(rec["file_type"])
        ft_entry["document_type"] = doc_type

        item = {
            "file_id": file_id,
            "source_relpath": rec["source_relpath"],
            "filename": rec["filename"],
            "extension": rec["extension"],
            "file_type": ft_entry,
            "metadata": meta,
            "metadata_provenance": prov,
            "missing_fields": missing_fields,
            "classification": cls,
            "tags": tags,
            "directory_placement": {},
            "deduplication": {
                "sha256": rec["sha256"],
                "size_bytes": rec["permissions_and_provenance"].get("size_bytes"),
                "exact_duplicate_cluster_id": None,
                "duplicate_status": "unique",
                "canonical_file_id": None,
                "matched_signals": [],
            },
            "version_lineage": {
                "version_stage": v_stage,
                "version_tag": v_tag,
                "work_group_id": None,
                "canonical_primary_file_id": None,
                "retention_decision": "pending",
                "decision_rationale": "",
                "evidence": v_evidence,
            },
            "permissions_and_provenance": copy.deepcopy(rec["permissions_and_provenance"]),
            "admin_directives": rec.get("admin_directives", []),
            "status": file_status,
            "uncertainty": {
                "has_uncertainty": bool(uncertainties),
                "confidence": cls["confidence"],
                "confidence_band": cls["confidence_band"],
                "flags": uncertainties,
            },
        }
        catalog.append(item)

    # Apply explicit overrides before version grouping and path assignment
    apply_overrides(catalog, overrides)

    extracted_text_by_id = {f"DOC-{idx:04d}": rec.get("extracted_text", "") for idx, rec in enumerate(records, start=1)}

    # Deduplication & Version Lineage resolution
    work_groups, conflict_resolutions = resolve_deduplication_and_versions(
        catalog, taxonomy, all_admin_directives, extracted_text_by_id=extracted_text_by_id
    )

    # Deterministic safe target paths
    assign_target_paths(
        catalog,
        taxonomy,
        naming_cfg,
        template_name=template_name,
        hierarchy_name=hierarchy_name,
    )

    # Aggregate statistics
    counts_by_category: dict[str, int] = defaultdict(int)
    counts_by_doctype: dict[str, int] = defaultdict(int)
    counts_by_stage: dict[str, int] = defaultdict(int)
    counts_by_status: dict[str, int] = defaultdict(int)
    tag_rollup: dict[str, dict[str, Any]] = {}

    for it in catalog:
        counts_by_category[it["classification"]["primary_category"]] += 1
        counts_by_doctype[it["file_type"]["document_type"]] += 1
        counts_by_stage[it["version_lineage"]["version_stage"]] += 1
        counts_by_status[it["status"]] += 1
        for tg in it["tags"]:
            tname = tg["tag"]
            if tname not in tag_rollup:
                tag_rollup[tname] = {"tag": tname, "facet": tg["facet"], "parent": tg["parent"], "count": 0, "files": []}
            tag_rollup[tname]["count"] += 1
            tag_rollup[tname]["files"].append(it["source_relpath"])

    if len(catalog) == 0:
        overall_status = "empty_input"
    elif any(it["status"].startswith(("failed_", "quarantined_")) for it in catalog):
        overall_status = "completed_with_warnings"
    elif any(it["uncertainty"]["has_uncertainty"] for it in catalog):
        overall_status = "completed_with_warnings"
    else:
        overall_status = "completed"

    case_id = "local-run"
    if case_spec and case_spec.get("case_id"):
        case_id = str(case_spec["case_id"])

    summary = {
        "total_input_files": len(catalog),
        "processed_clean": counts_by_status.get("processed", 0),
        "needs_review_or_quarantined": len(failures_and_recovery),
        "exact_duplicate_files": sum(1 for it in catalog if it["deduplication"]["duplicate_status"] == "exact_duplicate_archived"),
        "superseded_version_files": sum(1 for it in catalog if it["version_lineage"]["retention_decision"] == "archive_superseded_version"),
        "linked_companion_files": sum(1 for it in catalog if it["version_lineage"]["retention_decision"] == "keep_linked_companion"),
        "work_group_count": len(work_groups),
        "conflict_resolution_count": len(conflict_resolutions),
        "counts_by_category": dict(sorted(counts_by_category.items())),
        "counts_by_document_type": dict(sorted(counts_by_doctype.items())),
        "counts_by_version_stage": dict(sorted(counts_by_stage.items())),
        "counts_by_status": dict(sorted(counts_by_status.items())),
    }

    change_records = [
        {
            "file_id": it["file_id"],
            "source_relpath": it["source_relpath"],
            "target_relpath": it["directory_placement"]["target_relpath"],
            "sha256": it["deduplication"]["sha256"],
            "retention_decision": it["version_lineage"]["retention_decision"],
            "renamed": it["directory_placement"]["renamed"],
            "moved": it["directory_placement"]["moved"],
            "planned_action": "skip_unreadable" if it["status"] == "failed_permission" else "stage_or_move",
        }
        for it in catalog
    ]

    result: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "case_id": case_id,
        "status": overall_status,
        "input_dir": inventory.get("input_dir"),
        "summary": summary,
        "materials_result": {
            "catalog": catalog,
            "work_groups": work_groups,
            "conflict_resolutions": conflict_resolutions,
            "admin_directives_detected": all_admin_directives,
            "tags_summary": sorted(tag_rollup.values(), key=lambda x: (-x["count"], x["tag"])),
        },
        "operation_evidence": {
            "mode": "plan_only",
            "idempotent_key": "sha256+content_provenance",
            "input_file_count": len(catalog),
            "target_unique_path_count": len({it["directory_placement"]["target_relpath"] for it in catalog}),
            "zero_overwrite_verified": len({it["directory_placement"]["target_relpath"].lower() for it in catalog}) == len(catalog),
            "rollback_manifest": None,
            "operation_log": None,
        },
        "failures_and_recovery": failures_and_recovery,
        "sources": [
            {
                "file_id": it["file_id"],
                "source_relpath": it["source_relpath"],
                "sha256": it["deduplication"]["sha256"],
                "origin_hint": it["permissions_and_provenance"]["source_origin_hint"],
                "mode_octal": it["permissions_and_provenance"]["mode_octal"],
            }
            for it in catalog
        ],
        "uncertainty": {
            "total_uncertain_files": sum(1 for it in catalog if it["uncertainty"]["has_uncertainty"]),
            "items": [
                {
                    "file_id": it["file_id"],
                    "source_relpath": it["source_relpath"],
                    "confidence": it["uncertainty"]["confidence"],
                    "confidence_band": it["uncertainty"]["confidence_band"],
                    "flags": it["uncertainty"]["flags"],
                }
                for it in catalog
                if it["uncertainty"]["has_uncertainty"]
            ],
        },
        "change_records": change_records,
    }

    # Passthrough any extra output_contract keys defined in /input/case.json without inventing data
    if case_spec and isinstance(case_spec.get("output_contract"), dict):
        contract = case_spec["output_contract"]
        req_fields = contract.get("required_fields") or contract.get("fields") or []
        if isinstance(req_fields, list):
            for rf in req_fields:
                key = rf["name"] if isinstance(rf, dict) and "name" in rf else str(rf)
                if key not in result:
                    # Map common semantic aliases cleanly if present
                    alias_map = {
                        "catalog": catalog,
                        "files": catalog,
                        "work_groups": work_groups,
                        "conflicts": conflict_resolutions,
                        "tags": result["materials_result"]["tags_summary"],
                        "failures": failures_and_recovery,
                    }
                    result[key] = alias_map.get(key, {"note": "Populated by pipeline; review case.json requirements for domain-specific enrichment.", "status": overall_status})

    return result


def render_catalog_csv(catalog: list[dict[str, Any]]) -> str:
    """Render flat, cleanly escaped CSV inventory for spreadsheet/tool handoff."""
    buf = io.StringIO()
    headers = [
        "file_id",
        "source_relpath",
        "target_relpath",
        "document_type",
        "version_stage",
        "version_tag",
        "primary_category",
        "secondary_categories",
        "confidence",
        "title",
        "authors",
        "year",
        "venue_or_journal",
        "doi",
        "missing_fields",
        "duplicate_status",
        "work_group_id",
        "retention_decision",
        "sha256",
        "mode_octal",
        "status",
    ]
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(headers)
    for it in catalog:
        m = it["metadata"]
        writer.writerow(
            [
                it["file_id"],
                it["source_relpath"],
                it["directory_placement"].get("target_relpath", ""),
                it["file_type"].get("document_type", ""),
                it["version_lineage"].get("version_stage", ""),
                it["version_lineage"].get("version_tag") or "",
                it["classification"].get("primary_category", ""),
                ";".join(s["id"] for s in it["classification"].get("secondary_categories", [])),
                repr(it["classification"].get("confidence", 0.0)),
                (m.get("title") or "").replace("\n", " "),
                "; ".join(m.get("authors") or []),
                "" if m.get("year") is None else str(m["year"]),
                (m.get("venue_or_journal") or "").replace("\n", " "),
                m.get("doi") or "",
                ";".join(it.get("missing_fields", [])),
                it["deduplication"].get("duplicate_status", ""),
                it["version_lineage"].get("work_group_id") or "",
                it["version_lineage"].get("retention_decision", ""),
                it["deduplication"].get("sha256") or "",
                it["permissions_and_provenance"].get("mode_octal") or "",
                it["status"],
            ]
        )
    return buf.getvalue()


def render_index_markdown(result: dict[str, Any]) -> str:
    """Render searchable human-readable INDEX.md for team handoff and audit."""
    s = result["summary"]
    catalog = result["materials_result"]["catalog"]
    work_groups = result["materials_result"]["work_groups"]
    conflicts = result["materials_result"]["conflict_resolutions"]
    failures = result["failures_and_recovery"]

    lines = [
        f"# Research Library Organization Index (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}`",
        f"- **Total Input Files**: {s['total_input_files']}",
        f"- **Cleanly Processed**: {s['processed_clean']}",
        f"- **Needs Review / Quarantined**: {s['needs_review_or_quarantined']}",
        f"- **Work Groups (Versions/Duplicates/Companions)**: {s['work_group_count']}",
        f"- **Zero Overwrites Verified**: `{result['operation_evidence']['zero_overwrite_verified']}`",
        "",
        "## 1. File Catalog & Target Placement",
        "",
        "| ID | Source Path | Target Path | Type | Stage | Category | Conf | Retention | Missing Fields |",
        "|---|---|---|---|---|---|---:|---|---|",
    ]
    for it in catalog:
        miss = ", ".join(it["missing_fields"]) if it["missing_fields"] else "none"
        lines.append(
            f"| {it['file_id']} | `{it['source_relpath']}` | `{it['directory_placement']['target_relpath']}` "
            f"| {it['file_type']['document_type']} | {it['version_lineage']['version_stage']} "
            f"| {it['classification']['primary_category']} | {it['classification']['confidence']:.2f} "
            f"| {it['version_lineage']['retention_decision']} | {miss} |"
        )

    lines.extend(["", "## 2. Work Groups & Version Lineage", ""])
    if not work_groups:
        lines.append("_No duplicate or multi-version work groups detected._")
    else:
        for wg in work_groups:
            lines.append(f"### {wg['work_group_id']}: {wg['primary_title'] or wg['canonical_primary_relpath']}")
            lines.append(f"- **Primary Retained**: `{wg['canonical_primary_relpath']}`")
            lines.append(f"- **Link Evidence**: {', '.join(wg['link_evidence']) or 'N/A'}")
            for m in wg["members"]:
                lines.append(
                    f"  - `{m['source_relpath']}` — stage=`{m['version_stage']}`, tag=`{m['version_tag']}`, "
                    f"status=`{m['duplicate_status']}`, decision=`{m['retention_decision']}`, sha256=`{(m['sha256'] or '')[:12]}`"
                )
            lines.append("")

    lines.extend(["## 3. Conflict Resolutions", ""])
    if not conflicts:
        lines.append("_No filename, duplicate, or version conflicts detected._")
    else:
        for idx, c in enumerate(conflicts, start=1):
            lines.append(f"{idx}. **{c['conflict_type']}** — {c['resolution_summary']}")

    lines.extend(["", "## 4. Skipped, Quarantined, and Recovery Actions", ""])
    if not failures:
        lines.append("_No skipped, failed, or quarantined files._")
    else:
        lines.append("| ID | Source Path | Status | Reason | Recovery Action |")
        lines.append("|---|---|---|---|---|")
        for f in failures:
            lines.append(
                f"| {f['file_id']} | `{f['source_relpath']}` | `{f['status']}` | {f['reason']} | {f['recovery_action']} |"
            )

    return "\n".join(lines) + "\n"


def render_conflicts_markdown(result: dict[str, Any]) -> str:
    """Dedicated explanation of exact duplicates vs. preprints vs. published VoR vs. SI."""
    conflicts = result["materials_result"]["conflict_resolutions"]
    wgs = result["materials_result"]["work_groups"]
    admin_dirs = result["materials_result"]["admin_directives_detected"]

    lines = [
        "# Deduplication, Version Lineage & Conflict Resolution Report",
        "",
        "## Differentiation Policy",
        "1. **Exact Duplicate (Same SHA-256)**: Byte-identical copy; canonical copy retained, duplicate non-destructively archived under `90_Archive_Duplicates_And_Old_Versions/Exact_Duplicates/`.",
        "2. **Published VoR vs. Preprint / Revision**: Linked via DOI, arXiv base ID, high title+author similarity, or administrative notes. Published VoR (`published_vor`) takes precedence over `accepted_manuscript` > `revised_manuscript` > `preprint`; superseded versions are archived non-destructively under `90_Archive_Duplicates_And_Old_Versions/Superseded_Versions/`.",
        "3. **Supplementary Material & Datasets**: Recognized via SI/Supporting Information/Table S1/dataset markers and preserved as `keep_linked_companion` linked to the same `work_group_id` — never misclassified as duplicates.",
        "4. **Same-Filename Unrelated Collision**: Distinguished by SHA-256 and content metadata; assigned collision-free target paths with metadata + hash suffixes.",
        "",
        f"## Work Groups ({len(wgs)})",
        "",
    ]
    for wg in wgs:
        lines.append(f"- **{wg['work_group_id']}** (Primary: `{wg['canonical_primary_relpath']}`): evidence={wg['link_evidence']}")
        for m in wg["members"]:
            lines.append(f"  - `{m['source_relpath']}` -> `{m['retention_decision']}` ({m['version_stage']})")

    lines.extend(["", f"## Conflict Decisions ({len(conflicts)})", ""])
    for c in conflicts:
        lines.append(f"- **{c['conflict_type']}** (`{', '.join(c['involved_files'])}`): {c['resolution_summary']}")

    lines.extend(["", f"## Administrative Version Notes Parsed ({len(admin_dirs)})", ""])
    if not admin_dirs:
        lines.append("_No administrative version directives detected._")
    else:
        for d in admin_dirs:
            lines.append(f"- `{d['source_file']}:L{d['line']}` [{d['relation']}] refs={d['referenced_files']} — \"{d['quote']}\"")

    return "\n".join(lines) + "\n"
