#!/usr/bin/env python3
"""Unified multi-backend PDF and text-document ingestion layer.

Supports graceful degradation:
  1. PyMuPDF (fitz)           - full geometry, span baselines, vector tables, images, crop rendering
  2. pdftotext -bbox-layout   - poppler XHTML word/line/block bounding boxes
  3. pdfplumber               - Python geometry and vector table extraction
  4. pypdf / PyPDF2           - text-only fallback (honestly tagged degraded_backend_no_bbox)
  5. Pure-stdlib PDF stream   - zero-dependency emergency fallback for simple PDFs
  6. Structured JSON/MD/TXT   - direct ingestion for pre-extracted blocks or text fixtures
  OCR: tesseract TSV (+ fitz/pdftoppm rasterization + optional PIL preprocessing)
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SKILL_ROOT = Path(__file__).resolve().parent.parent
SYMBOL_CONFIG_PATH = SKILL_ROOT / "references" / "symbol_normalization.json"


def load_symbol_config() -> Dict[str, Any]:
    """Load symbol normalization & garble rules from references/symbol_normalization.json."""
    default: Dict[str, Any] = {
        "ligatures": {
            "\ufb00": "ff",
            "\ufb01": "fi",
            "\ufb02": "fl",
            "\ufb03": "ffi",
            "\ufb04": "ffl",
        },
        "typographic_spaces": {
            "\u00a0": " ",
            "\u2009": " ",
            "\u200b": "",
            "\ufeff": "",
        },
        "math_operator_normalization": {"\u2212": "-"},
        "symbol_font_ascii_map": {
            "a": "α", "b": "β", "g": "γ", "d": "δ", "e": "ε", "m": "μ",
            "p": "π", "r": "ρ", "s": "σ", "t": "τ", "w": "ω", "D": "Δ",
            "S": "Σ", "W": "Ω", "q": "θ", "l": "λ", "f": "φ",
        },
        "greek_letters": "αβγδεζηθικλμνξοπρσςτυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ",
        "math_operators": "±×·÷≤≥≠≈≡∞∂∇∑∏∫√→←↔⇒⇔∈∉⊂⊆",
        "garble_rules": {
            "cid_regex": r"\(cid:\d+\)",
            "pua_ranges": [[57344, 63743], [983040, 1048573], [1048576, 1114109]],
            "replacement_char": "\ufffd",
            "high_garble_ratio_threshold": 0.03,
            "low_ocr_confidence_threshold": 70.0,
        },
        "compound_hyphen_prefixes": [
            "self", "two", "three", "multi", "cross", "high", "low", "non",
            "pre", "post", "sub", "super", "co", "re", "inter", "intra",
            "well", "full", "half", "open", "real", "state", "time", "end",
        ],
    }
    if SYMBOL_CONFIG_PATH.exists():
        try:
            with SYMBOL_CONFIG_PATH.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            default.update(loaded)
        except Exception:
            pass
    return default


def detect_capabilities() -> Dict[str, Any]:
    """Probe available Python PDF libraries and CLI binaries."""
    py_mods = {}
    for mod in ("fitz", "pdfplumber", "pypdf", "PyPDF2", "PIL", "pytesseract"):
        py_mods[mod] = importlib.util.find_spec(mod) is not None
    cli_bins = {}
    for binary in ("pdftotext", "pdftohtml", "pdfinfo", "pdftoppm", "tesseract", "mutool", "gs"):
        cli_bins[binary] = shutil.which(binary) is not None
    return {
        "python_modules": py_mods,
        "cli_binaries": cli_bins,
        "can_render_crops": bool(py_mods["fitz"] or cli_bins["pdftoppm"]),
        "can_run_ocr": bool(cli_bins["tesseract"] and (py_mods["fitz"] or cli_bins["pdftoppm"])),
    }


def parse_page_spec(page_spec: Optional[str], total_pages: int) -> List[int]:
    """Parse 1-indexed page spec like '1-3,5,8-10' into sorted unique 1-indexed page numbers."""
    if not page_spec or page_spec.strip().lower() in ("all", "*"):
        return list(range(1, total_pages + 1))
    pages = set()
    for part in page_spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_str, b_str = part.split("-", 1)
            a = max(1, int(a_str.strip())) if a_str.strip() else 1
            b = min(total_pages, int(b_str.strip())) if b_str.strip() else total_pages
            for p in range(a, b + 1):
                pages.add(p)
        else:
            p = int(part)
            if 1 <= p <= total_pages:
                pages.add(p)
    return sorted(pages)


def analyze_garble(text: str, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Quantify CID tokens, Private Use Area glyphs, and replacement chars."""
    cfg = config or load_symbol_config()
    rules = cfg.get("garble_rules", {})
    cid_pattern = re.compile(rules.get("cid_regex", r"\(cid:\d+\)"))
    pua_ranges = rules.get("pua_ranges", [[57344, 63743]])
    repl_char = rules.get("replacement_char", "\ufffd")
    threshold = float(rules.get("high_garble_ratio_threshold", 0.03))

    cid_matches = cid_pattern.findall(text or "")
    cid_count = len(cid_matches)
    repl_count = (text or "").count(repl_char)
    pua_count = 0
    control_count = 0
    non_ws = 0
    for ch in text or "":
        if not ch.isspace():
            non_ws += 1
        cp = ord(ch)
        if any(lo <= cp <= hi for lo, hi in pua_ranges):
            pua_count += 1
        elif cp < 32 and ch not in ("\n", "\r", "\t"):
            control_count += 1

    # Count CID tokens as 1 garbled unit each; subtract their literal chars from denominator
    cid_chars = sum(len(m) for m in cid_matches)
    effective_units = max(1, non_ws - cid_chars + cid_count)
    garbled_units = cid_count + pua_count + repl_count + control_count
    garble_ratio = round(garbled_units / effective_units, 6) if non_ws > 0 else 0.0

    return {
        "non_ws_chars": non_ws,
        "cid_count": cid_count,
        "pua_count": pua_count,
        "replacement_count": repl_count,
        "control_count": control_count,
        "garbled_units": garbled_units,
        "garble_ratio": garble_ratio,
        "is_garbled": bool(garbled_units > 0 and (garble_ratio >= threshold or cid_count >= 3 or pua_count >= 3)),
        "has_any_garble": garbled_units > 0,
    }


def normalize_ligatures_and_spaces(text: str, config: Dict[str, Any]) -> Tuple[str, int]:
    """Replace standard PDF ligatures and exotic spaces deterministically."""
    changes = 0
    out = text
    for src, dst in config.get("ligatures", {}).items():
        if src in out:
            changes += out.count(src)
            out = out.replace(src, dst)
    for src, dst in config.get("typographic_spaces", {}).items():
        if src in out:
            changes += out.count(src)
            out = out.replace(src, dst)
    return out, changes


def _map_symbol_font_span(text: str, font_name: str, config: Dict[str, Any]) -> Tuple[str, bool]:
    """Map ASCII letters encoded in legacy PDF Symbol font to Unicode Greek."""
    if not font_name or "symbol" not in font_name.lower():
        return text, False
    sym_map = config.get("symbol_font_ascii_map", {})
    mapped = []
    changed = False
    for ch in text:
        if ch in sym_map:
            mapped.append(sym_map[ch])
            changed = True
        else:
            mapped.append(ch)
    return "".join(mapped), changed


