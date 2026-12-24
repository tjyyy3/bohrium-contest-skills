#!/usr/bin/env python3
"""Multi-carrier literature annotation parser with exact provenance anchoring
and honest unread-boundary reporting.

Supported carriers:
- Markdown / Plain text (.md, .markdown, .txt, .rst, .tex)
- JSON / JSONL (.json, .jsonl)
- HTML / Web clippings (.html, .htm) via stdlib html.parser
- DOCX (.docx) via stdlib zipfile + xml.etree.ElementTree
- PDF (.pdf) via PyMuPDF (fitz) -> pypdf -> stdlib binary fallback
"""

from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile


try:
    import fitz  # type: ignore
except ImportError:
    fitz = None  # type: ignore

try:
    import pypdf  # type: ignore
except ImportError:
    pypdf = None  # type: ignore


CALLOUT_RE = re.compile(
    r"^\s*>\s*\[!([a-zA-Z0-9_\-]+)\]\s*(.*)$", re.IGNORECASE
)
PREFIX_NOTE_RE = re.compile(
    r"^\s*(?:>\s*)?(?:\*\*|__)?(批注|笔记|注|批注说明|Note|Annotation|Comment|Question|Limitation|Evidence|Claim|Method|Conclusion)"
    r"(?:\*\*|__)?\s*[:：]\s*(.+)$",
    re.IGNORECASE,
)
HTML_COMMENT_RE = re.compile(r"<!--\s*(?:NOTE|ANNOTATION|批注|COMMENT)\s*[:：]?\s*(.*?)\s*-->", re.IGNORECASE)
INLINE_MARK_RE = re.compile(r"(?:<mark(?:\s+[^>]*)?>([^<]+)</mark>|==([^=]+)==)(?:\s*\[([^\]]+)\])?", re.IGNORECASE)
COLOR_TAG_RE = re.compile(r"\[(?:color\s*[:=]\s*|颜色\s*[:=]\s*)?([a-zA-Z]+|#[0-9a-fA-F]{6})\]", re.IGNORECASE)
TAG_RE = re.compile(r"(?:^|\s)#([a-zA-Z0-9_\-\u4e00-\u9fff]+)")
PAGE_REF_RE = re.compile(r"(?:\(|\[|\b)(?:p\.?|page|第)\s*(\d+)\s*(?:页)?(?:\)|\]|\b)", re.IGNORECASE)


def _normalize_color(raw: Any) -> str:
    if raw is None:
        return "unspecified"
    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        try:
            r, g, b = [float(x) for x in raw[:3]]
            if max(r, g, b) <= 1.0:
                r, g, b = r * 255.0, g * 255.0, b * 255.0
            if r > 200 and g > 200 and b < 140:
                return "yellow"
            if r > 200 and g < 150 and b > 140:
                return "pink"
            if r > 200 and g < 130 and b < 130:
                return "red"
            if g > 180 and r < 160:
                return "green"
            if b > 180 and r < 150:
                return "blue"
            return f"#{int(r):02x}{int(g):02x}{int(b):02x}"
        except (TypeError, ValueError):
            return "unspecified"
    s = str(raw).strip().lower()
    if not s:
        return "unspecified"
    hex_map = {
        "#ffeb3b": "yellow",
        "#ffff00": "yellow",
        "#ffd400": "yellow",
        "#ff6666": "red",
        "#ff99cc": "pink",
        "#f48fb1": "pink",
        "#5fb236": "green",
        "#a5d6a7": "green",
        "#2ea8e5": "blue",
        "#90caf9": "blue",
    }
    return hex_map.get(s, s)


def _resolve_color_meaning(color: str, color_legend: dict[str, str]) -> str:
    if color == "unspecified":
        return "unspecified_convention"
    return color_legend.get(color, "unspecified_convention")


def _extract_tags(text: str) -> list[str]:
    tags = []
    for m in TAG_RE.finditer(text):
        t = m.group(1).lower()
        if t not in tags:
            tags.append(t)
    for kw in ("claim", "evidence", "limitation", "method", "conclusion", "open_question", "reusable_point"):
        if re.search(rf"\[{kw}\]", text, re.IGNORECASE) and kw not in tags:
            tags.append(kw)
    return tags


def _context_window(full_text: str, start: int, end: int, radius: int = 100) -> tuple[str, str]:
    before = full_text[max(0, start - radius) : start].strip()
    after = full_text[end : min(len(full_text), end + radius)].strip()
    return before, after


