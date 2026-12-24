#!/usr/bin/env python3
"""Independent post-parse provenance, completeness, and fidelity auditor."""

from __future__ import annotations

import re
from typing import Any, Dict, List


def audit_parsed_document(parsed_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Audit extracted document for provenance coverage, garble integrity, reading order, and uncertainty honesty."""
    triage = parsed_doc.get("triage", {})
    body_blocks = parsed_doc.get("body_blocks", [])
    tables = parsed_doc.get("tables", [])
    equations = parsed_doc.get("equations", [])
    figures = parsed_doc.get("figures", [])
    references = parsed_doc.get("references", [])
    sections = parsed_doc.get("sections", [])
    footnotes = parsed_doc.get("footnotes", [])
    headers_footers = parsed_doc.get("headers_footers", [])
    uncertainty = parsed_doc.get("uncertainty", [])
    metadata = parsed_doc.get("metadata", {})

    total_pages = int(triage.get("total_pages", 0))
    page_summaries = triage.get("pages", [])
    scanned_pages = [p["page"] for p in page_summaries if p.get("page_class") == "scanned_no_text"]
    garbled_pages = [p["page"] for p in page_summaries if p.get("page_class") == "garbled_font"]
    empty_pages = [p["page"] for p in page_summaries if p.get("page_class") == "empty_page"]

    # 1. Provenance coverage across all extracted items
    def has_valid_page(item: Dict[str, Any]) -> bool:
        return isinstance(item.get("page"), int) and item["page"] >= 1

    def has_valid_bbox(item: Dict[str, Any], key: str = "bbox") -> bool:
        bb = item.get(key)
        return isinstance(bb, list) and len(bb) == 4 and all(isinstance(v, (int, float)) for v in bb)

    all_items_count = len(body_blocks) + len(tables) + len(equations) + len(figures) + len(references)
    page_anchored = (
        sum(1 for b in body_blocks if has_valid_page(b))
        + sum(1 for t in tables if has_valid_page(t))
        + sum(1 for e in equations if has_valid_page(e))
        + sum(1 for f in figures if has_valid_page(f))
        + sum(1 for r in references if has_valid_page(r))
    )
    bbox_anchored = (
        sum(1 for b in body_blocks if has_valid_bbox(b))
        + sum(1 for t in tables if has_valid_bbox(t))
        + sum(1 for e in equations if has_valid_bbox(e))
        + sum(1 for f in figures if has_valid_bbox(f, "caption_bbox"))
        + sum(1 for r in references if has_valid_bbox(r))
    )

    page_anchor_rate = round(page_anchored / all_items_count, 4) if all_items_count else 0.0
    bbox_anchor_rate = round(bbox_anchored / all_items_count, 4) if all_items_count else 0.0

    # 2. Character & garble integrity across body blocks
    total_cid = sum(int(b.get("garble", {}).get("cid_count", 0)) for b in body_blocks)
    total_pua = sum(int(b.get("garble", {}).get("pua_count", 0)) for b in body_blocks)
    total_repl = sum(int(b.get("garble", {}).get("replacement_count", 0)) for b in body_blocks)
    total_chars = sum(int(b.get("garble", {}).get("non_ws_chars", 0)) for b in body_blocks)
    overall_garble_ratio = round((total_cid + total_pua + total_repl) / max(1, total_chars), 6) if total_chars else 0.0

    # 3. Reading-order anomaly checks
    # Check if any running header/footer text leaked verbatim into body paragraphs
    hf_texts = {hf["text"].strip().lower() for hf in headers_footers if len(hf["text"].strip()) >= 6}
    hf_leaks = 0
    for b in body_blocks:
        if b.get("role") == "body_paragraph" and b["text"].strip().lower() in hf_texts:
            hf_leaks += 1

    # Check column monotonicity within non-spanning zones on each page
    col_reversals = 0
    prev_p = None
    prev_col = 0
    for b in body_blocks:
        p = b["page"]
        c = int(b.get("column_index", 1))
        if p == prev_p and c > 0 and prev_col > 0 and c < prev_col:
            col_reversals += 1
        if c == 0:
            prev_col = 0
        else:
            prev_col = c
        prev_p = p

    # Check broken mid-word hyphenation remnants like "exam- ple"
    residual_broken_hyphens = sum(
        len(re.findall(r"\b[A-Za-z]{3,}-\s+[a-z]{2,}\b", b["text"]))
        for b in body_blocks
        if b.get("role") == "body_paragraph"
    )

    # 4. Structural completeness checklist
    completeness = {
        "has_title": metadata.get("title") not in (None, "", "not_reported"),
        "has_authors": metadata.get("authors") not in (None, "", "not_reported"),
        "has_abstract": metadata.get("abstract") not in (None, "", "not_reported"),
        "section_count": len(sections),
        "body_block_count": len(body_blocks),
        "table_count": len(tables),
        "merged_cross_page_tables": sum(1 for t in tables if t.get("merged_cross_page")),
        "image_only_tables": sum(1 for t in tables if t.get("image_only")),
        "equation_count": len(equations),
        "degraded_equations": sum(1 for e in equations if e.get("fidelity_status") == "degraded_glyphs"),
        "figure_count": len(figures),
        "footnote_count": len(footnotes),
        "header_footer_count": len(headers_footers),
        "reference_count": len(references),
    }

    # 5. Uncertainty honesty verification
    unc_codes = {u.get("code") for u in uncertainty}
    honesty_warnings: List[str] = []
    if scanned_pages and "scanned_no_text_layer" not in unc_codes and not any(
        b.get("source_method") == "tesseract_ocr" for b in body_blocks
    ):
        honesty_warnings.append("Scanned pages detected without corresponding scanned_no_text_layer uncertainty or OCR output.")
    if (total_cid + total_pua + total_repl) > 0 and not (unc_codes & {"cid_garbled_font", "math_glyph_loss"}):
        honesty_warnings.append("Garbled glyphs detected in body/equations without corresponding uncertainty entry.")

    # 6. Determine overall audit status
    err_codes = {u.get("code") for u in uncertainty if u.get("severity") == "error"}
    warn_codes = {u.get("code") for u in uncertainty if u.get("severity") == "warning"}
    if not triage.get("ok", True):
        if "encrypted_pdf" in err_codes:
            recommended_status = "refused"
        else:
            recommended_status = "failed"
    elif err_codes or (warn_codes & {"cid_garbled_font", "math_glyph_loss", "image_only_table", "ocr_low_confidence", "ocr_unavailable"}):
        recommended_status = "partial"
    elif all_items_count == 0:
        recommended_status = "cannot_determine"
    else:
        recommended_status = "completed"

    return {
        "recommended_status": recommended_status,
        "page_coverage": {
            "total_pages": total_pages,
            "parsed_pages": len(page_summaries),
            "scanned_pages": scanned_pages,
            "garbled_pages": garbled_pages,
            "empty_pages": empty_pages,
        },
        "provenance_coverage": {
            "total_extracted_elements": all_items_count,
            "page_anchored_count": page_anchored,
            "page_anchor_rate": page_anchor_rate,
            "bbox_anchored_count": bbox_anchored,
            "bbox_anchor_rate": bbox_anchor_rate,
        },
        "character_integrity": {
            "total_non_ws_chars": total_chars,
            "cid_count": total_cid,
            "pua_count": total_pua,
            "replacement_count": total_repl,
            "overall_garble_ratio": overall_garble_ratio,
        },
        "reading_order_audit": {
            "header_footer_leaks": hf_leaks,
            "column_order_reversals": col_reversals,
            "residual_broken_hyphens": residual_broken_hyphens,
        },
        "structural_completeness": completeness,
        "uncertainty_summary": {
            "total_items": len(uncertainty),
            "error_count": sum(1 for u in uncertainty if u.get("severity") == "error"),
            "warning_count": sum(1 for u in uncertainty if u.get("severity") == "warning"),
            "info_count": sum(1 for u in uncertainty if u.get("severity") == "info"),
            "codes": sorted(c for c in unc_codes if c),
            "honesty_warnings": honesty_warnings,
        },
    }
