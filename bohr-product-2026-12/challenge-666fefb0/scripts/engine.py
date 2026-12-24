#!/usr/bin/env python3
"""Classification, controlled tagging, 4-tier dedup/version lineage, safe naming,
overrides, dynamic output_contract fulfillment, and deliverable renderers.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import copy, csv, datetime as dt, difflib, io, json, math, re, unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

from extractors import YEAR_RE, clean_doi, extract_case_contract_fields, extract_case_id, extract_case_questions, snippet

CORE_METADATA_FIELDS = ("title", "authors", "year", "venue_or_journal", "doi")
STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "and", "or", "to", "with", "by", "from", "via",
    "using", "toward", "towards", "based", "study", "analysis", "new", "novel", "at", "as", "into", "over", "under", "between", "through",
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_title(title: str | None) -> str:
    if not title:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u4e00-\u9fff]+", " ", unicodedata.normalize("NFKC", title).lower())).strip()


def first_author_surname(authors: list[str] | None) -> str | None:
    if not authors or not authors[0].strip():
        return None
    first = authors[0].strip()
    if "," in first:
        return first.split(",", 1)[0].strip()
    if re.search(r"[\u4e00-\u9fff]", first) and " " not in first:
        return first
    return first.split()[-1].strip()


def normalize_arxiv_base(arxiv_id: str | None) -> str | None:
    return re.sub(r"v\d+$", "", arxiv_id.strip().lower()) if arxiv_id else None


def parse_arxiv_version(arxiv_id: str | None) -> int | None:
    m = re.search(r"v(\d+)$", arxiv_id.strip().lower()) if arxiv_id else None
    return int(m.group(1)) if m else None


def sanitize_slug(text: str, max_chars: int, allow_cjk: bool = True) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", unicodedata.normalize("NFKC", text).strip())
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", s) if allow_cjk else re.sub(r"[^A-Za-z0-9_-]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_-.")
    return s[:max_chars].rstrip("_-.") if len(s) > max_chars else s


def make_short_title(title: str | None, max_chars: int, allow_cjk: bool = True) -> str | None:
    if not title:
        return None
    cleaned = unicodedata.normalize("NFKC", title).strip()
    if re.search(r"[\u4e00-\u9fff]", cleaned):
        return sanitize_slug(cleaned, max_chars=max_chars, allow_cjk=allow_cjk) or None
    words = re.findall(r"[A-Za-z0-9]+", cleaned)
    kept = [w for w in words if w.lower() not in STOPWORDS] or words
    out: list[str] = []
    cur = 0
    for w in kept:
        wc = w if w.isupper() and len(w) <= 6 else w.capitalize()
        add = len(wc) + (1 if out else 0)
        if cur + add > max_chars and out:
            break
        out.append(wc); cur += add
    return sanitize_slug("_".join(out), max_chars=max_chars, allow_cjk=allow_cjk) or None


def make_venue_abbr(venue: str | None) -> str | None:
    if not venue:
        return None
    words = [w for w in re.findall(r"[A-Za-z0-9]+", venue) if w.lower() not in {"of", "the", "and", "in", "on", "for"}]
    if not words:
        return sanitize_slug(venue, 16)
    return words[0][:12] if len(words) == 1 else "".join(w[0].upper() for w in words[:5])


def merge_dynamic_taxonomy(base_taxonomy: dict[str, Any], case_spec: dict[str, Any] | None = None, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    tax = copy.deepcopy(base_taxonomy)
    existing = {t["id"] for t in tax.get("topics", [])}
    extras: list[Any] = []
    if isinstance(case_spec, dict):
        for k in ("taxonomy", "custom_taxonomy", "categories", "topics"):
            v = case_spec.get(k)
            if isinstance(v, list):
                extras.extend(v)
            elif isinstance(v, dict) and isinstance(v.get("topics"), list):
                extras.extend(v["topics"])
    if isinstance(overrides, dict) and isinstance(overrides.get("extra_topics"), list):
        extras.extend(overrides["extra_topics"])

    for idx, entry in enumerate(extras, start=1):
        if isinstance(entry, str) and entry.strip():
            tid = sanitize_slug(entry.lower(), 36) or f"custom_topic_{idx}"
            if tid not in existing:
                tax["topics"].append({"id": tid, "label": entry.strip(), "folder": f"10_{sanitize_slug(entry, 40)}", "parent": "custom", "keywords": [entry.strip().lower()], "venue_hints": []})
                existing.add(tid)
        elif isinstance(entry, dict) and (entry.get("id") or entry.get("name") or entry.get("label")):
            raw_id = str(entry.get("id") or entry.get("name") or entry.get("label"))
            tid = sanitize_slug(raw_id.lower(), 36) or f"custom_topic_{idx}"
            label = str(entry.get("label") or entry.get("name") or raw_id)
            folder = str(entry.get("folder") or f"10_{sanitize_slug(label, 40)}")
            kws, vhs = [str(k).lower() for k in (entry.get("keywords") or [label])], [str(v).lower() for v in (entry.get("venue_hints") or [])]
            if tid in existing:
                for t in tax["topics"]:
                    if t["id"] == tid:
                        t["keywords"] = list(dict.fromkeys(t.get("keywords", []) + kws))
                        t["venue_hints"] = list(dict.fromkeys(t.get("venue_hints", []) + vhs))
                        if entry.get("folder"):
                            t["folder"] = folder
                        break
            else:
                tax["topics"].append({"id": tid, "label": label, "folder": folder, "parent": str(entry.get("parent") or "custom"), "keywords": kws, "venue_hints": vhs})
                existing.add(tid)
    return tax


def enrich_metadata_from_bibliographies(records: list[dict[str, Any]]) -> None:
    """Cross-file provenance-grounded metadata enrichment from batch .bib/.ris files."""
    bib_entries: list[dict[str, Any]] = []
    for r in records:
        if r["extension"] == ".bib":
            for e in r.get("structured_records", []):
                f = e.get("fields", {})
                bib_entries.append({
                    "source_file": r["source_relpath"], "line": e.get("line", 1), "title": f.get("title"),
                    "authors": [x.strip() for x in re.split(r"\band\b|;", f["author"]) if x.strip()] if f.get("author") else None,
                    "year": int(YEAR_RE.search(f["year"]).group(1)) if f.get("year") and YEAR_RE.search(f["year"]) else None,
                    "venue": f.get("journal") or f.get("booktitle"), "doi": clean_doi(f["doi"]) if f.get("doi") else None, "method": "cross_file_bibtex",
                })
        elif r["extension"] == ".ris":
            for e in r.get("structured_records", []):
                f = e.get("fields", {})
                yr = f.get("PY") or f.get("Y1") or ""
                bib_entries.append({
                    "source_file": r["source_relpath"], "line": e.get("line", 1), "title": f.get("TI") or f.get("T1"),
                    "authors": e.get("authors") or None, "year": int(YEAR_RE.search(yr).group(1)) if YEAR_RE.search(yr) else None,
                    "venue": f.get("JO") or f.get("JF") or f.get("T2"), "doi": clean_doi(f["DO"]) if f.get("DO") else None, "method": "cross_file_ris",
                })
    if not bib_entries:
        return

    for r in records:
        if r["extension"] in {".bib", ".ris"} or r["file_type"].get("is_corrupted") or r["file_type"].get("is_encrypted"):
            continue
        meta, prov = r.get("raw_metadata", {}), r.get("raw_provenance", {})
        r_doi, r_title = (meta.get("doi") or "").lower(), normalize_title(meta.get("title"))
        if not r_doi and len(r_title) < 16:
            continue
        matched = next((
            be for be in bib_entries
            if (r_doi and be["doi"] and r_doi == be["doi"].lower())
            or (len(r_title) >= 16 and len(normalize_title(be["title"])) >= 16 and difflib.SequenceMatcher(None, r_title, normalize_title(be["title"])).ratio() >= 0.95)
        ), None)
        if matched:
            for mf, bk in (("title", "title"), ("authors", "authors"), ("year", "year"), ("venue_or_journal", "venue"), ("doi", "doi")):
                if meta.get(mf) is None and matched.get(bk) is not None:
                    meta[mf] = matched[bk]
                    prov[mf] = {"source_file": matched["source_file"], "method": matched["method"], "locator": f"line:{matched['line']}:{bk}", "quote": snippet(f"{bk}: {matched[bk]}", 180)}


def detect_document_type_and_version(rec: dict[str, Any]) -> tuple[str, str, str | None, list[dict[str, str]]]:
    ft, ext, fname, rel = rec["file_type"], rec["extension"], rec["filename"], rec["source_relpath"]
    low_txt, low_name, meta = rec.get("extracted_text", "")[:8000].lower(), fname.lower(), rec.get("raw_metadata", {})
    ev: list[dict[str, str]] = []

    if rec["permissions_and_provenance"].get("access_error"):
        return "unreadable", "unknown", None, [{"signal": "access_error", "source": rel, "quote": str(rec["permissions_and_provenance"]["access_error"])}]
    if ft.get("is_empty"):
        return "corrupted_file", "unknown", None, [{"signal": "zero_bytes", "source": rel, "quote": "0 bytes"}]
    if ft.get("is_encrypted"):
        return "encrypted_pdf", "unknown", None, [{"signal": "pdf_encrypt", "source": rel, "quote": "PDF contains /Encrypt"}]
    if ft.get("is_corrupted"):
        return "corrupted_file", "unknown", None, [{"signal": "corrupted_structure", "source": rel, "quote": snippet("; ".join(rec.get("warnings", [])[:2]) or "Corrupted", 160)}]
    if ft.get("ocr_needed"):
        return "scanned_pdf_no_text", "unknown", None, [{"signal": "no_text_layer", "source": rel, "quote": f"pages={ft.get('page_count')}, chars={rec.get('text_length', 0)}"}]
    if ft.get("detected_magic") in {"unknown_binary", "zip_archive", "gzip_archive", "png_image", "jpeg_image", "gif_image"}:
        return "other", "unknown", None, [{"signal": "binary_magic", "source": rel, "quote": f"magic={ft.get('detected_magic')}"}]
    if ext in {".bib", ".ris"}:
        return "bibliography", "bibliography", None, [{"signal": "bibliography_format", "source": rel, "quote": f"ext={ext}, entries={len(rec.get('structured_records', []))}"}]
    if rec.get("admin_directives") and (
        any(k in low_txt[:600] for k in ("version note", "changelog", "alias", "supersedes", "replaces", "library repair", "版本说明", "更名记录", "修订记录"))
        or any(k in low_name for k in ("version_note", "changelog", "readme", "manifest", "admin", "alias", "版本说明"))
    ):
        return "admin_note", "admin_note", None, [{"signal": "admin_directives", "source": rel, "quote": rec["admin_directives"][0]["quote"]}]

    si_pats = (r"\bsupplementary\s+(?:information|material|materials|data|tables?|figures?|note)\b", r"\bsupporting\s+information\b", r"\btable\s+s\d+\b", r"\bfigure\s+s\d+\b", r"\bsupplemental\s+material\b", r"补充材料|支持信息|附表\s*s\d+")
    si_hit = next((m.group(0) for p in si_pats if (m := re.search(p, low_txt[:2500]))), None)
    if si_hit or re.search(r"(?:^|[_\-\s])(si|supp|supplementary|appendix)(?:[_\-\s.]|$)", low_name):
        return "supplementary", "supplementary", "SI", [{"signal": "supplementary_marker", "source": rel, "quote": si_hit or f"filename marker in {fname}"}]
    if ext in {".csv", ".tsv"}:
        return "dataset", "dataset", None, [{"signal": "tabular_dataset", "source": rel, "quote": f"columns={rec.get('csv_columns', [])[:8]}, rows={rec.get('csv_row_count')}"}]
    if ext == ".json" and not ({"title", "authors"} & set(rec.get("json_top_keys", [])) or {"title", "author"} & set(rec.get("json_top_keys", []))):
        return "dataset", "dataset", None, [{"signal": "json_data", "source": rel, "quote": f"top_keys={rec.get('json_top_keys', [])[:8]}"}]
    if ext == ".pptx":
        return "slides", "unknown", None, [{"signal": "slides_format", "source": rel, "quote": "OpenXML presentation"}]
    if re.search(r"(?:\b(?:ph\.?d\.?\s+thesis|doctoral\s+dissertation|master'?s\s+thesis)\b|学位论文|博士论文|硕士论文)", low_txt[:2500]):
        return "thesis", "published_vor", "Thesis", [{"signal": "thesis_marker", "source": rel, "quote": "Thesis marker in header"}]
    if re.search(r"\b(?:erratum|corrigendum|correction\s+to)\b", low_txt[:1500]):
        return "journal_article", "erratum_corrigendum", "Erratum", [{"signal": "erratum_marker", "source": rel, "quote": "Erratum/Corrigendum in text"}]

    arxiv_id, doi = meta.get("arxiv_id"), meta.get("doi")
    pre_m = re.search(r"(?:\b(?:arxiv:\s*\d{4}\.\d{4,5}(?:v\d+)?|biorxiv|medrxiv|chemrxiv|ssrn|preprint\s+(?:not\s+peer[- ]reviewed|version|draft))\b|预印本)", low_txt[:3000])
    pub_m = re.search(r"\b(version\s+of\s+record|published\s+(?:online|in)|journal\s+of|nature\s+[a-z]+|proceedings\s+of|volume\s+\d+|vol\.\s*\d+|pp\.\s*\d+|issn\s*\d{4}|©\s*20\d\d|all\s+rights\s+reserved|formal\s+published)\b", low_txt[:3500])
    rev_m = re.search(r"(?:\b(?:revised\s+manuscript|revision\s+\d+|minor\s+revision|major\s+revision|r[1-3]\s+revision|author'?s?\s+revised)\b|修订版|修改稿)", low_txt[:2500])
    acc_m = re.search(r"(?:\b(?:accepted\s+manuscript|author\s+accepted|in\s+press|camera[- ]ready)\b|已录用)", low_txt[:2500])
    conf_m = re.search(r"\b(proceedings\s+of|conference\s+on|neurips|icml|iclr|cvpr|acl|emnlp|icra|iros|aaai|sigcomm|sc\d\d)\b", low_txt[:3500])
    is_pre_doi = bool(doi and doi.startswith(("10.48550/", "10.1101/", "10.26434/")))
    paper_type = "conference_paper" if conf_m else "journal_article"
    vtag: str | None = None

    if doi and not is_pre_doi and (pub_m or meta.get("venue_or_journal")):
        dtype, vstage, vtag = paper_type, "published_vor", "VoR"
        ev.append({"signal": "published_doi_and_venue", "source": rel, "quote": f"DOI={doi}; venue={meta.get('venue_or_journal') or (pub_m.group(0) if pub_m else 'doi')}"})
    elif acc_m:
        dtype, vstage, vtag = paper_type, "accepted_manuscript", "AM"
        ev.append({"signal": "accepted_manuscript_marker", "source": rel, "quote": acc_m.group(0)})
    elif rev_m:
        rm = re.search(r"(?:r|v|rev(?:ision)?\s*)(\d+)", rev_m.group(0), re.IGNORECASE)
        dtype, vstage, vtag = paper_type, "revised_manuscript", (f"Rev{rm.group(1)}" if rm else "Rev")
        ev.append({"signal": "revised_manuscript_marker", "source": rel, "quote": rev_m.group(0)})
    elif pre_m or arxiv_id or is_pre_doi:
        av = parse_arxiv_version(arxiv_id)
        dtype, vstage, vtag = "preprint", "preprint", (f"v{av}" if av is not None else "Preprint")
        ev.append({"signal": "preprint_marker", "source": rel, "quote": pre_m.group(0) if pre_m else (f"arXiv:{arxiv_id}" if arxiv_id else f"DOI:{doi}")})
    elif pub_m or (doi and not is_pre_doi):
        dtype, vstage, vtag = paper_type, "published_vor", "VoR"
        ev.append({"signal": "published_marker", "source": rel, "quote": pub_m.group(0) if pub_m else f"DOI:{doi}"})
    elif re.search(r"(?:\b(?:draft|working\s+paper|manuscript\s+in\s+preparation)\b|草稿)", low_txt[:2000]):
        dtype, vstage, vtag = "report_or_note", "working_draft", "Draft"
        ev.append({"signal": "draft_marker", "source": rel, "quote": "Draft / working paper marker"})
    elif re.search(r"\b(abstract|introduction|methods|results|references)\b", low_txt[:5000]) and meta.get("title"):
        dtype, vstage = paper_type, "unknown"
        ev.append({"signal": "scholarly_structure", "source": rel, "quote": "Academic sections present"})
    else:
        dtype, vstage = "report_or_note", "unknown"
        ev.append({"signal": "general_document", "source": rel, "quote": f"Text document ({ext})"})

    if vtag is None and (vm := re.search(r"[_\-\s](v\d+|r\d+)(?:[_\-\s.]|$)", low_name)):
        vtag = vm.group(1)
    return dtype, vstage, vtag, ev


def match_term_in_text(term: str, text_lower: str) -> re.Match[str] | None:
    t = term.lower().strip()
    if not t:
        return None
    if re.search(r"[\u4e00-\u9fff]", t):
        return re.search(re.escape(t), text_lower) if t in text_lower else None
    if len(t) <= 5 and t.isalnum():
        return re.search(r"\b" + re.escape(t) + r"\b", text_lower)
    if len(t) >= 6 and re.fullmatch(r"[a-z0-9 -]+", t):
        return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"s?(?![a-z0-9])", text_lower)
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text_lower)


def classify_document(rec: dict[str, Any], taxonomy: dict[str, Any], doc_type: str) -> dict[str, Any]:
    weights, th, fb, meta, rel = taxonomy["scoring_weights"], taxonomy["thresholds"], taxonomy["fallback_categories"], rec["raw_metadata"], rec["source_relpath"]

    if doc_type in {"corrupted_file", "encrypted_pdf", "scanned_pdf_no_text", "unreadable"}:
        return {"primary_category": fb["needs_review"]["id"], "primary_label": fb["needs_review"]["label"], "primary_folder": fb["needs_review"]["folder"], "secondary_categories": [], "confidence": 0.0, "confidence_band": "unclassifiable", "ambiguous_boundary": False, "out_of_scope": False, "filename_content_conflict": False, "rationale": f"Quarantined ({doc_type}).", "evidence": [], "topic_scores": {}}
    if doc_type in {"admin_note", "bibliography"}:
        return {"primary_category": fb["admin_and_index"]["id"], "primary_label": fb["admin_and_index"]["label"], "primary_folder": fb["admin_and_index"]["folder"], "secondary_categories": [], "confidence": 0.95, "confidence_band": "high", "ambiguous_boundary": False, "out_of_scope": False, "filename_content_conflict": False, "rationale": f"Structural '{doc_type}'.", "evidence": [{"field": "structure", "source_file": rel, "matched_term": doc_type, "quote": snippet(rec.get("extracted_text", ""), 140)}], "topic_scores": {}}

    ftexts = {
        "title": (meta.get("title") or "").lower(), "keywords": " ".join(meta.get("keywords") or []).lower(),
        "abstract": (meta.get("abstract_excerpt") or "").lower(), "headings": " ".join(rec.get("headings") or []).lower(),
        "venue": (meta.get("venue_or_journal") or "").lower(), "body": (rec.get("extracted_text") or "")[:12000].lower(),
        "filename_hint": Path(rec["filename"]).stem.replace("_", " ").replace("-", " ").lower(),
    }
    t_scores: dict[str, float] = {}
    c_scores: dict[str, float] = {}
    f_scores: dict[str, float] = {}
    t_ev: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for topic in taxonomy["topics"]:
        tid = topic["id"]
        sc = csc = fsc = 0.0
        seen: set[tuple[str, str]] = set()
        for kw in topic.get("keywords", []):
            for fn, ft in ftexts.items():
                if ft and (fn, kw) not in seen and (m := match_term_in_text(kw, ft)):
                    seen.add((fn, kw))
                    w = float(weights.get(fn, 1.0))
                    sc += w
                    if fn == "filename_hint":
                        fsc += w
                    else:
                        csc += w
                    t_ev[tid].append({"field": fn, "source_file": rel, "matched_term": kw, "weight": w, "quote": snippet(ft[max(0, m.start() - 40) : min(len(ft), m.end() + 60)], 140)})
        if ftexts["venue"] or ftexts["body"]:
            for vh in topic.get("venue_hints", []):
                tf = "venue" if match_term_in_text(vh, ftexts["venue"]) else ("body" if match_term_in_text(vh, ftexts["body"][:2500]) else None)
                if tf:
                    w = float(weights.get("venue", 1.8)) if tf == "venue" else 1.2
                    sc += w; csc += w
                    t_ev[tid].append({"field": tf, "source_file": rel, "matched_term": vh, "weight": w, "quote": snippet(ftexts[tf][:250], 140)})
        if csc == 0.0 and fsc > 0.0:
            sc = min(sc, 0.5)
        if sc > 0.0:
            t_scores[tid], c_scores[tid], f_scores[tid] = round(sc, 4), round(csc, 4), round(fsc, 4)

    ranked = sorted(t_scores.items(), key=lambda kv: (-kv[1], kv[0]))
    by_tid = {t["id"]: t for t in taxonomy["topics"]}
    fn_conflict = False
    if ranked:
        top_c = max(c_scores.items(), key=lambda kv: (kv[1], kv[0]))[0]
        fp = [(k, v) for k, v in f_scores.items() if v > 0]
        if fp and c_scores.get(top_c, 0.0) >= th["primary_min_score"]:
            top_f = max(fp, key=lambda kv: (kv[1], kv[0]))[0]
            if top_f != top_c and c_scores.get(top_f, 0.0) == 0.0:
                fn_conflict = True

    if not ranked or c_scores.get(ranked[0][0], 0.0) < th["primary_min_score"]:
        return {
            "primary_category": fb["unclassified"]["id"], "primary_label": fb["unclassified"]["label"], "primary_folder": fb["unclassified"]["folder"],
            "secondary_categories": [], "confidence": 0.15 if ranked else 0.0, "confidence_band": "unclassifiable", "ambiguous_boundary": False,
            "out_of_scope": True, "filename_content_conflict": fn_conflict,
            "rationale": "Insufficient content-grounded evidence; routed to Unclassified.",
            "evidence": t_ev.get(ranked[0][0], [])[:3] if ranked else [], "topic_scores": t_scores,
        }

    pid, s1 = ranked[0]
    ptopic = by_tid[pid]
    s2 = ranked[1][1] if len(ranked) > 1 else 0.0
    secs = [
        {"id": tid, "label": by_tid[tid]["label"], "score": sc, "evidence": t_ev[tid][:3]}
        for tid, sc in ranked[1 : 1 + th["max_secondary_categories"]]
        if c_scores.get(tid, 0.0) >= th["secondary_min_score"] and (sc / s1) >= th["secondary_min_ratio"]
    ]
    margin = (s1 - s2) / s1 if s1 > 0 else 0.0
    ambig = bool(len(ranked) > 1 and c_scores.get(ranked[1][0], 0.0) >= th["secondary_min_score"] and margin <= th["ambiguity_max_margin_ratio"])
    conf = round(max(0.15, min(0.98, (1.0 - math.exp(-s1 / 6.0)) * (0.55 + 0.45 * min(1.0, margin / 0.5)) * (0.78 if ambig else 1.0))), 4)
    band = "high" if (conf >= 0.78 and not ambig) else ("medium" if conf >= 0.52 else "low")
    top_ev = sorted(t_ev[pid], key=lambda e: -e["weight"])[:5]
    r_parts = [f"Assigned '{ptopic['label']}' (score={s1}) from content: {', '.join(dict.fromkeys(e['matched_term'] for e in top_ev))}."]
    if secs:
        r_parts.append("Secondary: " + ", ".join(f"{s['label']} ({s['score']})" for s in secs) + ".")
    if ambig:
        r_parts.append(f"Ambiguous boundary (margin={margin:.2f} <= {th['ambiguity_max_margin_ratio']}).")
    if fn_conflict:
        r_parts.append("Filename conflicted with content; content took precedence.")

    return {
        "primary_category": pid, "primary_label": ptopic["label"], "primary_folder": ptopic["folder"],
        "secondary_categories": secs, "confidence": conf, "confidence_band": band,
        "ambiguous_boundary": ambig, "out_of_scope": False, "filename_content_conflict": fn_conflict,
        "rationale": " ".join(r_parts), "evidence": top_ev, "topic_scores": t_scores,
    }


def generate_controlled_tags(rec: dict[str, Any], taxonomy: dict[str, Any], cls: dict[str, Any], doc_type: str, stage: str, meta: dict[str, Any]) -> list[dict[str, Any]]:
    th, rel = taxonomy["thresholds"], rec["source_relpath"]
    t_low = ((meta.get("title") or "") + "\n" + (rec.get("extracted_text") or "")[:12000]).lower()
    f_low = rec["filename"].lower()
    tags: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(canon: str, facet: str, parent: str, sf: str, matched: str, quote: str) -> None:
        if canon not in seen:
            seen.add(canon)
            tags.append({"tag": canon, "facet": facet, "parent": parent, "source_field": sf, "matched_term": matched, "evidence_quote": snippet(quote, 120), "source_file": rel})

    add(f"doctype:{doc_type}", "document_type", "doctype:root", "structure", doc_type, f"document_type={doc_type}")
    add(f"stage:{stage}", "version_stage", "stage:root", "structure", stage, f"version_stage={stage}")
    if cls["primary_category"] not in {"unclassified", "needs_review"}:
        ev0 = cls["evidence"][0] if cls.get("evidence") else {}
        add(f"topic:{cls['primary_category']}", "topic", "topic:root", ev0.get("field", "content"), ev0.get("matched_term", cls["primary_category"]), ev0.get("quote", cls["rationale"]))
    for sec in cls.get("secondary_categories", []):
        ev0 = sec["evidence"][0] if sec.get("evidence") else {}
        add(f"topic:{sec['id']}", "topic", "topic:root", ev0.get("field", "content"), ev0.get("matched_term", sec["id"]), ev0.get("quote", sec["label"]))

    for facet_name, vocab in taxonomy.get("faceted_tag_vocabulary", {}).items():
        cnt = 0
        for item in vocab:
            if cnt >= th["max_tags_per_facet"] or len(tags) >= th["max_total_tags"]:
                break
            for syn in item["synonyms"]:
                blob = f_low if syn.startswith(".") else t_low
                m = re.search(re.escape(syn) + r"$", f_low) if syn.startswith(".") else match_term_in_text(syn, blob)
                if m:
                    add(item["canonical"], facet_name, item["parent"], "filename_ext" if syn.startswith(".") else "content", syn, blob[max(0, m.start() - 35) : min(len(blob), m.end() + 55)])
                    cnt += 1
                    break
    return tags[: th["max_total_tags"]]


def apply_overrides_to_item(item: dict[str, Any], ov: dict[str, Any], taxonomy: dict[str, Any]) -> None:
    src = str(ov.get("provenance_source") or "user_or_admin_override")
    quote = str(ov.get("provenance_quote") or "Verified override supplied via --overrides")
    for f, v in ov.get("metadata", {}).items():
        if v is not None:
            item["metadata"][f] = v
            item["metadata_provenance"][f] = {"source_file": src, "method": "explicit_override", "locator": f"override:{item['source_relpath']}:{f}", "quote": snippet(quote, 180)}
    if ov.get("document_type"):
        item["file_type"]["document_type"] = str(ov["document_type"])
    if ov.get("version_stage"):
        item["version_lineage"]["version_stage"] = str(ov["version_stage"])
        item["version_lineage"]["evidence"].append({"signal": "explicit_override", "source": src, "quote": snippet(quote, 160)})
    if "version_tag" in ov:
        item["version_lineage"]["version_tag"] = ov["version_tag"]
    if ov.get("primary_category"):
        by_tid = {t["id"]: t for t in taxonomy.get("topics", [])}
        cid = str(ov["primary_category"])
        ti = by_tid.get(cid, {})
        item["classification"].update({
            "primary_category": cid, "primary_label": str(ov.get("primary_label") or ti.get("label") or cid),
            "primary_folder": str(ov.get("primary_folder") or ti.get("folder") or f"10_{sanitize_slug(cid, 40)}"),
            "out_of_scope": False, "ambiguous_boundary": False,
            "confidence": max(float(item["classification"].get("confidence", 0.0)), 0.9), "confidence_band": "high",
        })
        item["classification"]["evidence"].append({"field": "override", "source_file": src, "matched_term": cid, "weight": 5.0, "quote": snippet(quote, 140)})
        item["classification"]["rationale"] += f" [Override from {src}: {snippet(quote, 120)}]"
    if ov.get("retention_decision"):
        item["version_lineage"]["retention_decision"] = str(ov["retention_decision"])
        item["version_lineage"]["decision_rationale"] = f"Override from {src}: {snippet(quote, 140)}"
    item["missing_fields"] = [f for f in CORE_METADATA_FIELDS if item["metadata"].get(f) is None]


def resolve_deduplication_and_versions(
    items: list[dict[str, Any]], taxonomy: dict[str, Any], all_admin_directives: list[dict[str, Any]],
    extracted_text_by_id: dict[str, str] | None = None, override_links: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    prio_map = taxonomy.get("version_stage_priority", {})
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        if it["deduplication"]["sha256"]:
            by_hash[it["deduplication"]["sha256"]].append(it)

    ex_idx = 0
    for hval, grp in sorted(by_hash.items()):
        if len(grp) <= 1:
            grp[0]["deduplication"].update({"exact_duplicate_cluster_id": None, "duplicate_status": "unique"})
            continue
        ex_idx += 1
        cid = f"EXACT-{ex_idx:03d}"
        ordered = sorted(grp, key=lambda x: (1 if re.search(r"(?:copy|dup|backup|\(\d+\)|_2\.)", x["filename"].lower()) else 0, len(x["source_relpath"]), x["source_relpath"]))
        canon = ordered[0]
        cd = canon["deduplication"]
        cd.update({"exact_duplicate_cluster_id": cid, "duplicate_status": "canonical_kept"})
        cd["matched_signals"].append(f"sha256_exact_cluster:{cid} (canonical of {len(ordered)})")
        for dup in ordered[1:]:
            dd, dvl = dup["deduplication"], dup["version_lineage"]
            dd.update({"exact_duplicate_cluster_id": cid, "duplicate_status": "exact_duplicate_archived", "canonical_file_id": canon["file_id"]})
            dd["matched_signals"].append(f"sha256_identical_to:{canon['source_relpath']}")
            if dvl["retention_decision"] == "pending":
                dvl.update({"retention_decision": "archive_exact_duplicate", "decision_rationale": f"Byte-identical (SHA-256={hval[:12]}) to '{canon['source_relpath']}'."})

    parent = {it["file_id"]: it["file_id"] for it in items}
    link_reasons: dict[tuple[str, str], list[str]] = defaultdict(list)

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x

    def union(a: str, b: str, reason: str) -> None:
        ra, rb = find(a), find(b)
        pair = (min(a, b), max(a, b))
        if reason not in link_reasons[pair]:
            link_reasons[pair].append(reason)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_rel = {it["source_relpath"].lower(): it for it in items}
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_name[it["filename"].lower()].append(it)

    for hval, grp in by_hash.items():
        for o in grp[1:]:
            union(grp[0]["file_id"], o["file_id"], f"exact_sha256:{hval[:12]}")

    by_doi: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_ax: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        if it["file_type"]["document_type"] in {"bibliography", "admin_note"}:
            continue
        if it["metadata"].get("doi"):
            by_doi[it["metadata"]["doi"].lower()].append(it)
        if ax := normalize_arxiv_base(it["metadata"].get("arxiv_id")):
            by_ax[ax].append(it)
    for dval, grp in by_doi.items():
        for o in grp[1:]:
            union(grp[0]["file_id"], o["file_id"], f"shared_doi:{dval}")
    for ax, grp in by_ax.items():
        for o in grp[1:]:
            union(grp[0]["file_id"], o["file_id"], f"shared_arxiv_base:{ax}")

    scholarly = [
        it for it in items
        if it["file_type"]["document_type"] not in {"bibliography", "admin_note", "corrupted_file", "encrypted_pdf", "scanned_pdf_no_text", "unreadable"}
        and len(normalize_title(it["metadata"].get("title"))) >= 16
    ]
    for i, a in enumerate(scholarly):
        ta, aa = normalize_title(a["metadata"]["title"]), (first_author_surname(a["metadata"].get("authors")) or "").lower()
        for b in scholarly[i + 1 :]:
            tb, ab = normalize_title(b["metadata"]["title"]), (first_author_surname(b["metadata"].get("authors")) or "").lower()
            ratio = difflib.SequenceMatcher(None, ta, tb).ratio()
            contained = (len(ta) >= 20 and ta in tb) or (len(tb) >= 20 and tb in ta)
            if (ratio >= 0.88 or contained) and not (aa and ab and aa != ab and not contained and ratio < 0.95):
                union(a["file_id"], b["file_id"], f"title_similarity:{ratio:.2f}")

    if extracted_text_by_id:
        for comp in [it for it in items if it["version_lineage"]["version_stage"] in {"supplementary", "dataset"}]:
            cnorm = normalize_title(extracted_text_by_id.get(comp["file_id"], "")[:6000])
            if len(cnorm) < 20:
                continue
            for paper in scholarly:
                pt = normalize_title(paper["metadata"].get("title"))
                if paper["file_id"] != comp["file_id"] and len(pt) >= 24 and pt in cnorm:
                    union(comp["file_id"], paper["file_id"], "companion_mentions_parent_title")

    def resolve_ref(ref: str) -> dict[str, Any] | None:
        rl = ref.strip().lower().replace("\\", "/")
        if rl in by_rel:
            return by_rel[rl]
        bm = by_name.get(Path(rl).name, [])
        return bm[0] if len(bm) == 1 else None

    for d in all_admin_directives:
        if d["relation"] in {"supersedes", "alias_of", "supplement_of"} and len(d["referenced_files"]) >= 2:
            res = [m for ref in d["referenced_files"] if (m := resolve_ref(ref)) is not None]
            for t in res[1:]:
                union(res[0]["file_id"], t["file_id"], f"admin_note:{d['source_file']}:L{d['line']}:{d['relation']}")
    for lnk in override_links or []:
        res = [m for ref in lnk.get("files", []) if (m := resolve_ref(str(ref))) is not None]
        for t in res[1:]:
            union(res[0]["file_id"], t["file_id"], f"override_link:{lnk.get('provenance_source', 'override')}:{lnk.get('reason', 'linked')}")

    groups_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        groups_map[find(it["file_id"])].append(it)

    work_groups: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    wg_idx = 0

    for root_id in sorted(groups_map):
        members = sorted(groups_map[root_id], key=lambda x: x["source_relpath"])
        if len(members) == 1:
            m = members[0]
            m["version_lineage"]["work_group_id"] = None
            if m["version_lineage"]["retention_decision"] == "pending":
                if m["classification"]["primary_category"] in {"needs_review", "unclassified"}:
                    m["version_lineage"].update({"retention_decision": "quarantine_review", "decision_rationale": "Routed to review/quarantine."})
                else:
                    m["version_lineage"].update({"retention_decision": "retain_primary", "decision_rationale": "Unique file; no duplicate/version conflict."})
            continue

        wg_idx += 1
        wg_id = f"WORK-{wg_idx:03d}"
        ordered = sorted(
            members,
            key=lambda x: (
                1 if x["deduplication"]["duplicate_status"] == "exact_duplicate_archived" else 0,
                1 if x["version_lineage"]["version_stage"] in {"supplementary", "dataset"} else 0,
                -int(prio_map.get(x["version_lineage"]["version_stage"], 10)),
                -int(x["metadata"].get("year") or 0),
                -(parse_arxiv_version(x["metadata"].get("arxiv_id")) or 0),
                x["source_relpath"],
            ),
        )
        primary = ordered[0]
        reasons = list(dict.fromkeys(r for i in range(len(members)) for j in range(i + 1, len(members)) for r in link_reasons.get((min(members[i]["file_id"], members[j]["file_id"]), max(members[i]["file_id"], members[j]["file_id"])), [])))

        for m in members:
            mvl, mdd = m["version_lineage"], m["deduplication"]
            mvl.update({"work_group_id": wg_id, "canonical_primary_file_id": primary["file_id"]})
            if mvl["retention_decision"] != "pending":
                continue
            if m["file_id"] == primary["file_id"]:
                mvl.update({"retention_decision": "retain_primary", "decision_rationale": f"Primary ({mvl['version_stage']}) for {wg_id}."})
            elif mdd["duplicate_status"] == "exact_duplicate_archived":
                pass
            elif mvl["version_stage"] in {"supplementary", "dataset", "erratum_corrigendum"}:
                mdd["duplicate_status"] = "linked_companion"
                mvl.update({"retention_decision": "keep_linked_companion", "decision_rationale": f"Linked companion ({mvl['version_stage']}) to '{primary['source_relpath']}'."})
            else:
                mdd["duplicate_status"] = "version_variant"
                mvl.update({"retention_decision": "archive_superseded_version", "decision_rationale": f"Superseded ({mvl['version_stage']}) by '{primary['source_relpath']}'."})

        work_groups.append({
            "work_group_id": wg_id, "canonical_primary_file_id": primary["file_id"], "canonical_primary_relpath": primary["source_relpath"],
            "primary_title": primary["metadata"].get("title"), "link_evidence": reasons,
            "members": [{"file_id": m["file_id"], "source_relpath": m["source_relpath"], "sha256": m["deduplication"]["sha256"], "document_type": m["file_type"]["document_type"], "version_stage": m["version_lineage"]["version_stage"], "version_tag": m["version_lineage"]["version_tag"], "duplicate_status": m["deduplication"]["duplicate_status"], "retention_decision": m["version_lineage"]["retention_decision"]} for m in ordered],
        })
        conflicts.append({
            "conflict_type": "work_group_version_or_duplicate", "work_group_id": wg_id,
            "involved_files": [m["source_relpath"] for m in ordered], "link_evidence": reasons,
            "resolution_summary": f"Retained '{primary['source_relpath']}' ({primary['version_lineage']['version_stage']}); " + "; ".join(f"'{m['source_relpath']}' -> {m['version_lineage']['retention_decision']}" for m in ordered[1:]),
        })

    by_base: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_base[it["filename"].lower()].append(it)
    for bname, grp in sorted(by_base.items()):
        if len(grp) <= 1:
            continue
        hashes, wgs = {g["deduplication"]["sha256"] for g in grp}, {g["version_lineage"]["work_group_id"] for g in grp}
        if len(hashes) == 1:
            ctype, expl = "same_filename_exact_duplicate", "Identical SHA-256 copies; canonical kept, duplicate archived."
        elif len(wgs) == 1 and None not in wgs:
            ctype, expl = "same_filename_different_version", "Different versions/companions of same work; disambiguated non-destructively."
        else:
            ctype, expl = "same_filename_distinct_works", "Unrelated distinct works sharing basename; assigned unique paths."
        conflicts.append({"conflict_type": ctype, "filename": bname, "involved_files": [g["source_relpath"] for g in sorted(grp, key=lambda x: x["source_relpath"])], "resolution_summary": expl})

    return work_groups, conflicts


def assign_target_paths(items: list[dict[str, Any]], taxonomy: dict[str, Any], naming_cfg: dict[str, Any], template_name: str = "author_year_title", hierarchy_name: str = "by_topic_type") -> None:
    san, fb, st_sfx, dfolders = naming_cfg["sanitization"], naming_cfg["fallbacks"], naming_cfg["stage_suffixes"], naming_cfg["doc_type_folders"]
    template = naming_cfg["templates"].get(template_name, naming_cfg["default_template"])
    h_tpl = naming_cfg["hierarchy_presets"].get(hierarchy_name, naming_cfg["hierarchy_presets"]["by_topic_type"])
    reserved = set(san.get("windows_reserved_names", []))
    used: set[str] = set()

    for it in sorted(items, key=lambda x: x["source_relpath"]):
        meta, dtype, stage, ret, cls, ext = it["metadata"], it["file_type"]["document_type"], it["version_lineage"]["version_stage"], it["version_lineage"]["retention_decision"], it["classification"], it["extension"] or ""
        sha_s = (it["deduplication"]["sha256"] or "nohash")[: naming_cfg["collision_policy"]["fallback_hash_len"]]
        degs: list[str] = []

        if ret == "archive_exact_duplicate":
            tdir = f"{taxonomy['fallback_categories']['duplicates_archive']['folder']}/Exact_Duplicates"
        elif ret == "archive_superseded_version":
            tdir = f"{taxonomy['fallback_categories']['duplicates_archive']['folder']}/Superseded_Versions"
        elif cls["primary_category"] in {"needs_review", "unclassified"}:
            tdir = f"{cls['primary_folder']}/{dfolders.get(dtype, 'Needs_Review')}"
        elif cls["primary_category"] == "admin_and_index":
            tdir = f"{cls['primary_folder']}/{dfolders.get(dtype, 'Admin')}"
        else:
            tdir = h_tpl.format(topic_folder=cls["primary_folder"], doc_type_folder=dfolders.get(dtype, "Other_Materials"), year_bucket=str(meta["year"]) if meta.get("year") else "Undated")

        if dtype in {"corrupted_file", "encrypted_pdf", "scanned_pdf_no_text", "unreadable", "admin_note", "bibliography"}:
            oslug = sanitize_slug(Path(it["filename"]).stem, max_chars=70, allow_cjk=san["allow_cjk"]) or "file"
            stem = oslug if dtype in {"admin_note", "bibliography"} else f"{oslug}_{sha_s}"
            degs.append(f"preserved_original_stem_for_{dtype}")
        else:
            if asur := first_author_surname(meta.get("authors")):
                aslug = sanitize_slug(asur, max_chars=san["max_author_chars"], allow_cjk=san["allow_cjk"])
            else:
                aslug = fb["missing_author"]; degs.append("missing_author->UnknownAuthor")
            if meta.get("year"):
                yslug = str(meta["year"])
            else:
                yslug = fb["missing_year"]; degs.append("missing_year->Undated")
            tslug = make_short_title(meta.get("title"), max_chars=san["max_title_slug_chars"], allow_cjk=san["allow_cjk"])
            if not tslug:
                oslug = sanitize_slug(Path(it["filename"]).stem, max_chars=36, allow_cjk=san["allow_cjk"])
                tslug = f"{fb['missing_title']}_{oslug}" if oslug else f"{fb['missing_title']}_{sha_s}"
                degs.append("missing_title->Untitled_fallback")
            vslug = make_venue_abbr(meta.get("venue_or_journal")) or fb["missing_venue"]
            dslug = sanitize_slug(meta["doi"].replace("/", "_"), max_chars=32, allow_cjk=False) if meta.get("doi") else fb["missing_doi"]
            sfx = st_sfx.get(stage, "")
            vtag = it["version_lineage"].get("version_tag")
            if stage in {"preprint", "revised_manuscript"} and vtag and vtag.lower() not in sfx.lower():
                sfx = f"{sfx}_{sanitize_slug(vtag, 12, allow_cjk=False)}"
            stem = sanitize_slug(template.format(first_author=aslug, year=yslug, short_title=tslug, stage_suffix=sfx, venue_abbr=vslug, doi_slug=dslug), max_chars=san["max_filename_chars"] - len(ext) - 10, allow_cjk=san["allow_cjk"])

        if not stem or stem.upper() in reserved:
            stem = f"doc_{sha_s}"; degs.append("reserved_or_empty_stem->doc_hash")
        cname, crel = f"{stem}{ext}", f"{tdir}/{stem}{ext}"
        if crel.lower() in used:
            cname, crel = f"{stem}_{sha_s}{ext}", f"{tdir}/{stem}_{sha_s}{ext}"
            degs.append(f"collision_avoided->appended_{sha_s}")
            cnt = 2
            while crel.lower() in used:
                cname, crel = f"{stem}_{sha_s}_{cnt}{ext}", f"{tdir}/{stem}_{sha_s}_{cnt}{ext}"
                cnt += 1
        used.add(crel.lower())
        it["directory_placement"] = {
            "target_dir": tdir, "target_filename": cname, "target_relpath": crel, "naming_template": template_name,
            "hierarchy_preset": hierarchy_name, "degradation_rules_applied": degs, "renamed": cname != it["filename"], "moved": crel != it["source_relpath"],
        }


def collect_question_evidence(questions: list[str], catalog: list[dict[str, Any]], txt_by_id: dict[str, str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for q in questions:
        toks = [t.lower() for t in re.findall(r"[A-Za-z0-9_.-]{3,}|[\u4e00-\u9fff]{2,}", q) if t.lower() not in STOPWORDS]
        scored = []
        for it in catalog:
            blob = " ".join([it["source_relpath"], it["directory_placement"].get("target_relpath", ""), str(it["metadata"].get("title") or ""), " ".join(it["metadata"].get("authors") or []), str(it["metadata"].get("doi") or ""), it["version_lineage"]["version_stage"], it["version_lineage"]["retention_decision"], txt_by_id.get(it["file_id"], "")[:4000]]).lower()
            if hits := [t for t in dict.fromkeys(toks) if t in blob]:
                scored.append((len(hits), {"file_id": it["file_id"], "source_relpath": it["source_relpath"], "target_relpath": it["directory_placement"].get("target_relpath"), "matched_terms": hits[:8], "version_stage": it["version_lineage"]["version_stage"], "retention_decision": it["version_lineage"]["retention_decision"], "sha256": it["deduplication"]["sha256"]}))
        scored.sort(key=lambda x: (-x[0], x[1]["source_relpath"]))
        out.append({"question": q, "candidate_evidence": [x[1] for x in scored[:6]]})
    return out


def _typed_default(etype: str | None) -> Any:
    t = (etype or "").lower()
    return [] if t in {"array", "list"} else ({} if t in {"object", "dict"} else (False if t in {"boolean", "bool"} else (0 if t in {"integer", "int", "number", "float"} else "")))


def build_catalog_and_plan(
    inventory: dict[str, Any], taxonomy: dict[str, Any], naming_cfg: dict[str, Any],
    template_name: str = "author_year_title", hierarchy_name: str = "by_topic_type",
    overrides: dict[str, Any] | None = None, case_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    eff_tax = merge_dynamic_taxonomy(taxonomy, case_spec=case_spec, overrides=overrides)
    records = copy.deepcopy(inventory.get("records", []))
    enrich_metadata_from_bibliographies(records)
    all_admin = [d for r in records for d in r.get("admin_directives", [])]
    file_ovs = overrides.get("files", {}) if isinstance(overrides, dict) else {}
    catalog: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for idx, rec in enumerate(records, start=1):
        fid = f"DOC-{idx:04d}"
        dtype, vstage, vtag, vev = detect_document_type_and_version(rec)
        cls = classify_document(rec, eff_tax, dtype)
        meta, prov = copy.deepcopy(rec.get("raw_metadata", {})), copy.deepcopy(rec.get("raw_provenance", {}))
        for cf in CORE_METADATA_FIELDS:
            meta.setdefault(cf, None)
        ft = {**copy.deepcopy(rec["file_type"]), "document_type": dtype}
        item: dict[str, Any] = {
            "file_id": fid, "source_relpath": rec["source_relpath"], "filename": rec["filename"], "extension": rec["extension"],
            "file_type": ft, "metadata": meta, "metadata_provenance": prov,
            "missing_fields": [cf for cf in CORE_METADATA_FIELDS if meta.get(cf) is None],
            "classification": cls, "tags": [], "directory_placement": {},
            "deduplication": {"sha256": rec["sha256"], "size_bytes": rec["permissions_and_provenance"].get("size_bytes"), "exact_duplicate_cluster_id": None, "duplicate_status": "unique", "canonical_file_id": None, "matched_signals": []},
            "version_lineage": {"version_stage": vstage, "version_tag": vtag, "work_group_id": None, "canonical_primary_file_id": None, "retention_decision": "pending", "decision_rationale": "", "evidence": vev},
            "permissions_and_provenance": copy.deepcopy(rec["permissions_and_provenance"]), "admin_directives": rec.get("admin_directives", []),
            "status": "processed", "uncertainty": {"has_uncertainty": False, "confidence": cls["confidence"], "confidence_band": cls["confidence_band"], "flags": []},
        }
        if isinstance(ov := (file_ovs.get(rec["source_relpath"]) or file_ovs.get(rec["filename"])), dict):
            apply_overrides_to_item(item, ov, eff_tax)

        edtype, estage, ecls = item["file_type"]["document_type"], item["version_lineage"]["version_stage"], item["classification"]
        item["tags"] = generate_controlled_tags(rec, eff_tax, ecls, edtype, estage, item["metadata"])

        unc: list[str] = []
        fstat, rec_act = "processed", None
        err_map = {
            "corrupted_file": ("quarantined_corrupted", "Verify download integrity and replace corrupted file.", "Empty, truncated, corrupted, or spoofed file."),
            "encrypted_pdf": ("quarantined_encrypted", "Decrypt PDF with authorized password (qpdf --decrypt) and re-run.", "Password-encrypted PDF."),
            "scanned_pdf_no_text": ("quarantined_ocr_needed", "Re-run with --enable-ocr (pdftoppm+tesseract).", "PDF has no text layer; OCR required."),
        }
        if rec["permissions_and_provenance"].get("access_error"):
            fstat, rec_act = "failed_permission", "Grant read permissions and re-run with --resume."
            unc.append(f"Permission/access error: {rec['permissions_and_provenance']['access_error']}")
        elif edtype in err_map:
            fstat, rec_act, msg = err_map[edtype]; unc.append(msg)
        elif ecls.get("out_of_scope"):
            fstat, rec_act = "needs_review_unclassified", "Extend taxonomy or supply --overrides."
            unc.append("No configured taxonomy domain met minimum content-grounded score.")
        elif ecls.get("ambiguous_boundary"):
            fstat, rec_act = "needs_review_ambiguous", "Confirm primary domain or keep multi-label assignment."
            unc.append("Close classification scores across top-2 domains; secondary facet attached.")

        if ecls.get("filename_content_conflict"):
            unc.append("Filename hint disagreed with content; content took precedence.")
        if rec["file_type"].get("encoding_warnings"):
            unc.extend(rec["file_type"]["encoding_warnings"])
        if item["missing_fields"] and edtype in {"journal_article", "conference_paper", "thesis"}:
            unc.append(f"Missing core metadata fields (left null): {', '.join(item['missing_fields'])}")

        item["status"] = fstat
        item["uncertainty"] = {"has_uncertainty": bool(unc), "confidence": ecls["confidence"], "confidence_band": ecls["confidence_band"], "flags": unc}
        if fstat != "processed":
            failures.append({"file_id": fid, "source_relpath": rec["source_relpath"], "status": fstat, "reason": "; ".join(unc) or edtype, "recovery_action": rec_act or "Manual inspection recommended."})
        catalog.append(item)

    txt_by_id = {f"DOC-{i:04d}": r.get("extracted_text", "") for i, r in enumerate(records, start=1)}
    ov_links = overrides.get("work_group_links", []) if isinstance(overrides, dict) else []
    work_groups, conflicts = resolve_deduplication_and_versions(catalog, eff_tax, all_admin, extracted_text_by_id=txt_by_id, override_links=ov_links)

    # Align ambiguous/unclassified linked companions with verified primary work's domain
    by_id = {it["file_id"]: it for it in catalog}
    aligned: set[str] = set()
    for it in catalog:
        if it["version_lineage"]["retention_decision"] == "keep_linked_companion" and it["status"] in {"needs_review_ambiguous", "needs_review_unclassified"}:
            p = by_id.get(it["version_lineage"].get("canonical_primary_file_id") or "")
            if p and p["status"] == "processed" and p["classification"]["primary_category"] not in {"needs_review", "unclassified", "admin_and_index"}:
                pc, wg_id = p["classification"], it["version_lineage"]["work_group_id"]
                conf = round(min(0.88, max(float(it["classification"]["confidence"]), float(pc["confidence"]) * 0.92)), 4)
                it["classification"].update({"primary_category": pc["primary_category"], "primary_label": pc["primary_label"], "primary_folder": pc["primary_folder"], "out_of_scope": False, "ambiguous_boundary": False, "confidence": conf, "confidence_band": "high" if conf >= 0.78 else "medium"})
                it["classification"]["evidence"].append({"field": "work_group_parent", "source_file": p["source_relpath"], "matched_term": pc["primary_category"], "weight": 3.0, "quote": f"Linked companion of {p['source_relpath']} ({wg_id})"})
                it["classification"]["rationale"] += f" Domain aligned with primary work '{p['source_relpath']}' ({wg_id})."
                it["status"] = "processed"
                it["uncertainty"]["flags"] = [fl for fl in it["uncertainty"]["flags"] if not fl.startswith(("Close classification scores", "No configured taxonomy domain"))]
                it["uncertainty"].update({"has_uncertainty": bool(it["uncertainty"]["flags"]), "confidence": conf, "confidence_band": it["classification"]["confidence_band"]})
                aligned.add(it["file_id"])
    if aligned:
        failures = [f for f in failures if f["file_id"] not in aligned]

    assign_target_paths(catalog, eff_tax, naming_cfg, template_name=template_name, hierarchy_name=hierarchy_name)

    c_cat: dict[str, int] = defaultdict(int)
    c_doc: dict[str, int] = defaultdict(int)
    c_stg: dict[str, int] = defaultdict(int)
    c_sta: dict[str, int] = defaultdict(int)
    tag_roll: dict[str, dict[str, Any]] = {}
    for it in catalog:
        c_cat[it["classification"]["primary_category"]] += 1; c_doc[it["file_type"]["document_type"]] += 1
        c_stg[it["version_lineage"]["version_stage"]] += 1; c_sta[it["status"]] += 1
        for tg in it["tags"]:
            tn = tg["tag"]
            tr = tag_roll.setdefault(tn, {"tag": tn, "facet": tg["facet"], "parent": tg["parent"], "count": 0, "files": []})
            tr["count"] += 1; tr["files"].append(it["source_relpath"])

    has_perm = any(it["status"] == "failed_permission" for it in catalog)
    has_warn = any(it["status"].startswith(("quarantined_", "needs_review_")) or it["classification"].get("filename_content_conflict") or bool(it["file_type"].get("encoding_warnings")) for it in catalog)
    overall = "empty_input" if not catalog else ("partial" if has_perm else ("completed_with_warnings" if has_warn else "completed"))
    case_id = extract_case_id(case_spec)
    qs = extract_case_questions(case_spec)
    q_ev = collect_question_evidence(qs, catalog, txt_by_id) if qs else []

    change_records = [
        {"file_id": it["file_id"], "source_relpath": it["source_relpath"], "target_relpath": it["directory_placement"]["target_relpath"], "sha256": it["deduplication"]["sha256"], "retention_decision": it["version_lineage"]["retention_decision"], "renamed": it["directory_placement"]["renamed"], "moved": it["directory_placement"]["moved"], "planned_action": "skip_unreadable" if it["status"] == "failed_permission" else "stage_or_move"}
        for it in catalog
    ]
    result: dict[str, Any] = {
        "schema_version": "1.0.0", "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "case_id": case_id, "status": overall, "input_dir": inventory.get("input_dir"),
        "exclude_root_control_files": bool(inventory.get("exclude_root_control_files", False)),
        "summary": {
            "total_input_files": len(catalog), "processed_clean": c_sta.get("processed", 0), "needs_review_or_quarantined": len(failures),
            "exact_duplicate_files": sum(1 for it in catalog if it["deduplication"]["duplicate_status"] == "exact_duplicate_archived"),
            "superseded_version_files": sum(1 for it in catalog if it["version_lineage"]["retention_decision"] == "archive_superseded_version"),
            "linked_companion_files": sum(1 for it in catalog if it["version_lineage"]["retention_decision"] == "keep_linked_companion"),
            "work_group_count": len(work_groups), "conflict_resolution_count": len(conflicts),
            "counts_by_category": dict(sorted(c_cat.items())), "counts_by_document_type": dict(sorted(c_doc.items())),
            "counts_by_version_stage": dict(sorted(c_stg.items())), "counts_by_status": dict(sorted(c_sta.items())),
        },
        "materials_result": {
            "catalog": catalog, "work_groups": work_groups, "conflict_resolutions": conflicts,
            "admin_directives_detected": all_admin, "tags_summary": sorted(tag_roll.values(), key=lambda x: (-x["count"], x["tag"])),
        },
        "operation_evidence": {
            "mode": "plan_only", "idempotent_key": "sha256+content_provenance", "input_file_count": len(catalog),
            "target_unique_path_count": len({it["directory_placement"]["target_relpath"] for it in catalog}),
            "zero_overwrite_verified": len({it["directory_placement"]["target_relpath"].lower() for it in catalog}) == len(catalog),
            "rollback_manifest": None, "operation_log": None, "before_after_diff": None,
        },
        "failures_and_recovery": failures,
        "sources": [{"file_id": it["file_id"], "source_relpath": it["source_relpath"], "sha256": it["deduplication"]["sha256"], "origin_hint": it["permissions_and_provenance"]["source_origin_hint"], "mode_octal": it["permissions_and_provenance"]["mode_octal"]} for it in catalog],
        "uncertainty": {
            "total_uncertain_files": sum(1 for it in catalog if it["uncertainty"]["has_uncertainty"]), "unfilled_contract_fields": [],
            "items": [{"file_id": it["file_id"], "source_relpath": it["source_relpath"], "confidence": it["uncertainty"]["confidence"], "confidence_band": it["uncertainty"]["confidence_band"], "flags": it["uncertainty"]["flags"]} for it in catalog if it["uncertainty"]["has_uncertainty"]],
        },
        "change_records": change_records,
    }

    if isinstance(overrides, dict) and isinstance(overrides.get("extra_result_fields"), dict):
        result.update(overrides["extra_result_fields"])

    alias_map: dict[str, Any] = {
        "catalog": catalog, "files": catalog, "documents": catalog, "inventory": catalog, "records": catalog,
        "work_groups": work_groups, "version_groups": work_groups, "versions": work_groups, "version_lineage": work_groups,
        "conflicts": conflicts, "conflict_resolutions": conflicts, "duplicates": work_groups,
        "tags": result["materials_result"]["tags_summary"], "tags_summary": result["materials_result"]["tags_summary"],
        "failures": failures, "skipped": failures, "recovery": failures, "changes": change_records,
        "evidence": result["operation_evidence"], "admin_directives": all_admin, "question_evidence": q_ev, "answers": q_ev,
    }
    unfilled: list[str] = []
    for cf in extract_case_contract_fields(case_spec):
        k = cf["name"]
        if k not in result:
            if k in alias_map:
                result[k] = alias_map[k]
            else:
                result[k] = _typed_default(cf.get("type")); unfilled.append(k)
    result["uncertainty"]["unfilled_contract_fields"] = unfilled
    return result


def render_catalog_csv(catalog: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["file_id", "source_relpath", "target_relpath", "document_type", "version_stage", "version_tag", "primary_category", "secondary_categories", "confidence", "title", "authors", "year", "venue_or_journal", "doi", "missing_fields", "duplicate_status", "work_group_id", "retention_decision", "sha256", "mode_octal", "status"])
    for it in catalog:
        m = it["metadata"]
        w.writerow([it["file_id"], it["source_relpath"], it["directory_placement"].get("target_relpath", ""), it["file_type"].get("document_type", ""), it["version_lineage"].get("version_stage", ""), it["version_lineage"].get("version_tag") or "", it["classification"].get("primary_category", ""), ";".join(s["id"] for s in it["classification"].get("secondary_categories", [])), repr(it["classification"].get("confidence", 0.0)), (m.get("title") or "").replace("\n", " "), "; ".join(m.get("authors") or []), "" if m.get("year") is None else str(m["year"]), (m.get("venue_or_journal") or "").replace("\n", " "), m.get("doi") or "", ";".join(it.get("missing_fields", [])), it["deduplication"].get("duplicate_status", ""), it["version_lineage"].get("work_group_id") or "", it["version_lineage"].get("retention_decision", ""), it["deduplication"].get("sha256") or "", it["permissions_and_provenance"].get("mode_octal") or "", it["status"]])
    return buf.getvalue()


def render_index_markdown(result: dict[str, Any]) -> str:
    s, cat, wgs, confs, fails = result["summary"], result["materials_result"]["catalog"], result["materials_result"]["work_groups"], result["materials_result"]["conflict_resolutions"], result["failures_and_recovery"]
    lines = [
        f"# Research Library Index (`{result['case_id']}`)", "",
        f"- **Status**: `{result['status']}` | **Total**: {s['total_input_files']} | **Clean**: {s['processed_clean']} | **Review/Quarantine**: {s['needs_review_or_quarantined']} | **Work Groups**: {s['work_group_count']} | **Zero Overwrites**: `{result['operation_evidence']['zero_overwrite_verified']}`", "",
        "## 1. Catalog & Placement", "", "| ID | Source | Target | Type | Stage | Category | Conf | Retention | Missing |", "|---|---|---|---|---|---|---:|---|---|",
    ]
    for it in cat:
        lines.append(f"| {it['file_id']} | `{it['source_relpath']}` | `{it['directory_placement']['target_relpath']}` | {it['file_type']['document_type']} | {it['version_lineage']['version_stage']} | {it['classification']['primary_category']} | {it['classification']['confidence']:.2f} | {it['version_lineage']['retention_decision']} | {', '.join(it['missing_fields']) or 'none'} |")
    lines.extend(["", "## 2. Work Groups", ""])
    for wg in wgs or []:
        lines.append(f"### {wg['work_group_id']}: {wg['primary_title'] or wg['canonical_primary_relpath']} (`{wg['canonical_primary_relpath']}`)")
        for m in wg["members"]:
            lines.append(f"- `{m['source_relpath']}`: stage=`{m['version_stage']}`, decision=`{m['retention_decision']}`, sha256=`{(m['sha256'] or '')[:12]}`")
    if not wgs:
        lines.append("_None_")
    lines.extend(["", "## 3. Conflicts", ""])
    lines.extend([f"{i}. **{c['conflict_type']}** — {c['resolution_summary']}" for i, c in enumerate(confs, 1)] or ["_None_"])
    lines.extend(["", "## 4. Failures & Recovery", ""])
    if fails:
        lines.extend(["| ID | Source | Status | Reason | Recovery |", "|---|---|---|---|---|"] + [f"| {f['file_id']} | `{f['source_relpath']}` | `{f['status']}` | {f['reason']} | {f['recovery_action']} |" for f in fails])
    else:
        lines.append("_None_")
    return "\n".join(lines) + "\n"


def render_conflicts_markdown(result: dict[str, Any]) -> str:
    confs, wgs, admins = result["materials_result"]["conflict_resolutions"], result["materials_result"]["work_groups"], result["materials_result"]["admin_directives_detected"]
    lines = [
        "# Deduplication, Version Lineage & Conflict Report", "",
        "- **Exact Duplicate (SHA-256)**: archived under `90_Archive_Duplicates_And_Old_Versions/Exact_Duplicates/`.",
        "- **VoR vs. Preprint/Revision**: `published_vor > accepted_manuscript > revised_manuscript > preprint`; superseded archived under `Superseded_Versions/`.",
        "- **SI & Datasets**: preserved as `keep_linked_companion` (never archived as duplicates).", "",
        f"## Work Groups ({len(wgs)})",
    ]
    for wg in wgs:
        lines.append(f"- **{wg['work_group_id']}** (Primary `{wg['canonical_primary_relpath']}`): {wg['link_evidence']}")
        lines.extend(f"  - `{m['source_relpath']}` -> `{m['retention_decision']}` ({m['version_stage']})" for m in wg["members"])
    lines.extend(["", f"## Conflicts ({len(confs)})"] + [f"- **{c['conflict_type']}** (`{', '.join(c['involved_files'])}`): {c['resolution_summary']}" for c in confs])
    lines.extend(["", f"## Admin Directives ({len(admins)})"] + ([f"- `{d['source_file']}:L{d['line']}` [{d['relation']}] refs={d['referenced_files']} — \"{d['quote']}\"" for d in admins] or ["_None_"]))
    return "\n".join(lines) + "\n"
