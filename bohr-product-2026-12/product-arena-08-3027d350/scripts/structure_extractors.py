#!/usr/bin/env python3
"""Academic structure extractors:
- Document metadata (title, authors, affiliations, abstract, keywords, DOI/arXiv)
- Multi-level section hierarchy & block section_path assignment
- Complex table reconstruction (vector + coordinate-cluster + Markdown) with rowspan/colspan HTML & cross-page merging
- Display/inline equation & special-symbol extraction with garble/glyph-loss detection
- Figure & caption extraction with subpanel labels & image bbox association
- Bibliography / reference parsing & in-text citation linkage
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, List, Optional, Tuple

from pdf_backends import analyze_garble, load_symbol_config


# Heading patterns
NUMBERED_HEADING_RE = re.compile(
    r"^(?:(?P<num>\d+(?:\.\d+){0,3})\.?|(?P<roman>[IVXLCDM]{1,5})\.|(?P<app>Appendix\s+[A-Z])|(?P<zh>[一二三四五六七八九十]+、|\（[一二三四五六七八九十]+\）))\s+(?P<title>.+)$"
)
STANDARD_HEADINGS = {
    "abstract", "introduction", "background", "related work", "methods",
    "materials and methods", "methodology", "experimental", "experiments",
    "results", "results and discussion", "discussion", "conclusion",
    "conclusions", "acknowledgments", "acknowledgements", "references",
    "bibliography", "appendix", "supplementary information", "data availability",
    "code availability", "摘要", "引言", "方法", "实验", "结果", "讨论", "结论", "致谢", "参考文献",
}
TABLE_CAPTION_RE = re.compile(
    r"^(?P<label>(?:Table|Tab\.?|表|续表)\s*(?:S?\d+[A-Za-z]?|[IVX]+))(?P<cont>\s*[\(\[（](?:continued|cont\.?|续)[\)\]）])?\s*[:.\-—\s]\s*(?P<title>.*)$",
    re.IGNORECASE,
)
FIG_CAPTION_RE = re.compile(
    r"^(?P<label>(?:Figure|Fig\.?|Scheme|Chart|图)\s*(?:S?\d+[A-Za-z]?|[IVX]+))\s*[:.\-—\s]\s*(?P<title>.*)$",
    re.IGNORECASE,
)
EQ_NUM_END_RE = re.compile(r"(?:\s+|(?<=[^\s]))(\(\d+(?:\.\d+)?[a-z]?\)|\[\d+[a-z]?\])\s*$")
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
ARXIV_RE = re.compile(r"\barXiv:\s*(\d{4}\.\d{4,5}(?:v\d+)?)\b", re.IGNORECASE)
AFFIL_KEYWORDS = (
    "university", "institute", "department", "laboratory", "lab", "college",
    "school of", "center for", "centre for", "academy", "hospital", "college",
    "大学", "研究所", "学院", "实验室", "中心",
)


def _extract_metadata(
    ordered_blocks: List[Dict[str, Any]],
    body_median_font: float,
    doc_metadata: Dict[str, Any],
) -> Dict[str, Any]:
    """Extract document metadata strictly from page-1 evidence; mark absent fields 'not_reported'."""
    p1_blocks = [b for b in ordered_blocks if b["page"] == 1]

    title_blk: Optional[Dict[str, Any]] = None
    if p1_blocks:
        # Prefer top-half largest-font non-caption block on page 1
        candidates = []
        for idx, b in enumerate(p1_blocks[:12]):
            txt = b["text"].strip()
            if not txt or len(txt) < 6 or len(txt) > 320:
                continue
            if re.match(r"^(?:abstract|introduction|keywords|doi:|arxiv:)", txt, re.IGNORECASE):
                continue
            score = float(b.get("font_size", body_median_font)) * (1.15 if b.get("is_bold") else 1.0)
            if b.get("column_index") == 0:
                score *= 1.15
            if idx == 0:
                score *= 1.08
            candidates.append((score, -idx, b))
        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
            title_blk = candidates[0][2]

    title_val = title_blk["text"].strip() if title_blk else (doc_metadata.get("title") or "not_reported")
    title_prov = (
        {"page": title_blk["page"], "printed_page": title_blk["printed_page"], "bbox": title_blk["bbox"]}
        if title_blk
        else None
    )

    authors_val: Any = "not_reported"
    authors_prov = None
    affiliations: List[Dict[str, Any]] = []
    abstract_val: str = "not_reported"
    abstract_prov = None
    keywords_val: Any = "not_reported"
    keywords_prov = None

    # Scan blocks after title up to first numbered section on page 1
    title_idx = p1_blocks.index(title_blk) if title_blk and title_blk in p1_blocks else -1
    for idx, b in enumerate(p1_blocks):
        txt = b["text"].strip()
        low = txt.lower()
        if idx > title_idx and idx <= title_idx + 8:
            # Abstract inline ("Abstract. ...") or next block after "Abstract"
            m_abs = re.match(r"^(?:abstract|摘要)\s*[:.\-—]?\s*(.*)$", txt, re.IGNORECASE | re.DOTALL)
            if m_abs:
                rest = m_abs.group(1).strip()
                if rest:
                    abstract_val = rest
                    abstract_prov = {"page": b["page"], "printed_page": b["printed_page"], "bbox": b["bbox"]}
                elif idx + 1 < len(p1_blocks):
                    nxt = p1_blocks[idx + 1]
                    abstract_val = nxt["text"].strip()
                    abstract_prov = {"page": nxt["page"], "printed_page": nxt["printed_page"], "bbox": nxt["bbox"]}
                continue

            m_kw = re.match(r"^(?:keywords?|index terms|关键词)\s*[:.\-—]\s*(.+)$", txt, re.IGNORECASE)
            if m_kw:
                kws = [k.strip() for k in re.split(r"[;,；，]", m_kw.group(1)) if k.strip()]
                keywords_val = kws if kws else m_kw.group(1).strip()
                keywords_prov = {"page": b["page"], "printed_page": b["printed_page"], "bbox": b["bbox"]}
                continue

            # Affiliations vs Authors heuristic
            if any(k in low for k in AFFIL_KEYWORDS) or ("@" in txt and "." in txt):
                affiliations.append({
                    "text": txt,
                    "page": b["page"],
                    "bbox": b["bbox"],
                })
                continue

            if authors_val == "not_reported" and idx <= title_idx + 3 and len(txt) <= 240:
                if not NUMBERED_HEADING_RE.match(txt) and low not in STANDARD_HEADINGS:
                    authors_val = txt
                    authors_prov = {"page": b["page"], "printed_page": b["printed_page"], "bbox": b["bbox"]}

    full_head_text = "\n".join(b["text"] for b in p1_blocks[:20])
    doi_m = DOI_RE.search(full_head_text)
    arxiv_m = ARXIV_RE.search(full_head_text)

    return {
        "title": title_val,
        "title_provenance": title_prov,
        "authors": authors_val,
        "authors_provenance": authors_prov,
        "affiliations": affiliations if affiliations else "not_reported",
        "abstract": abstract_val,
        "abstract_provenance": abstract_prov,
        "keywords": keywords_val,
        "keywords_provenance": keywords_prov,
        "doi": doi_m.group(1) if doi_m else "not_reported",
        "arxiv_id": arxiv_m.group(1) if arxiv_m else "not_reported",
        "pdf_embedded_metadata": doc_metadata,
    }


def _classify_heading(blk: Dict[str, Any], body_median_font: float, is_title_block: bool) -> Optional[Tuple[int, str, str]]:
    """Return (level, number_str, title_str) if block is a section heading, else None."""
    if is_title_block:
        return None
    txt = blk["text"].strip()
    if not txt or len(txt) > 150 or "\n" in txt:
        return None
    if TABLE_CAPTION_RE.match(txt) or FIG_CAPTION_RE.match(txt):
        return None
    if re.match(r"^\[\d+\]", txt):
        return None
    # Sentences ending in period are rarely headings unless numbered like "1. Introduction"
    low = re.sub(r"[:.\s]+$", "", txt.lower())
    fsize = float(blk.get("font_size", body_median_font))
    is_emphasized = bool(blk.get("is_bold")) or (fsize >= body_median_font * 1.08)

    if low in STANDARD_HEADINGS:
        return (1, "", txt.rstrip(":."))

    m = NUMBERED_HEADING_RE.match(txt)
    if m:
        title_part = m.group("title").strip()
        # Avoid false positives like "2024 results show that..." or long prose sentences
        if len(title_part) > 110 or (title_part.endswith(".") and len(title_part.split()) > 10):
            return None
        num = m.group("num") or m.group("roman") or m.group("app") or m.group("zh") or ""
        if m.group("num"):
            # Reject 4-digit years like "2023 something"
            first_seg = num.split(".")[0]
            if len(first_seg) >= 3 and int(first_seg) > 50:
                return None
            level = min(4, num.count(".") + 1)
        elif m.group("zh"):
            level = 2 if num.startswith("（") else 1
        else:
            level = 1
        if is_emphasized or len(title_part.split()) <= 12:
            return (level, num, title_part)

    # Unnumbered emphasized short heading (e.g., "Dataset Construction")
    if is_emphasized and len(txt) <= 80 and not txt.endswith((".", ",", ";", "?", "!")) and len(txt.split()) <= 9:
        if fsize >= body_median_font * 1.18:
            return (1, "", txt)
        if fsize >= body_median_font * 1.06 and blk.get("is_bold"):
            return (2, "", txt)

    return None


def _build_sections(
    ordered_blocks: List[Dict[str, Any]],
    body_median_font: float,
    title_block_id: Optional[str],
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Build nested section outline and map each block_id to its hierarchical section_path."""
    sections: List[Dict[str, Any]] = []
    block_to_section_path: Dict[str, str] = {}
    stack: List[Dict[str, Any]] = []
    cur_sec: Optional[Dict[str, Any]] = None

    for blk in ordered_blocks:
        heading = _classify_heading(blk, body_median_font, blk["block_id"] == title_block_id)
        if heading is not None:
            level, num, title = heading
            while stack and stack[-1]["level"] >= level:
                stack.pop()
            parent_id = stack[-1]["section_id"] if stack else None
            sec_id = f"sec_{len(sections) + 1:02d}"
            label = f"{num} {title}".strip() if num else title
            path_parts = [s["label"] for s in stack] + [label]
            sec_path = " > ".join(path_parts)

            sec_obj = {
                "section_id": sec_id,
                "parent_id": parent_id,
                "level": level,
                "number": num,
                "title": title,
                "label": label,
                "section_path": sec_path,
                "heading_block_id": blk["block_id"],
                "page_start": blk["page"],
                "page_end": blk["page"],
                "printed_page_start": blk["printed_page"],
                "bbox": blk["bbox"],
                "block_ids": [blk["block_id"]],
            }
            sections.append(sec_obj)
            stack.append(sec_obj)
            cur_sec = sec_obj
            blk["is_heading"] = True
            blk["section_id"] = sec_id
            blk["section_path"] = sec_path
            block_to_section_path[blk["block_id"]] = sec_path
        else:
            blk["is_heading"] = False
            if cur_sec is not None:
                cur_sec["page_end"] = max(cur_sec["page_end"], blk["page"])
                cur_sec["block_ids"].append(blk["block_id"])
                blk["section_id"] = cur_sec["section_id"]
                blk["section_path"] = cur_sec["section_path"]
                block_to_section_path[blk["block_id"]] = cur_sec["section_path"]
            else:
                blk["section_id"] = "front_matter"
                blk["section_path"] = "Front Matter"
                block_to_section_path[blk["block_id"]] = "Front Matter"

    return sections, block_to_section_path