def _reconstruct_line_with_scripts(
    spans: List[Dict[str, Any]],
    config: Dict[str, Any],
) -> Tuple[str, str, bool]:
    """Build both plain text and super/subscript-annotated rich_text from PyMuPDF spans."""
    if not spans:
        return "", "", False

    # Filter non-empty spans for baseline statistics
    non_empty = [s for s in spans if s.get("text", "").strip()]
    if not non_empty:
        joined = "".join(s.get("text", "") for s in spans)
        plain, _ = normalize_ligatures_and_spaces(joined, config)
        return plain, plain, False

    sizes = [float(s.get("size", 10.0)) for s in non_empty]
    median_size = statistics.median(sizes)
    # Main-sized spans define line vertical baseline and midpoint
    main_spans = [s for s in non_empty if float(s.get("size", 10.0)) >= 0.85 * median_size]
    if not main_spans:
        main_spans = non_empty

    main_mids = [0.5 * (s["bbox"][1] + s["bbox"][3]) for s in main_spans if s.get("bbox")]
    main_heights = [max(1.0, s["bbox"][3] - s["bbox"][1]) for s in main_spans if s.get("bbox")]
    line_mid = statistics.median(main_mids) if main_mids else 0.0
    line_h = statistics.median(main_heights) if main_heights else max(1.0, median_size)

    raw_parts: List[str] = []
    rich_parts: List[str] = []
    has_scripts = False

    prev_x1: Optional[float] = None
    for s in spans:
        txt = s.get("text", "")
        if not txt:
            continue
        txt, _ = _map_symbol_font_span(txt, s.get("font", ""), config)
        txt, _ = normalize_ligatures_and_spaces(txt, config)

        bbox = s.get("bbox")
        # Insert a space if there is a clear horizontal gap between consecutive spans
        if prev_x1 is not None and bbox and not txt.startswith(" ") and raw_parts and not raw_parts[-1].endswith(" "):
            gap = bbox[0] - prev_x1
            if gap > max(1.2, 0.22 * median_size):
                raw_parts.append(" ")
                rich_parts.append(" ")

        size = float(s.get("size", median_size))
        stripped = txt.strip()
        is_small = size <= 0.82 * median_size and len(stripped) > 0 and len(stripped) <= 24
        if is_small and bbox and len(main_spans) > 0:
            span_mid = 0.5 * (bbox[1] + bbox[3])
            delta = span_mid - line_mid  # negative = higher (superscript), positive = lower (subscript)
            if delta <= -0.14 * line_h:
                raw_parts.append(txt)
                rich_parts.append(f"^{{{stripped}}}")
                has_scripts = True
            elif delta >= 0.14 * line_h:
                raw_parts.append(txt)
                rich_parts.append(f"_{{{stripped}}}")
                has_scripts = True
            else:
                raw_parts.append(txt)
                rich_parts.append(txt)
        else:
            raw_parts.append(txt)
            rich_parts.append(txt)

        if bbox:
            prev_x1 = bbox[2]

    plain_text = re.sub(r"[ \t]+", " ", "".join(raw_parts)).strip()
    rich_text = re.sub(r"[ \t]+", " ", "".join(rich_parts)).strip()
    return plain_text, rich_text, has_scripts


def _norm_bbox(bbox: Optional[List[float]], width: float, height: float) -> Optional[List[float]]:
    if not bbox or len(bbox) != 4 or width <= 0 or height <= 0:
        return None
    return [
        round(max(0.0, min(1.0, bbox[0] / width)), 4),
        round(max(0.0, min(1.0, bbox[1] / height)), 4),
        round(max(0.0, min(1.0, bbox[2] / width)), 4),
        round(max(0.0, min(1.0, bbox[3] / height)), 4),
    ]


