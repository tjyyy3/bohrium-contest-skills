#!/usr/bin/env python3
"""Knowledge synthesis engine for challenge-c050aaed:
Knowledge Cards (quote/commentary/tag separation), cross-version & cross-file
reconciliation, explainable linking (over-link guard), conflict preservation,
thematic synthesis, recovery planning, and alias-aware IDF faceted search.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from difflib import SequenceMatcher
import math
from pathlib import Path
import re
from typing import Any

CONTROLLED_TAGS = ("claim", "evidence", "method", "conclusion", "reusable_point", "limitation", "open_question")
TAG_CUE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("limitation", ("limitation", "drawback", "caveat", "fails", "failure", "cannot", "underperform", "bias", "artifact", "drops below", "degrades", "局限", "不足", "缺陷", "失效", "偏差", "限制")),
    ("open_question", ("open question", "unclear", "to verify", "verify", "question", "why ", "whether ", "uncertain", "疑点", "待验证", "未明", "疑问", "需核实", "?", "？")),
    ("method", ("method", "algorithm", "pipeline", "protocol", "procedure", "workflow", "architecture", "equation", "formula", "方法", "流程", "算法", "步骤", "公式")),
    ("evidence", ("evidence", "measured", "observed", "dataset", "benchmark", "table ", "figure ", "accuracy", "rmse", "p <", "p=", "ci ", "%", "实验", "数据", "指标", "表", "图", "实测")),
    ("conclusion", ("conclusion", "conclude", "in summary", "therefore", "demonstrates that", "shows that", "结论", "综上", "表明", "证明")),
    ("reusable_point", ("reusable", "takeaway", "template", "rule of thumb", "best practice", "可复用", "经验", "要点", "借鉴")),
]
STOP_ENTITIES = {
    "the", "this", "that", "with", "from", "into", "using", "based", "study", "paper", "work",
    "result", "results", "method", "methods", "model", "models", "data", "analysis", "approach",
    "section", "page", "note", "notes", "figure", "table", "et", "al", "our", "their", "however",
    "therefore", "because", "where", "which", "when", "than", "also", "more", "less", "very",
    "such", "what", "does", "have", "been", "were", "will", "about", "other", "between", "under",
    "above", "below", "研究", "论文", "方法", "结果", "模型", "数据", "分析", "实验", "批注", "笔记", "问题", "结论",
}
QUERY_STOPWORDS = STOP_ENTITIES | {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "for", "how", "in", "is",
    "it", "of", "on", "or", "to", "was", "we", "who", "why", "的", "了", "是", "在", "有", "和", "与", "什么", "如何", "哪些", "是否", "吗", "呢",
}
POSITIVE_CUES = ("improves", "outperforms", "increases", "higher", "strengthen", "supports", "validates", "consistent", "reduces latency", "有效", "提升", "优于", "支持", "上升")
NEGATIVE_CUES = ("fails", "degrades", "decreases", "drops below", "lower", "contradicts", "cannot", "limitation", "inconsistent", "does not", "失效", "下降", "低于", "矛盾", "不成立", "局限")
TOKEN_RE = re.compile(r"[A-Za-z0-9_.\-]+|[\u4e00-\u9fff]{1,}")


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def extract_entities(text: str) -> list[str]:
    entities, seen = [], set()
    def _add(tok: str) -> None:
        clean = tok.strip(".,;:()[]{}\"'` ")
        low = clean.lower()
        if len(clean) >= 2 and low not in STOP_ENTITIES and not low.isdigit() and low not in seen:
            seen.add(low)
            entities.append(clean)
    for pat in (
        r"\b10\.\d{4,9}/[^\s\],;>]+|\b\d{4}\.\d{4,5}(?:v\d+)?\b",
        r"\b[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+\b|\b[A-Z][A-Z0-9_]{1,12}\b",
        r"\b[A-Za-z][A-Za-z0-9_]{3,}\b",
        r"[\u4e00-\u9fff]{2,8}",
    ):
        for m in re.finditer(pat, text):
            _add(m.group(0))
    return entities[:24]


def classify_annotation_tags(ann: dict[str, Any]) -> tuple[str, list[str], str]:
    explicit = [t for t in ann.get("tags", []) if t in CONTROLLED_TAGS]
    if explicit:
        return explicit[0], explicit[1:], f"explicit_tag:{explicit[0]}"
    cm = str(ann.get("color_meaning", "")).lower()
    if cm and cm != "unspecified_convention":
        for tag in CONTROLLED_TAGS:
            if tag.replace("_", " ") in cm or tag in cm:
                return tag, [], f"declared_color_legend:{ann.get('color')}->{tag}"
        for tag, cues in TAG_CUE_RULES:
            if any(c in cm for c in cues):
                return tag, [], f"declared_color_legend:{ann.get('color')}->{tag}"
    comb = f"{ann.get('reader_commentary', ann.get('note_text', ''))} {ann.get('verbatim_quote', '')}".lower()
    matched = [tag for tag, cues in TAG_CUE_RULES if any(c in comb for c in cues)]
    return (matched[0], matched[1:], f"lexical_cue:{matched[0]}") if matched else ("claim", [], "default_quote_classification")


def reconcile_cross_version_annotations(
    annotations: list[dict[str, Any]],
    version_relations: list[dict[str, Any]],
    doc_texts: dict[str, str],
    *,
    inventory: list[dict[str, Any]] | None = None,
    doc_page_texts: dict[str, dict[int, str]] | None = None,
    aliases: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    reconciliations, conflicts = [], []
    norm_texts = {did: _norm_ws(txt) for did, txt in doc_texts.items()}
    ann_by_doc: dict[str, list[dict[str, Any]]] = {}
    for a in annotations:
        ann_by_doc.setdefault(a["doc_id"], []).append(a)

    for vgrp in version_relations:
        cid = vgrp["canonical_doc_id"]
        ctext = norm_texts.get(cid, "")
        if not ctext:
            continue
        csents = [s.strip() for s in re.split(r"[.!?。！？\n]+", ctext) if len(s.strip()) >= 8]
        for ve in vgrp["versions"]:
            did = ve["doc_id"]
            if did == cid or ve.get("is_exact_duplicate"):
                continue
            for ann in ann_by_doc.get(did, []):
                q = _norm_ws(ann.get("verbatim_quote", ""))
                if not q:
                    continue
                if q in ctext:
                    reconciliations.append({"annotation_id": ann["annotation_id"], "source_doc_id": did, "canonical_doc_id": cid, "status": "preserved_exact", "similarity": 1.0})
                    ann["anchor_status"] = "verified_normalized"
                else:
                    best_sim, best_m = 0.0, ""
                    for s in csents:
                        sim = SequenceMatcher(None, q, s).ratio()
                        if sim > best_sim:
                            best_sim, best_m = sim, s
                    if best_sim >= 0.72:
                        st, ann["anchor_status"] = "modified_in_newer_version", "shifted_or_fuzzy"
                    else:
                        st, ann["anchor_status"] = "dropped_or_diverged_in_newer_version", "legacy_version_needs_reanchor"
                    reconciliations.append({"annotation_id": ann["annotation_id"], "source_doc_id": did, "canonical_doc_id": cid, "status": st, "similarity": round(best_sim, 4), "closest_canonical_excerpt": best_m[:160]})
                    conflicts.append({
                        "conflict_id": f"CONF-VER-{len(conflicts)+1:03d}", "conflict_type": "version_drift_conflict",
                        "target": f"{ann['annotation_id']} ({ann['rel_path']} -> {vgrp['canonical_rel_path']})",
                        "details": f"Legacy annotation quote ({st}, similarity={best_sim:.3f}): '{ann['verbatim_quote'][:100]}'",
                        "sources": [ann["rel_path"], vgrp["canonical_rel_path"]],
                    })

    if inventory:
        amap = aliases or {}
        by_rel = {d["rel_path"]: d for d in inventory}
        by_id = {d["doc_id"]: d for d in inventory}
        by_name: dict[str, list[dict[str, Any]]] = {}
        for d in inventory:
            by_name.setdefault(d["filename"], []).append(d)
        for ann in annotations:
            sref, q = str(ann.get("source_doc_ref", "")).strip(), _norm_ws(ann.get("verbatim_quote", ""))
            if not sref or not q:
                continue
            rref = amap.get(sref, sref).replace("\\", "/")
            tgt = by_rel.get(rref) or by_id.get(rref) or (by_name.get(Path(rref).name, [None])[0] if len(by_name.get(Path(rref).name, [])) == 1 else None)
            if not tgt or tgt["doc_id"] == ann["doc_id"]:
                continue
            tid, ttxt = tgt["doc_id"], norm_texts.get(tgt["doc_id"], "")
            if not ttxt:
                ann["cross_file_verification"] = "referenced_source_unread_or_unparsed"
                continue
            cpg = int(ann.get("page", 0) or 0)
            pmap = (doc_page_texts or {}).get(tid, {})
            if cpg > 0 and pmap:
                if cpg in pmap and q in _norm_ws(pmap[cpg]):
                    ann["cross_file_verification"] = "verified_on_claimed_page"
                else:
                    actual = [pg for pg, pt in sorted(pmap.items()) if q in _norm_ws(pt)]
                    if actual:
                        ann["cross_file_verification"] = f"page_mismatch_found_on_{actual}"
                        ann["anchor_status"] = "shifted_or_fuzzy"
                        conflicts.append({
                            "conflict_id": f"CONF-PG-{len(conflicts)+1:03d}", "conflict_type": "page_anchor_mismatch",
                            "target": f"{ann['annotation_id']} -> {tgt['rel_path']}",
                            "details": f"Note claims page {cpg} of {tgt['rel_path']}, but verbatim quote was found on page(s) {actual}.",
                            "sources": [ann["rel_path"], tgt["rel_path"]],
                        })
                    else:
                        ann["cross_file_verification"], ann["anchor_status"] = "quote_not_found_in_referenced_source", "shifted_or_fuzzy"
            elif q in ttxt:
                ann["cross_file_verification"] = "verified_in_referenced_source"
            else:
                ann["cross_file_verification"], ann["anchor_status"] = "quote_not_found_in_referenced_source", "shifted_or_fuzzy"
    return reconciliations, conflicts


def build_knowledge_cards(annotations: list[dict[str, Any]], unread_boundaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build provenance-anchored cards processing canonical files before exact duplicates."""
    bmap = {b["doc_id"]: b for b in unread_boundaries}
    ordered = sorted(annotations, key=lambda a: (1 if a.get("is_exact_duplicate_source") else 0, a["annotation_id"]))
    cards: list[dict[str, Any]] = []
    dedup_idx: dict[tuple[str, str, str, str], int] = {}

    for ann in ordered:
        ptag, stags, basis = classify_annotation_tags(ann)
        q = ann.get("verbatim_quote", "").strip()
        c = ann.get("reader_commentary", ann.get("note_text", "")).strip()
        anchor = {
            "annotation_id": ann["annotation_id"], "doc_id": ann["doc_id"], "rel_path": ann["rel_path"],
            "file_sha256": ann["file_sha256"], "version_label": ann.get("version_label", "unspecified"),
            "page": ann.get("page", 0), "line_start": ann.get("line_start", 0), "line_end": ann.get("line_end", 0),
            "bbox": ann.get("bbox", []), "section_path": ann.get("section_path", ""),
            "verbatim_quote": q, "reader_commentary": c,
            "content_role": ann.get("content_role", "quote_with_commentary"), "anchor_status": ann.get("anchor_status", "unanchored"),
        }
        dkey = (ann.get("file_sha256", ""), q, c, ptag)
        if ann.get("is_exact_duplicate_source") and dkey in dedup_idx:
            cards[dedup_idx[dkey]]["provenance_anchors"].append(anchor)
            continue

        ast = ann.get("anchor_status", "unanchored")
        vst = "anchored_verified" if ast in ("verified_exact", "verified_normalized") else (
            "anchored_legacy_version" if ast == "legacy_version_needs_reanchor" else (
                "needs_ocr_or_human_review" if ast in ("ocr_low_confidence", "shifted_or_fuzzy") else "unanchored"
            )
        )
        crole = ann.get("content_role") or ("quote_with_commentary" if (q and c) else ("quote_only" if q else ("commentary_only" if c else "marker_only")))
        if c and q and c != q:
            summary = f"Commentary: {c} | Verbatim quote: \"{q}\""
        elif c:
            summary = f"Commentary: {c}"
        elif q:
            summary = f"Verbatim quote: \"{q}\""
        else:
            summary = "Annotation marker without extractable text."
        if vst in ("needs_ocr_or_human_review", "unanchored"):
            summary = f"[NEEDS_VERIFICATION:{ast}] {summary}"

        db = bmap.get(ann["doc_id"], {})
        uu = db.get("unparsed_or_unread_units", [])
        bnote = f"Source document has unread/unparsed units {uu} ({db.get('boundary_reason', 'partial_read')})." if uu else "Full source text read without unread sections."
        snip = re.sub(r"\s+", " ", c or q or "Annotation").strip()
        title = f"[{ptag}] {ann.get('section_path') or 'Document'}: {snip[:61].rstrip() + '...' if len(snip) > 64 else snip}"

        card = {
            "card_id": f"KC-{len(cards) + 1:04d}", "title": title, "doc_id": ann["doc_id"],
            "canonical_doc_id": ann.get("canonical_doc_id", ann["doc_id"]),
            "version_label": ann.get("version_label", "unspecified"), "rel_path": ann["rel_path"],
            "file_sha256": ann["file_sha256"], "card_type": ptag, "secondary_tags": stags,
            "user_tags": [t for t in ann.get("tags", []) if t not in CONTROLLED_TAGS],
            "tagging_basis": basis, "content_role": crole,
            "verbatim_quotes": [{"quote": q, "annotation_id": ann["annotation_id"], "doc_id": ann["doc_id"], "rel_path": ann["rel_path"], "page": ann.get("page", 0), "line_start": ann.get("line_start", 0), "line_end": ann.get("line_end", 0), "bbox": ann.get("bbox", []), "section_path": ann.get("section_path", ""), "anchor_status": ast}] if q else [],
            "reader_commentary": [{"commentary": c, "author": ann.get("author", "unspecified"), "created_at": ann.get("created_at", "unspecified"), "annotation_id": ann["annotation_id"], "doc_id": ann["doc_id"], "rel_path": ann["rel_path"]}] if c else [],
            "structured_summary": summary, "provenance_anchors": [anchor],
            "entities": extract_entities(f"{ann.get('section_path', '')} {c} {q}"),
            "verification_status": vst, "unread_boundary_note": bnote,
            "author": ann.get("author", "unspecified"), "created_at": ann.get("created_at", "unspecified"),
            "color": ann.get("color", "unspecified"), "annotation_type": ann.get("annotation_type", "unclassified_annotation"),
            "source_doc_ref": ann.get("source_doc_ref", ""),
        }
        dedup_idx[dkey] = len(cards)
        cards.append(card)
    return cards