def _parse_markdown_or_text(
    path: Path, doc: dict[str, Any], color_legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    lines = raw_text.splitlines()
    heading_stack: list[tuple[int, str]] = []
    records: list[dict[str, Any]] = []

    line_offsets: list[tuple[int, int]] = []
    pos = 0
    for line in lines:
        line_offsets.append((pos, pos + len(line)))
        pos += len(line) + 1

    def current_section() -> str:
        return " > ".join(h[1] for h in heading_stack) if heading_stack else "Document Root"

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        s = line.strip()

        m_head = re.match(r"^(#{1,6})\s+(.+)$", s)
        if m_head:
            lvl = len(m_head.group(1))
            title = m_head.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= lvl:
                heading_stack.pop()
            heading_stack.append((lvl, title))
            idx += 1
            continue

        # 1. Callout blocks: > [!note] ...
        m_call = CALLOUT_RE.match(line)
        if m_call:
            ctype = m_call.group(1).lower()
            block_lines = [m_call.group(2).strip()] if m_call.group(2).strip() else []
            start_ln = idx + 1
            end_ln = idx + 1
            j = idx + 1
            while j < len(lines) and lines[j].lstrip().startswith(">"):
                block_lines.append(lines[j].lstrip()[1:].strip())
                end_ln = j + 1
                j += 1
            body = "\n".join(x for x in block_lines if x).strip()
            char_s = line_offsets[start_ln - 1][0]
            char_e = line_offsets[end_ln - 1][1]
            before, after = _context_window(raw_text, char_s, char_e)
            col_m = COLOR_TAG_RE.search(body)
            color = _normalize_color(col_m.group(1) if col_m else "unspecified")
            pg_m = PAGE_REF_RE.search(body)
            records.append(
                {
                    "carrier": "markdown" if doc["ext"] in (".md", ".markdown") else "text",
                    "annotation_type": "callout_note",
                    "color": color,
                    "color_meaning": _resolve_color_meaning(color, color_legend),
                    "page": int(pg_m.group(1)) if pg_m else 0,
                    "bbox": [],
                    "line_start": start_ln,
                    "line_end": end_ln,
                    "section_path": current_section(),
                    "char_offset_start": char_s,
                    "char_offset_end": char_e,
                    "verbatim_quote": body,
                    "note_text": f"[{ctype}] {body}",
                    "context_before": before,
                    "context_after": after,
                    "author": "unspecified",
                    "created_at": "unspecified",
                    "tags": list(dict.fromkeys([ctype] + _extract_tags(body))),
                    "anchor_status": "verified_exact",
                    "anchor_confidence": 1.0,
                    "column_layout_hint": "unpaginated",
                }
            )
            idx = j
            continue

        # 2. Inline <mark> or ==highlight==
        for m_hl in INLINE_MARK_RE.finditer(line):
            quote = (m_hl.group(1) or m_hl.group(2) or "").strip()
            bracket = (m_hl.group(3) or "").strip()
            col_m = COLOR_TAG_RE.search(bracket or line)
            color = _normalize_color(col_m.group(1) if col_m else "yellow")
            char_s = line_offsets[idx][0] + m_hl.start()
            char_e = line_offsets[idx][0] + m_hl.end()
            before, after = _context_window(raw_text, char_s, char_e)
            records.append(
                {
                    "carrier": "markdown" if doc["ext"] in (".md", ".markdown") else "text",
                    "annotation_type": "highlight",
                    "color": color,
                    "color_meaning": _resolve_color_meaning(color, color_legend),
                    "page": 0,
                    "bbox": [],
                    "line_start": idx + 1,
                    "line_end": idx + 1,
                    "section_path": current_section(),
                    "char_offset_start": char_s,
                    "char_offset_end": char_e,
                    "verbatim_quote": quote,
                    "note_text": bracket,
                    "context_before": before,
                    "context_after": after,
                    "author": "unspecified",
                    "created_at": "unspecified",
                    "tags": _extract_tags(bracket or line),
                    "anchor_status": "verified_exact",
                    "anchor_confidence": 1.0,
                    "column_layout_hint": "unpaginated",
                }
            )

        # 3. Prefixed note or blockquote + note pair
        m_pref = PREFIX_NOTE_RE.match(line)
        if m_pref:
            label = m_pref.group(1).lower()
            note_body = m_pref.group(2).strip()
            # Check if immediately preceded by a blockquote quote!
            verbatim = note_body
            start_ln = idx + 1
            if idx > 0 and lines[idx - 1].lstrip().startswith(">") and not PREFIX_NOTE_RE.match(lines[idx - 1]):
                verbatim = lines[idx - 1].lstrip()[1:].strip().strip('"“”')
                start_ln = idx
            char_s = line_offsets[start_ln - 1][0]
            char_e = line_offsets[idx][1]
            before, after = _context_window(raw_text, char_s, char_e)
            col_m = COLOR_TAG_RE.search(note_body)
            color = _normalize_color(col_m.group(1) if col_m else "unspecified")
            pg_m = PAGE_REF_RE.search(note_body)
            atype = "margin_note" if label in ("note", "annotation", "comment", "批注", "笔记", "注", "批注说明") else "inline_comment"
            tags = _extract_tags(note_body)
            if label in ("limitation", "question", "evidence", "claim", "method", "conclusion"):
                tags = list(dict.fromkeys([label] + tags))
            records.append(
                {
                    "carrier": "markdown" if doc["ext"] in (".md", ".markdown") else "text",
                    "annotation_type": atype,
                    "color": color,
                    "color_meaning": _resolve_color_meaning(color, color_legend),
                    "page": int(pg_m.group(1)) if pg_m else 0,
                    "bbox": [],
                    "line_start": start_ln,
                    "line_end": idx + 1,
                    "section_path": current_section(),
                    "char_offset_start": char_s,
                    "char_offset_end": char_e,
                    "verbatim_quote": verbatim,
                    "note_text": note_body,
                    "context_before": before,
                    "context_after": after,
                    "author": "unspecified",
                    "created_at": "unspecified",
                    "tags": tags,
                    "anchor_status": "verified_exact",
                    "anchor_confidence": 1.0,
                    "column_layout_hint": "unpaginated",
                }
            )

        # 4. HTML comment annotation inside MD
        for m_com in HTML_COMMENT_RE.finditer(line):
            body = m_com.group(1).strip()
            char_s = line_offsets[idx][0] + m_com.start()
            char_e = line_offsets[idx][0] + m_com.end()
            before, after = _context_window(raw_text, char_s, char_e)
            records.append(
                {
                    "carrier": "markdown" if doc["ext"] in (".md", ".markdown") else "text",
                    "annotation_type": "inline_comment",
                    "color": "unspecified",
                    "color_meaning": "unspecified_convention",
                    "page": 0,
                    "bbox": [],
                    "line_start": idx + 1,
                    "line_end": idx + 1,
                    "section_path": current_section(),
                    "char_offset_start": char_s,
                    "char_offset_end": char_e,
                    "verbatim_quote": body,
                    "note_text": body,
                    "context_before": before,
                    "context_after": after,
                    "author": "unspecified",
                    "created_at": "unspecified",
                    "tags": _extract_tags(body),
                    "anchor_status": "verified_exact",
                    "anchor_confidence": 1.0,
                    "column_layout_hint": "unpaginated",
                }
            )

        idx += 1

    boundary = {
        "doc_id": doc["doc_id"],
        "rel_path": doc["rel_path"],
        "total_units": len(lines),
        "parsed_units": len(lines),
        "unparsed_or_unread_units": [],
        "coverage_ratio": 1.0,
        "boundary_reason": "complete_text_read",
    }
    return records, boundary, raw_text


def _parse_json_annotations(
    path: Path, doc: dict[str, Any], color_legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    items: list[dict[str, Any]] = []

    if doc["ext"] == ".jsonl":
        for line in raw_text.splitlines():
            if line.strip():
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
    else:
        data = json.loads(raw_text)
        if isinstance(data, list):
            items = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            for key in ("annotations", "highlights", "notes", "items", "records"):
                if isinstance(data.get(key), list):
                    items = [x for x in data[key] if isinstance(x, dict)]
                    break

    records: list[dict[str, Any]] = []
    for idx, item in enumerate(items, 1):
        # Support Zotero / Hypothesis / generic schema
        quote = (
            item.get("verbatim_quote")
            or item.get("quote")
            or item.get("annotationText")
            or item.get("exact")
            or item.get("selected_text")
            or ""
        )
        # Hypothesis target selector fallback
        if not quote and isinstance(item.get("target"), list):
            for tgt in item["target"]:
                for sel in tgt.get("selector", []):
                    if isinstance(sel, dict) and sel.get("exact"):
                        quote = sel["exact"]
                        break

        note = (
            item.get("note_text")
            or item.get("comment")
            or item.get("annotationComment")
            or item.get("note")
            or item.get("text")
            or ""
        )
        if not quote and not note:
            continue

        raw_type = str(
            item.get("annotation_type") or item.get("type") or item.get("annotationType") or "highlight"
        ).strip().lower()
        type_map = {
            "highlight": "highlight",
            "underline": "underline",
            "note": "margin_note",
            "text": "sticky_note",
            "freetext": "margin_note",
            "ink": "handwritten_ink",
            "image": "handwritten_ink",
            "web_clip": "web_clip",
        }
        atype = type_map.get(raw_type, raw_type)
        color = _normalize_color(item.get("color") or item.get("annotationColor"))

        page_val = item.get("page") or item.get("annotationPageLabel") or 0
        try:
            page_num = int(re.sub(r"[^\d]", "", str(page_val))) if str(page_val).strip() else 0
        except ValueError:
            page_num = 0

        bbox = item.get("bbox") or item.get("rects") or []
        if not isinstance(bbox, list):
            bbox = []

        tags = item.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        tags = list(dict.fromkeys([str(t).lower() for t in tags] + _extract_tags(str(note))))

        ocr_conf = item.get("ocr_confidence")
        anchor_status = str(item.get("anchor_status") or "verified_exact")
        anchor_conf = float(item.get("anchor_confidence", 1.0))
        if ocr_conf is not None and float(ocr_conf) < 0.75:
            anchor_status = "ocr_low_confidence"
            anchor_conf = min(anchor_conf, float(ocr_conf))

        records.append(
            {
                "carrier": "json",
                "annotation_type": atype,
                "color": color,
                "color_meaning": _resolve_color_meaning(color, color_legend),
                "page": page_num,
                "bbox": bbox,
                "line_start": idx,
                "line_end": idx,
                "section_path": str(item.get("section_path") or item.get("section") or f"Record {idx}"),
                "char_offset_start": 0,
                "char_offset_end": len(str(quote)),
                "verbatim_quote": str(quote).strip(),
                "note_text": str(note).strip(),
                "context_before": str(item.get("context_before") or item.get("prefix") or ""),
                "context_after": str(item.get("context_after") or item.get("suffix") or ""),
                "author": str(item.get("author") or "unspecified"),
                "created_at": str(item.get("created_at") or item.get("date") or "unspecified"),
                "tags": tags,
                "anchor_status": anchor_status,
                "anchor_confidence": anchor_conf,
                "column_layout_hint": str(item.get("column_layout_hint") or "structured_json"),
            }
        )

    boundary = {
        "doc_id": doc["doc_id"],
        "rel_path": doc["rel_path"],
        "total_units": len(items),
        "parsed_units": len(items),
        "unparsed_or_unread_units": [],
        "coverage_ratio": 1.0,
        "boundary_reason": "complete_json_read",
    }
    return records, boundary, raw_text


class _WebClipHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.section_stack: list[tuple[int, str]] = []
        self.in_heading: int = 0
        self.heading_buf: list[str] = []
        self.capture_stack: list[dict[str, Any]] = []
        self.full_chunks: list[str] = []
        self.captures: list[dict[str, Any]] = []
        self.skip_depth: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self.skip_depth += 1
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.in_heading = int(t[1])
            self.heading_buf = []

        cls = attr_map.get("class", "").lower()
        style = attr_map.get("style", "").lower()
        is_hl = (
            t in ("mark", "ins", "u")
            or any(k in cls for k in ("highlight", "annotation", "clip", "note", "comment"))
            or "data-note" in attr_map
            or "data-annotation" in attr_map
        )
        if is_hl:
            m_bg = re.search(r"background(?:-color)?\s*:\s*([^;]+)", style)
            raw_col = attr_map.get("data-color") or (m_bg.group(1).strip() if m_bg else "")
            if not raw_col and t == "mark":
                raw_col = "yellow"
            atype = "underline" if t == "u" else ("margin_note" if "note" in cls or "comment" in cls else "web_clip")
            self.capture_stack.append(
                {
                    "tag": t,
                    "atype": atype,
                    "color": _normalize_color(raw_col),
                    "note": attr_map.get("data-note") or attr_map.get("title") or attr_map.get("data-comment") or "",
                    "tags": attr_map.get("data-tags", ""),
                    "section_path": " > ".join(x[1] for x in self.section_stack) or "Document Root",
                    "buf": [],
                    "char_start": sum(len(x) for x in self.full_chunks),
                }
            )

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self.skip_depth > 0:
            self.skip_depth -= 1
            return
        if self.in_heading and t == f"h{self.in_heading}":
            htext = re.sub(r"\s+", " ", "".join(self.heading_buf)).strip()
            if htext:
                while self.section_stack and self.section_stack[-1][0] >= self.in_heading:
                    self.section_stack.pop()
                self.section_stack.append((self.in_heading, htext))
            self.in_heading = 0
        if self.capture_stack and self.capture_stack[-1]["tag"] == t:
            cap = self.capture_stack.pop()
            text = re.sub(r"\s+", " ", "".join(cap["buf"])).strip()
            cap["text"] = text
            cap["char_end"] = sum(len(x) for x in self.full_chunks)
            if text or cap["note"]:
                self.captures.append(cap)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        self.full_chunks.append(data)
        if self.in_heading:
            self.heading_buf.append(data)
        for cap in self.capture_stack:
            cap["buf"].append(data)


def _parse_html_webclip(
    path: Path, doc: dict[str, Any], color_legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    raw_html = path.read_text(encoding="utf-8", errors="replace")
    parser = _WebClipHTMLParser()
    parser.feed(raw_html)
    parser.close()
    plain_text = "".join(parser.full_chunks)

    records: list[dict[str, Any]] = []
    for idx, cap in enumerate(parser.captures, 1):
        before, after = _context_window(plain_text, cap["char_start"], cap["char_end"])
        extra_tags = [t.strip().lower() for t in cap["tags"].split(",") if t.strip()]
        tags = list(dict.fromkeys(extra_tags + _extract_tags(cap["note"])))
        records.append(
            {
                "carrier": "html",
                "annotation_type": cap["atype"],
                "color": cap["color"],
                "color_meaning": _resolve_color_meaning(cap["color"], color_legend),
                "page": 0,
                "bbox": [],
                "line_start": idx,
                "line_end": idx,
                "section_path": cap["section_path"],
                "char_offset_start": cap["char_start"],
                "char_offset_end": cap["char_end"],
                "verbatim_quote": cap["text"],
                "note_text": cap["note"],
                "context_before": before,
                "context_after": after,
                "author": "unspecified",
                "created_at": "unspecified",
                "tags": tags,
                "anchor_status": "verified_exact",
                "anchor_confidence": 1.0,
                "column_layout_hint": "html_dom",
            }
        )

    boundary = {
        "doc_id": doc["doc_id"],
        "rel_path": doc["rel_path"],
        "total_units": len(plain_text.splitlines()) or 1,
        "parsed_units": len(plain_text.splitlines()) or 1,
        "unparsed_or_unread_units": [],
        "coverage_ratio": 1.0,
        "boundary_reason": "complete_html_dom_read",
    }
    return records, boundary, plain_text


def _parse_docx_annotations(
    path: Path, doc: dict[str, Any], color_legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """Parse DOCX highlights and comments using pure stdlib zipfile + XML."""
    W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    records: list[dict[str, Any]] = []
    paragraphs: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        comments_map: dict[str, dict[str, str]] = {}
        if "word/comments.xml" in zf.namelist():
            c_root = ET.fromstring(zf.read("word/comments.xml"))
            for com in c_root.findall(f".//{W_NS}comment"):
                cid = com.attrib.get(f"{W_NS}id", "")
                author = com.attrib.get(f"{W_NS}author", "unspecified")
                date = com.attrib.get(f"{W_NS}date", "unspecified")
                ctext = "".join(t.text or "" for t in com.findall(f".//{W_NS}t"))
                comments_map[cid] = {"author": author, "date": date, "text": ctext.strip()}

        doc_root = ET.fromstring(zf.read("word/document.xml"))
        active_comments: dict[str, list[str]] = {}

        for p_idx, p_el in enumerate(doc_root.findall(f".//{W_NS}p"), 1):
            p_texts: list[str] = []
            for elem in p_el.iter():
                if elem.tag == f"{W_NS}commentRangeStart":
                    cid = elem.attrib.get(f"{W_NS}id", "")
                    if cid:
                        active_comments[cid] = []
                elif elem.tag == f"{W_NS}commentRangeEnd":
                    cid = elem.attrib.get(f"{W_NS}id", "")
                    if cid in active_comments:
                        quote = "".join(active_comments.pop(cid)).strip()
                        cmeta = comments_map.get(cid, {})
                        records.append(
                            {
                                "carrier": "docx",
                                "annotation_type": "margin_note",
                                "color": "unspecified",
                                "color_meaning": "unspecified_convention",
                                "page": 0,
                                "bbox": [],
                                "line_start": p_idx,
                                "line_end": p_idx,
                                "section_path": f"Paragraph {p_idx}",
                                "char_offset_start": 0,
                                "char_offset_end": len(quote),
                                "verbatim_quote": quote,
                                "note_text": cmeta.get("text", ""),
                                "context_before": "",
                                "context_after": "",
                                "author": cmeta.get("author", "unspecified"),
                                "created_at": cmeta.get("date", "unspecified"),
                                "tags": _extract_tags(cmeta.get("text", "")),
                                "anchor_status": "verified_exact" if quote else "unanchored",
                                "anchor_confidence": 1.0 if quote else 0.5,
                                "column_layout_hint": "docx_paragraph",
                            }
                        )
                elif elem.tag == f"{W_NS}r":
                    r_text = "".join(t.text or "" for t in elem.findall(f".//{W_NS}t"))
                    p_texts.append(r_text)
                    for cid in active_comments:
                        active_comments[cid].append(r_text)
                    rPr = elem.find(f"{W_NS}rPr")
                    if rPr is not None and r_text.strip():
                        hl = rPr.find(f"{W_NS}highlight")
                        u_el = rPr.find(f"{W_NS}u")
                        if hl is not None or u_el is not None:
                            col = _normalize_color(hl.attrib.get(f"{W_NS}val") if hl is not None else "unspecified")
                            atype = "highlight" if hl is not None else "underline"
                            records.append(
                                {
                                    "carrier": "docx",
                                    "annotation_type": atype,
                                    "color": col,
                                    "color_meaning": _resolve_color_meaning(col, color_legend),
                                    "page": 0,
                                    "bbox": [],
                                    "line_start": p_idx,
                                    "line_end": p_idx,
                                    "section_path": f"Paragraph {p_idx}",
                                    "char_offset_start": 0,
                                    "char_offset_end": len(r_text.strip()),
                                    "verbatim_quote": r_text.strip(),
                                    "note_text": "",
                                    "context_before": "",
                                    "context_after": "",
                                    "author": "unspecified",
                                    "created_at": "unspecified",
                                    "tags": [],
                                    "anchor_status": "verified_exact",
                                    "anchor_confidence": 1.0,
                                    "column_layout_hint": "docx_paragraph",
                                }
                            )
            paragraphs.append("".join(p_texts))

    full_text = "\n".join(paragraphs)
    boundary = {
        "doc_id": doc["doc_id"],
        "rel_path": doc["rel_path"],
        "total_units": len(paragraphs),
        "parsed_units": len(paragraphs),
        "unparsed_or_unread_units": [],
        "coverage_ratio": 1.0,
        "boundary_reason": "complete_docx_xml_read",
    }
    return records, boundary, full_text


def _column_sorted_words(words: list[tuple[Any, ...]], page_width: float) -> tuple[list[tuple[Any, ...]], str]:
    """Detect two-column layout and sort words in human reading order."""
    if not words:
        return [], "unknown"
    mid = page_width * 0.5
    left_words = [w for w in words if (w[0] + w[2]) * 0.5 < mid - page_width * 0.04]
    right_words = [w for w in words if (w[0] + w[2]) * 0.5 > mid + page_width * 0.04]
    spanning = [w for w in words if w not in left_words and w not in right_words]
    if len(left_words) >= 15 and len(right_words) >= 15 and len(spanning) < max(6, int(0.15 * len(words))):
        sorted_left = sorted(left_words, key=lambda w: (round(w[1] / 6.0), w[0]))
        sorted_right = sorted(right_words, key=lambda w: (round(w[1] / 6.0), w[0]))
        sorted_span = sorted(spanning, key=lambda w: (round(w[1] / 6.0), w[0]))
        return sorted_span + sorted_left + sorted_right, "multi_column_sorted"
    return sorted(words, key=lambda w: (round(w[1] / 6.0), w[0])), "single_column"


def _parse_pdf_annotations(
    path: Path, doc: dict[str, Any], color_legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    records: list[dict[str, Any]] = []
    text_pages: list[str] = []
    unread_pages: list[int] = []

    if fitz is not None:
        pdf_doc = fitz.open(str(path))
        if pdf_doc.needs_pass:
            pdf_doc.close()
            raise PermissionError("encrypted_pdf_requires_password")
        total_pages = len(pdf_doc)
        for p_idx in range(total_pages):
            page = pdf_doc[p_idx]
            page_num = p_idx + 1
            raw_words = page.get_text("words")
            sorted_words, layout_hint = _column_sorted_words(raw_words, float(page.rect.width))
            page_text = " ".join(w[4] for w in sorted_words)
            text_pages.append(page_text)
            has_text = len(page_text.strip()) > 0
            if not has_text:
                unread_pages.append(page_num)

            for annot in page.annots() or []:
                subtype = (annot.type[1] or "Unknown").lower()
                type_map = {
                    "highlight": "highlight",
                    "underline": "underline",
                    "squiggly": "underline",
                    "strikeout": "underline",
                    "text": "sticky_note",
                    "freetext": "margin_note",
                    "ink": "handwritten_ink",
                }
                atype = type_map.get(subtype, "unclassified_annotation")
                colors = annot.colors or {}
                col = _normalize_color(colors.get("stroke") or colors.get("fill"))
                rect = [round(float(x), 2) for x in annot.rect]
                note = (annot.info.get("content") or "").strip()
                author = (annot.info.get("title") or "unspecified").strip()
                created = (annot.info.get("creationDate") or "unspecified").strip()

                quote = ""
                if has_text and subtype in ("highlight", "underline", "squiggly", "strikeout"):
                    r = annot.rect
                    hit_words = [
                        w[4]
                        for w in sorted_words
                        if not (w[2] < r.x0 - 1.5 or w[0] > r.x1 + 1.5 or w[3] < r.y0 - 1.5 or w[1] > r.y1 + 1.5)
                    ]
                    quote = " ".join(hit_words).strip()

                anchor_status = "verified_exact" if (quote or (has_text and note)) else "unanchored_no_text_layer"
                anchor_conf = 0.95 if quote else (0.75 if has_text and note else 0.25)
                if atype == "handwritten_ink" and not note:
                    anchor_status = "unanchored_no_text_layer"
                    anchor_conf = 0.2

                records.append(
                    {
                        "carrier": "pdf",
                        "annotation_type": atype,
                        "color": col,
                        "color_meaning": _resolve_color_meaning(col, color_legend),
                        "page": page_num,
                        "bbox": rect,
                        "line_start": page_num,
                        "line_end": page_num,
                        "section_path": f"Page {page_num}",
                        "char_offset_start": 0,
                        "char_offset_end": len(quote),
                        "verbatim_quote": quote,
                        "note_text": note,
                        "context_before": "",
                        "context_after": "",
                        "author": author,
                        "created_at": created,
                        "tags": _extract_tags(note),
                        "anchor_status": anchor_status,
                        "anchor_confidence": anchor_conf,
                        "column_layout_hint": layout_hint,
                    }
                )
        pdf_doc.close()
        parsed_count = total_pages - len(unread_pages)
        boundary = {
            "doc_id": doc["doc_id"],
            "rel_path": doc["rel_path"],
            "total_units": total_pages,
            "parsed_units": parsed_count,
            "unparsed_or_unread_units": unread_pages,
            "coverage_ratio": round(parsed_count / total_pages, 4) if total_pages else 0.0,
            "boundary_reason": "no_selectable_text_layer_on_unread_pages" if unread_pages else "complete_pdf_read",
        }
        return records, boundary, "\n\n".join(text_pages)

    if pypdf is not None:
        reader = pypdf.PdfReader(str(path))
        if reader.is_encrypted:
            raise PermissionError("encrypted_pdf_requires_password")
        total_pages = len(reader.pages)
        for p_idx, page in enumerate(reader.pages):
            page_num = p_idx + 1
            ptext = page.extract_text() or ""
            text_pages.append(ptext)
            if not ptext.strip():
                unread_pages.append(page_num)
            annots = page.get("/Annots") or []
            for aref in annots:
                aobj = aref.get_object()
                subtype = str(aobj.get("/Subtype", "/Unknown")).lstrip("/").lower()
                if subtype == "link":
                    continue
                rect = [round(float(x), 2) for x in (aobj.get("/Rect") or [])]
                col = _normalize_color(aobj.get("/C"))
                note = str(aobj.get("/Contents") or "").strip()
                records.append(
                    {
                        "carrier": "pdf",
                        "annotation_type": subtype,
                        "color": col,
                        "color_meaning": _resolve_color_meaning(col, color_legend),
                        "page": page_num,
                        "bbox": rect,
                        "line_start": page_num,
                        "line_end": page_num,
                        "section_path": f"Page {page_num}",
                        "char_offset_start": 0,
                        "char_offset_end": 0,
                        "verbatim_quote": "",
                        "note_text": note,
                        "context_before": "",
                        "context_after": "",
                        "author": str(aobj.get("/T") or "unspecified"),
                        "created_at": str(aobj.get("/CreationDate") or "unspecified"),
                        "tags": _extract_tags(note),
                        "anchor_status": "shifted_or_fuzzy" if note else "unanchored_no_text_layer",
                        "anchor_confidence": 0.6 if note else 0.25,
                        "column_layout_hint": "pypdf_stream",
                    }
                )
        parsed_count = total_pages - len(unread_pages)
        boundary = {
            "doc_id": doc["doc_id"],
            "rel_path": doc["rel_path"],
            "total_units": total_pages,
            "parsed_units": parsed_count,
            "unparsed_or_unread_units": unread_pages,
            "coverage_ratio": round(parsed_count / total_pages, 4) if total_pages else 0.0,
            "boundary_reason": "pypdf_fallback_used",
        }
        return records, boundary, "\n\n".join(text_pages)

    # Pure stdlib fallback for environments without fitz/pypdf
    raw = path.read_bytes()
    text_latin = raw.decode("latin-1", errors="ignore")
    pages_est = max(1, len(re.findall(r"/Type\s*/Page\b", text_latin)))
    for m in re.finditer(r"/Subtype\s*/(Highlight|Underline|Text|FreeText|Ink)\b", text_latin):
        records.append(
            {
                "carrier": "pdf",
                "annotation_type": m.group(1).lower(),
                "color": "unspecified",
                "color_meaning": "unspecified_convention",
                "page": 0,
                "bbox": [],
                "line_start": 0,
                "line_end": 0,
                "section_path": "Unparsed PDF Stream",
                "char_offset_start": 0,
                "char_offset_end": 0,
                "verbatim_quote": "",
                "note_text": "",
                "context_before": "",
                "context_after": "",
                "author": "unspecified",
                "created_at": "unspecified",
                "tags": [],
                "anchor_status": "unanchored_no_text_layer",
                "anchor_confidence": 0.2,
                "column_layout_hint": "stdlib_pdf_fallback",
            }
        )
    boundary = {
        "doc_id": doc["doc_id"],
        "rel_path": doc["rel_path"],
        "total_units": pages_est,
        "parsed_units": 0,
        "unparsed_or_unread_units": list(range(1, pages_est + 1)),
        "coverage_ratio": 0.0,
        "boundary_reason": "pdf_library_unavailable_stdlib_fallback",
    }
    return records, boundary, ""


def extract_annotations(
    input_dir: Path, inventory_result: dict[str, Any]
) -> dict[str, Any]:
    """Parse all readable reading_material documents and return annotations, doc_texts, and unread_boundaries."""
    color_legend = inventory_result["metadata"].get("color_legend", {})
    all_annotations: list[dict[str, Any]] = []
    doc_texts: dict[str, str] = {}
    unread_boundaries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    ann_counter = 1
    for doc in inventory_result["inventory"]:
        if doc["file_role"] != "reading_material":
            continue
        fpath = input_dir / doc["rel_path"]
        if not doc["readable"]:
            unread_boundaries.append(
                {
                    "doc_id": doc["doc_id"],
                    "rel_path": doc["rel_path"],
                    "total_units": 0,
                    "parsed_units": 0,
                    "unparsed_or_unread_units": ["ALL"],
                    "coverage_ratio": 0.0,
                    "boundary_reason": doc["format_status"],
                }
            )
            continue

        ext = doc["ext"]
        try:
            if ext in (".md", ".markdown", ".txt", ".rst", ".tex"):
                recs, boundary, full_text = _parse_markdown_or_text(fpath, doc, color_legend)
            elif ext in (".json", ".jsonl"):
                recs, boundary, full_text = _parse_json_annotations(fpath, doc, color_legend)
            elif ext in (".html", ".htm"):
                recs, boundary, full_text = _parse_html_webclip(fpath, doc, color_legend)
            elif ext == ".docx":
                recs, boundary, full_text = _parse_docx_annotations(fpath, doc, color_legend)
            elif ext == ".pdf":
                recs, boundary, full_text = _parse_pdf_annotations(fpath, doc, color_legend)
            else:
                recs, boundary, full_text = [], {
                    "doc_id": doc["doc_id"],
                    "rel_path": doc["rel_path"],
                    "total_units": 0,
                    "parsed_units": 0,
                    "unparsed_or_unread_units": ["ALL"],
                    "coverage_ratio": 0.0,
                    "boundary_reason": f"unsupported_reading_extension:{ext}",
                }, ""
        except Exception as exc:  # noqa: BLE001 - capture parser errors honestly without aborting batch
            errors.append({"stage": "parse", "doc_id": doc["doc_id"], "rel_path": doc["rel_path"], "error": str(exc)})
            unread_boundaries.append(
                {
                    "doc_id": doc["doc_id"],
                    "rel_path": doc["rel_path"],
                    "total_units": 0,
                    "parsed_units": 0,
                    "unparsed_or_unread_units": ["ALL"],
                    "coverage_ratio": 0.0,
                    "boundary_reason": f"parse_error:{exc}",
                }
            )
            continue

        doc_texts[doc["doc_id"]] = full_text
        unread_boundaries.append(boundary)

        is_legacy = doc.get("canonical_doc_id", doc["doc_id"]) != doc["doc_id"] and not doc.get("is_exact_duplicate")
        for r in recs:
            r["annotation_id"] = f"ANN-{ann_counter:04d}"
            ann_counter += 1
            r["doc_id"] = doc["doc_id"]
            r["canonical_doc_id"] = doc.get("canonical_doc_id", doc["doc_id"])
            r["rel_path"] = doc["rel_path"]
            r["file_sha256"] = doc["sha256"]
            r["version_label"] = doc.get("version_label", "unspecified")
            r["is_exact_duplicate_source"] = bool(doc.get("is_exact_duplicate", False))
            if is_legacy and r["anchor_status"] == "verified_exact":
                r["anchor_status"] = "legacy_version_needs_reanchor"
            all_annotations.append(r)

    return {
        "annotations": all_annotations,
        "doc_texts": doc_texts,
        "unread_boundaries": unread_boundaries,
        "errors": errors,
    }