def _matrix_to_cells_md_html(
    matrix: List[List[str]],
    header_rows: int = 1,
) -> Tuple[str, str, Dict[str, Any]]:
    """Convert a 2D table matrix into Markdown, rowspan/colspan-aware HTML, and structured JSON."""
    if not matrix:
        return "", "<table></table>", {"headers": [], "rows": [], "cells": []}

    ncols = max(len(r) for r in matrix)
    norm_matrix = [r + [""] * (ncols - len(r)) for r in matrix]
    nrows = len(norm_matrix)
    header_rows = max(1, min(header_rows, nrows - 1 if nrows > 1 else 1))

    # Build Markdown (flattening multi-row header with " / ")
    header_names: List[str] = []
    for c in range(ncols):
        parts = []
        for r in range(header_rows):
            val = norm_matrix[r][c].strip()
            if val and (not parts or parts[-1] != val):
                parts.append(val)
        header_names.append(" / ".join(parts) if parts else f"Col_{c + 1}")

    def esc_md(s: str) -> str:
        return s.replace("|", "\\|").replace("\n", " ").strip()

    md_lines = [
        "| " + " | ".join(esc_md(h) for h in header_names) + " |",
        "| " + " | ".join("---" for _ in header_names) + " |",
    ]
    data_rows: List[Dict[str, str]] = []
    for r in range(header_rows, nrows):
        row_vals = [esc_md(v) for v in norm_matrix[r]]
        md_lines.append("| " + " | ".join(row_vals) + " |")
        data_rows.append({header_names[c]: norm_matrix[r][c].strip() for c in range(ncols)})
    md_str = "\n".join(md_lines)

    # Infer horizontal colspan in header rows when adjacent cells are empty after a label
    cells_struct: List[Dict[str, Any]] = []
    html_parts = ["<table>"]
    for section_tag, r_start, r_end, cell_tag in (
        ("thead", 0, header_rows, "th"),
        ("tbody", header_rows, nrows, "td"),
    ):
        if r_start >= r_end:
            continue
        html_parts.append(f"  <{section_tag}>")
        for r in range(r_start, r_end):
            html_parts.append("    <tr>")
            c = 0
            while c < ncols:
                val = norm_matrix[r][c].strip()
                colspan = 1
                # In multi-row headers, merge trailing blank cells on top header row into colspan
                if section_tag == "thead" and header_rows > 1 and r == 0 and val:
                    while c + colspan < ncols and not norm_matrix[r][c + colspan].strip():
                        colspan += 1
                attrs = f' colspan="{colspan}"' if colspan > 1 else ""
                html_parts.append(f"      <{cell_tag}{attrs}>{html.escape(val)}</{cell_tag}>")
                cells_struct.append({
                    "row": r,
                    "col": c,
                    "rowspan": 1,
                    "colspan": colspan,
                    "is_header": section_tag == "thead",
                    "text": val,
                })
                c += colspan
            html_parts.append("    </tr>")
        html_parts.append(f"  </{section_tag}>")
    html_parts.append("</table>")

    structured = {
        "headers": header_names,
        "header_row_count": header_rows,
        "row_count": nrows,
        "col_count": ncols,
        "rows": data_rows,
        "cells": cells_struct,
    }
    return md_str, "\n".join(html_parts), structured