def _extract_pdf_with_fitz(
    input_path: Path,
    page_spec: Optional[str],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Primary high-fidelity PDF extractor using PyMuPDF (fitz)."""
    import fitz  # type: ignore

    if hasattr(fitz, "TOOLS") and hasattr(fitz.TOOLS, "mupdf_display_warnings"):
        try:
            fitz.TOOLS.mupdf_display_warnings(False)
        except Exception:
            pass
    doc = fitz.open(str(input_path))
    try:
        if doc.needs_pass:
            if not doc.authenticate(""):
                return {
                    "ok": False,
                    "error_code": "encrypted_pdf",
                    "error_message": "PDF is encrypted and requires a password.",
                    "backend": "pymupdf",
                    "total_pages": len(doc),
                    "pages": [],
                    "doc_metadata": {},
                }

        total_pages = len(doc)
        selected_pages = parse_page_spec(page_spec, total_pages)
        raw_meta = doc.metadata or {}
        pages_out: List[Dict[str, Any]] = []

        for page_num in selected_pages:
            page = doc[page_num - 1]
            rect = page.rect
            width = float(rect.width)
            height = float(rect.height)
            try:
                page_label = page.get_label() or None
            except Exception:
                page_label = None

            page_dict = page.get_text("dict")
            blocks_out: List[Dict[str, Any]] = []
            page_text_chunks: List[str] = []

            for b_idx, blk in enumerate(page_dict.get("blocks", [])):
                if blk.get("type", 0) != 0:
                    continue
                b_bbox = [round(float(v), 2) for v in blk.get("bbox", [0, 0, 0, 0])]
                lines_out: List[Dict[str, Any]] = []
                blk_sizes: List[float] = []
                blk_bold_chars = 0
                blk_italic_chars = 0
                blk_total_chars = 0
                blk_fonts: List[str] = []
                blk_has_scripts = False

                for line in blk.get("lines", []):
                    spans = line.get("spans", [])
                    plain_line, rich_line, line_has_scripts = _reconstruct_line_with_scripts(spans, config)
                    if not plain_line:
                        continue
                    blk_has_scripts = blk_has_scripts or line_has_scripts
                    l_bbox = [round(float(v), 2) for v in line.get("bbox", b_bbox)]
                    line_sizes = [float(s.get("size", 10.0)) for s in spans if s.get("text", "").strip()]
                    line_size = round(statistics.median(line_sizes), 2) if line_sizes else 10.0
                    for s in spans:
                        st = s.get("text", "").strip()
                        if not st:
                            continue
                        n_ch = len(st)
                        blk_total_chars += n_ch
                        blk_sizes.append(float(s.get("size", 10.0)))
                        flags = int(s.get("flags", 0))
                        font_name = str(s.get("font", ""))
                        blk_fonts.append(font_name)
                        if (flags & 16) or ("bold" in font_name.lower()) or ("black" in font_name.lower()):
                            blk_bold_chars += n_ch
                        if (flags & 2) or ("italic" in font_name.lower()) or ("oblique" in font_name.lower()):
                            blk_italic_chars += n_ch

                    lines_out.append({
                        "text": plain_line,
                        "rich_text": rich_line,
                        "has_scripts": line_has_scripts,
                        "bbox": l_bbox,
                        "font_size": line_size,
                    })

                if not lines_out:
                    continue

                raw_block_text = "\n".join(l["text"] for l in lines_out)
                rich_block_text = "\n".join(l["rich_text"] for l in lines_out)
                page_text_chunks.append(raw_block_text)
                garble = analyze_garble(raw_block_text, config)
                blocks_out.append({
                    "block_id": f"p{page_num}_b{b_idx}",
                    "page": page_num,
                    "bbox": b_bbox,
                    "bbox_norm": _norm_bbox(b_bbox, width, height),
                    "lines": lines_out,
                    "text": raw_block_text,
                    "rich_text": rich_block_text,
                    "has_scripts": blk_has_scripts,
                    "font_size": round(statistics.median(blk_sizes), 2) if blk_sizes else 10.0,
                    "is_bold": bool(blk_total_chars > 0 and (blk_bold_chars / blk_total_chars) >= 0.6),
                    "is_italic": bool(blk_total_chars > 0 and (blk_italic_chars / blk_total_chars) >= 0.6),
                    "fonts": sorted(set(blk_fonts))[:5],
                    "garble": garble,
                    "source_method": "pymupdf_blocks",
                    "confidence": 1.0 if not garble["is_garbled"] else max(0.2, round(1.0 - garble["garble_ratio"] * 3.0, 3)),
                })

            # Extract vector horizontal/vertical ruling lines for footnote & table detection
            h_rules: List[List[float]] = []
            try:
                for drw in page.get_drawings():
                    r = drw.get("rect")
                    if not r:
                        continue
                    rw = float(r.x1 - r.x0)
                    rh = float(r.y1 - r.y0)
                    if rw >= 35.0 and rh <= 3.0:
                        h_rules.append([round(float(r.x0), 2), round(float(r.y0), 2), round(float(r.x1), 2), round(float(r.y1), 2)])
            except Exception:
                pass

            # Extract image bounding boxes and image coverage
            image_bboxes: List[List[float]] = []
            image_area = 0.0
            try:
                for info in page.get_image_info(xrefs=True):
                    ib = info.get("bbox")
                    if ib and len(ib) == 4:
                        ib_r = [round(float(v), 2) for v in ib]
                        image_bboxes.append(ib_r)
                        image_area += max(0.0, ib_r[2] - ib_r[0]) * max(0.0, ib_r[3] - ib_r[1])
            except Exception:
                pass
            page_area = max(1.0, width * height)
            image_coverage = round(min(1.0, image_area / page_area), 4)

            # Extract vector tables via fitz.find_tables() if supported
            vector_tables: List[Dict[str, Any]] = []
            if hasattr(page, "find_tables"):
                try:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        finder = page.find_tables()
                    for t_idx, tab in enumerate(getattr(finder, "tables", []) or []):
                        t_bbox = [round(float(v), 2) for v in tab.bbox]
                        matrix = tab.extract() or []
                        # Clean None cells
                        cleaned_matrix = [
                            [normalize_ligatures_and_spaces((c or "").replace("\n", " ").strip(), config)[0] for c in row]
                            for row in matrix
                        ]
                        non_empty_cells = sum(1 for r in cleaned_matrix for c in r if c)
                        if len(cleaned_matrix) >= 2 and non_empty_cells >= 2:
                            vector_tables.append({
                                "page": page_num,
                                "bbox": t_bbox,
                                "bbox_norm": _norm_bbox(t_bbox, width, height),
                                "matrix": cleaned_matrix,
                                "row_count": len(cleaned_matrix),
                                "col_count": max((len(r) for r in cleaned_matrix), default=0),
                                "source_method": "pymupdf_find_tables",
                                "raw_table_index": t_idx,
                            })
                except Exception:
                    pass

            full_page_text = "\n".join(page_text_chunks)
            page_garble = analyze_garble(full_page_text, config)
            non_ws = page_garble["non_ws_chars"]

            if non_ws < 20 and image_coverage >= 0.30:
                page_class = "scanned_no_text"
            elif non_ws == 0 and image_coverage < 0.05:
                page_class = "empty_page"
            elif page_garble["is_garbled"]:
                page_class = "garbled_font"
            elif image_coverage >= 0.45:
                page_class = "hybrid_image_heavy"
            else:
                page_class = "native_text"

            pages_out.append({
                "page": page_num,
                "pdf_page_label": page_label,
                "width": round(width, 2),
                "height": round(height, 2),
                "page_class": page_class,
                "non_ws_chars": non_ws,
                "image_coverage": image_coverage,
                "image_bboxes": image_bboxes,
                "horizontal_rules": h_rules,
                "garble": page_garble,
                "blocks": blocks_out,
                "vector_tables": vector_tables,
                "source_method": "pymupdf_blocks",
            })

        return {
            "ok": True,
            "error_code": None,
            "error_message": None,
            "backend": "pymupdf",
            "total_pages": total_pages,
            "selected_pages": selected_pages,
            "pages": pages_out,
            "doc_metadata": {k: v for k, v in raw_meta.items() if v},
        }
    finally:
        doc.close()


def _extract_pdf_with_pdftotext_bbox(
    input_path: Path,
    page_spec: Optional[str],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Poppler CLI fallback using `pdftotext -bbox-layout`."""
    proc = subprocess.run(
        ["pdftotext", "-bbox-layout", str(input_path), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        code = "encrypted_pdf" if ("password" in err.lower() or "encrypt" in err.lower()) else "backend_failed"
        return {
            "ok": False,
            "error_code": code,
            "error_message": err or "pdftotext failed",
            "backend": "pdftotext_bbox",
            "total_pages": 0,
            "pages": [],
            "doc_metadata": {},
        }

    root = ET.fromstring(proc.stdout)
    # Handle optional XHTML namespace
    ns_match = re.match(r"\{([^}]+)\}", root.tag)
    ns = f"{{{ns_match.group(1)}}}" if ns_match else ""
    page_elems = root.findall(f".//{ns}page")
    total_pages = len(page_elems)
    selected_pages = parse_page_spec(page_spec, total_pages)
    selected_set = set(selected_pages)

    pages_out: List[Dict[str, Any]] = []
    for p_idx, pe in enumerate(page_elems, start=1):
        if p_idx not in selected_set:
            continue
        width = float(pe.attrib.get("width", 612.0))
        height = float(pe.attrib.get("height", 792.0))
        blocks_out: List[Dict[str, Any]] = []
        chunks: List[str] = []

        for b_idx, be in enumerate(pe.findall(f".//{ns}block")):
            b_bbox = [
                round(float(be.attrib.get("xMin", 0)), 2),
                round(float(be.attrib.get("yMin", 0)), 2),
                round(float(be.attrib.get("xMax", 0)), 2),
                round(float(be.attrib.get("yMax", 0)), 2),
            ]
            lines_out = []
            for le in be.findall(f"{ns}line"):
                l_bbox = [
                    round(float(le.attrib.get("xMin", b_bbox[0])), 2),
                    round(float(le.attrib.get("yMin", b_bbox[1])), 2),
                    round(float(le.attrib.get("xMax", b_bbox[2])), 2),
                    round(float(le.attrib.get("yMax", b_bbox[3])), 2),
                ]
                words = [we.text or "" for we in le.findall(f"{ns}word")]
                line_text, _ = normalize_ligatures_and_spaces(" ".join(words).strip(), config)
                if not line_text:
                    continue
                est_size = round(max(6.0, (l_bbox[3] - l_bbox[1]) * 0.85), 2)
                lines_out.append({
                    "text": line_text,
                    "rich_text": line_text,
                    "has_scripts": False,
                    "bbox": l_bbox,
                    "font_size": est_size,
                })
            if not lines_out:
                continue
            txt = "\n".join(l["text"] for l in lines_out)
            chunks.append(txt)
            garble = analyze_garble(txt, config)
            med_size = statistics.median([l["font_size"] for l in lines_out])
            blocks_out.append({
                "block_id": f"p{p_idx}_b{b_idx}",
                "page": p_idx,
                "bbox": b_bbox,
                "bbox_norm": _norm_bbox(b_bbox, width, height),
                "lines": lines_out,
                "text": txt,
                "rich_text": txt,
                "has_scripts": False,
                "font_size": round(med_size, 2),
                "is_bold": False,
                "is_italic": False,
                "fonts": [],
                "garble": garble,
                "source_method": "pdftotext_bbox",
                "confidence": 0.95 if not garble["is_garbled"] else 0.3,
            })

        full_text = "\n".join(chunks)
        p_garble = analyze_garble(full_text, config)
        non_ws = p_garble["non_ws_chars"]
        page_class = "scanned_no_text" if non_ws < 20 else ("garbled_font" if p_garble["is_garbled"] else "native_text")
        pages_out.append({
            "page": p_idx,
            "pdf_page_label": None,
            "width": round(width, 2),
            "height": round(height, 2),
            "page_class": page_class,
            "non_ws_chars": non_ws,
            "image_coverage": 0.0,
            "image_bboxes": [],
            "horizontal_rules": [],
            "garble": p_garble,
            "blocks": blocks_out,
            "vector_tables": [],
            "source_method": "pdftotext_bbox",
        })

    return {
        "ok": True,
        "error_code": None,
        "error_message": None,
        "backend": "pdftotext_bbox",
        "total_pages": total_pages,
        "selected_pages": selected_pages,
        "pages": pages_out,
        "doc_metadata": {},
    }


def _extract_pdf_with_pypdf(
    input_path: Path,
    page_spec: Optional[str],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Text-only Python fallback via pypdf/PyPDF2."""
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        from PyPDF2 import PdfReader  # type: ignore

    reader = PdfReader(str(input_path))
    if getattr(reader, "is_encrypted", False):
        try:
            res = reader.decrypt("")
            if not res:
                return {
                    "ok": False,
                    "error_code": "encrypted_pdf",
                    "error_message": "PDF is encrypted and requires a password.",
                    "backend": "pypdf",
                    "total_pages": len(reader.pages),
                    "pages": [],
                    "doc_metadata": {},
                }
        except Exception:
            return {
                "ok": False,
                "error_code": "encrypted_pdf",
                "error_message": "PDF is encrypted and could not be decrypted.",
                "backend": "pypdf",
                "total_pages": 0,
                "pages": [],
                "doc_metadata": {},
            }

    total_pages = len(reader.pages)
    selected_pages = parse_page_spec(page_spec, total_pages)
    pages_out: List[Dict[str, Any]] = []

    for page_num in selected_pages:
        page = reader.pages[page_num - 1]
        mb = page.mediabox
        width = float(mb.width) if mb else 612.0
        height = float(mb.height) if mb else 792.0
        raw_text = page.extract_text() or ""
        norm_text, _ = normalize_ligatures_and_spaces(raw_text, config)
        garble = analyze_garble(norm_text, config)

        blocks_out = []
        paras = [p.strip() for p in re.split(r"\n\s*\n", norm_text) if p.strip()]
        for b_idx, para in enumerate(paras):
            lines = [
                {"text": ln.strip(), "rich_text": ln.strip(), "has_scripts": False, "bbox": None, "font_size": 10.0}
                for ln in para.splitlines()
                if ln.strip()
            ]
            blocks_out.append({
                "block_id": f"p{page_num}_b{b_idx}",
                "page": page_num,
                "bbox": None,
                "bbox_norm": None,
                "lines": lines,
                "text": para,
                "rich_text": para,
                "has_scripts": False,
                "font_size": 10.0,
                "is_bold": False,
                "is_italic": False,
                "fonts": [],
                "garble": analyze_garble(para, config),
                "source_method": "pypdf_text_only",
                "confidence": 0.75 if not garble["is_garbled"] else 0.25,
            })

        non_ws = garble["non_ws_chars"]
        page_class = "scanned_no_text" if non_ws < 20 else ("garbled_font" if garble["is_garbled"] else "native_text")
        pages_out.append({
            "page": page_num,
            "pdf_page_label": None,
            "width": round(width, 2),
            "height": round(height, 2),
            "page_class": page_class,
            "non_ws_chars": non_ws,
            "image_coverage": 0.0,
            "image_bboxes": [],
            "horizontal_rules": [],
            "garble": garble,
            "blocks": blocks_out,
            "vector_tables": [],
            "source_method": "pypdf_text_only",
        })

    return {
        "ok": True,
        "error_code": None,
        "error_message": None,
        "backend": "pypdf",
        "total_pages": total_pages,
        "selected_pages": selected_pages,
        "pages": pages_out,
        "doc_metadata": {},
    }


def _unescape_pdf_literal(s: str) -> str:
    """Decode PDF parenthesized literal string escapes."""
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt in "01234567":
                oct_digits = s[i + 1:i + 4]
                m = re.match(r"[0-7]{1,3}", oct_digits)
                if m:
                    out.append(chr(int(m.group(0), 8)))
                    i += 1 + len(m.group(0))
                    continue
            escape_map = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
            out.append(escape_map.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _extract_text_ops_from_pdf_stream(stream_text: str) -> List[Tuple[float, float, str]]:
    """Parse minimal BT..ET text blocks with Tm/Td coordinates and Tj/TJ strings."""
    items: List[Tuple[float, float, str]] = []
    for bt_match in re.finditer(r"BT(.*?)ET", stream_text, flags=re.DOTALL):
        body = bt_match.group(1)
        x, y = 72.0, 720.0
        # Walk lines/tokens in order
        for token_match in re.finditer(
            r"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(?:Td|TD)"
            r"|-?\d+(?:\.\d+)?\s+-?\d+(?:\.\d+)?\s+-?\d+(?:\.\d+)?\s+-?\d+(?:\.\d+)?\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+Tm"
            r"|\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj"
            r"|\[(.*?)\]\s*TJ",
            body,
            flags=re.DOTALL,
        ):
            if token_match.group(1) is not None:
                x += float(token_match.group(1))
                y += float(token_match.group(2))
            elif token_match.group(3) is not None:
                x = float(token_match.group(3))
                y = float(token_match.group(4))
            elif token_match.group(5) is not None:
                txt = _unescape_pdf_literal(token_match.group(5))
                if txt.strip():
                    items.append((x, y, txt))
            elif token_match.group(6) is not None:
                arr_content = token_match.group(6)
                parts = []
                for lit in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)|(-?\d+(?:\.\d+)?)", arr_content):
                    if lit.group(1) is not None:
                        parts.append(_unescape_pdf_literal(lit.group(1)))
                    elif lit.group(2) is not None and float(lit.group(2)) <= -180.0:
                        parts.append(" ")
                joined = "".join(parts)
                if joined.strip():
                    items.append((x, y, joined))
    return items


def _extract_pdf_with_stdlib(
    input_path: Path,
    page_spec: Optional[str],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Pure-Python stdlib emergency PDF text-stream parser (zero third-party deps)."""
    raw_bytes = input_path.read_bytes()
    if not raw_bytes.startswith(b"%PDF-"):
        return {
            "ok": False,
            "error_code": "invalid_or_empty_input",
            "error_message": "File does not begin with valid %PDF- header.",
            "backend": "stdlib_pdf_stream",
            "total_pages": 0,
            "pages": [],
            "doc_metadata": {},
        }
    if b"/Encrypt" in raw_bytes:
        return {
            "ok": False,
            "error_code": "encrypted_pdf",
            "error_message": "PDF contains /Encrypt dictionary; encrypted PDFs cannot be decoded without password.",
            "backend": "stdlib_pdf_stream",
            "total_pages": 0,
            "pages": [],
            "doc_metadata": {},
        }

    # Parse MediaBox if present
    mb_match = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", raw_bytes)
    width = float(mb_match.group(3)) - float(mb_match.group(1)) if mb_match else 612.0
    height = float(mb_match.group(4)) - float(mb_match.group(2)) if mb_match else 792.0

    # Extract content streams in order; each text-bearing stream is treated as a page unit
    page_streams: List[List[Tuple[float, float, str]]] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.DOTALL):
        payload = m.group(1)
        # Check preceding dictionary for FlateDecode
        prefix = raw_bytes[max(0, m.start() - 250):m.start()]
        decoded: Optional[bytes] = None
        if b"/FlateDecode" in prefix:
            try:
                decoded = zlib.decompress(payload)
            except Exception:
                decoded = None
        else:
            decoded = payload
        if not decoded:
            continue
        text_stream = decoded.decode("latin-1", errors="replace")
        if "BT" in text_stream and ("Tj" in text_stream or "TJ" in text_stream):
            ops = _extract_text_ops_from_pdf_stream(text_stream)
            if ops:
                page_streams.append(ops)

    total_pages = max(1, len(page_streams))
    selected_pages = parse_page_spec(page_spec, total_pages)
    pages_out: List[Dict[str, Any]] = []

    for p_num in selected_pages:
        ops = page_streams[p_num - 1] if p_num - 1 < len(page_streams) else []
        blocks_out: List[Dict[str, Any]] = []
        chunks: List[str] = []
        for idx, (x, y_pdf, txt) in enumerate(ops):
            norm_t, _ = normalize_ligatures_and_spaces(txt, config)
            # Convert PDF bottom-left y to top-left y
            y_top = max(0.0, height - y_pdf)
            est_w = min(width - x - 20.0, max(20.0, len(norm_t) * 5.2))
            bbox = [round(x, 2), round(max(0.0, y_top - 10.0), 2), round(min(width, x + est_w), 2), round(min(height, y_top + 2.0), 2)]
            chunks.append(norm_t)
            garble = analyze_garble(norm_t, config)
            blocks_out.append({
                "block_id": f"p{p_num}_b{idx}",
                "page": p_num,
                "bbox": bbox,
                "bbox_norm": _norm_bbox(bbox, width, height),
                "lines": [{"text": norm_t, "rich_text": norm_t, "has_scripts": False, "bbox": bbox, "font_size": 10.0}],
                "text": norm_t,
                "rich_text": norm_t,
                "has_scripts": False,
                "font_size": 10.0,
                "is_bold": False,
                "is_italic": False,
                "fonts": [],
                "garble": garble,
                "source_method": "stdlib_pdf_stream",
                "confidence": 0.7 if not garble["is_garbled"] else 0.25,
            })

        full_text = "\n".join(chunks)
        p_garble = analyze_garble(full_text, config)
        non_ws = p_garble["non_ws_chars"]
        page_class = "scanned_no_text" if non_ws < 20 else ("garbled_font" if p_garble["is_garbled"] else "native_text")
        pages_out.append({
            "page": p_num,
            "pdf_page_label": None,
            "width": round(width, 2),
            "height": round(height, 2),
            "page_class": page_class,
            "non_ws_chars": non_ws,
            "image_coverage": 0.0,
            "image_bboxes": [],
            "horizontal_rules": [],
            "garble": p_garble,
            "blocks": blocks_out,
            "vector_tables": [],
            "source_method": "stdlib_pdf_stream",
        })

    return {
        "ok": True,
        "error_code": None,
        "error_message": None,
        "backend": "stdlib_pdf_stream",
        "total_pages": total_pages,
        "selected_pages": selected_pages,
        "pages": pages_out,
        "doc_metadata": {},
    }


def _extract_structured_text_or_json(
    input_path: Path,
    page_spec: Optional[str],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Ingest plain text, Markdown, or pre-structured JSON block fixtures cleanly."""
    text = input_path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return {
            "ok": False,
            "error_code": "invalid_or_empty_input",
            "error_message": "Input text/JSON file is empty.",
            "backend": "text_fixture",
            "total_pages": 0,
            "pages": [],
            "doc_metadata": {},
        }

    if input_path.suffix.lower() == ".json":
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("pages"), list):
            # Already in page-block fixture format
            total_pages = len(data["pages"])
            selected = set(parse_page_spec(page_spec, total_pages))
            pages_out = []
            for idx, p in enumerate(data["pages"], start=1):
                pnum = int(p.get("page", idx))
                if pnum not in selected:
                    continue
                w = float(p.get("width", 612.0))
                h = float(p.get("height", 792.0))
                blks = []
                chunks = []
                for b_idx, b in enumerate(p.get("blocks", [])):
                    bt, _ = normalize_ligatures_and_spaces(str(b.get("text", "")), config)
                    if not bt.strip():
                        continue
                    chunks.append(bt)
                    bbox = b.get("bbox")
                    garble = analyze_garble(bt, config)
                    lines = b.get("lines") or [
                        {"text": ln, "rich_text": ln, "has_scripts": False, "bbox": bbox, "font_size": float(b.get("font_size", 10.0))}
                        for ln in bt.splitlines() if ln.strip()
                    ]
                    blks.append({
                        "block_id": b.get("block_id", f"p{pnum}_b{b_idx}"),
                        "page": pnum,
                        "bbox": bbox,
                        "bbox_norm": _norm_bbox(bbox, w, h),
                        "lines": lines,
                        "text": bt,
                        "rich_text": b.get("rich_text", bt),
                        "has_scripts": bool(b.get("has_scripts", False)),
                        "font_size": float(b.get("font_size", 10.0)),
                        "is_bold": bool(b.get("is_bold", False)),
                        "is_italic": bool(b.get("is_italic", False)),
                        "fonts": b.get("fonts", []),
                        "garble": garble,
                        "source_method": b.get("source_method", "json_block_fixture"),
                        "confidence": float(b.get("confidence", 1.0)),
                    })
                p_garble = analyze_garble("\n".join(chunks), config)
                pages_out.append({
                    "page": pnum,
                    "pdf_page_label": p.get("pdf_page_label"),
                    "width": w,
                    "height": h,
                    "page_class": p.get("page_class", "garbled_font" if p_garble["is_garbled"] else "native_text"),
                    "non_ws_chars": p_garble["non_ws_chars"],
                    "image_coverage": float(p.get("image_coverage", 0.0)),
                    "image_bboxes": p.get("image_bboxes", []),
                    "horizontal_rules": p.get("horizontal_rules", []),
                    "garble": p_garble,
                    "blocks": blks,
                    "vector_tables": p.get("vector_tables", []),
                    "source_method": "json_block_fixture",
                })
            return {
                "ok": True,
                "error_code": None,
                "error_message": None,
                "backend": "json_block_fixture",
                "total_pages": total_pages,
                "selected_pages": sorted(selected),
                "pages": pages_out,
                "doc_metadata": data.get("doc_metadata", {}),
            }

    # Plain text / Markdown ingestion split by form-feed (\f) if present
    raw_pages = text.split("\f") if "\f" in text else [text]
    total_pages = len(raw_pages)
    selected = parse_page_spec(page_spec, total_pages)
    pages_out = []
    for pnum in selected:
        p_text, _ = normalize_ligatures_and_spaces(raw_pages[pnum - 1], config)
        garble = analyze_garble(p_text, config)
        paras = [p.strip() for p in re.split(r"\n\s*\n", p_text) if p.strip()]
        blks = []
        for b_idx, para in enumerate(paras):
            lines = [{"text": ln.strip(), "rich_text": ln.strip(), "has_scripts": False, "bbox": None, "font_size": 10.0} for ln in para.splitlines() if ln.strip()]
            blks.append({
                "block_id": f"p{pnum}_b{b_idx}",
                "page": pnum,
                "bbox": None,
                "bbox_norm": None,
                "lines": lines,
                "text": para,
                "rich_text": para,
                "has_scripts": False,
                "font_size": 10.0,
                "is_bold": False,
                "is_italic": False,
                "fonts": [],
                "garble": analyze_garble(para, config),
                "source_method": "plain_text",
                "confidence": 1.0 if not garble["is_garbled"] else 0.3,
            })
        pages_out.append({
            "page": pnum,
            "pdf_page_label": None,
            "width": 612.0,
            "height": 792.0,
            "page_class": "garbled_font" if garble["is_garbled"] else "native_text",
            "non_ws_chars": garble["non_ws_chars"],
            "image_coverage": 0.0,
            "image_bboxes": [],
            "horizontal_rules": [],
            "garble": garble,
            "blocks": blks,
            "vector_tables": [],
            "source_method": "plain_text",
        })
    return {
        "ok": True,
        "error_code": None,
        "error_message": None,
        "backend": "plain_text",
        "total_pages": total_pages,
        "selected_pages": selected,
        "pages": pages_out,
        "doc_metadata": {},
    }


def render_page_crop(
    input_path: str,
    page_num: int,
    out_path: str,
    bbox: Optional[List[float]] = None,
    dpi: int = 220,
) -> Dict[str, Any]:
    """Render a full page or bounding-box crop to PNG for visual/OCR inspection."""
    src = Path(input_path)
    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    caps = detect_capabilities()

    if caps["python_modules"]["fitz"]:
        import fitz  # type: ignore

        doc = fitz.open(str(src))
        try:
            if doc.needs_pass and not doc.authenticate(""):
                return {"ok": False, "error": "encrypted_pdf", "out_path": None}
            if page_num < 1 or page_num > len(doc):
                return {"ok": False, "error": f"page {page_num} out of range 1..{len(doc)}", "out_path": None}
            page = doc[page_num - 1]
            clip = fitz.Rect(*bbox) if bbox and len(bbox) == 4 else None
            pix = page.get_pixmap(dpi=dpi, clip=clip)
            pix.save(str(dst))
            return {
                "ok": True,
                "out_path": str(dst),
                "width_px": pix.width,
                "height_px": pix.height,
                "dpi": dpi,
                "method": "pymupdf_pixmap",
            }
        finally:
            doc.close()

    if caps["cli_binaries"]["pdftoppm"]:
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td) / "page"
            proc = subprocess.run(
                ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page_num), "-l", str(page_num), str(src), str(prefix)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode != 0:
                return {"ok": False, "error": proc.stderr.strip() or "pdftoppm failed", "out_path": None}
            rendered = sorted(Path(td).glob("page*.png"))
            if not rendered:
                return {"ok": False, "error": "pdftoppm produced no image", "out_path": None}
            shutil.copyfile(rendered[0], dst)
            return {"ok": True, "out_path": str(dst), "dpi": dpi, "method": "pdftoppm"}

    return {"ok": False, "error": "No PDF renderer (fitz or pdftoppm) available.", "out_path": None}


def run_ocr_on_page(
    input_path: Path,
    page_num: int,
    page_width: float,
    page_height: float,
    config: Dict[str, Any],
    dpi: int = 240,
    lang: str = "eng",
) -> Dict[str, Any]:
    """Run tesseract TSV OCR on a rasterized PDF page with confidence tracking."""
    caps = detect_capabilities()
    if not caps["can_run_ocr"]:
        return {"ok": False, "reason": "ocr_unavailable", "blocks": [], "mean_confidence": 0.0}

    with tempfile.TemporaryDirectory() as td:
        img_path = Path(td) / f"page_{page_num}.png"
        render_res = render_page_crop(str(input_path), page_num, str(img_path), dpi=dpi)
        if not render_res.get("ok"):
            return {"ok": False, "reason": render_res.get("error", "render_failed"), "blocks": [], "mean_confidence": 0.0}

        # Optional PIL grayscale + autocontrast preprocessing
        img_w_px = render_res.get("width_px") or int(page_width * dpi / 72.0)
        img_h_px = render_res.get("height_px") or int(page_height * dpi / 72.0)
        if caps["python_modules"]["PIL"]:
            try:
                from PIL import Image, ImageOps  # type: ignore

                with Image.open(img_path) as im:
                    img_w_px, img_h_px = im.size
                    gray = ImageOps.autocontrast(im.convert("L"))
                    gray.save(img_path)
            except Exception:
                pass

        # Choose available tesseract languages gracefully
        proc = subprocess.run(
            ["tesseract", str(img_path), "stdout", "-l", lang, "--psm", "6", "tsv"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if proc.returncode != 0:
            return {"ok": False, "reason": proc.stderr.strip() or "tesseract_failed", "blocks": [], "mean_confidence": 0.0}

        scale_x = page_width / max(1, img_w_px)
        scale_y = page_height / max(1, img_h_px)
        # Group TSV rows by (block_num, par_num, line_num)
        grouped: Dict[Tuple[int, int], Dict[int, List[Dict[str, Any]]]] = {}
        confs: List[float] = []
        rows = proc.stdout.splitlines()
        for row in rows[1:]:
            cols = row.split("\t")
            if len(cols) < 12:
                continue
            word = cols[11].strip()
            if not word:
                continue
            try:
                conf = float(cols[10])
                b_num = int(cols[2])
                p_num = int(cols[3])
                l_num = int(cols[4])
                left = float(cols[6]) * scale_x
                top = float(cols[7]) * scale_y
                w = float(cols[8]) * scale_x
                h = float(cols[9]) * scale_y
            except ValueError:
                continue
            if conf >= 0:
                confs.append(conf)
            grouped.setdefault((b_num, p_num), {}).setdefault(l_num, []).append({
                "word": word,
                "conf": max(0.0, conf),
                "bbox": [round(left, 2), round(top, 2), round(left + w, 2), round(top + h, 2)],
            })

        blocks_out: List[Dict[str, Any]] = []
        for idx, ((b_num, p_num), lines_map) in enumerate(sorted(grouped.items())):
            lines_out = []
            block_confs = []
            all_x0, all_y0, all_x1, all_y1 = [], [], [], []
            for l_num in sorted(lines_map.keys()):
                words = lines_map[l_num]
                l_text = " ".join(w["word"] for w in words)
                l_bbox = [
                    min(w["bbox"][0] for w in words),
                    min(w["bbox"][1] for w in words),
                    max(w["bbox"][2] for w in words),
                    max(w["bbox"][3] for w in words),
                ]
                all_x0.append(l_bbox[0]); all_y0.append(l_bbox[1])
                all_x1.append(l_bbox[2]); all_y1.append(l_bbox[3])
                block_confs.extend(w["conf"] for w in words)
                lines_out.append({
                    "text": l_text,
                    "rich_text": l_text,
                    "has_scripts": False,
                    "bbox": [round(v, 2) for v in l_bbox],
                    "font_size": round(max(6.0, (l_bbox[3] - l_bbox[1]) * 0.85), 2),
                })
            if not lines_out:
                continue
            b_bbox = [round(min(all_x0), 2), round(min(all_y0), 2), round(max(all_x1), 2), round(max(all_y1), 2)]
            b_text = "\n".join(l["text"] for l in lines_out)
            mean_c = (sum(block_confs) / len(block_confs)) if block_confs else 0.0
            blocks_out.append({
                "block_id": f"p{page_num}_ocr{idx}",
                "page": page_num,
                "bbox": b_bbox,
                "bbox_norm": _norm_bbox(b_bbox, page_width, page_height),
                "lines": lines_out,
                "text": b_text,
                "rich_text": b_text,
                "has_scripts": False,
                "font_size": round(statistics.median([l["font_size"] for l in lines_out]), 2),
                "is_bold": False,
                "is_italic": False,
                "fonts": [],
                "garble": analyze_garble(b_text, config),
                "source_method": "tesseract_ocr",
                "confidence": round(max(0.0, min(1.0, mean_c / 100.0)), 3),
                "ocr_mean_confidence": round(mean_c, 2),
            })

        overall_conf = round((sum(confs) / len(confs)), 2) if confs else 0.0
        return {
            "ok": True,
            "reason": None,
            "blocks": blocks_out,
            "mean_confidence": overall_conf,
        }


def extract_document_raw(
    input_path: str,
    page_spec: Optional[str] = None,
    prefer_backend: str = "auto",
    enable_ocr: bool = True,
    render_flagged_dir: Optional[str] = None,
    dpi: int = 220,
) -> Dict[str, Any]:
    """Unified entry point: validate file, run best available backend, trigger OCR/crops on flagged pages."""
    config = load_symbol_config()
    caps = detect_capabilities()
    path = Path(input_path)

    if not path.exists() or not path.is_file():
        return {
            "ok": False,
            "error_code": "invalid_or_empty_input",
            "error_message": f"Input file does not exist: {input_path}",
            "backend": "none",
            "capabilities": caps,
            "total_pages": 0,
            "pages": [],
            "uncertainty": [{
                "code": "invalid_or_empty_input",
                "severity": "error",
                "page": None,
                "bbox": None,
                "region_id": None,
                "message": f"Input file not found: {input_path}",
                "human_takeover": "Verify the file path declared in /input/case.json.",
                "crop_path": None,
            }],
            "doc_metadata": {},
        }

    file_size = path.stat().st_size
    if file_size == 0:
        return {
            "ok": False,
            "error_code": "invalid_or_empty_input",
            "error_message": f"Input file is empty (0 bytes): {input_path}",
            "backend": "none",
            "capabilities": caps,
            "total_pages": 0,
            "pages": [],
            "uncertainty": [{
                "code": "invalid_or_empty_input",
                "severity": "error",
                "page": None,
                "bbox": None,
                "region_id": None,
                "message": "Input file is 0 bytes and contains no parseable content.",
                "human_takeover": "Provide a non-empty PDF or text document.",
                "crop_path": None,
            }],
            "doc_metadata": {},
        }

    header = path.read_bytes()[:8]
    is_pdf = path.suffix.lower() == ".pdf" or header.startswith(b"%PDF-")

    if not is_pdf:
        res = _extract_structured_text_or_json(path, page_spec, config)
        res["capabilities"] = caps
        res["uncertainty"] = []
        if not res["ok"]:
            res["uncertainty"].append({
                "code": res.get("error_code") or "invalid_or_empty_input",
                "severity": "error",
                "page": None,
                "bbox": None,
                "region_id": None,
                "message": res.get("error_message") or "Could not parse non-PDF input.",
                "human_takeover": "Check input encoding and format.",
                "crop_path": None,
            })
        return res

    # Validate PDF magic header early so malformed .pdf files fail cleanly
    if not header.startswith(b"%PDF-"):
        return {
            "ok": False,
            "error_code": "invalid_or_empty_input",
            "error_message": "File has .pdf extension but lacks valid %PDF- magic bytes.",
            "backend": "none",
            "capabilities": caps,
            "total_pages": 0,
            "pages": [],
            "uncertainty": [{
                "code": "invalid_or_empty_input",
                "severity": "error",
                "page": None,
                "bbox": None,
                "region_id": None,
                "message": "Malformed or corrupted PDF file (missing %PDF- header).",
                "human_takeover": "Verify whether the input file was truncated or misnamed.",
                "crop_path": None,
            }],
            "doc_metadata": {},
        }

    # Backend cascade
    order: List[str]
    if prefer_backend == "stdlib":
        order = ["stdlib"]
    elif prefer_backend == "pypdf":
        order = ["pypdf", "stdlib"]
    elif prefer_backend == "pdftotext":
        order = ["pdftotext", "pymupdf", "pypdf", "stdlib"]
    elif prefer_backend == "pymupdf":
        order = ["pymupdf", "pdftotext", "pypdf", "stdlib"]
    else:
        order = ["pymupdf", "pdftotext", "pypdf", "stdlib"]

    res: Optional[Dict[str, Any]] = None
    last_err = None
    for candidate in order:
        try:
            if candidate == "pymupdf" and caps["python_modules"]["fitz"]:
                res = _extract_pdf_with_fitz(path, page_spec, config)
            elif candidate == "pdftotext" and caps["cli_binaries"]["pdftotext"]:
                res = _extract_pdf_with_pdftotext_bbox(path, page_spec, config)
            elif candidate == "pypdf" and (caps["python_modules"]["pypdf"] or caps["python_modules"]["PyPDF2"]):
                res = _extract_pdf_with_pypdf(path, page_spec, config)
            elif candidate == "stdlib":
                res = _extract_pdf_with_stdlib(path, page_spec, config)
            else:
                continue

            if res.get("ok") or res.get("error_code") == "encrypted_pdf":
                break
            last_err = res.get("error_message")
        except Exception as exc:
            last_err = f"{candidate}: {exc}"
            res = None

    if res is None:
        return {
            "ok": False,
            "error_code": "invalid_or_empty_input",
            "error_message": f"All PDF extraction backends failed. Last error: {last_err}",
            "backend": "none",
            "capabilities": caps,
            "total_pages": 0,
            "pages": [],
            "uncertainty": [{
                "code": "invalid_or_empty_input",
                "severity": "error",
                "page": None,
                "bbox": None,
                "region_id": None,
                "message": f"All PDF backends failed: {last_err}",
                "human_takeover": "Inspect raw PDF integrity or install PyMuPDF/poppler.",
                "crop_path": None,
            }],
            "doc_metadata": {},
        }

    uncertainty: List[Dict[str, Any]] = []
    if not res.get("ok"):
        code = res.get("error_code") or "invalid_or_empty_input"
        uncertainty.append({
            "code": code,
            "severity": "error",
            "page": None,
            "bbox": None,
            "region_id": None,
            "message": res.get("error_message") or "PDF extraction failed.",
            "human_takeover": (
                "Supply the PDF decryption password or an unlocked copy."
                if code == "encrypted_pdf"
                else "Inspect the PDF file for structural corruption."
            ),
            "crop_path": None,
        })
        res["capabilities"] = caps
        res["uncertainty"] = uncertainty
        return res

    # Record backend geometry limitation honestly
    if res["backend"] in ("pypdf", "stdlib_pdf_stream"):
        uncertainty.append({
            "code": "degraded_backend_no_bbox",
            "severity": "warning",
            "page": None,
            "bbox": None,
            "region_id": None,
            "message": (
                f"Document parsed via fallback backend '{res['backend']}'. "
                "Exact span bounding boxes, font styles, and vector table grids may be unavailable or approximate."
            ),
            "human_takeover": "Install PyMuPDF (fitz) or poppler (pdftotext -bbox-layout) for full geometric provenance.",
            "crop_path": None,
        })

    if page_spec and len(res.get("selected_pages", [])) < res.get("total_pages", 0):
        uncertainty.append({
            "code": "partial_page_range",
            "severity": "info",
            "page": None,
            "bbox": None,
            "region_id": None,
            "message": f"Only subset of pages parsed ({len(res['selected_pages'])}/{res['total_pages']}): {page_spec}.",
            "human_takeover": "Re-run without --pages restriction for full document coverage.",
            "crop_path": None,
        })

    low_ocr_thresh = float(config.get("garble_rules", {}).get("low_ocr_confidence_threshold", 70.0))

    # Per-page OCR fallback and flagged-page crop rendering
    for page in res.get("pages", []):
        pnum = page["page"]
        pclass = page["page_class"]
        if pclass in ("scanned_no_text", "garbled_font"):
            crop_saved: Optional[str] = None
            if render_flagged_dir and caps["can_render_crops"]:
                crop_file = str(Path(render_flagged_dir) / f"page_{pnum:03d}_{pclass}.png")
                r_res = render_page_crop(str(path), pnum, crop_file, dpi=dpi)
                if r_res.get("ok"):
                    crop_saved = r_res["out_path"]

            if enable_ocr and caps["can_run_ocr"]:
                ocr_res = run_ocr_on_page(path, pnum, page["width"], page["height"], config, dpi=max(220, dpi))
                if ocr_res.get("ok") and ocr_res.get("blocks"):
                    page["ocr_fallback_used"] = True
                    page["ocr_mean_confidence"] = ocr_res["mean_confidence"]
                    if pclass == "scanned_no_text":
                        page["blocks"] = ocr_res["blocks"]
                        page["source_method"] = "tesseract_ocr"
                        page["non_ws_chars"] = sum(b["garble"]["non_ws_chars"] for b in ocr_res["blocks"])
                    else:
                        # Keep native text and store OCR alternative blocks for verification
                        page["ocr_alternate_blocks"] = ocr_res["blocks"]
                    if ocr_res["mean_confidence"] < low_ocr_thresh:
                        uncertainty.append({
                            "code": "ocr_low_confidence",
                            "severity": "warning",
                            "page": pnum,
                            "bbox": [0.0, 0.0, page["width"], page["height"]],
                            "region_id": f"page_{pnum}",
                            "message": f"Page {pnum} OCR mean confidence is {ocr_res['mean_confidence']}% (< {low_ocr_thresh}%).",
                            "human_takeover": "Visually verify OCR text on this page against rendered PNG crop.",
                            "crop_path": crop_saved,
                        })
                    continue

            # OCR not run or unavailable: log honest uncertainty
            if pclass == "scanned_no_text":
                uncertainty.append({
                    "code": "scanned_no_text_layer",
                    "severity": "error",
                    "page": pnum,
                    "bbox": [0.0, 0.0, page["width"], page["height"]],
                    "region_id": f"page_{pnum}",
                    "message": (
                        f"Page {pnum} appears scanned (only {page['non_ws_chars']} text chars, "
                        f"image coverage {page['image_coverage']:.2f}). "
                        + ("OCR engine (tesseract) is unavailable in this environment." if not caps["can_run_ocr"] else "OCR was disabled or returned no text.")
                    ),
                    "human_takeover": "Run tesseract/vision OCR on the rendered page image or inspect visually.",
                    "crop_path": crop_saved,
                })
                if enable_ocr and not caps["can_run_ocr"]:
                    uncertainty.append({
                        "code": "ocr_unavailable",
                        "severity": "warning",
                        "page": pnum,
                        "bbox": None,
                        "region_id": f"page_{pnum}",
                        "message": "tesseract CLI is not installed; scanned page could not be OCR-transcribed automatically.",
                        "human_takeover": "Install tesseract-ocr or inspect the rendered PNG image directly.",
                        "crop_path": crop_saved,
                    })
            elif pclass == "garbled_font":
                g = page["garble"]
                uncertainty.append({
                    "code": "cid_garbled_font",
                    "severity": "warning",
                    "page": pnum,
                    "bbox": [0.0, 0.0, page["width"], page["height"]],
                    "region_id": f"page_{pnum}",
                    "message": (
                        f"Page {pnum} has garbled/unmapped glyphs (CID={g['cid_count']}, "
                        f"PUA={g['pua_count']}, U+FFFD={g['replacement_count']}, ratio={g['garble_ratio']:.3f})."
                    ),
                    "human_takeover": "Render page crop and verify garbled words/symbols visually or via OCR.",
                    "crop_path": crop_saved,
                })

    res["capabilities"] = caps
    res["uncertainty"] = uncertainty
    return res


def triage_document(input_path: str, page_spec: Optional[str] = None) -> Dict[str, Any]:
    """Fast document triage summary without running OCR."""
    raw = extract_document_raw(input_path, page_spec=page_spec, enable_ocr=False)
    pages_summary = []
    class_counts: Dict[str, int] = {}
    for p in raw.get("pages", []):
        pc = p["page_class"]
        class_counts[pc] = class_counts.get(pc, 0) + 1
        pages_summary.append({
            "page": p["page"],
            "pdf_page_label": p.get("pdf_page_label"),
            "size_pt": [p["width"], p["height"]],
            "page_class": pc,
            "non_ws_chars": p["non_ws_chars"],
            "block_count": len(p.get("blocks", [])),
            "vector_table_count": len(p.get("vector_tables", [])),
            "image_count": len(p.get("image_bboxes", [])),
            "image_coverage": p["image_coverage"],
            "garble_ratio": p["garble"]["garble_ratio"],
            "cid_count": p["garble"]["cid_count"],
        })
    return {
        "ok": raw["ok"],
        "input_path": str(input_path),
        "backend": raw.get("backend"),
        "error_code": raw.get("error_code"),
        "error_message": raw.get("error_message"),
        "total_pages": raw.get("total_pages", 0),
        "page_class_counts": class_counts,
        "capabilities": raw.get("capabilities", detect_capabilities()),
        "doc_metadata": raw.get("doc_metadata", {}),
        "pages": pages_summary,
        "initial_uncertainty": raw.get("uncertainty", []),
    }