def _polarity(text: str) -> int:
    low = text.lower()
    p, n = sum(1 for c in POSITIVE_CUES if c in low), sum(1 for c in NEGATIVE_CUES if c in low)
    return 1 if (p > 0 and n == 0) else (-1 if (n > 0 and p == 0) else 0)


def build_cross_links(cards: list[dict[str, Any]], inventory: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    n = len(cards)
    if n < 2:
        return [], [], []
    dlook = {d["doc_id"]: d for d in inventory}
    edf: dict[str, int] = {}
    emaps: list[dict[str, str]] = []
    for c in cards:
        em = {}
        for ent in c.get("entities", []):
            em.setdefault(ent.lower(), ent)
        emaps.append(em)
        for low in em:
            edf[low] = edf.get(low, 0) + 1
    gcut = max(3, math.ceil(0.6 * n)) if n >= 4 else n + 1
    spec_sets = [{low for low in em if edf.get(low, 0) <= gcut} for em in emaps]

    def _dtoks(c: dict[str, Any]) -> set[str]:
        hm = dlook.get(c["doc_id"], {}).get("header_metadata", {})
        return {c["doc_id"].lower(), Path(c["rel_path"]).name.lower(), str(hm.get("doi", "")).lower(), str(hm.get("arxiv_id", "")).lower()} - {""}

    links, suppressed, conflicts = [], [], []
    for i in range(n):
        c1, t1, d1t = cards[i], cards[i]["structured_summary"].lower(), _dtoks(cards[i])
        for j in range(i + 1, n):
            c2, t2 = cards[j], cards[j]["structured_summary"].lower()
            p1, p2 = _polarity(c1["structured_summary"]), _polarity(c2["structured_summary"])
            tension = (p1 != 0 and p2 != 0 and p1 != p2) or {c1["card_type"], c2["card_type"]} == {"claim", "limitation"}

            if c1["doc_id"] == c2["doc_id"]:
                q1 = _norm_ws(c1["verbatim_quotes"][0]["quote"]) if c1.get("verbatim_quotes") else ""
                q2 = _norm_ws(c2["verbatim_quotes"][0]["quote"]) if c2.get("verbatim_quotes") else ""
                diff_auth = c1.get("author", "unspecified") not in ("unspecified", c2.get("author", "unspecified")) and c2.get("author", "unspecified") != "unspecified"
                ss = sorted(spec_sets[i] & spec_sets[j])
                if tension and ((q1 and q1 == q2) or (diff_auth and ss)):
                    terms = [emaps[i][t] for t in ss[:6]] or ["same_quote"]
                    links.append({"link_id": f"LNK-{len(links)+1:04d}", "source_card_id": c1["card_id"], "target_card_id": c2["card_id"], "link_type": "potential_conflict", "link_basis": "intra_file_conflicting_notes_preserved", "shared_evidence_terms": terms, "confidence": 0.85, "explanation": f"Conflicting notes inside {c1['rel_path']} preserved without overwrite on {', '.join(terms)}."})
                    conflicts.append({"conflict_id": f"CONF-NOTE-{len(conflicts)+1:03d}", "conflict_type": "conflicting_note_preserved", "target": f"{c1['card_id']} <-> {c2['card_id']}", "details": f"Conflicting commentary preserved in {c1['rel_path']} ({c1.get('author','?')} vs {c2.get('author','?')}) on {', '.join(terms)}.", "sources": [c1["rel_path"]]})
                continue

            if c1["canonical_doc_id"] == c2["canonical_doc_id"]:
                links.append({"link_id": f"LNK-{len(links)+1:04d}", "source_card_id": c1["card_id"], "target_card_id": c2["card_id"], "link_type": "same_work_cross_version", "link_basis": f"shared_canonical_doc:{c1['canonical_doc_id']}", "shared_evidence_terms": sorted(set(emaps[i]) & set(emaps[j]))[:8], "confidence": 0.95, "explanation": f"Cards originate from versions of the same work ({c1['version_label']} vs {c2['version_label']})."})
                continue

            d2t = _dtoks(c2)
            ehits = [tok for tok in d2t if tok in t1] + [tok for tok in d1t if tok in t2]
            if c1.get("source_doc_ref") and Path(c1["source_doc_ref"]).name.lower() == Path(c2["rel_path"]).name.lower():
                ehits.append(Path(c2["rel_path"]).name)
            if c2.get("source_doc_ref") and Path(c2["source_doc_ref"]).name.lower() == Path(c1["rel_path"]).name.lower():
                ehits.append(Path(c1["rel_path"]).name)
            if ehits:
                ue = sorted(set(ehits))
                links.append({"link_id": f"LNK-{len(links)+1:04d}", "source_card_id": c1["card_id"], "target_card_id": c2["card_id"], "link_type": "explicit_reference", "link_basis": "explicit_doc_or_identifier_reference", "shared_evidence_terms": ue, "confidence": 0.92, "explanation": f"Explicit cross-reference via identifier(s): {', '.join(ue)}."})
                continue

            ss = sorted(spec_sets[i] & spec_sets[j])
            sr = sorted(set(emaps[i]) & set(emaps[j]))
            if not ss:
                if len(sr) == 1:
                    suppressed.append({"source_card_id": c1["card_id"], "target_card_id": c2["card_id"], "rejected_terms": sr, "reason": "overlink_guard_single_generic_or_high_df_term"})
                continue
            rare = [t for t in ss if edf.get(t, 99) == 2]
            if len(ss) >= 2 or (rare and tension):
                dterms = [emaps[i][t] for t in ss[:8]]
                links.append({
                    "link_id": f"LNK-{len(links)+1:04d}", "source_card_id": c1["card_id"], "target_card_id": c2["card_id"],
                    "link_type": "potential_conflict" if tension else "shared_method_or_entity",
                    "link_basis": "multi_entity_evidence_overlap" if len(ss) >= 2 else "rare_entity_polarity_tension",
                    "shared_evidence_terms": dterms, "confidence": round(min(0.9, 0.55 + 0.1 * len(ss)), 3),
                    "explanation": f"Shared specific concepts ({', '.join(dterms)})" + (" with opposing claim/limitation cues." if tension else "."),
                })
                if tension:
                    conflicts.append({"conflict_id": f"CONF-CLM-{len(conflicts)+1:03d}", "conflict_type": "claim_conflict", "target": f"{c1['card_id']} <-> {c2['card_id']}", "details": f"Opposing evidence/limitation tension on {', '.join(dterms)}: {c1['rel_path']} vs {c2['rel_path']}", "sources": [c1["rel_path"], c2["rel_path"]]})
            elif len(ss) == 1:
                suppressed.append({"source_card_id": c1["card_id"], "target_card_id": c2["card_id"], "rejected_terms": [emaps[i][ss[0]]], "reason": "overlink_guard_single_term_insufficient_without_tension"})
    return links, suppressed, conflicts


def build_thematic_synthesis(cards: list[dict[str, Any]], conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not cards:
        return []
    ecards: dict[str, list[dict[str, Any]]] = {}
    dname: dict[str, str] = {}
    for c in cards:
        for ent in c.get("entities", []):
            low = ent.lower()
            dname.setdefault(low, ent)
            if c not in ecards.setdefault(low, []):
                ecards[low].append(c)
    groups = sorted([(k, cl) for k, cl in ecards.items() if len(cl) >= 2], key=lambda kv: (-len(kv[1]), kv[0]))[:8]
    if not groups:
        by_t: dict[str, list[dict[str, Any]]] = {}
        for c in cards:
            by_t.setdefault(c["card_type"], []).append(c)
        groups = [(f"tag:{k}", v) for k, v in sorted(by_t.items())]

    themes = []
    for idx, (key, cl) in enumerate(groups, 1):
        cids = [c["card_id"] for c in cl]
        rconfs = [cf["conflict_id"] for cf in conflicts if any(cid in cf.get("target", "") for cid in cids) or key in cf.get("details", "").lower()]
        themes.append({
            "theme_id": f"THM-{idx:03d}", "theme": dname.get(key, key), "card_ids": cids,
            "card_types": sorted({c["card_type"] for c in cl}), "source_files": sorted({c["rel_path"] for c in cl}),
            "supporting_quotes": [{"card_id": c["card_id"], "annotation_id": q["annotation_id"], "rel_path": q["rel_path"], "page": q["page"], "line_start": q["line_start"], "quote": q["quote"]} for c in cl for q in c.get("verbatim_quotes", [])],
            "reader_commentaries": [{"card_id": c["card_id"], "annotation_id": rc["annotation_id"], "author": rc["author"], "commentary": rc["commentary"]} for c in cl for rc in c.get("reader_commentary", [])],
            "related_conflicts": rconfs,
        })
    return themes


def build_recovery_actions(inventory: list[dict[str, Any]], unread_boundaries: list[dict[str, Any]], conflicts: list[dict[str, Any]], annotations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    actions = []
    rmap = {
        "permission_denied": "Request read permissions or owner export and rerun pipeline.",
        "encrypted_pdf": "Provide decryption password or decrypted PDF copy.",
        "corrupt_or_non_pdf": "Re-download or repair source PDF; verify %PDF- header.",
        "corrupt_docx": "Repair or re-save DOCX archive and verify word/document.xml.",
        "empty_file": "Replace 0-byte file with valid source document.",
        "malformed_json": "Fix JSON syntax error and re-ingest.",
        "malformed_jsonl": "Fix malformed JSONL line(s) and re-ingest.",
        "malformed_csv": "Fix CSV/TSV encoding or quoting and re-ingest.",
        "skipped_symlink": "Replace symlink with regular readable file inside workspace.",
    }
    for doc in inventory:
        fs = doc.get("format_status", "ok")
        if fs != "ok":
            actions.append({"action_id": f"REC-{len(actions)+1:03d}", "target": doc["rel_path"], "issue_type": fs, "severity": "high", "current_disposition": "skipped_unreadable", "recommended_recovery": rmap.get(fs, "Inspect file integrity and format."), "recoverable_automatically": False})
    for b in unread_boundaries:
        if b.get("unparsed_or_unread_units") and b.get("unparsed_or_unread_units") != ["ALL"]:
            actions.append({"action_id": f"REC-{len(actions)+1:03d}", "target": f"{b['rel_path']} units={b['unparsed_or_unread_units']}", "issue_type": b.get("boundary_reason", "partial_read"), "severity": "medium", "current_disposition": "partial_extraction_boundary_logged", "recommended_recovery": "Run OCR with layout preservation on unread pages and re-anchor annotations.", "recoverable_automatically": False})
    low_ocr = [a for a in annotations if a.get("anchor_status") in ("ocr_low_confidence", "unanchored_no_text_layer", "unanchored")]
    if low_ocr:
        actions.append({"action_id": f"REC-{len(actions)+1:03d}", "target": f"{len(low_ocr)} annotation(s): {[a['annotation_id'] for a in low_ocr[:10]]}", "issue_type": "unanchored_or_low_confidence_annotations", "severity": "medium", "current_disposition": "retained_with_needs_verification_flag", "recommended_recovery": "Inspect source page/coordinates manually or re-run high-DPI OCR.", "recoverable_automatically": False})
    for conf in conflicts:
        actions.append({"action_id": f"REC-{len(actions)+1:03d}", "target": conf["target"], "issue_type": conf["conflict_type"], "severity": "medium", "current_disposition": "conflict_preserved_not_overwritten", "recommended_recovery": "Review conflicting sources and update administrative manifest/notes.", "recoverable_automatically": False})
    return actions


def _tokenize(text: str, *, drop_stopwords: bool = False) -> list[str]:
    tokens = []
    for m in TOKEN_RE.finditer(text.lower()):
        tok = m.group(0)
        if re.fullmatch(r"[\u4e00-\u9fff]+", tok) and len(tok) > 1:
            if not (drop_stopwords and tok in QUERY_STOPWORDS):
                tokens.append(tok)
            for i in range(len(tok) - 1):
                bg = tok[i : i + 2]
                if not (drop_stopwords and bg in QUERY_STOPWORDS):
                    tokens.append(bg)
        elif not (drop_stopwords and (tok in QUERY_STOPWORDS or len(tok) < 2)):
            tokens.append(tok)
    return tokens


def build_search_index(cards: list[dict[str, Any]], annotations: list[dict[str, Any]], inventory: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    amap = {a["annotation_id"]: a for a in annotations}
    dmap = {d["doc_id"]: d for d in inventory}
    entries, token_df = [], {}
    facets: dict[str, dict[str, int]] = {k: {} for k in ("card_type", "color", "annotation_type", "doc_id", "verification_status", "content_role")}

    for c in cards:
        doc = dmap.get(c["doc_id"], {})
        hdr, decl = doc.get("header_metadata", {}), doc.get("declared_metadata", {})
        authors = decl.get("authors") or hdr.get("authors") or []
        year = str(decl.get("year") or decl.get("date") or hdr.get("date") or "")
        all_tags = list(dict.fromkeys([c["card_type"]] + c.get("secondary_tags", []) + c.get("user_tags", [])))
        quotes = [a.get("verbatim_quote", "") for a in c.get("provenance_anchors", [])]
        notes = [amap[a["annotation_id"]].get("reader_commentary", "") for a in c.get("provenance_anchors", []) if a["annotation_id"] in amap]
        blob = " ".join([c["title"], c["structured_summary"], " ".join(quotes), " ".join(notes), " ".join(c.get("entities", [])), " ".join(all_tags), c["rel_path"], c.get("source_doc_ref", ""), " ".join(str(x) for x in authors)])
        tset = sorted(set(_tokenize(blob)))
        for t in tset:
            token_df[t] = token_df.get(t, 0) + 1
        ent = {
            "card_id": c["card_id"], "doc_id": c["doc_id"], "canonical_doc_id": c["canonical_doc_id"],
            "rel_path": c["rel_path"], "version_label": c["version_label"], "title": c["title"],
            "card_type": c["card_type"], "content_role": c.get("content_role", "quote_with_commentary"),
            "tags": all_tags, "entities": c.get("entities", []), "color": c.get("color", "unspecified"),
            "annotation_type": c.get("annotation_type", "unclassified_annotation"),
            "verification_status": c["verification_status"], "authors": authors,
            "created_at": c.get("created_at", "unspecified"), "year": year,
            "provenance_anchors": c["provenance_anchors"], "verbatim_quotes": c.get("verbatim_quotes", []),
            "reader_commentary": c.get("reader_commentary", []), "structured_summary": c["structured_summary"],
            "tokens": tset,
        }
        entries.append(ent)
        for fk in facets:
            fv = str(ent.get(fk, "unspecified"))
            facets[fk][fv] = facets[fk].get(fv, 0) + 1
    return {"index_version": "2.0", "total_entries": len(entries), "aliases": metadata.get("aliases", {}), "token_df": token_df, "facet_counts": facets, "entries": entries}


def search_index(
    index_data: dict[str, Any], *, query: str = "", tag: str = "", entity: str = "", source: str = "",
    color: str = "", annotation_type: str = "", time_from: str = "", time_to: str = "", top_k: int = 10,
) -> dict[str, Any]:
    entries, aliases, tdf = index_data.get("entries", []), index_data.get("aliases", {}), index_data.get("token_df", {})
    ndocs = max(1, len(entries))
    rsrc, exp_aliases = source, []
    if source:
        for k, v in aliases.items():
            if source.strip().lower() == k.lower():
                rsrc = v
                exp_aliases.extend([k, v])
                break
    q_low, exp_q = query.strip().lower(), query
    for k, v in aliases.items():
        if k.lower() in q_low:
            exp_aliases.extend([k, v])
            exp_q = f"{exp_q} {v}"
        elif v.lower() in q_low:
            exp_aliases.extend([k, v])
    qtoks = _tokenize(exp_q, drop_stopwords=True) if exp_q.strip() else []
    if not qtoks and query.strip():
        qtoks = _tokenize(query, drop_stopwords=False)

    filt, drop_log = list(entries), []
    for label, val, fn in (
        ("tag", tag, lambda e, v: v in [x.lower() for x in e.get("tags", [])]),
        ("entity", entity, lambda e, v: any(v in x.lower() for x in e.get("entities", [])) or v in e.get("structured_summary", "").lower()),
        (f"source={source}->{rsrc}", rsrc, lambda e, v: v in e.get("doc_id", "").lower() or v in e.get("canonical_doc_id", "").lower() or v in e.get("rel_path", "").lower()),
        ("color", color, lambda e, v: e.get("color", "").lower() == v),
        ("annotation_type", annotation_type, lambda e, v: e.get("annotation_type", "").lower() == v),
    ):
        if val:
            b = len(filt)
            filt = [e for e in filt if fn(e, val.strip().lower())]
            drop_log.append(f"{label}={val}: {b} -> {len(filt)}" if "->" not in label else f"{label}: {b} -> {len(filt)}")
    if time_from or time_to:
        b = len(filt)
        kept = []
        for e in filt:
            cand = e.get("created_at", "") if re.match(r"^\d{4}", e.get("created_at", "")) else e.get("year", "")
            if cand and (not time_from or cand[: len(time_from)] >= time_from) and (not time_to or cand[: len(time_to)] <= time_to):
                kept.append(e)
        filt = kept
        drop_log.append(f"time=[{time_from},{time_to}]: {b} -> {len(filt)}")

    uq, hits = list(dict.fromkeys(qtoks)), []
    for e in filt:
        mtoks, sc = [], 0.0
        if not uq:
            sc = 1.0
        else:
            et = set(e.get("tokens", []))
            for qt in uq:
                if qt in et:
                    mtoks.append(qt)
                    sc += math.log((ndocs + 1.0) / (tdf.get(qt, 1) + 0.5)) + 1.0
            if q_low and q_low in e.get("structured_summary", "").lower():
                sc += 2.5
            if q_low and any(q_low in a.get("verbatim_quote", "").lower() for a in e.get("provenance_anchors", [])):
                sc += 2.5
            if sc == 0.0:
                continue
            sc = round(sc / max(1.0, len(uq) * 0.75), 4)
        pwarn = ["legacy_version_hit_verify_against_canonical"] if e["verification_status"] == "anchored_legacy_version" else (
            [f"low_anchor_confidence:{e['verification_status']}"] if e["verification_status"] in ("needs_ocr_or_human_review", "unanchored") else []
        )
        hits.append({
            "card_id": e["card_id"], "doc_id": e["doc_id"], "canonical_doc_id": e["canonical_doc_id"],
            "rel_path": e["rel_path"], "version_label": e["version_label"], "card_type": e["card_type"],
            "content_role": e.get("content_role", "quote_with_commentary"), "title": e["title"],
            "structured_summary": e["structured_summary"], "provenance_anchors": e["provenance_anchors"],
            "verification_status": e["verification_status"], "score": sc,
            "matched_tokens": sorted(set(mtoks)), "precision_warnings": pwarn,
        })

    hits.sort(key=lambda h: (-h["score"], 0 if h["verification_status"] == "anchored_verified" else 1, h["card_id"]))
    top = hits[:top_k]
    diag: dict[str, Any] = {
        "total_indexed": len(entries), "post_filter_candidates": len(filt), "total_matched": len(hits),
        "aliases_expanded": sorted(set(exp_aliases)), "filter_drop_log": drop_log,
        "recall_status": "ok" if top else "zero_recall", "under_recall_suggestions": [], "false_recall_risks": [],
    }
    if not top:
        if drop_log:
            diag["under_recall_suggestions"].append("Relax one or more facet filters (see filter_drop_log).")
        if exp_aliases:
            diag["under_recall_suggestions"].append(f"Alias expansion checked: {sorted(set(exp_aliases))}.")
        if uq:
            diag["under_recall_suggestions"].append("Broaden query keywords or check unread_boundaries for unparsed/scanned documents.")
    else:
        for h in top:
            if h["precision_warnings"]:
                diag["false_recall_risks"].append({"card_id": h["card_id"], "warnings": h["precision_warnings"]})
            elif uq and len(h["matched_tokens"]) == 1 and len(uq) >= 3:
                diag["false_recall_risks"].append({"card_id": h["card_id"], "warnings": [f"partial_token_match_only:{h['matched_tokens']}"]})

    return {
        "query": query,
        "filters": {"tag": tag, "entity": entity, "source": source, "color": color, "annotation_type": annotation_type, "time_from": time_from, "time_to": time_to},
        "hits": top,
        "diagnostics": diag,
    }
