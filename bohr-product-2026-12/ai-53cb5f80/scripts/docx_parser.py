#!/usr/bin/env python3
"""Pure-stdlib OOXML (.docx) parser for scientific manuscript candidate extraction.

Extracts in exact document order:
- Paragraphs and tables (with section hierarchy and paragraph IDs P001..PNNN)
- Merged run-level highlight spans (w:highlight and yellow-family w:shd)
- Native Word comments (word/comments.xml anchored via commentRangeStart/End/Reference)
- Candidate anchors reconciled across candidate_groups, comments, inline IDs, and tables
- Author editing scope, locked-section constraints, and study-design/terminology notes
"""

from __future__ import annotations

import hashlib
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_PREFIX = f"{{{W_NS}}}"


def w_tag(local: str) -> str:
    return f"{W_PREFIX}{local}"


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_for_match(text: str) -> str:
    cleaned = text or ""
    cleaned = cleaned.replace("\u3000", " ").replace("\xa0", " ")
    cleaned = (
        cleaned.replace("“", '"')
        .replace("”", '"')
        .replace("‘", "'")
        .replace("’", "'")
    )
    return re.sub(r"\s+", "", cleaned)


def is_yellow_shading(fill: str | None, cfg: dict[str, Any]) -> bool:
    if not fill:
        return False
    hex_val = fill.strip().lstrip("#").upper()
    if hex_val in {"AUTO", "NONE", "FFFFFF", "000000"} or len(hex_val) != 6:
        return False
    if not re.fullmatch(r"[0-9A-F]{6}", hex_val):
        return False
    r = int(hex_val[0:2], 16)
    g = int(hex_val[2:4], 16)
    b = int(hex_val[4:6], 16)
    min_r = int(cfg.get("yellow_shading_rgb_min_r", 220))
    min_g = int(cfg.get("yellow_shading_rgb_min_g", 200))
    max_b = int(cfg.get("yellow_shading_rgb_max_b", 180))
    return r >= min_r and g >= min_g and b <= max_b and (r - b) >= 40 and (g - b) >= 30


def extract_run_text(run_elem: ET.Element) -> str:
    parts: list[str] = []
    for child in run_elem:
        tag = child.tag
        if tag == w_tag("t"):
            parts.append(child.text or "")
        elif tag == w_tag("tab"):
            parts.append("\t")
        elif tag in (w_tag("br"), w_tag("cr")):
            parts.append("\n")
        elif tag == w_tag("noBreakHyphen"):
            parts.append("-")
        elif tag == w_tag("softHyphen"):
            parts.append("")
    return "".join(parts)