def _infer_header_rows(matrix: List[List[str]]) -> int:
    """Estimate header row count by checking where numeric-heavy data rows begin."""
    if len(matrix) <= 1:
        return 1
    def numeric_ratio(row: List[str]) -> float:
        non_empty = [c.strip() for c in row if c.strip()]
        if not non_empty:
            return 0.0
        num_like = sum(1 for c in non_empty if re.search(r"\d", c))
        return num_like / len(non_empty)

    if len(matrix) >= 3 and numeric_ratio(matrix[0]) < 0.25 and numeric_ratio(matrix[1]) < 0.25 and numeric_ratio(matrix[2]) >= 0.4:
        return 2
    return 1


def _extract_tables(
    raw_doc: Dict[str, Any],
    ordered_blocks: List[Dict[str, Any]],
    printed_pages: Dict[int, Optional[str]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], set]:
    """Extract vector tables, pipe/borderless tables, merge cross-page continuations, and flag image-only tables."""
    tables: List[Dict[str, Any]] = []
    uncertainties: List[Dict[str, Any]] = []
    caption_block_ids = set()

    # Collect Table captions per page
    captions_by_page: Dict[int, List[Dict[str, Any]]] = {}
    for blk in ordered_blocks:
        m = TABLE_CAPTION_RE.match(blk["text"].strip())
        if m:
            caption_block_ids.add(blk["block_id"])
            captions_by_page.setdefault(blk["page"], []).append({
                "block": blk,
                "label": m.group("label").strip(),
                "is_continuation": bool(m.group("cont")) or blk["text"].strip().lower().startswith("续表"),
                "caption": blk["text"].strip(),
                "used": False,
            })

    # 1. Process vector tables detected by PyMuPDF/pdfplumber
    raw_tables: List[Dict[str, Any]] = []
    for p in raw_doc.get("pages", []):
        pnum = p["page"]
        p_caps = captions_by_page.get(pnum, [])
        for vt in p.get("vector_tables", []):
            tb = vt["bbox"]
            # Match nearest table caption above (or slightly below) this table
            best_cap = None
            best_dist = 1e9
            for cap in p_caps:
                if cap["used"]:
                    continue
                cb = cap["block"].get("bbox")
                if not cb or not tb:
                    best_cap = cap
                    break
                # Caption above table is standard
                dist = abs(tb[1] - cb[3]) if cb[3] <= tb[1] + 25 else abs(cb[1] - tb[3]) + 60
                if dist < best_dist and dist <= 160:
                    best_dist = dist
                    best_cap = cap
            if best_cap:
                best_cap["used"] = True

            raw_tables.append({
                "page": pnum,
                "printed_page": printed_pages.get(pnum),
                "bbox": tb,
                "bbox_norm": vt.get("bbox_norm"),
                "matrix": vt["matrix"],
                "label": best_cap["label"] if best_cap else f"Table_p{pnum}_{len(raw_tables) + 1}",
                "caption": best_cap["caption"] if best_cap else "not_reported",
                "is_continuation": bool(best_cap["is_continuation"]) if best_cap else False,
                "section_path": best_cap["block"].get("section_path", "Unknown") if best_cap else "Unknown",
                "source_method": vt.get("source_method", "vector_table"),
            })

    # 2. Check unused table captions for (a) Markdown/pipe tables in text or (b) image-only tables
    pages_by_num = {p["page"]: p for p in raw_doc.get("pages", [])}
    for pnum, caps in captions_by_page.items():
        page_obj = pages_by_num.get(pnum, {})
        img_bboxes = page_obj.get("image_bboxes", [])
        for cap in caps:
            if cap["used"]:
                continue
            cb = cap["block"].get("bbox")
            # Check if an image bbox sits directly below/near this Table caption
            matched_img = None
            if cb and img_bboxes:
                for ib in img_bboxes:
                    v_gap = ib[1] - cb[3]
                    if -20 <= v_gap <= 140:
                        matched_img = ib
                        break
            if matched_img is not None:
                uncertainties.append({
                    "code": "image_only_table",
                    "severity": "warning",
                    "page": pnum,
                    "bbox": matched_img,
                    "region_id": cap["label"],
                    "message": (
                        f"{cap['label']} on page {pnum} is rendered as a raster image with no extractable vector table text."
                    ),
                    "human_takeover": "Render crop of this bbox and transcribe cells via vision inspection or table OCR.",
                    "crop_path": None,
                })
                raw_tables.append({
                    "page": pnum,
                    "printed_page": printed_pages.get(pnum),
                    "bbox": matched_img,
                    "bbox_norm": None,
                    "matrix": [],
                    "label": cap["label"],
                    "caption": cap["caption"],
                    "is_continuation": cap["is_continuation"],
                    "section_path": cap["block"].get("section_path", "Unknown"),
                    "source_method": "image_only_table_detected",
                    "image_only": True,
                })
                cap["used"] = True

    # 3. Also detect explicit Markdown pipe tables in plain-text/Markdown documents
    for blk in ordered_blocks:
        lines = [ln.strip() for ln in blk.get("raw_lines", []) if ln.strip()]
        if len(lines) >= 3 and all("|" in ln for ln in lines[:3]) and re.match(r"^\|?[\s\-:|]+\|?$", lines[1]):
            matrix = []
            for idx, ln in enumerate(lines):
                if idx == 1:
                    continue
                row = [c.strip() for c in ln.strip("|").split("|")]
                matrix.append(row)
            if matrix:
                raw_tables.append({
                    "page": blk["page"],
                    "printed_page": blk["printed_page"],
                    "bbox": blk["bbox"],
                    "bbox_norm": blk["bbox_norm"],
                    "matrix": matrix,
                    "label": f"Table_md_{len(raw_tables) + 1}",
                    "caption": "not_reported",
                    "is_continuation": False,
                    "section_path": blk.get("section_path", "Unknown"),
                    "source_method": "markdown_pipe_table",
                })

    # 4. Merge cross-page continuation tables
    raw_tables.sort(key=lambda t: (t["page"], t["bbox"][1] if t.get("bbox") else 0.0))
    merged: List[Dict[str, Any]] = []

    def norm_label_num(lbl: str) -> str:
        m = re.search(r"(S?\d+[A-Za-z]?|[IVX]+)", lbl)
        return m.group(1).lower() if m else lbl.lower()

    for rt in raw_tables:
        if merged and not rt.get("image_only") and not merged[-1].get("image_only"):
            prev = merged[-1]
            same_or_next_page = rt["page"] == prev["pages"][-1] + 1
            same_num = norm_label_num(rt["label"]) == norm_label_num(prev["label"])
            prev_cols = max((len(r) for r in prev["matrix"]), default=0)
            cur_cols = max((len(r) for r in rt["matrix"]), default=0)
            explicit_cont = rt["is_continuation"] and same_or_next_page
            implicit_cont = (
                same_or_next_page
                and rt["caption"] == "not_reported"
                and prev_cols > 0
                and prev_cols == cur_cols
            )
            if (explicit_cont and (same_num or prev_cols == cur_cols)) or implicit_cont:
                # Drop repeated header row if continuation repeats the exact header
                cur_rows = rt["matrix"]
                if cur_rows and prev["matrix"] and [c.lower() for c in cur_rows[0]] == [c.lower() for c in prev["matrix"][0]]:
                    cur_rows = cur_rows[1:]
                start_row_idx = len(prev["matrix"])
                prev["matrix"].extend(cur_rows)
                prev["pages"].append(rt["page"])
                prev["printed_pages"].append(rt["printed_page"])
                prev["bboxes"].append({"page": rt["page"], "bbox": rt["bbox"]})
                prev["merged_cross_page"] = True
                prev["row_page_spans"].append({
                    "page": rt["page"],
                    "row_start": start_row_idx,
                    "row_end": len(prev["matrix"]) - 1,
                })
                continue

        merged.append({
            "table_id": f"table_{len(merged) + 1:02d}",
            "label": rt["label"],
            "caption": rt["caption"],
            "pages": [rt["page"]],
            "printed_pages": [rt["printed_page"]],
            "page": rt["page"],
            "bbox": rt["bbox"],
            "bboxes": [{"page": rt["page"], "bbox": rt["bbox"]}],
            "section_path": rt["section_path"],
            "source_method": rt["source_method"],
            "merged_cross_page": False,
            "image_only": bool(rt.get("image_only", False)),
            "matrix": list(rt["matrix"]),
            "row_page_spans": [{"page": rt["page"], "row_start": 0, "row_end": max(0, len(rt["matrix"]) - 1)}],
        })

    # Finalize Markdown, HTML, and structured JSON for each merged table
    for t in merged:
        if t["image_only"]:
            t["markdown"] = ""
            t["html"] = ""
            t["structured"] = {"headers": [], "rows": [], "cells": [], "note": "image_only_table"}
        else:
            hdr_rows = _infer_header_rows(t["matrix"])
            md, html_str, struct = _matrix_to_cells_md_html(t["matrix"], header_rows=hdr_rows)
            t["markdown"] = md
            t["html"] = html_str
            t["structured"] = struct
        del t["matrix"]

    return merged, uncertainties, caption_block_ids


