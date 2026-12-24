#!/usr/bin/env python3
"""Layout-aware reading order reconstruction, header/footer separation,
footnote isolation, de-hyphenation, and cross-column/cross-page stitching.
"""

from __future__ import annotations

import re
import statistics
from typing import Any, Dict, List, Optional, Tuple

from pdf_backends import load_symbol_config


PAGE_NUM_RE = re.compile(
    r"^(?:page\s*)?(\d{1,4}|[ivxlcdm]{1,7}|[A-Z]-?\d{1,3}|S\d{1,3})(?:\s*/\s*\d{1,4})?$",
    re.IGNORECASE,
)
FOOTNOTE_MARKER_RE = re.compile(
    r"^(?:[\*†‡§¶]|\d{1,2}\s+(?=[A-Z\u4e00-\u9fff])|[a-c]\s+(?=[A-Z]))"
)
TERMINAL_PUNCT = (".", "!", "?", ":", ";", "。", "！", "？", "：", "；", ")", "]", "\"", "”")


def _fingerprint_text(text: str) -> str:
    """Normalize header/footer candidate text by collapsing digits and whitespace."""
    t = re.sub(r"\d+", "#", text.strip().lower())
    t = re.sub(r"\s+", " ", t)
    return t


def _bbox_overlap_ratio(inner: Optional[List[float]], outer: Optional[List[float]]) -> float:
    """Fraction of inner bbox area covered by outer bbox."""
    if not inner or not outer or len(inner) != 4 or len(outer) != 4:
        return 0.0
    ix0 = max(inner[0], outer[0])
    iy0 = max(inner[1], outer[1])
    ix1 = min(inner[2], outer[2])
    iy1 = min(inner[3], outer[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    area = max(1e-6, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return inter / area


def _detect_headers_footers_and_page_labels(
    pages: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[int, Optional[str]], set, List[Dict[str, Any]]]:
    """Identify running headers, running footers, and printed page numbers across pages."""
    top_fp_pages: Dict[str, set] = {}
    bot_fp_pages: Dict[str, set] = {}

    for p in pages:
        pnum = p["page"]
        h = max(1.0, float(p.get("height", 792.0)))
        for b in p.get("blocks", []):
            bbox = b.get("bbox")
            if not bbox:
                continue
            text = b.get("text", "").strip()
            if not text or len(text) > 180:
                continue
            y_mid = 0.5 * (bbox[1] + bbox[3])
            fp = _fingerprint_text(text)
            if y_mid <= 0.095 * h:
                top_fp_pages.setdefault(fp, set()).add(pnum)
            elif y_mid >= 0.905 * h:
                bot_fp_pages.setdefault(fp, set()).add(pnum)

    headers_footers: List[Dict[str, Any]] = []
    printed_pages: Dict[int, Optional[str]] = {}
    excluded_block_ids = set()
    page_mismatch_uncertainty: List[Dict[str, Any]] = []

    for p in pages:
        pnum = p["page"]
        h = max(1.0, float(p.get("height", 792.0)))
        w = max(1.0, float(p.get("width", 612.0)))
        detected_printed: Optional[str] = p.get("pdf_page_label") or None

        for b in p.get("blocks", []):
            bbox = b.get("bbox")
            if not bbox:
                continue
            text = b.get("text", "").strip()
            if not text or len(text) > 180:
                continue
            y_mid = 0.5 * (bbox[1] + bbox[3])
            fp = _fingerprint_text(text)
            in_top = y_mid <= 0.095 * h
            in_bot = y_mid >= 0.905 * h
            if not (in_top or in_bot):
                continue

            is_page_num = bool(PAGE_NUM_RE.match(text))
            repeats_top = in_top and len(top_fp_pages.get(fp, set())) >= 2
            repeats_bot = in_bot and len(bot_fp_pages.get(fp, set())) >= 2
            # Single-page fallback: very small/top-edge journal header line with "|" or "Vol." or page number
            single_page_hf = (
                len(pages) == 1
                and (is_page_num or (in_top and y_mid <= 0.065 * h and len(text.splitlines()) == 1 and float(b.get("font_size", 10)) <= 9.5))
            )

            if is_page_num or repeats_top or repeats_bot or single_page_hf:
                role = "page_number" if is_page_num else ("running_header" if in_top else "running_footer")
                excluded_block_ids.add(b["block_id"])
                headers_footers.append({
                    "id": f"hf_{b['block_id']}",
                    "role": role,
                    "text": text,
                    "page": pnum,
                    "bbox": bbox,
                    "bbox_norm": b.get("bbox_norm"),
                    "source_method": b.get("source_method", "layout_band_filter"),
                })
                if is_page_num:
                    m = PAGE_NUM_RE.match(text)
                    if m:
                        detected_printed = m.group(1)
                else:
                    # Check if running header/footer contains a trailing or leading page number
                    m_tail = re.search(
                        r"(?:^|\|\s*|—\s*|Page\s+|\s+)(\d{1,4}|[ivxlcdm]{1,6})$",
                        text,
                        re.IGNORECASE,
                    )
                    if m_tail and detected_printed is None:
                        cand = m_tail.group(1)
                        is_likely_year = cand.isdigit() and len(cand) == 4 and cand.startswith(("19", "20"))
                        if not is_likely_year and (cand.isdigit() or len(cand) <= 4):
                            detected_printed = cand
                    elif detected_printed is None:
                        m_head = re.match(r"^(\d{1,4})\s+\S", text)
                        if m_head:
                            cand = m_head.group(1)
                            if not (len(cand) == 4 and cand.startswith(("19", "20"))):
                                detected_printed = cand

        printed_pages[pnum] = detected_printed
        if detected_printed is not None and str(detected_printed).strip().lower() != str(pnum):
            page_mismatch_uncertainty.append({
                "code": "page_number_mismatch",
                "severity": "info",
                "page": pnum,
                "bbox": None,
                "region_id": f"page_{pnum}",
                "message": (
                    f"Physical PDF page {pnum} carries printed page label '{detected_printed}'. "
                    "All provenance anchors preserve both physical 'page' and 'printed_page'."
                ),
                "human_takeover": "Cite using both physical PDF page and printed page label when cross-referencing.",
                "crop_path": None,
            })

    return headers_footers, printed_pages, excluded_block_ids, page_mismatch_uncertainty


def _detect_footnotes(
    pages: List[Dict[str, Any]],
    excluded_block_ids: set,
    body_median_font: float,
    printed_pages: Dict[int, Optional[str]],
) -> Tuple[List[Dict[str, Any]], set]:
    """Isolate bottom-of-page footnotes from body prose."""
    footnotes: List[Dict[str, Any]] = []
    footnote_ids = set()

    for p in pages:
        pnum = p["page"]
        h = max(1.0, float(p.get("height", 792.0)))
        w = max(1.0, float(p.get("width", 612.0)))
        # Footnote separator rule typically lies in y in [0.68*h, 0.92*h] and spans 15%-60% of width
        rule_ys = [
            r[1] for r in p.get("horizontal_rules", [])
            if 0.65 * h <= r[1] <= 0.92 * h and 0.12 * w <= (r[2] - r[0]) <= 0.65 * w
        ]
        min_rule_y = min(rule_ys) if rule_ys else None

        for b in p.get("blocks", []):
            if b["block_id"] in excluded_block_ids:
                continue
            bbox = b.get("bbox")
            if not bbox:
                continue
            text = b.get("text", "").strip()
            if not text:
                continue
            # Never steal figure/table captions as footnotes
            if re.match(r"^(?:Fig\.?|Figure|Table|Scheme|Chart|图|表)\s*\d+", text, re.IGNORECASE):
                continue

            y0 = bbox[1]
            fsize = float(b.get("font_size", body_median_font))
            is_small = fsize <= body_median_font * 0.90
            has_marker = bool(FOOTNOTE_MARKER_RE.match(text))
            below_rule = min_rule_y is not None and y0 >= (min_rule_y - 2.0)
            in_bottom_zone = y0 >= 0.78 * h

            if (below_rule and (is_small or has_marker)) or (in_bottom_zone and is_small and has_marker):
                footnote_ids.add(b["block_id"])
                footnotes.append({
                    "footnote_id": f"fn_{b['block_id']}",
                    "text": text,
                    "page": pnum,
                    "printed_page": printed_pages.get(pnum),
                    "bbox": bbox,
                    "bbox_norm": b.get("bbox_norm"),
                    "source_method": b.get("source_method", "footnote_detector"),
                })

    return footnotes, footnote_ids


def _detect_zone_columns(
    zone_blocks: List[Dict[str, Any]],
    content_x0: float,
    content_x1: float,
) -> List[Tuple[float, float]]:
    """Detect 1, 2, or 3 vertical columns in a non-spanning horizontal zone using a gutter histogram."""
    if len(zone_blocks) < 2:
        return [(content_x0, content_x1)]

    span_w = max(1.0, content_x1 - content_x0)
    n_bins = 100
    counts = [0] * n_bins

    for b in zone_blocks:
        bbox = b.get("bbox")
        if not bbox:
            continue
        bx0 = max(content_x0, bbox[0])
        bx1 = min(content_x1, bbox[2])
        if bx1 <= bx0:
            continue
        # Shrink slightly by 1 bin on edges to avoid tiny overhang hiding true gutters
        i0 = max(0, min(n_bins - 1, int(((bx0 - content_x0) / span_w) * n_bins)))
        i1 = max(0, min(n_bins - 1, int(((bx1 - content_x0) / span_w) * n_bins)))
        for i in range(i0, i1 + 1):
            counts[i] += 1

    def find_trough(lo_bin: int, hi_bin: int) -> Optional[float]:
        best_run: Tuple[int, int] = (0, 0)
        cur_start: Optional[int] = None
        for i in range(lo_bin, hi_bin + 1):
            if counts[i] == 0:
                if cur_start is None:
                    cur_start = i
            else:
                if cur_start is not None:
                    if (i - cur_start) > (best_run[1] - best_run[0]):
                        best_run = (cur_start, i)
                    cur_start = None
        if cur_start is not None and (hi_bin + 1 - cur_start) > (best_run[1] - best_run[0]):
            best_run = (cur_start, hi_bin + 1)

        width_bins = best_run[1] - best_run[0]
        if width_bins >= 2:
            mid_bin = 0.5 * (best_run[0] + best_run[1])
            return content_x0 + (mid_bin / n_bins) * span_w
        return None

    # Check 3-column split first (gutters near 33% and 67%)
    g1 = find_trough(26, 40)
    g2 = find_trough(60, 74)
    if g1 is not None and g2 is not None:
        c1 = sum(1 for b in zone_blocks if b["bbox"][2] <= g1 + 6)
        c2 = sum(1 for b in zone_blocks if b["bbox"][0] >= g1 - 6 and b["bbox"][2] <= g2 + 6)
        c3 = sum(1 for b in zone_blocks if b["bbox"][0] >= g2 - 6)
        if c1 >= 1 and c2 >= 1 and c3 >= 1:
            return [(content_x0, g1), (g1, g2), (g2, content_x1)]

    # Check 2-column split (gutter near 50%)
    g_mid = find_trough(38, 62)
    if g_mid is not None:
        left_cnt = sum(1 for b in zone_blocks if 0.5 * (b["bbox"][0] + b["bbox"][2]) < g_mid)
        right_cnt = sum(1 for b in zone_blocks if 0.5 * (b["bbox"][0] + b["bbox"][2]) >= g_mid)
        if left_cnt >= 1 and right_cnt >= 1:
            return [(content_x0, g_mid), (g_mid, content_x1)]

    return [(content_x0, content_x1)]


def _order_page_blocks(
    page: Dict[str, Any],
    excluded_block_ids: set,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Order remaining blocks on a single page via Spanning-Band XY-Cut + Gutter Histogram."""
    blocks = [b for b in page.get("blocks", []) if b["block_id"] not in excluded_block_ids]
    if not blocks:
        return [], {"detected_columns": 1, "spanning_blocks": 0, "has_geometry": False}

    geom_blocks = [b for b in blocks if b.get("bbox") is not None]
    if not geom_blocks:
        # Fallback for text-only backends without bbox
        ordered = []
        for idx, b in enumerate(blocks):
            nb = dict(b)
            nb["column_index"] = 1
            nb["reading_order_in_page"] = idx
            ordered.append(nb)
        return ordered, {"detected_columns": 1, "spanning_blocks": 0, "has_geometry": False}

    page_w = max(1.0, float(page.get("width", 612.0)))
    content_x0 = min(b["bbox"][0] for b in geom_blocks)
    content_x1 = max(b["bbox"][2] for b in geom_blocks)
    content_w = max(1.0, content_x1 - content_x0)
    content_mid_x = 0.5 * (content_x0 + content_x1)

    # Also treat wide vector tables as horizontal zone barriers so captions/text above & below are zoned separately
    spanning_barriers: List[Tuple[float, float]] = []
    for vt in page.get("vector_tables", []):
        tb = vt.get("bbox")
        if tb and (tb[2] - tb[0]) >= 0.52 * content_w:
            spanning_barriers.append((tb[1], tb[3]))

    # Classify spanning blocks: either wide (>= 56% of content width) OR crossing the horizontal center
    # when narrow column-bounded blocks exist on both sides of the page
    left_side_narrow = sum(1 for b in geom_blocks if b["bbox"][2] < content_mid_x + 8)
    right_side_narrow = sum(1 for b in geom_blocks if b["bbox"][0] > content_mid_x - 8)
    has_two_sided_content = left_side_narrow >= 1 and right_side_narrow >= 1

    spanning: List[Dict[str, Any]] = []
    narrow: List[Dict[str, Any]] = []
    for b in geom_blocks:
        bw = b["bbox"][2] - b["bbox"][0]
        is_wide = bw >= 0.56 * content_w and content_w >= 0.45 * page_w
        crosses_center = (
            has_two_sided_content
            and b["bbox"][0] < content_mid_x - 14
            and b["bbox"][2] > content_mid_x + 14
        )
        if is_wide or crosses_center:
            spanning.append(b)
        else:
            narrow.append(b)

    # Build unified sorted list of horizontal zone cuts (spanning text blocks + wide vector table barriers)
    zone_events: List[Tuple[float, float, Optional[Dict[str, Any]]]] = [
        (sp["bbox"][1], sp["bbox"][3], sp) for sp in spanning
    ] + [(by0, by1, None) for (by0, by1) in spanning_barriers]
    zone_events.sort(key=lambda e: (e[0], e[1]))

    # Partition narrow blocks into vertical zones separated by spanning blocks/tables
    ordered: List[Dict[str, Any]] = []
    max_cols = 1

    def emit_zone(z_blocks: List[Dict[str, Any]]) -> None:
        nonlocal max_cols
        if not z_blocks:
            return
        cols = _detect_zone_columns(z_blocks, content_x0, content_x1)
        max_cols = max(max_cols, len(cols))
        col_buckets: List[List[Dict[str, Any]]] = [[] for _ in cols]
        for b in z_blocks:
            cx = 0.5 * (b["bbox"][0] + b["bbox"][2])
            assigned = len(cols) - 1
            for c_idx, (cx0, cx1) in enumerate(cols):
                if cx <= cx1 or c_idx == len(cols) - 1:
                    assigned = c_idx
                    break
            col_buckets[assigned].append(b)

        for c_idx, bucket in enumerate(col_buckets, start=1):
            bucket.sort(key=lambda b: (round(b["bbox"][1], 1), round(b["bbox"][0], 1)))
            for b in bucket:
                nb = dict(b)
                nb["column_index"] = c_idx
                ordered.append(nb)

    prev_y_cut = -1e9
    for ev_y0, ev_y1, sp in zone_events:
        above = [b for b in narrow if prev_y_cut <= 0.5 * (b["bbox"][1] + b["bbox"][3]) < ev_y0]
        emit_zone(above)
        if sp is not None:
            nb_sp = dict(sp)
            nb_sp["column_index"] = 0
            ordered.append(nb_sp)
        prev_y_cut = max(prev_y_cut, ev_y1)

    below = [b for b in narrow if 0.5 * (b["bbox"][1] + b["bbox"][3]) >= prev_y_cut]
    emit_zone(below)

    # Guard: ensure no narrow block overlapping spanning y-band was dropped
    seen_ids = {b["block_id"] for b in ordered}
    missed = [b for b in geom_blocks if b["block_id"] not in seen_ids]
    if missed:
        emit_zone(missed)

    for idx, b in enumerate(ordered):
        b["reading_order_in_page"] = idx

    return ordered, {
        "detected_columns": max_cols,
        "spanning_blocks": len(spanning),
        "has_geometry": True,
    }


def dehyphenate_lines(lines: List[str], compound_prefixes: set) -> Tuple[str, int]:
    """Join wrapped lines within a block, removing soft hyphens while preserving compound words."""
    if not lines:
        return "", 0
    out = lines[0].strip()
    dehyphen_count = 0
    for nxt_raw in lines[1:]:
        nxt = nxt_raw.strip()
        if not nxt:
            continue
        if out.endswith("-") and len(out) >= 2 and out[-2].isalpha() and nxt[0].islower():
            # Extract trailing stem before hyphen
            m_stem = re.search(r"([A-Za-z]+)-$", out)
            stem = m_stem.group(1).lower() if m_stem else ""
            if stem in compound_prefixes or len(stem) <= 1:
                out = out + nxt
            else:
                out = out[:-1] + nxt
                dehyphen_count += 1
        else:
            # Join CJK without extra space, Latin with single space
            if out and nxt and ("\u4e00" <= out[-1] <= "\u9fff") and ("\u4e00" <= nxt[0] <= "\u9fff"):
                out = out + nxt
            else:
                out = out + " " + nxt
    return out, dehyphen_count


def _is_special_non_prose(text: str, is_bold: bool, font_size: float, body_median_font: float) -> bool:
    """Detect headings, captions, equations, and reference items that must NOT be stitched into adjacent paragraphs."""
    t = text.strip()
    if not t:
        return True
    if re.match(r"^(?:Fig\.?|Figure|Table|Scheme|Chart|Algorithm|图|表)\s*\d+", t, re.IGNORECASE):
        return True
    if re.match(r"^(?:\[\d+\]|\d+\.\s+[A-Z])", t):
        return True
    if re.match(r"^(?:\d+(?:\.\d+)*\.?\s+[A-Z\u4e00-\u9fff]|[IVX]+\.\s+[A-Z]|Abstract|Introduction|Methods?|Results?|Discussion|Conclusion|References|Bibliography|Appendix|Acknowledgments?)\b", t, re.IGNORECASE) and len(t) <= 120:
        return True
    if re.search(r"\(\d+[a-z]?\)\s*$", t) and len(t) <= 160 and any(op in t for op in ("=", "≈", "≤", "≥", "∑", "∫", "∂")):
        return True
    if (is_bold and len(t) <= 120) or (font_size >= body_median_font * 1.15 and len(t) <= 180):
        return True
    return False


def reconstruct_reading_order(raw_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Full layout reconstruction pipeline across all pages."""
    config = load_symbol_config()
    compound_prefixes = set(config.get("compound_hyphen_prefixes", []))
    pages = raw_doc.get("pages", [])

    # Estimate global body font size from medium/long blocks
    all_body_sizes = [
        float(b.get("font_size", 10.0))
        for p in pages
        for b in p.get("blocks", [])
        if len(b.get("text", "").strip()) >= 40
    ]
    if not all_body_sizes:
        all_body_sizes = [
            float(b.get("font_size", 10.0))
            for p in pages
            for b in p.get("blocks", [])
        ] or [10.0]
    body_median_font = round(statistics.median(all_body_sizes), 2)

    headers_footers, printed_pages, hf_excluded_ids, page_mismatch_unc = _detect_headers_footers_and_page_labels(pages)

    # Exclude blocks that fall inside detected vector tables so table cells don't duplicate into body prose
    table_excluded_ids = set()
    for p in pages:
        vtables = p.get("vector_tables", [])
        if not vtables:
            continue
        for b in p.get("blocks", []):
            if b["block_id"] in hf_excluded_ids:
                continue
            for vt in vtables:
                if _bbox_overlap_ratio(b.get("bbox"), vt.get("bbox")) >= 0.65:
                    table_excluded_ids.add(b["block_id"])
                    break

    combined_excluded = hf_excluded_ids | table_excluded_ids
    footnotes, footnote_ids = _detect_footnotes(pages, combined_excluded, body_median_font, printed_pages)
    all_excluded = combined_excluded | footnote_ids

    ordered_blocks: List[Dict[str, Any]] = []
    page_layouts: List[Dict[str, Any]] = []
    total_dehyphen = 0

    for p in pages:
        pnum = p["page"]
        p_ordered, p_meta = _order_page_blocks(p, all_excluded)
        p_meta["page"] = pnum
        p_meta["printed_page"] = printed_pages.get(pnum)
        page_layouts.append(p_meta)

        for b in p_ordered:
            plain_lines = [l["text"] for l in b.get("lines", [])] or b.get("text", "").splitlines()
            rich_lines = [l["rich_text"] for l in b.get("lines", [])] or b.get("rich_text", "").splitlines()
            joined_plain, dh_cnt = dehyphenate_lines(plain_lines, compound_prefixes)
            joined_rich, _ = dehyphenate_lines(rich_lines, compound_prefixes)
            total_dehyphen += dh_cnt

            span = {
                "page": pnum,
                "printed_page": printed_pages.get(pnum),
                "bbox": b.get("bbox"),
                "bbox_norm": b.get("bbox_norm"),
                "column_index": b.get("column_index", 1),
                "source_method": b.get("source_method", "unknown"),
                "confidence": b.get("confidence", 1.0),
            }
            ordered_blocks.append({
                "block_id": b["block_id"],
                "page": pnum,
                "printed_page": printed_pages.get(pnum),
                "bbox": b.get("bbox"),
                "bbox_norm": b.get("bbox_norm"),
                "column_index": b.get("column_index", 1),
                "font_size": b.get("font_size", body_median_font),
                "is_bold": b.get("is_bold", False),
                "is_italic": b.get("is_italic", False),
                "has_scripts": b.get("has_scripts", False),
                "text": joined_plain,
                "rich_text": joined_rich,
                "raw_lines": plain_lines,
                "garble": b.get("garble", {}),
                "source_method": b.get("source_method", "unknown"),
                "confidence": b.get("confidence", 1.0),
                "provenance_spans": [span],
                "stitched_continuation": False,
            })

    # Stitch cross-column and cross-page incomplete prose paragraphs
    stitched_blocks: List[Dict[str, Any]] = []
    stitch_count = 0
    for blk in ordered_blocks:
        if not stitched_blocks:
            stitched_blocks.append(blk)
            continue

        prev = stitched_blocks[-1]
        prev_text = prev["text"].strip()
        cur_text = blk["text"].strip()

        cross_boundary = (
            (blk["page"] == prev["page"] and blk["column_index"] > prev["column_index"] and prev["column_index"] > 0)
            or (blk["page"] == prev["page"] + 1 and prev["column_index"] >= 0 and blk["column_index"] >= 0)
        )
        prev_is_prose = not _is_special_non_prose(prev_text, prev["is_bold"], prev["font_size"], body_median_font)
        cur_is_prose = not _is_special_non_prose(cur_text, blk["is_bold"], blk["font_size"], body_median_font)
        same_font_band = abs(prev["font_size"] - blk["font_size"]) <= 1.2
        ends_incomplete = bool(prev_text) and not prev_text.endswith(TERMINAL_PUNCT)
        starts_continuation = bool(cur_text) and (cur_text[0].islower() or cur_text[0] in (",", ";", ")", "]"))

        if cross_boundary and prev_is_prose and cur_is_prose and same_font_band and ends_incomplete and starts_continuation:
            joined_text, dh = dehyphenate_lines([prev_text, cur_text], compound_prefixes)
            joined_rich, _ = dehyphenate_lines([prev["rich_text"].strip(), blk["rich_text"].strip()], compound_prefixes)
            total_dehyphen += dh
            prev["text"] = joined_text
            prev["rich_text"] = joined_rich
            prev["has_scripts"] = prev["has_scripts"] or blk["has_scripts"]
            prev["provenance_spans"].extend(blk["provenance_spans"])
            prev["stitched_continuation"] = True
            prev["confidence"] = round(min(prev["confidence"], blk["confidence"]), 3)
            stitch_count += 1
        else:
            stitched_blocks.append(blk)

    return {
        "body_median_font": body_median_font,
        "printed_pages": printed_pages,
        "page_layouts": page_layouts,
        "ordered_blocks": stitched_blocks,
        "headers_footers": headers_footers,
        "footnotes": footnotes,
        "table_excluded_block_ids": sorted(table_excluded_ids),
        "layout_stats": {
            "dehyphenations": total_dehyphen,
            "stitched_continuations": stitch_count,
            "headers_footers_removed": len(headers_footers),
            "footnotes_isolated": len(footnotes),
            "table_overlap_blocks_deduped": len(table_excluded_ids),
        },
        "uncertainty": page_mismatch_unc,
    }