def get_run_highlight(run_elem: ET.Element, cfg: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (highlight_kind, color_value) if run is highlighted, else (None, None)."""
    rpr = run_elem.find(w_tag("rPr"))
    if rpr is None:
        return None, None
    hl = rpr.find(w_tag("highlight"))
    if hl is not None:
        val = (hl.attrib.get(w_tag("val")) or "").strip()
        if val and val.lower() != "none":
            return "highlight", val
    shd = rpr.find(w_tag("shd"))
    if shd is not None:
        fill = (shd.attrib.get(w_tag("fill")) or "").strip()
        if is_yellow_shading(fill, cfg):
            return "shading", fill.upper()
    return None, None


def get_paragraph_style(p_elem: ET.Element) -> str:
    ppr = p_elem.find(w_tag("pPr"))
    if ppr is None:
        return ""
    pstyle = ppr.find(w_tag("pStyle"))
    if pstyle is None:
        return ""
    return (pstyle.attrib.get(w_tag("val")) or "").strip()


def looks_like_heading(text: str, style: str) -> bool:
    stripped = text.strip()
    if not stripped or len(stripped) > 80:
        return False
    style_low = style.lower()
    if any(tok in style_low for tok in ("heading", "title", "subtitle", "标题")):
        return True
    if re.match(
        r"^(?:[一二三四五六七八九十]+[、.．]|第[一二三四五六七八九十0-9]+[章节部分]|"
        r"\d+(?:\.\d+){0,2}\s+\S|"
        r"(?:摘要|引言|背景|研究背景|研究命题|理论框架|研究方法|方法|材料与方法|结果|讨论|局限|局限性|伦理|伦理边界|结论|参考文献|作者要求|编辑范围|任务说明|锁定要求)[\s：:]*$)",
        stripped,
    ):
        return True
    return False


def split_sentences_with_offsets(text: str) -> list[tuple[int, int, str]]:
    """Split Chinese/English paragraph text into (start, end, sentence) spans."""
    if not text:
        return []
    spans: list[tuple[int, int, str]] = []
    start = 0
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        is_end = False
        if ch in "。！？\n":
            is_end = True
        elif ch in ".!?" and (i + 1 == n or text[i + 1].isspace()):
            prev_tok = text[max(0, i - 4) : i + 1].lower()
            if not re.search(r"(?:e\.g\.|i\.e\.|et al\.|fig\.|vs\.|dr\.|no\.|\d\.)$", prev_tok):
                is_end = True
        if is_end:
            j = i + 1
            while j < n and text[j] in "”’\"')）】》":
                j += 1
            seg = text[start:j].strip()
            if seg:
                spans.append((start, j, seg))
            start = j
            i = j
            continue
        i += 1
    if start < n:
        tail = text[start:].strip()
        if tail:
            spans.append((start, n, tail))
    return spans or [(0, n, text.strip())]


def find_enclosing_sentence(paragraph_text: str, span_start: int, span_end: int) -> str:
    sentences = split_sentences_with_offsets(paragraph_text)
    matched = [s for st, en, s in sentences if en > span_start and st < span_end]
    if matched:
        return " ".join(matched)
    return paragraph_text.strip()


def parse_comments_xml(zf: zipfile.ZipFile) -> dict[str, dict[str, Any]]:
    comments: dict[str, dict[str, Any]] = {}
    if "word/comments.xml" not in zf.namelist():
        return comments
    root = ET.fromstring(zf.read("word/comments.xml"))
    for c_elem in root.findall(w_tag("comment")):
        cid = c_elem.attrib.get(w_tag("id"), "")
        author = c_elem.attrib.get(w_tag("author"), "")
        date = c_elem.attrib.get(w_tag("date"), "")
        paras: list[str] = []
        for p_elem in c_elem.findall(w_tag("p")):
            p_text = "".join(extract_run_text(r) for r in p_elem.findall(f".//{w_tag('r')}"))
            if p_text.strip():
                paras.append(p_text.strip())
        comments[cid] = {
            "comment_id": cid,
            "author": author,
            "date": date,
            "text": "\n".join(paras).strip(),
            "anchored_spans": [],
        }
    return comments


def parse_paragraph(
    p_elem: ET.Element,
    paragraph_id: str,
    section_heading: str,
    active_comments: set[str],
    comments_map: dict[str, dict[str, Any]],
    cfg: dict[str, Any],
    table_ref: str | None = None,
) -> dict[str, Any]:
    style = get_paragraph_style(p_elem)
    text_parts: list[str] = []
    offset = 0
    raw_highlights: list[dict[str, Any]] = []
    comment_spans: dict[str, list[tuple[int, int]]] = {}
    referenced_comments: set[str] = set()
    open_in_para: dict[str, int] = {cid: 0 for cid in active_comments}

    def walk(node: ET.Element) -> None:
        nonlocal offset
        for child in node:
            tag = child.tag
            if tag == w_tag("commentRangeStart"):
                cid = child.attrib.get(w_tag("id"), "")
                if cid:
                    active_comments.add(cid)
                    open_in_para[cid] = offset
            elif tag == w_tag("commentRangeEnd"):
                cid = child.attrib.get(w_tag("id"), "")
                if cid:
                    st = open_in_para.pop(cid, 0)
                    comment_spans.setdefault(cid, []).append((st, offset))
                    active_comments.discard(cid)
                    referenced_comments.add(cid)
            elif tag == w_tag("r"):
                for ref in child.findall(w_tag("commentReference")):
                    cid = ref.attrib.get(w_tag("id"), "")
                    if cid:
                        referenced_comments.add(cid)
                        if cid not in comment_spans and cid not in open_in_para:
                            comment_spans.setdefault(cid, []).append((offset, offset))
                r_text = extract_run_text(child)
                if r_text:
                    start = offset
                    end = offset + len(r_text)
                    text_parts.append(r_text)
                    offset = end
                    hl_kind, hl_color = get_run_highlight(child, cfg)
                    if hl_kind:
                        raw_highlights.append(
                            {
                                "start": start,
                                "end": end,
                                "text": r_text,
                                "kind": hl_kind,
                                "color": hl_color,
                            }
                        )
            elif tag in (
                w_tag("hyperlink"),
                w_tag("smartTag"),
                w_tag("sdt"),
                w_tag("sdtContent"),
                w_tag("ins"),
                w_tag("customXml"),
            ):
                walk(child)

    walk(p_elem)
    full_text = "".join(text_parts)

    for cid, st in open_in_para.items():
        comment_spans.setdefault(cid, []).append((st, offset))
        referenced_comments.add(cid)

    # Merge contiguous highlighted spans of compatible highlight color/kind
    merged_highlights: list[dict[str, Any]] = []
    for seg in raw_highlights:
        if (
            merged_highlights
            and merged_highlights[-1]["end"] == seg["start"]
            and merged_highlights[-1]["kind"] == seg["kind"]
            and merged_highlights[-1]["color"] == seg["color"]
        ):
            merged_highlights[-1]["end"] = seg["end"]
            merged_highlights[-1]["text"] += seg["text"]
        else:
            merged_highlights.append(dict(seg))

    # Drop whitespace-only highlights
    merged_highlights = [h for h in merged_highlights if h["text"].strip()]

    # Attach comment details to paragraph and back-link into comments_map
    para_comments: list[dict[str, Any]] = []
    for cid in sorted(referenced_comments, key=lambda x: (int(x) if x.isdigit() else 10**9, x)):
        c_info = comments_map.get(cid)
        spans = comment_spans.get(cid, [(0, len(full_text))])
        anchor_texts = [full_text[s:e] for s, e in spans if e > s]
        anchor_text = " ".join(t.strip() for t in anchor_texts if t.strip())
        if c_info is not None:
            c_info["anchored_spans"].append(
                {
                    "paragraph_id": paragraph_id,
                    "table_ref": table_ref,
                    "spans": spans,
                    "anchor_text": anchor_text,
                }
            )
            para_comments.append(
                {
                    "comment_id": cid,
                    "author": c_info["author"],
                    "text": c_info["text"],
                    "spans": spans,
                    "anchor_text": anchor_text,
                }
            )

    for h in merged_highlights:
        h["paragraph_id"] = paragraph_id
        h["sentence"] = find_enclosing_sentence(full_text, h["start"], h["end"])
        overlapping_cids: list[str] = []
        for pc in para_comments:
            for cs, ce in pc["spans"]:
                if (ce > h["start"] and cs < h["end"]) or (cs == ce and abs(cs - h["end"]) <= 2):
                    overlapping_cids.append(pc["comment_id"])
                    break
        h["comment_ids"] = overlapping_cids

    return {
        "paragraph_id": paragraph_id,
        "style": style,
        "is_heading": looks_like_heading(full_text, style) if table_ref is None else False,
        "section_heading": section_heading,
        "table_ref": table_ref,
        "text": full_text,
        "highlights": merged_highlights,
        "comments": para_comments,
    }


def extract_docx_document(docx_path: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Parse a .docx file into ordered paragraphs, tables, highlights, comments, and sections."""
    if not docx_path.exists():
        raise FileNotFoundError(f"DOCX file not found: {docx_path}")
    if not zipfile.is_zipfile(docx_path):
        raise ValueError(f"File is not a valid OOXML zip archive: {docx_path}")

    sha256 = compute_sha256(docx_path)
    with zipfile.ZipFile(docx_path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError(f"Missing word/document.xml in archive: {docx_path}")
        comments_map = parse_comments_xml(zf)
        doc_root = ET.fromstring(zf.read("word/document.xml"))

    body = doc_root.find(w_tag("body"))
    if body is None:
        raise ValueError(f"Missing w:body in word/document.xml: {docx_path}")

    paragraphs: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    active_comments: set[str] = set()
    current_section = "文档开头"
    p_counter = 0
    t_counter = 0

    for child in body:
        tag = child.tag
        if tag == w_tag("p"):
            p_counter += 1
            pid = f"P{p_counter:03d}"
            p_obj = parse_paragraph(child, pid, current_section, active_comments, comments_map, cfg)
            if p_obj["is_heading"] and p_obj["text"].strip():
                current_section = p_obj["text"].strip()
                p_obj["section_heading"] = current_section
                sections.append(
                    {
                        "heading": current_section,
                        "start_paragraph_id": pid,
                    }
                )
            paragraphs.append(p_obj)
        elif tag == w_tag("tbl"):
            t_counter += 1
            tid = f"T{t_counter:02d}"
            rows_out: list[list[str]] = []
            table_paras: list[dict[str, Any]] = []
            for r_idx, tr in enumerate(child.findall(w_tag("tr")), start=1):
                row_cells: list[str] = []
                for c_idx, tc in enumerate(tr.findall(w_tag("tc")), start=1):
                    cell_texts: list[str] = []
                    for tp in tc.findall(w_tag("p")):
                        p_counter += 1
                        pid = f"P{p_counter:03d}"
                        cell_ref = f"{tid}R{r_idx}C{c_idx}"
                        p_obj = parse_paragraph(
                            tp,
                            pid,
                            current_section,
                            active_comments,
                            comments_map,
                            cfg,
                            table_ref=cell_ref,
                        )
                        paragraphs.append(p_obj)
                        table_paras.append(p_obj)
                        if p_obj["text"].strip():
                            cell_texts.append(p_obj["text"].strip())
                    row_cells.append("\n".join(cell_texts).strip())
                rows_out.append(row_cells)
            tables.append(
                {
                    "table_id": tid,
                    "section_heading": current_section,
                    "row_count": len(rows_out),
                    "col_count": max((len(r) for r in rows_out), default=0),
                    "rows": rows_out,
                    "paragraph_ids": [p["paragraph_id"] for p in table_paras],
                }
            )

    all_highlights = [h for p in paragraphs for h in p["highlights"]]
    all_comments = sorted(
        comments_map.values(),
        key=lambda c: (int(c["comment_id"]) if str(c["comment_id"]).isdigit() else 10**9, str(c["comment_id"])),
    )

    return {
        "source_format": "docx",
        "path": str(docx_path),
        "filename": docx_path.name,
        "sha256": sha256,
        "paragraph_count": len(paragraphs),
        "table_count": len(tables),
        "highlight_count": len(all_highlights),
        "comment_count": len(all_comments),
        "sections": sections,
        "paragraphs": paragraphs,
        "tables": tables,
        "comments": all_comments,
    }


def extract_plain_text_document(text_path: Path) -> dict[str, Any]:
    """Fallback parser for plain text / markdown manuscripts when no .docx is provided."""
    raw = text_path.read_text(encoding="utf-8")
    sha256 = compute_sha256(text_path)
    blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]
    paragraphs: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    current_section = "文档开头"
    for idx, block in enumerate(blocks, start=1):
        pid = f"P{idx:03d}"
        is_h = block.startswith("#") or looks_like_heading(block, "")
        clean_h = block.lstrip("#").strip() if block.startswith("#") else block
        if is_h:
            current_section = clean_h
            sections.append({"heading": current_section, "start_paragraph_id": pid})
        paragraphs.append(
            {
                "paragraph_id": pid,
                "style": "MarkdownHeading" if block.startswith("#") else "",
                "is_heading": is_h,
                "section_heading": current_section,
                "table_ref": None,
                "text": block,
                "highlights": [],
                "comments": [],
            }
        )
    return {
        "source_format": text_path.suffix.lstrip(".").lower() or "txt",
        "path": str(text_path),
        "filename": text_path.name,
        "sha256": sha256,
        "paragraph_count": len(paragraphs),
        "table_count": 0,
        "highlight_count": 0,
        "comment_count": 0,
        "sections": sections,
        "paragraphs": paragraphs,
        "tables": [],
        "comments": [],
    }