def _extract_equations(
    ordered_blocks: List[Dict[str, Any]],
    config: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Extract display equations and verify symbol/glyph fidelity."""
    equations: List[Dict[str, Any]] = []
    uncertainties: List[Dict[str, Any]] = []
    greek_set = set(config.get("greek_letters", ""))
    op_set = set(config.get("math_operators", "")) | {"=", "+", "-", "/", "^", "_", "<", ">"}

    for blk in ordered_blocks:
        if blk.get("is_heading"):
            continue
        raw_t = blk["text"].strip()
        rich_t = blk["rich_text"].strip()
        if not raw_t or len(raw_t) > 320:
            continue
        if TABLE_CAPTION_RE.match(raw_t) or FIG_CAPTION_RE.match(raw_t):
            continue

        m_num = EQ_NUM_END_RE.search(raw_t)
        eq_num = m_num.group(1) if m_num else None

        found_greek = sorted({ch for ch in rich_t if ch in greek_set})
        found_ops = sorted({ch for ch in rich_t if ch in op_set})
        has_eq_sign = any(sym in rich_t for sym in ("=", "≈", "≤", "≥", "≡", "∝"))
        has_scripts = bool(blk.get("has_scripts") or "^{" in rich_t or "_{" in rich_t)
        garble = analyze_garble(raw_t, config)

        # Equation qualification: numbered with math sign, OR short high-math-density display line
        word_count = len(raw_t.split())
        is_display_eq = (
            (eq_num is not None and (has_eq_sign or len(found_greek) >= 1 or has_scripts or garble["has_any_garble"]))
            or (has_eq_sign and word_count <= 22 and (len(found_greek) >= 1 or len(found_ops) >= 3 or has_scripts))
        )
        if not is_display_eq:
            continue

        norm_eq = rich_t
        for src, dst in config.get("math_operator_normalization", {}).items():
            norm_eq = norm_eq.replace(src, dst)

        fidelity = "degraded_glyphs" if garble["has_any_garble"] else "clean"
        eq_id = f"eq_{len(equations) + 1:02d}"
        equations.append({
            "equation_id": eq_id,
            "equation_number": eq_num or "unnumbered",
            "raw_text": raw_t,
            "normalized_text": norm_eq,
            "has_super_or_subscript": has_scripts,
            "symbol_inventory": {
                "greek_letters": found_greek,
                "math_operators": found_ops,
            },
            "fidelity_status": fidelity,
            "garble": garble,
            "page": blk["page"],
            "printed_page": blk["printed_page"],
            "bbox": blk["bbox"],
            "bbox_norm": blk["bbox_norm"],
            "section_path": blk.get("section_path", "Unknown"),
            "source_method": blk["source_method"],
        })

        if fidelity == "degraded_glyphs":
            uncertainties.append({
                "code": "math_glyph_loss",
                "severity": "warning",
                "page": blk["page"],
                "bbox": blk["bbox"],
                "region_id": eq_id,
                "message": (
                    f"Equation {eq_id} ({eq_num or 'unnumbered'}) on page {blk['page']} contains unmapped/garbled glyphs "
                    f"(CID={garble['cid_count']}, PUA={garble['pua_count']}, U+FFFD={garble['replacement_count']})."
                ),
                "human_takeover": "Render a high-DPI crop of this equation bbox to verify symbols visually.",
                "crop_path": None,
            })

    return equations, uncertainties


def _extract_figures(
    raw_doc: Dict[str, Any],
    ordered_blocks: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], set]:
    """Extract figure captions, subpanel labels, and nearest image bbox."""
    figures: List[Dict[str, Any]] = []
    fig_block_ids = set()
    pages_by_num = {p["page"]: p for p in raw_doc.get("pages", [])}

    for blk in ordered_blocks:
        txt = blk["text"].strip()
        m = FIG_CAPTION_RE.match(txt)
        if not m:
            continue
        fig_block_ids.add(blk["block_id"])
        pnum = blk["page"]
        cb = blk.get("bbox")
        img_bboxes = pages_by_num.get(pnum, {}).get("image_bboxes", [])
        nearest_img = None
        if cb and img_bboxes:
            best_d = 1e9
            for ib in img_bboxes:
                # Image usually above caption
                d = abs(cb[1] - ib[3]) if ib[3] <= cb[1] + 25 else abs(ib[1] - cb[3]) + 60
                if d < best_d and d <= 220:
                    best_d = d
                    nearest_img = ib

        panels = sorted(set(re.findall(r"(?:^|\s)\(([a-h])\)|\b([a-h]),\s+(?=[A-Z])", txt)))
        panel_labels = sorted({a or b for a, b in panels if (a or b)})
        figures.append({
            "figure_id": f"fig_{len(figures) + 1:02d}",
            "label": m.group("label").strip(),
            "caption": txt,
            "subpanel_labels": panel_labels,
            "page": pnum,
            "printed_page": blk["printed_page"],
            "caption_bbox": cb,
            "image_bbox": nearest_img,
            "section_path": blk.get("section_path", "Unknown"),
            "source_method": blk["source_method"],
        })

    return figures, fig_block_ids


def _extract_references_and_citations(
    ordered_blocks: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], set]:
    """Parse References/Bibliography entries and link in-text citations."""
    ref_blocks: List[Dict[str, Any]] = []
    ref_block_ids = set()
    in_refs = False

    for blk in ordered_blocks:
        sec_low = blk.get("section_path", "").lower()
        if any(k in sec_low for k in ("references", "bibliography", "参考文献")):
            if blk.get("is_heading"):
                in_refs = True
                continue
            in_refs = True
            ref_blocks.append(blk)
            ref_block_ids.add(blk["block_id"])
        elif in_refs and blk.get("is_heading"):
            # Exited references into Appendix etc.
            in_refs = False

    # Split reference blocks into individual entries across block boundaries
    all_ref_lines: List[Tuple[str, Dict[str, Any], bool]] = []
    for blk in ref_blocks:
        lines = [ln.strip() for ln in (blk.get("raw_lines") or blk["text"].splitlines()) if ln.strip()]
        for l_idx, s in enumerate(lines):
            all_ref_lines.append((s, blk, l_idx == 0))

    has_bracket_nums = any(re.match(r"^\[\d+\]", s) for s, _, _ in all_ref_lines)
    has_dot_nums = (not has_bracket_nums) and any(re.match(r"^\d{1,3}\.\s+[A-Z\u4e00-\u9fff]", s) for s, _, _ in all_ref_lines)

    grouped_entries: List[Tuple[str, Dict[str, Any]]] = []
    cur_lines: List[str] = []
    cur_blk: Optional[Dict[str, Any]] = None

    for s, blk, is_block_start in all_ref_lines:
        is_new_entry = False
        if has_bracket_nums:
            is_new_entry = bool(re.match(r"^\[\d+\]", s))
        elif has_dot_nums:
            is_new_entry = bool(re.match(r"^\d{1,3}\.\s+[A-Z\u4e00-\u9fff]", s))
        else:
            is_new_entry = is_block_start

        if is_new_entry and cur_lines and cur_blk is not None:
            grouped_entries.append((" ".join(cur_lines), cur_blk))
            cur_lines = [s]
            cur_blk = blk
        else:
            if cur_blk is None:
                cur_blk = blk
            cur_lines.append(s)

    if cur_lines and cur_blk is not None:
        grouped_entries.append((" ".join(cur_lines), cur_blk))

    references: List[Dict[str, Any]] = []
    for raw_entry, blk in grouped_entries:
        m_num = re.match(r"^(?:\[(\d+)\]|(\d{1,3})\.)\s*(.+)$", raw_entry)
        if m_num:
            ref_num = m_num.group(1) or m_num.group(2)
            body = m_num.group(3).strip()
        else:
            ref_num = str(len(references) + 1)
            body = raw_entry.strip()

        year_m = re.search(r"\b((?:19|20)\d{2}[a-z]?)\b", body)
        doi_m = DOI_RE.search(body)
        arxiv_m = ARXIV_RE.search(body)
        # Extract leading authors segment before first sentence break (avoid stopping at single-letter initials like 'J.')
        auth_m = re.match(r"^(.+?)(?<!\b[A-Z])\.\s+", body)
        authors_seg = auth_m.group(1).strip() if auth_m else (body.split(".", 1)[0].strip() if "." in body else "not_reported")
        references.append({
            "ref_id": f"ref_{ref_num}",
            "number": ref_num,
            "raw_text": raw_entry,
            "authors_heuristic": authors_seg[:160] if authors_seg else "not_reported",
            "year": year_m.group(1) if year_m else "not_reported",
            "doi": doi_m.group(1) if doi_m else "not_reported",
            "arxiv_id": arxiv_m.group(1) if arxiv_m else "not_reported",
            "page": blk["page"],
            "printed_page": blk["printed_page"],
            "bbox": blk["bbox"],
        })

    known_ref_nums = {r["number"] for r in references}

    # Extract in-text citations from non-reference blocks
    citations: List[Dict[str, Any]] = []
    for blk in ordered_blocks:
        if blk["block_id"] in ref_block_ids or blk.get("is_heading"):
            continue
        txt = blk["text"]
        # Bracket numeric citations: [1], [1, 2], [1-3], [1–3, 5]
        for m in re.finditer(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]", txt):
            inner = m.group(1)
            nums: List[str] = []
            for part in inner.split(","):
                part = part.strip()
                range_m = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", part)
                if range_m:
                    a, b = int(range_m.group(1)), int(range_m.group(2))
                    if 0 < b - a <= 25:
                        nums.extend(str(k) for k in range(a, b + 1))
                elif part.isdigit():
                    nums.append(part)
            resolved = [f"ref_{n}" for n in nums if n in known_ref_nums]
            citations.append({
                "mention": m.group(0),
                "style": "numeric_bracket",
                "resolved_ref_ids": resolved,
                "unresolved_numbers": [n for n in nums if n not in known_ref_nums],
                "page": blk["page"],
                "bbox": blk["bbox"],
                "section_path": blk.get("section_path", "Unknown"),
            })
        # Author-year citations: (Smith et al., 2021) or (Smith & Lee, 2020)
        for m in re.finditer(r"\(([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|&\s+[A-Z][A-Za-z\-]+|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?)\)", txt):
            citations.append({
                "mention": m.group(0),
                "style": "author_year",
                "resolved_ref_ids": [],
                "page": blk["page"],
                "bbox": blk["bbox"],
                "section_path": blk.get("section_path", "Unknown"),
            })

    return references, citations, ref_block_ids


def extract_document_structure(
    raw_doc: Dict[str, Any],
    layout_doc: Dict[str, Any],
) -> Dict[str, Any]:
    """Run all academic structure extractors over the layout-ordered blocks."""
    config = load_symbol_config()
    ordered_blocks = layout_doc["ordered_blocks"]
    body_median_font = layout_doc["body_median_font"]
    printed_pages = layout_doc["printed_pages"]

    metadata = _extract_metadata(ordered_blocks, body_median_font, raw_doc.get("doc_metadata", {}))
    title_block_id = None
    if metadata.get("title_provenance"):
        for b in ordered_blocks:
            if b["page"] == metadata["title_provenance"]["page"] and b["bbox"] == metadata["title_provenance"]["bbox"]:
                title_block_id = b["block_id"]
                break

    sections, _ = _build_sections(ordered_blocks, body_median_font, title_block_id)
    tables, table_unc, table_cap_ids = _extract_tables(raw_doc, ordered_blocks, printed_pages)
    equations, eq_unc = _extract_equations(ordered_blocks, config)
    figures, fig_cap_ids = _extract_figures(raw_doc, ordered_blocks)
    references, citations, ref_block_ids = _extract_references_and_citations(ordered_blocks)

    # Tag block roles cleanly
    body_blocks: List[Dict[str, Any]] = []
    for blk in ordered_blocks:
        bid = blk["block_id"]
        if bid == title_block_id:
            role = "title"
        elif blk.get("is_heading"):
            role = "section_heading"
        elif bid in table_cap_ids:
            role = "table_caption"
        elif bid in fig_cap_ids:
            role = "figure_caption"
        elif bid in ref_block_ids:
            role = "reference_block"
        else:
            role = "body_paragraph"

        body_blocks.append({
            "block_id": bid,
            "role": role,
            "section_id": blk.get("section_id", "front_matter"),
            "section_path": blk.get("section_path", "Front Matter"),
            "page": blk["page"],
            "printed_page": blk["printed_page"],
            "column_index": blk["column_index"],
            "bbox": blk["bbox"],
            "bbox_norm": blk["bbox_norm"],
            "text": blk["text"],
            "rich_text": blk["rich_text"],
            "has_scripts": blk["has_scripts"],
            "stitched_continuation": blk["stitched_continuation"],
            "provenance_spans": blk["provenance_spans"],
            "source_method": blk["source_method"],
            "confidence": blk["confidence"],
            "garble": blk["garble"],
        })

    all_unc = list(raw_doc.get("uncertainty", [])) + list(layout_doc.get("uncertainty", [])) + table_unc + eq_unc

    return {
        "metadata": metadata,
        "sections": sections,
        "body_blocks": body_blocks,
        "tables": tables,
        "equations": equations,
        "figures": figures,
        "footnotes": layout_doc["footnotes"],
        "headers_footers": layout_doc["headers_footers"],
        "references": references,
        "citations": citations,
        "uncertainty": all_unc,
    }
