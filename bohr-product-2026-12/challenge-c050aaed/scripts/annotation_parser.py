#!/usr/bin/env python3
"""Multi-carrier literature annotation parser with strict separation between
verbatim original quotes, reader commentary, and tags, plus exact provenance
anchoring and honest unread-boundary reporting.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
from html.parser import HTMLParser
import io
import json
import math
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

CALLOUT_RE = re.compile(r"^\s*>\s*\[!([a-zA-Z0-9_\-]+)\]\s*(.*)$", re.IGNORECASE)
PREFIX_NOTE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:>\s*)?(?:\*\*|__)?(批注|笔记|注|批注说明|评论|观点|Note|Annotation|Comment|Commentary|"
    r"Question|Limitation|Evidence|Claim|Method|Conclusion|Takeaway)(?:\*\*|__)?\s*[:：]\s*(.+)$",
    re.IGNORECASE,
)
BULLET_QUOTE_NOTE_RE = re.compile(
    r'^\s*[-*]\s*(?:"([^"]{8,})"|“([^”]{8,})”|「([^」]{6,})」)\s*(?:—|--|-|:|：|\|)\s*(.+)$'
)
HTML_COMMENT_RE = re.compile(r"<!--\s*(?:NOTE|ANNOTATION|批注|COMMENT)\s*[:：]?\s*(.*?)\s*-->", re.IGNORECASE)
INLINE_MARK_RE = re.compile(
    r"(?:<mark(?:\s+[^>]*)?>([^<]+)</mark>|==([^=]+)==|<u>([^<]+)</u>)(?:\s*\[([^\]]+)\])?",
    re.IGNORECASE,
)
COLOR_TAG_RE = re.compile(r"\[(?:color\s*[:=]\s*|颜色\s*[:=]\s*)?([a-zA-Z]+|#[0-9a-fA-F]{6})\]", re.IGNORECASE)
TAG_RE = re.compile(r"(?:^|\s)#([a-zA-Z0-9_\-\u4e00-\u9fff]+)")
PAGE_REF_RE = re.compile(r"(?:\(|\[|\b)(?:p\.?|page|第)\s*(\d+)\s*(?:页)?(?:\)|\]|\b)", re.IGNORECASE)
INLINE_QUOTED_SPAN_RE = re.compile(r'(?:"([^"]{12,})"|“([^”]{12,})”|「([^」]{8,})」)')
HEX_COLORS = {
    "#ffeb3b": "yellow", "#ffff00": "yellow", "#ffd400": "yellow", "#ff6666": "red",
    "#ff99cc": "pink", "#f48fb1": "pink", "#5fb236": "green", "#a5d6a7": "green",
    "#2ea8e5": "blue", "#90caf9": "blue",
}


def _finite_float(val: Any, default: float) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _content_role(quote: str, commentary: str) -> str:
    q, c = quote.strip(), commentary.strip()
    if q and c:
        return "quote_with_commentary"
    if q:
        return "quote_only"
    return "commentary_only" if c else "marker_only"


def _normalize_color(raw: Any) -> str:
    if raw is None:
        return "unspecified"
    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        r, g, b = [_finite_float(x, 0.0) for x in raw[:3]]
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
        return f"#{int(max(0, min(255, r))):02x}{int(max(0, min(255, g))):02x}{int(max(0, min(255, b))):02x}"
    s = str(raw).strip().lower()
    return HEX_COLORS.get(s, s) if s else "unspecified"


def _color_meaning(color: str, legend: dict[str, str]) -> str:
    return "unspecified_convention" if color == "unspecified" else legend.get(color, "unspecified_convention")


def _extract_tags(text: str) -> list[str]:
    tags = list(dict.fromkeys(m.group(1).lower() for m in TAG_RE.finditer(text)))
    for kw in ("claim", "evidence", "limitation", "method", "conclusion", "open_question", "reusable_point"):
        if re.search(rf"\[{kw}\]", text, re.IGNORECASE) and kw not in tags:
            tags.append(kw)
    return tags


def _ctx(full: str, start: int, end: int, radius: int = 100) -> tuple[str, str]:
    return full[max(0, start - radius) : start].strip(), full[end : min(len(full), end + radius)].strip()


def _split_inline_quote(text: str) -> tuple[str, str]:
    m = INLINE_QUOTED_SPAN_RE.search(text)
    if not m:
        return "", text.strip()
    quote = (m.group(1) or m.group(2) or m.group(3) or "").strip()
    rem = (text[: m.start()] + " " + text[m.end() :]).strip(" -—:：|;,.")
    return quote, rem


def _make_record(
    *,
    carrier: str,
    atype: str,
    color: str,
    legend: dict[str, str],
    quote: str,
    commentary: str,
    page: int = 0,
    bbox: list[float] | None = None,
    line_start: int = 0,
    line_end: int = 0,
    section_path: str = "Document Root",
    char_start: int = 0,
    char_end: int = 0,
    ctx_before: str = "",
    ctx_after: str = "",
    author: str = "unspecified",
    created_at: str = "unspecified",
    tags: list[str] | None = None,
    source_doc_ref: str = "",
    anchor_status: str = "verified_exact",
    anchor_conf: float = 1.0,
    layout_hint: str = "unpaginated",
) -> dict[str, Any]:
    q, c = quote.strip(), commentary.strip()
    return {
        "carrier": carrier,
        "annotation_type": atype,
        "color": color,
        "color_meaning": _color_meaning(color, legend),
        "page": page,
        "bbox": bbox if bbox is not None else [],
        "line_start": line_start,
        "line_end": line_end,
        "section_path": section_path,
        "char_offset_start": char_start,
        "char_offset_end": char_end,
        "verbatim_quote": q,
        "reader_commentary": c,
        "note_text": c,
        "content_role": _content_role(q, c),
        "context_before": ctx_before,
        "context_after": ctx_after,
        "author": author,
        "created_at": created_at,
        "tags": tags if tags is not None else [],
        "source_doc_ref": source_doc_ref,
        "anchor_status": anchor_status,
        "anchor_confidence": round(_finite_float(anchor_conf, 1.0), 4),
        "column_layout_hint": layout_hint,
    }


def _make_boundary(doc: dict[str, Any], total: int, parsed: int, unread: list[Any], reason: str) -> dict[str, Any]:
    return {
        "doc_id": doc["doc_id"],
        "rel_path": doc["rel_path"],
        "total_units": total,
        "parsed_units": parsed,
        "unparsed_or_unread_units": unread,
        "coverage_ratio": round(parsed / total, 4) if total else 0.0,
        "boundary_reason": reason,
    }


def _parse_markdown_or_text(
    path: Path, doc: dict[str, Any], legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str, dict[int, str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    headings: list[tuple[int, str]] = []
    recs: list[dict[str, Any]] = []
    offsets: list[tuple[int, int]] = []
    pos = 0
    for ln in lines:
        offsets.append((pos, pos + len(ln)))
        pos += len(ln) + 1

    def sec() -> str:
        return " > ".join(h[1] for h in headings) if headings else "Document Root"

    carrier = "markdown" if doc["ext"] in (".md", ".markdown") else "text"
    label_tag_map = {
        "limitation": "limitation", "question": "open_question", "evidence": "evidence",
        "claim": "claim", "method": "method", "conclusion": "conclusion", "takeaway": "reusable_point",
    }
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        m_head = re.match(r"^(#{1,6})\s+(.+)$", line.strip())
        if m_head:
            lvl = len(m_head.group(1))
            while headings and headings[-1][0] >= lvl:
                headings.pop()
            headings.append((lvl, m_head.group(2).strip()))
            idx += 1
            continue

        m_call = CALLOUT_RE.match(line)
        if m_call:
            ctype = m_call.group(1).lower()
            q_lines: list[str] = []
            n_lines = [m_call.group(2).strip()] if m_call.group(2).strip() else []
            start_ln, end_ln, j = idx + 1, idx + 1, idx + 1
            while j < len(lines) and lines[j].lstrip().startswith(">"):
                inner = lines[j].lstrip()[1:].strip()
                if inner.startswith(">"):
                    q_lines.append(inner.lstrip("> ").strip().strip('"“”'))
                elif inner:
                    n_lines.append(inner)
                end_ln, j = j + 1, j + 1
            body = "\n".join(x for x in n_lines if x).strip()
            v_quote, comm = (" ".join(q_lines).strip(), body) if q_lines else _split_inline_quote(body)
            if not comm and not v_quote:
                comm = body
            if not comm and v_quote:
                comm = f"[{ctype}]"
            cs, ce = offsets[start_ln - 1][0], offsets[end_ln - 1][1]
            cb, ca = _ctx(raw, cs, ce)
            col_m, pg_m = COLOR_TAG_RE.search(body), PAGE_REF_RE.search(body)
            recs.append(
                _make_record(
                    carrier=carrier, atype="callout_note",
                    color=_normalize_color(col_m.group(1) if col_m else "unspecified"),
                    legend=legend, quote=v_quote, commentary=comm,
                    page=int(pg_m.group(1)) if pg_m else 0, line_start=start_ln, line_end=end_ln,
                    section_path=sec(), char_start=cs, char_end=ce, ctx_before=cb, ctx_after=ca,
                    tags=list(dict.fromkeys([ctype] + _extract_tags(body))),
                )
            )
            idx = j
            continue

        inline_hit = False
        for m_hl in INLINE_MARK_RE.finditer(line):
            inline_hit = True
            quote = (m_hl.group(1) or m_hl.group(2) or m_hl.group(3) or "").strip()
            bracket = (m_hl.group(4) or "").strip()
            is_u = m_hl.group(3) is not None
            col_m = COLOR_TAG_RE.search(bracket or line)
            color = _normalize_color(col_m.group(1) if col_m else ("unspecified" if is_u else "yellow"))
            comm = COLOR_TAG_RE.sub("", f"[{bracket}]").strip(" []") if bracket else ""
            cs, ce = offsets[idx][0] + m_hl.start(), offsets[idx][0] + m_hl.end()
            cb, ca = _ctx(raw, cs, ce)
            recs.append(
                _make_record(
                    carrier=carrier, atype="underline" if is_u else "highlight", color=color, legend=legend,
                    quote=quote, commentary=comm, line_start=idx + 1, line_end=idx + 1,
                    section_path=sec(), char_start=cs, char_end=ce, ctx_before=cb, ctx_after=ca,
                    tags=_extract_tags(bracket or line),
                )
            )

        m_pref = PREFIX_NOTE_RE.match(line)
        if m_pref and not inline_hit:
            label, body = m_pref.group(1).lower(), m_pref.group(2).strip()
            verbatim, start_ln = "", idx + 1
            if idx > 0 and lines[idx - 1].lstrip().startswith(">") and not PREFIX_NOTE_RE.match(lines[idx - 1]) and not CALLOUT_RE.match(lines[idx - 1]):
                verbatim = lines[idx - 1].lstrip()[1:].strip().strip('"“”')
                start_ln = idx
            else:
                vi, rc = _split_inline_quote(body)
                if vi:
                    verbatim, body = vi, rc or body
            cs, ce = offsets[start_ln - 1][0], offsets[idx][1]
            cb, ca = _ctx(raw, cs, ce)
            col_m, pg_m = COLOR_TAG_RE.search(body), PAGE_REF_RE.search(body)
            atype = "margin_note" if label in ("note", "annotation", "comment", "commentary", "批注", "笔记", "注", "批注说明", "评论", "观点") else "inline_comment"
            tags = _extract_tags(body)
            if label in label_tag_map:
                tags = list(dict.fromkeys([label_tag_map[label]] + tags))
            recs.append(
                _make_record(
                    carrier=carrier, atype=atype,
                    color=_normalize_color(col_m.group(1) if col_m else "unspecified"),
                    legend=legend, quote=verbatim, commentary=body,
                    page=int(pg_m.group(1)) if pg_m else 0, line_start=start_ln, line_end=idx + 1,
                    section_path=sec(), char_start=cs, char_end=ce, ctx_before=cb, ctx_after=ca, tags=tags,
                )
            )
        elif not inline_hit:
            m_bq = BULLET_QUOTE_NOTE_RE.match(line)
            if m_bq:
                vq = (m_bq.group(1) or m_bq.group(2) or m_bq.group(3) or "").strip()
                comm = m_bq.group(4).strip()
                cs, ce = offsets[idx]
                cb, ca = _ctx(raw, cs, ce)
                col_m, pg_m = COLOR_TAG_RE.search(comm), PAGE_REF_RE.search(comm)
                recs.append(
                    _make_record(
                        carrier=carrier, atype="margin_note",
                        color=_normalize_color(col_m.group(1) if col_m else "unspecified"),
                        legend=legend, quote=vq, commentary=comm,
                        page=int(pg_m.group(1)) if pg_m else 0, line_start=idx + 1, line_end=idx + 1,
                        section_path=sec(), char_start=cs, char_end=ce, ctx_before=cb, ctx_after=ca,
                        tags=_extract_tags(comm),
                    )
                )

        for m_com in HTML_COMMENT_RE.finditer(line):
            body = m_com.group(1).strip()
            cs, ce = offsets[idx][0] + m_com.start(), offsets[idx][0] + m_com.end()
            cb, ca = _ctx(raw, cs, ce)
            recs.append(
                _make_record(
                    carrier=carrier, atype="inline_comment", color="unspecified", legend=legend,
                    quote="", commentary=body, line_start=idx + 1, line_end=idx + 1,
                    section_path=sec(), char_start=cs, char_end=ce, ctx_before=cb, ctx_after=ca,
                    tags=_extract_tags(body),
                )
            )
        idx += 1

    return recs, _make_boundary(doc, len(lines), len(lines), [], "complete_text_read"), raw, {}


def _structured_item(item: dict[str, Any], idx: int, carrier: str, legend: dict[str, str]) -> dict[str, Any] | None:
    quote = (
        item.get("verbatim_quote") or item.get("quote") or item.get("annotationText")
        or item.get("exact") or item.get("selected_text") or item.get("highlight")
        or item.get("excerpt") or item.get("原文") or ""
    )
    if not quote and isinstance(item.get("target"), list):
        for tgt in item["target"]:
            if isinstance(tgt, dict):
                for sel in tgt.get("selector", []):
                    if isinstance(sel, dict) and sel.get("exact"):
                        quote = sel["exact"]
                        break
    comm = (
        item.get("reader_commentary") or item.get("note_text") or item.get("comment")
        or item.get("commentary") or item.get("annotationComment") or item.get("note")
        or item.get("reflection") or item.get("text") or item.get("批注") or item.get("笔记") or ""
    )
    qs, cs = str(quote).strip(), str(comm).strip()
    if not qs and not cs:
        return None

    raw_t = str(item.get("annotation_type") or item.get("type") or item.get("annotationType") or item.get("类型") or "highlight").strip().lower()
    tmap = {"highlight": "highlight", "underline": "underline", "note": "margin_note", "comment": "margin_note",
            "text": "sticky_note", "freetext": "margin_note", "ink": "handwritten_ink", "image": "handwritten_ink", "web_clip": "web_clip"}
    color = _normalize_color(item.get("color") or item.get("annotationColor") or item.get("颜色"))
    digits = re.sub(r"[^\d]", "", str(item.get("page") or item.get("page_number") or item.get("annotationPageLabel") or item.get("页码") or 0))
    page_num = int(digits) if digits else 0

    bbox = item.get("bbox") or item.get("rects") or []
    if isinstance(bbox, str):
        try:
            bbox = json.loads(bbox)
        except json.JSONDecodeError:
            bbox = []
    clean_bbox = [round(_finite_float(x, 0.0), 2) for x in bbox if isinstance(x, (int, float))] if isinstance(bbox, list) else []

    rtags = item.get("tags") or item.get("标签") or []
    if isinstance(rtags, str):
        rtags = [t.strip() for t in re.split(r"[,;，；]", rtags) if t.strip()]
    tags = list(dict.fromkeys([str(t).strip().lower() for t in rtags if str(t).strip()] + _extract_tags(cs)))

    astatus = str(item.get("anchor_status") or "verified_exact")
    aconf = _finite_float(item.get("anchor_confidence", 1.0), 1.0)
    ocr_raw = item.get("ocr_confidence")
    if ocr_raw is not None and str(ocr_raw).strip() != "":
        ov = _finite_float(ocr_raw, 1.0)
        if ov < 0.75:
            astatus, aconf = "ocr_low_confidence", min(aconf, ov)

    sref = str(item.get("source_doc_ref") or item.get("source_file") or item.get("source")
               or item.get("document") or item.get("paper") or item.get("pdf") or item.get("来源") or "").strip()
    return _make_record(
        carrier=carrier, atype=tmap.get(raw_t, raw_t), color=color, legend=legend, quote=qs, commentary=cs,
        page=page_num, bbox=clean_bbox, line_start=idx, line_end=idx,
        section_path=str(item.get("section_path") or item.get("section") or item.get("章节") or f"Record {idx}"),
        char_end=len(qs), ctx_before=str(item.get("context_before") or item.get("prefix") or ""),
        ctx_after=str(item.get("context_after") or item.get("suffix") or ""),
        author=str(item.get("author") or item.get("作者") or "unspecified"),
        created_at=str(item.get("created_at") or item.get("date") or item.get("时间") or "unspecified"),
        tags=tags, source_doc_ref=sref, anchor_status=astatus, anchor_conf=aconf,
        layout_hint=str(item.get("column_layout_hint") or f"structured_{carrier}"),
    )


def _parse_json_annotations(
    path: Path, doc: dict[str, Any], legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str, dict[int, str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    items: list[dict[str, Any]] = []
    if doc["ext"] == ".jsonl":
        items = [obj for ln in raw.splitlines() if ln.strip() and isinstance((obj := json.loads(ln)), dict)]
    else:
        data = json.loads(raw)
        if isinstance(data, list):
            items = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            for box in (data, data.get("data") if isinstance(data.get("data"), dict) else {}):
                for key in ("annotations", "highlights", "notes", "reading_notes", "clips", "items", "records"):
                    if isinstance(box.get(key), list):
                        items = [x for x in box[key] if isinstance(x, dict)]
                        break
                if items:
                    break
    recs = [r for i, it in enumerate(items, 1) if (r := _structured_item(it, i, "json", legend)) is not None]
    return recs, _make_boundary(doc, len(items), len(items), [], "complete_json_read"), raw, {}


def _parse_csv_annotations(
    path: Path, doc: dict[str, Any], legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str, dict[int, str]]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter="\t" if doc["ext"] == ".tsv" else ","))
    recs = [
        r for i, row in enumerate(rows, 1)
        if (r := _structured_item({str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}, i, "csv", legend)) is not None
    ]
    return recs, _make_boundary(doc, len(rows), len(rows), [], "complete_csv_read"), raw, {}


class _WebClipHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.sec_stack: list[tuple[int, str]] = []
        self.in_h, self.h_buf, self.skip = 0, [], 0
        self.cap_stack: list[dict[str, Any]] = []
        self.chunks: list[str] = []
        self.captures: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self.skip += 1
            return
        amap = {k.lower(): (v or "") for k, v in attrs}
        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.in_h, self.h_buf = int(t[1]), []
        cls, style = amap.get("class", "").lower(), amap.get("style", "").lower()
        is_note = ("note" in cls or "comment" in cls) and t not in ("mark", "ins", "u")
        if t in ("mark", "ins", "u") or any(k in cls for k in ("highlight", "annotation", "clip", "note", "comment")) or "data-note" in amap or "data-annotation" in amap:
            m_bg = re.search(r"background(?:-color)?\s*:\s*([^;]+)", style)
            raw_col = amap.get("data-color") or (m_bg.group(1).strip() if m_bg else ("yellow" if t == "mark" else ""))
            self.cap_stack.append({
                "tag": t, "atype": "underline" if t == "u" else ("margin_note" if is_note else "web_clip"),
                "is_note": is_note, "color": _normalize_color(raw_col),
                "note": amap.get("data-note") or amap.get("title") or amap.get("data-comment") or "",
                "tags": amap.get("data-tags", ""), "sec": " > ".join(x[1] for x in self.sec_stack) or "Document Root",
                "buf": [], "cs": sum(len(x) for x in self.chunks),
            })

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self.skip > 0:
            self.skip -= 1
            return
        if self.in_h and t == f"h{self.in_h}":
            ht = re.sub(r"\s+", " ", "".join(self.h_buf)).strip()
            if ht:
                while self.sec_stack and self.sec_stack[-1][0] >= self.in_h:
                    self.sec_stack.pop()
                self.sec_stack.append((self.in_h, ht))
            self.in_h = 0
        if self.cap_stack and self.cap_stack[-1]["tag"] == t:
            cap = self.cap_stack.pop()
            cap["text"] = re.sub(r"\s+", " ", "".join(cap["buf"])).strip()
            cap["ce"] = sum(len(x) for x in self.chunks)
            if cap["text"] or cap["note"]:
                self.captures.append(cap)

    def handle_data(self, data: str) -> None:
        if self.skip > 0:
            return
        self.chunks.append(data)
        if self.in_h:
            self.h_buf.append(data)
        for cap in self.cap_stack:
            cap["buf"].append(data)


def _parse_html_webclip(
    path: Path, doc: dict[str, Any], legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str, dict[int, str]]:
    p = _WebClipHTMLParser()
    p.feed(path.read_text(encoding="utf-8", errors="replace"))
    p.close()
    plain = "".join(p.chunks)
    recs: list[dict[str, Any]] = []
    for idx, cap in enumerate(p.captures, 1):
        cb, ca = _ctx(plain, cap["cs"], cap["ce"])
        vq, comm = ("", cap["text"]) if (cap["is_note"] and not cap["note"]) else (cap["text"], cap["note"])
        tags = list(dict.fromkeys([t.strip().lower() for t in cap["tags"].split(",") if t.strip()] + _extract_tags(comm)))
        recs.append(
            _make_record(
                carrier="html", atype=cap["atype"], color=cap["color"], legend=legend, quote=vq, commentary=comm,
                line_start=idx, line_end=idx, section_path=cap["sec"], char_start=cap["cs"], char_end=cap["ce"],
                ctx_before=cb, ctx_after=ca, tags=tags, layout_hint="html_dom",
            )
        )
    n = len(plain.splitlines()) or 1
    return recs, _make_boundary(doc, n, n, [], "complete_html_dom_read"), plain, {}


def _parse_docx_annotations(
    path: Path, doc: dict[str, Any], legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str, dict[int, str]]:
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    recs, paras, headings = [], [], []
    with zipfile.ZipFile(path, "r") as zf:
        cmap: dict[str, dict[str, str]] = {}
        if "word/comments.xml" in zf.namelist():
            for com in ET.fromstring(zf.read("word/comments.xml")).findall(f".//{W}comment"):
                cid = com.attrib.get(f"{W}id", "")
                cmap[cid] = {
                    "author": com.attrib.get(f"{W}author", "unspecified"),
                    "date": com.attrib.get(f"{W}date", "unspecified"),
                    "text": "".join(t.text or "" for t in com.findall(f".//{W}t")).strip(),
                }
        active: dict[str, list[str]] = {}
        for p_idx, p_el in enumerate(ET.fromstring(zf.read("word/document.xml")).findall(f".//{W}p"), 1):
            ptexts, precs, h_lvl = [], [], 0
            pPr = p_el.find(f"{W}pPr")
            if pPr is not None and (pSt := pPr.find(f"{W}pStyle")) is not None:
                if (mh := re.match(r"heading\s*([1-6])", pSt.attrib.get(f"{W}val", ""), re.IGNORECASE)):
                    h_lvl = int(mh.group(1))
            sec_path = " > ".join(h[1] for h in headings) or f"Paragraph {p_idx}"
            for el in p_el.iter():
                if el.tag == f"{W}commentRangeStart" and (cid := el.attrib.get(f"{W}id", "")):
                    active[cid] = []
                elif el.tag == f"{W}commentRangeEnd" and (cid := el.attrib.get(f"{W}id", "")) in active:
                    q = "".join(active.pop(cid)).strip()
                    cm = cmap.get(cid, {})
                    precs.append(
                        _make_record(
                            carrier="docx", atype="margin_note", color="unspecified", legend=legend,
                            quote=q, commentary=cm.get("text", ""), line_start=p_idx, line_end=p_idx,
                            section_path=sec_path, char_end=len(q), author=cm.get("author", "unspecified"),
                            created_at=cm.get("date", "unspecified"), tags=_extract_tags(cm.get("text", "")),
                            anchor_status="verified_exact" if q else "unanchored",
                            anchor_conf=1.0 if q else 0.5, layout_hint="docx_paragraph",
                        )
                    )
                elif el.tag == f"{W}r":
                    rt = "".join(t.text or "" for t in el.findall(f".//{W}t"))
                    ptexts.append(rt)
                    for cid in active:
                        active[cid].append(rt)
                    rPr = el.find(f"{W}rPr")
                    if rPr is not None and rt.strip():
                        hl, ul = rPr.find(f"{W}highlight"), rPr.find(f"{W}u")
                        if hl is not None or ul is not None:
                            precs.append(
                                _make_record(
                                    carrier="docx", atype="highlight" if hl is not None else "underline",
                                    color=_normalize_color(hl.attrib.get(f"{W}val") if hl is not None else "unspecified"),
                                    legend=legend, quote=rt.strip(), commentary="", line_start=p_idx, line_end=p_idx,
                                    section_path=sec_path, char_end=len(rt.strip()), layout_hint="docx_paragraph",
                                )
                            )
            p_full = "".join(ptexts)
            if h_lvl and p_full.strip():
                while headings and headings[-1][0] >= h_lvl:
                    headings.pop()
                headings.append((h_lvl, p_full.strip()))
            for r in precs:
                if r["verbatim_quote"] and r["verbatim_quote"] in p_full:
                    pos = p_full.find(r["verbatim_quote"])
                    r["context_before"], r["context_after"] = _ctx(p_full, pos, pos + len(r["verbatim_quote"]))
            recs.extend(precs)
            paras.append(p_full)
    return recs, _make_boundary(doc, len(paras), len(paras), [], "complete_docx_xml_read"), "\n".join(paras), {}


def _column_sorted_words(words: list[tuple[Any, ...]], width: float) -> tuple[list[tuple[Any, ...]], str]:
    if not words:
        return [], "unknown"
    mid = width * 0.5
    left = [w for w in words if (w[0] + w[2]) * 0.5 < mid - width * 0.04]
    right = [w for w in words if (w[0] + w[2]) * 0.5 > mid + width * 0.04]
    span = [w for w in words if w not in left and w not in right]
    key = lambda w: (round(w[1] / 6.0), w[0])
    if len(left) >= 15 and len(right) >= 15 and len(span) < max(6, int(0.15 * len(words))):
        return sorted(span, key=key) + sorted(left, key=key) + sorted(right, key=key), "multi_column_sorted"
    return sorted(words, key=key), "single_column"


def _quad_rects(annot: Any) -> list[tuple[float, float, float, float]]:
    verts = getattr(annot, "vertices", None)
    if verts and len(verts) >= 4 and len(verts) % 4 == 0:
        return [
            (min(float(p[0]) for p in verts[i : i + 4]), min(float(p[1]) for p in verts[i : i + 4]),
             max(float(p[0]) for p in verts[i : i + 4]), max(float(p[1]) for p in verts[i : i + 4]))
            for i in range(0, len(verts), 4)
        ]
    r = annot.rect
    return [(float(r.x0), float(r.y0), float(r.x1), float(r.y1))]


def _parse_pdf_annotations(
    path: Path, doc: dict[str, Any], legend: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, Any], str, dict[int, str]]:
    recs, text_pages, page_map, unread = [], [], {}, []
    if fitz is not None:
        pdf_doc = fitz.open(str(path))
        if pdf_doc.needs_pass:
            pdf_doc.close()
            raise PermissionError("encrypted_pdf_requires_password")
        total = len(pdf_doc)
        tmap = {"highlight": "highlight", "underline": "underline", "squiggly": "underline",
                "strikeout": "underline", "text": "sticky_note", "freetext": "margin_note",
                "ink": "handwritten_ink", "caret": "margin_note", "stamp": "margin_note"}
        for p_idx in range(total):
            page, pnum = pdf_doc[p_idx], p_idx + 1
            swords, lhint = _column_sorted_words(page.get_text("words"), float(page.rect.width))
            ptext = " ".join(w[4] for w in swords)
            text_pages.append(ptext)
            page_map[pnum] = ptext
            has_text = bool(ptext.strip())
            if not has_text:
                unread.append(pnum)
            for annot in page.annots() or []:
                sub = (annot.type[1] or "Unknown").lower()
                if sub in ("link", "widget", "popup"):
                    continue
                atype = tmap.get(sub, "unclassified_annotation")
                cols = annot.colors or {}
                col = _normalize_color(cols.get("stroke") or cols.get("fill"))
                rect = [round(_finite_float(x, 0.0), 2) for x in annot.rect]
                note = (annot.info.get("content") or "").strip()
                quote, cb, ca = "", "", ""
                if has_text and sub in ("highlight", "underline", "squiggly", "strikeout"):
                    qrects = _quad_rects(annot)
                    hits = [
                        wi for wi, w in enumerate(swords)
                        if any(x0 - 1.5 <= (w[0] + w[2]) * 0.5 <= x1 + 1.5 and y0 - 1.5 <= (w[1] + w[3]) * 0.5 <= y1 + 1.5
                               for (x0, y0, x1, y1) in qrects)
                    ]
                    if hits:
                        quote = " ".join(swords[wi][4] for wi in hits).strip()
                        cb = " ".join(w[4] for w in swords[max(0, hits[0] - 12) : hits[0]]).strip()
                        ca = " ".join(w[4] for w in swords[hits[-1] + 1 : min(len(swords), hits[-1] + 13)]).strip()
                ast = "verified_exact" if (quote or (has_text and note)) else "unanchored_no_text_layer"
                acf = 0.95 if quote else (0.75 if has_text and note else 0.25)
                if atype == "handwritten_ink" and not note:
                    ast, acf = "unanchored_no_text_layer", 0.2
                recs.append(
                    _make_record(
                        carrier="pdf", atype=atype, color=col, legend=legend, quote=quote, commentary=note,
                        page=pnum, bbox=rect, line_start=pnum, line_end=pnum, section_path=f"Page {pnum}",
                        char_end=len(quote), ctx_before=cb, ctx_after=ca,
                        author=(annot.info.get("title") or "unspecified").strip(),
                        created_at=(annot.info.get("creationDate") or "unspecified").strip(),
                        tags=_extract_tags(note), anchor_status=ast, anchor_conf=acf, layout_hint=lhint,
                    )
                )
        pdf_doc.close()
        reason = "no_selectable_text_layer_on_unread_pages" if unread else "complete_pdf_read"
        return recs, _make_boundary(doc, total, total - len(unread), unread, reason), "\n\n".join(text_pages), page_map

    if pypdf is not None:
        reader = pypdf.PdfReader(str(path))
        if reader.is_encrypted:
            raise PermissionError("encrypted_pdf_requires_password")
        total = len(reader.pages)
        for p_idx, page in enumerate(reader.pages):
            pnum, ptext = p_idx + 1, page.extract_text() or ""
            text_pages.append(ptext)
            page_map[pnum] = ptext
            if not ptext.strip():
                unread.append(pnum)
            for aref in page.get("/Annots") or []:
                aobj = aref.get_object()
                sub = str(aobj.get("/Subtype", "/Unknown")).lstrip("/").lower()
                if sub in ("link", "widget", "popup"):
                    continue
                note = str(aobj.get("/Contents") or "").strip()
                recs.append(
                    _make_record(
                        carrier="pdf", atype=sub, color=_normalize_color(aobj.get("/C")), legend=legend,
                        quote="", commentary=note, page=pnum,
                        bbox=[round(_finite_float(x, 0.0), 2) for x in (aobj.get("/Rect") or [])],
                        line_start=pnum, line_end=pnum, section_path=f"Page {pnum}",
                        author=str(aobj.get("/T") or "unspecified"),
                        created_at=str(aobj.get("/CreationDate") or "unspecified"),
                        tags=_extract_tags(note),
                        anchor_status="shifted_or_fuzzy" if note else "unanchored_no_text_layer",
                        anchor_conf=0.6 if note else 0.25, layout_hint="pypdf_stream",
                    )
                )
        return recs, _make_boundary(doc, total, total - len(unread), unread, "pypdf_fallback_used"), "\n\n".join(text_pages), page_map

    text_latin = path.read_bytes().decode("latin-1", errors="ignore")
    pages_est = max(1, len(re.findall(r"/Type\s*/Page\b", text_latin)))
    for m in re.finditer(r"/Subtype\s*/(Highlight|Underline|Text|FreeText|Ink)\b", text_latin):
        recs.append(
            _make_record(
                carrier="pdf", atype=m.group(1).lower(), color="unspecified", legend=legend, quote="",
                commentary="", section_path="Unparsed PDF Stream", anchor_status="unanchored_no_text_layer",
                anchor_conf=0.2, layout_hint="stdlib_pdf_fallback",
            )
        )
    return recs, _make_boundary(doc, pages_est, 0, list(range(1, pages_est + 1)), "pdf_library_unavailable_stdlib_fallback"), "", {}


def extract_annotations(input_dir: Path, inventory_result: dict[str, Any]) -> dict[str, Any]:
    """Parse all readable reading materials (plus admin files with embedded annotations)."""
    legend = inventory_result["metadata"].get("color_legend", {})
    all_anns, doc_texts, doc_page_texts, boundaries, errors = [], {}, {}, [], []
    counter = 1

    for doc in inventory_result["inventory"]:
        if doc["file_role"] != "reading_material" and not (doc["file_role"] == "admin_metadata" and doc.get("has_embedded_annotations")):
            continue
        fpath = input_dir / doc["rel_path"]
        if not doc["readable"]:
            boundaries.append(_make_boundary(doc, 0, 0, ["ALL"], doc["format_status"]))
            continue
        ext = doc["ext"]
        try:
            if ext in (".md", ".markdown", ".txt", ".rst", ".tex"):
                recs, bnd, ftxt, pmap = _parse_markdown_or_text(fpath, doc, legend)
            elif ext in (".json", ".jsonl"):
                recs, bnd, ftxt, pmap = _parse_json_annotations(fpath, doc, legend)
            elif ext in (".csv", ".tsv"):
                recs, bnd, ftxt, pmap = _parse_csv_annotations(fpath, doc, legend)
            elif ext in (".html", ".htm"):
                recs, bnd, ftxt, pmap = _parse_html_webclip(fpath, doc, legend)
            elif ext == ".docx":
                recs, bnd, ftxt, pmap = _parse_docx_annotations(fpath, doc, legend)
            elif ext == ".pdf":
                recs, bnd, ftxt, pmap = _parse_pdf_annotations(fpath, doc, legend)
            else:
                recs, bnd, ftxt, pmap = [], _make_boundary(doc, 0, 0, ["ALL"], f"unsupported_reading_extension:{ext}"), "", {}
        except Exception as exc:  # noqa: BLE001
            errors.append({"stage": "parse", "doc_id": doc["doc_id"], "rel_path": doc["rel_path"], "error": str(exc)})
            boundaries.append(_make_boundary(doc, 0, 0, ["ALL"], f"parse_error:{exc}"))
            continue

        doc_texts[doc["doc_id"]] = ftxt
        if pmap:
            doc_page_texts[doc["doc_id"]] = pmap
        boundaries.append(bnd)
        is_legacy = doc.get("canonical_doc_id", doc["doc_id"]) != doc["doc_id"] and not doc.get("is_exact_duplicate")
        for r in recs:
            r["annotation_id"] = f"ANN-{counter:04d}"
            counter += 1
            r["doc_id"] = doc["doc_id"]
            r["canonical_doc_id"] = doc.get("canonical_doc_id", doc["doc_id"])
            r["rel_path"] = doc["rel_path"]
            r["file_sha256"] = doc["sha256"]
            r["version_label"] = doc.get("version_label", "unspecified")
            r["is_exact_duplicate_source"] = bool(doc.get("is_exact_duplicate", False))
            if is_legacy and r["anchor_status"] == "verified_exact":
                r["anchor_status"] = "legacy_version_needs_reanchor"
            all_anns.append(r)

    return {
        "annotations": all_anns,
        "doc_texts": doc_texts,
        "doc_page_texts": doc_page_texts,
        "unread_boundaries": boundaries,
        "errors": errors,
    }
