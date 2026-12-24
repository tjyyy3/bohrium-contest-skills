"""Stage 1: Case inspection, multi-format ingestion, cross-page stitching, and semantic segmentation."""

from __future__ import annotations

import argparse
import collections
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from common import (
    detect_language_profile,
    extract_protected_inventory,
    mask_protected_tokens,
    read_json_utf8,
    read_text_utf8,
    split_sentences,
    write_json_utf8,
)

SUPPORTED_TEXT_EXTS = {".md", ".markdown", ".txt", ".tex", ".latex", ".rst", ".csv", ".tsv"}
SUPPORTED_DOC_EXTS = SUPPORTED_TEXT_EXTS | {".pdf", ".json"}

HEADING_MD_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
HEADING_TEX_RE = re.compile(r"^\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\{(.+?)\}")
HEADING_NUM_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+)*\.?|[IVXLCDM]+\.)\s+[A-Z][^\n]{1,120}|"
    r"(?:Abstract|Introduction|Background|Related Work|Methods?|Materials and Methods|"
    r"Experimental(?: Section)?|Results?|Results and Discussion|Discussion|Conclusion(?:s)?|"
    r"Acknowledgments?|Acknowledgements?|References|Appendix|Supplementary Information|"
    r"摘要|引言|绪论|方法|实验部分|结果与讨论|结果|讨论|结论|致谢|参考文献))\s*$",
    re.IGNORECASE,
)
FIG_CAPTION_RE = re.compile(
    r"^(?:(?:Extended\s+Data\s+|Supplementary\s+)?(?:Fig\.?|Figure)\s*[S]?\d+[A-Za-z]?|图\s*[S]?\d+)\s*[:.\-–—\s]",
    re.IGNORECASE,
)
TAB_CAPTION_RE = re.compile(
    r"^(?:(?:Extended\s+Data\s+|Supplementary\s+)?(?:Table|Tab\.?)\s*[S]?\d+[A-Za-z]?|表\s*[S]?\d+)\s*[:.\-–—\s]",
    re.IGNORECASE,
)
REF_ITEM_RE = re.compile(r"^(?:\[\d+\]|\d+\.\s+[A-Z][A-Za-z\-]+,\s)")
CID_ARTIFACT_RE = re.compile(r"\(cid:\d+\)")
SENTENCE_END_RE = re.compile(r"[.?!。？！:;；\]\)”’\"']\s*$")


def inspect_case(input_dir: str | Path) -> dict[str, Any]:
    """Inspect Harbor /input directory, case.json, task.md, and all attached source files."""
    base = Path(input_dir)
    result: dict[str, Any] = {
        "input_dir": str(base),
        "exists": base.exists(),
        "case_id": None,
        "case_json_path": None,
        "task_md_path": None,
        "output_contract": {},
        "case_glossary": [],
        "candidate_source_files": [],
        "all_files": [],
        "warnings": [],
    }
    if not base.exists():
        result["warnings"].append(f"Input directory does not exist: {base}")
        return result

    all_files = sorted(p for p in base.rglob("*") if p.is_file())
    result["all_files"] = [str(p.relative_to(base)).replace("\\", "/") for p in all_files]

    case_json_path = base / "case.json"
    if case_json_path.exists():
        result["case_json_path"] = str(case_json_path)
        try:
            case_data = read_json_utf8(case_json_path)
            if isinstance(case_data, dict):
                result["case_id"] = case_data.get("case_id") or case_data.get("id")
                result["output_contract"] = case_data.get("output_contract") or {}
                result["case_metadata_keys"] = sorted(case_data.keys())
                # Extract any explicit glossary supplied in case.json
                for gkey in ("glossary", "terminology", "terms", "term_table"):
                    if isinstance(case_data.get(gkey), list):
                        result["case_glossary"] = case_data[gkey]
                        break
                    if isinstance(case_data.get(gkey), dict):
                        result["case_glossary"] = [
                            {"source_term": k, "target_term": str(v), "priority": "case", "status": "locked"}
                            for k, v in case_data[gkey].items()
                        ]
                        break
        except Exception as exc:
            result["warnings"].append(f"Failed to parse case.json: {exc}")

    task_md_path = base / "task.md"
    if task_md_path.exists():
        result["task_md_path"] = str(task_md_path)
        result["task_md_chars"] = len(read_text_utf8(task_md_path))

    for p in all_files:
        if p.name in {"case.json", "task.md"}:
            continue
        if p.suffix.lower() in SUPPORTED_DOC_EXTS:
            result["candidate_source_files"].append(
                {
                    "path": str(p),
                    "relative_path": str(p.relative_to(base)).replace("\\", "/"),
                    "ext": p.suffix.lower(),
                    "size_bytes": p.stat().st_size,
                }
            )
    if not result["candidate_source_files"]:
        result["warnings"].append("No separate source document files found besides case.json/task.md; check if source text is embedded in case.json or task.md.")
    return result


def _assess_page_text_quality(text: str) -> dict[str, Any]:
    """Assess whether an extracted PDF page has a usable text layer or requires OCR."""
    stripped = text.strip()
    total_chars = len(stripped)
    cid_count = len(CID_ARTIFACT_RE.findall(stripped))
    replacement_count = stripped.count("\ufffd")
    meaningful_chars = len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]", stripped))
    garbled_ratio = (cid_count * 6 + replacement_count) / max(total_chars, 1)
    needs_ocr = meaningful_chars < 40 or garbled_ratio > 0.15
    return {
        "total_chars": total_chars,
        "meaningful_chars": meaningful_chars,
        "cid_artifacts": cid_count,
        "replacement_chars": replacement_count,
        "garbled_ratio": round(garbled_ratio, 4),
        "needs_ocr": needs_ocr,
    }


def _try_ocr_pdf_page(pdf_path: Path, page_number_1based: int) -> tuple[str | None, str]:
    """Render a single PDF page via pdftoppm and run tesseract if available in runtime."""
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm or not tesseract:
        return None, "ocr_tools_unavailable"
    with tempfile.TemporaryDirectory() as tmpdir:
        prefix = Path(tmpdir) / "page"
        try:
            subprocess.run(
                [pdftoppm, "-png", "-r", "250", "-f", str(page_number_1based), "-l", str(page_number_1based), str(pdf_path), str(prefix)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            pngs = sorted(Path(tmpdir).glob("page*.png"))
            if not pngs:
                return None, "ocr_render_produced_no_image"
            # Try eng+chi_sim first, fall back to eng
            for lang in ("eng+chi_sim", "eng"):
                proc = subprocess.run(
                    [tesseract, str(pngs[0]), "stdout", "-l", lang],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=90,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip(), f"tesseract_{lang}"
            return None, "ocr_empty_output"
        except Exception as exc:
            return None, f"ocr_error:{exc}"


def _extract_pdf_pages(pdf_path: Path) -> dict[str, Any]:
    """Multi-tier PDF extraction with two-column sorting and automatic OCR fallback."""
    pages_raw: list[dict[str, Any]] = []
    method = "none"
    warnings: list[str] = []

    # Tier 1: PyMuPDF (fitz) with two-column reading order heuristic
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        method = "pymupdf_column_sorted"
        for idx, page in enumerate(doc, start=1):
            width = float(page.rect.width or 600.0)
            mid_x = width * 0.5
            blocks = page.get_text("blocks")
            # Separate spanning header/footer blocks from left/right column blocks
            left_col: list[tuple[float, float, str]] = []
            right_col: list[tuple[float, float, str]] = []
            full_width: list[tuple[float, float, str]] = []
            for b in blocks:
                x0, y0, x1, y1, btext = b[0], b[1], b[2], b[3], b[4]
                if not isinstance(btext, str) or not btext.strip():
                    continue
                if (x1 - x0) > width * 0.62:
                    full_width.append((y0, x0, btext.strip()))
                elif x0 < mid_x:
                    left_col.append((y0, x0, btext.strip()))
                else:
                    right_col.append((y0, x0, btext.strip()))
            is_two_col = len(left_col) >= 2 and len(right_col) >= 2
            if is_two_col:
                # Top full-width (title/abstract) before columns, bottom full-width after
                top_full = sorted((b for b in full_width if b[0] < page.rect.height * 0.35), key=lambda t: (t[0], t[1]))
                bot_full = sorted((b for b in full_width if b[0] >= page.rect.height * 0.35), key=lambda t: (t[0], t[1]))
                ordered = top_full + sorted(left_col, key=lambda t: (t[0], t[1])) + sorted(right_col, key=lambda t: (t[0], t[1])) + bot_full
                text = "\n\n".join(item[2] for item in ordered)
            else:
                ordered = sorted(full_width + left_col + right_col, key=lambda t: (t[0], t[1]))
                text = "\n\n".join(item[2] for item in ordered)
            pages_raw.append({"page": idx, "text": text, "two_column_detected": is_two_col, "extraction_method": method})
        doc.close()
    except Exception:
        pages_raw = []

    # Tier 2: pypdf / PyPDF2
    if not pages_raw:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(pdf_path))
                method = mod_name
                for idx, page in enumerate(reader.pages, start=1):
                    text = page.extract_text() or ""
                    pages_raw.append({"page": idx, "text": text, "two_column_detected": False, "extraction_method": method})
                break
            except Exception:
                pages_raw = []

    # Tier 3: pdftotext CLI
    if not pages_raw:
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            try:
                proc = subprocess.run(
                    [pdftotext, str(pdf_path), "-"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                )
                if proc.returncode == 0:
                    method = "pdftotext"
                    split_pages = proc.stdout.split("\f")
                    if split_pages and not split_pages[-1].strip():
                        split_pages = split_pages[:-1]
                    for idx, ptext in enumerate(split_pages, start=1):
                        pages_raw.append({"page": idx, "text": ptext, "two_column_detected": False, "extraction_method": method})
            except Exception as exc:
                warnings.append(f"pdftotext failed: {exc}")

    if not pages_raw:
        warnings.append("No PDF text extractor succeeded (pymupdf/pypdf/pdftotext unavailable or PDF corrupted).")
        return {
            "path": str(pdf_path),
            "format": "pdf",
            "extraction_method": "failed",
            "pages": [],
            "ocr_pages": [],
            "unreadable_pages": [],
            "warnings": warnings,
        }

    # Evaluate per-page text quality & run OCR fallback on scanned/garbled pages
    ocr_pages: list[int] = []
    unreadable_pages: list[int] = []
    for p in pages_raw:
        q = _assess_page_text_quality(p["text"])
        p["quality"] = q
        if q["needs_ocr"]:
            ocr_text, ocr_status = _try_ocr_pdf_page(pdf_path, p["page"])
            if ocr_text:
                p["text"] = ocr_text
                p["extraction_method"] = f"ocr:{ocr_status}"
                p["ocr_used"] = True
                ocr_pages.append(p["page"])
                warnings.append(f"Page {p['page']} had missing/garbled text layer; extracted via {ocr_status} (mark [OCR_LOW_CONF]).")
            else:
                p["ocr_used"] = False
                p["unreadable"] = True
                unreadable_pages.append(p["page"])
                warnings.append(f"Page {p['page']} lacks a readable text layer and OCR failed ({ocr_status}).")
        else:
            p["ocr_used"] = False
            p["unreadable"] = False

    return {
        "path": str(pdf_path),
        "format": "pdf",
        "extraction_method": method,
        "pages": pages_raw,
        "ocr_pages": ocr_pages,
        "unreadable_pages": unreadable_pages,
        "warnings": warnings,
    }


def extract_document(path: str | Path) -> dict[str, Any]:
    """Read a supported source file (PDF, Markdown, TXT, LaTeX, JSON, CSV/TSV) into page-level blocks."""
    p = Path(path)
    if not p.exists():
        return {
            "path": str(p),
            "format": "missing",
            "extraction_method": "none",
            "pages": [],
            "ocr_pages": [],
            "unreadable_pages": [],
            "warnings": [f"Source file does not exist: {p}"],
        }
    ext = p.suffix.lower()
    if ext == ".pdf":
        return _extract_pdf_pages(p)

    try:
        raw_text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw_text = p.read_text(encoding="utf-8", errors="replace")
        warnings = ["File contained invalid UTF-8 bytes replaced with U+FFFD; inspect for [SOURCE_TRUNCATED]."]
    else:
        warnings = []

    if not raw_text.strip():
        return {
            "path": str(p),
            "format": ext.lstrip(".") or "text",
            "extraction_method": "utf8_text",
            "pages": [],
            "ocr_pages": [],
            "unreadable_pages": [],
            "warnings": warnings + ["Source file is empty."],
        }

    # Support explicit page breaks (\f or <!-- PAGE N -->) in text/markdown inputs
    if "\f" in raw_text:
        raw_pages = raw_text.split("\f")
    elif re.search(r"<!--\s*PAGE\s+\d+\s*-->", raw_text, re.IGNORECASE):
        raw_pages = [chunk for chunk in re.split(r"<!--\s*PAGE\s+\d+\s*-->", raw_text, flags=re.IGNORECASE) if chunk.strip()]
    else:
        raw_pages = [raw_text]

    pages = []
    for idx, ptext in enumerate(raw_pages, start=1):
        pages.append(
            {
                "page": idx,
                "text": ptext,
                "two_column_detected": False,
                "extraction_method": "utf8_text",
                "ocr_used": False,
                "unreadable": False,
                "quality": _assess_page_text_quality(ptext),
            }
        )
    return {
        "path": str(p),
        "format": ext.lstrip(".") or "text",
        "extraction_method": "utf8_text",
        "pages": pages,
        "ocr_pages": [],
        "unreadable_pages": [],
        "warnings": warnings,
    }


def _dehyphenate_text(text: str) -> str:
    """Fix line-wrap hyphenation (e.g. 'electro-\\nchemical' -> 'electrochemical') without touching bullet lists."""
    return re.sub(r"([A-Za-z]{2,})-\n([a-z]{2,})", r"\1\2", text)


def _filter_running_headers_footers(pages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Detect and strip repeating running headers/footers across >=3 pages and standalone page numbers."""
    filtered_artifacts: list[dict[str, Any]] = []
    if len(pages) < 2:
        return pages, filtered_artifacts

    first_lines = collections.Counter()
    last_lines = collections.Counter()
    for p in pages:
        lines = [ln.strip() for ln in p["text"].splitlines() if ln.strip()]
        if lines:
            first_lines[lines[0]] += 1
            last_lines[lines[-1]] += 1

    threshold = 3 if len(pages) >= 3 else 999
    repeating_headers = {line for line, cnt in first_lines.items() if cnt >= threshold and len(line) <= 100}
    repeating_footers = {line for line, cnt in last_lines.items() if cnt >= threshold and len(line) <= 100}

    cleaned_pages = []
    for p in pages:
        lines = p["text"].splitlines()
        new_lines = []
        for idx, line in enumerate(lines):
            s = line.strip()
            if idx == 0 and s in repeating_headers:
                filtered_artifacts.append({"page": p["page"], "kind": "running_header", "text": s})
                continue
            if idx == len(lines) - 1 and s in repeating_footers:
                filtered_artifacts.append({"page": p["page"], "kind": "running_footer", "text": s})
                continue
            if re.match(r"^(?:Page\s+)?\d{1,4}(?:\s*/\s*\d{1,4})?$", s, re.IGNORECASE) and (idx == 0 or idx == len(lines) - 1):
                filtered_artifacts.append({"page": p["page"], "kind": "page_number", "text": s})
                continue
            new_lines.append(line)
        cp = dict(p)
        cp["text"] = "\n".join(new_lines)
        cleaned_pages.append(cp)
    return cleaned_pages, filtered_artifacts


def _classify_block(text: str, is_first_block: bool, in_references: bool) -> tuple[str, int | None]:
    """Classify a text block into canonical academic block types."""
    s = text.strip()
    if not s:
        return "empty", None
    m_md = HEADING_MD_RE.match(s)
    if m_md and "\n" not in s:
        level = len(m_md.group(1))
        if level == 1 and is_first_block:
            return "title", 1
        return "heading", level
    m_tex = HEADING_TEX_RE.match(s)
    if m_tex and "\n" not in s:
        return "heading", 2
    if s.startswith("\\title{"):
        return "title", 1
    if FIG_CAPTION_RE.match(s):
        return "figure_caption", None
    if TAB_CAPTION_RE.match(s):
        return "table_caption", None
    if s.startswith("|") and "\n|" in s:
        return "table", None
    if (
        (s.startswith("$$") and s.endswith("$$"))
        or (s.startswith("\\[") and s.endswith("\\]"))
        or (s.startswith("\\begin{equation") and "\\end{equation" in s)
        or (s.startswith("\\begin{align") and "\\end{align" in s)
    ):
        return "equation_block", None
    if in_references or REF_ITEM_RE.match(s):
        return "reference", None
    if "\n" not in s and len(s) <= 120 and HEADING_NUM_RE.match(s):
        return "heading", 2
    if is_first_block and "\n" not in s and 8 <= len(s) <= 220 and not s.endswith("."):
        return "title", 1
    return "paragraph", None


def _split_page_into_blocks(page_text: str) -> list[str]:
    """Split a page into logical blocks while keeping tables and display math intact."""
    normalized = _dehyphenate_text(page_text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = normalized.split("\n")
    blocks: list[str] = []
    buf: list[str] = []
    in_display_math = False
    in_code_fence = False

    def flush() -> None:
        if buf:
            text = "\n".join(buf).strip()
            if text:
                blocks.append(text)
            buf.clear()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            buf.append(line)
            continue
        if in_code_fence:
            buf.append(line)
            continue
        if stripped.startswith("$$") or stripped.startswith("\\begin{equation") or stripped.startswith("\\begin{align"):
            if not in_display_math:
                flush()
                in_display_math = not (stripped.endswith("$$") and len(stripped) > 2) and not ("\\end{equation" in stripped or "\\end{align" in stripped)
                buf.append(line)
                if not in_display_math:
                    flush()
                continue
            else:
                buf.append(line)
                in_display_math = False
                flush()
                continue
        if in_display_math:
            buf.append(line)
            if stripped.endswith("$$") or "\\end{equation" in stripped or "\\end{align" in stripped:
                in_display_math = False
                flush()
            continue

        if not stripped:
            flush()
            continue

        # Ignore standalone HTML metadata/comment lines (e.g. <!-- ... -->)
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            flush()
            continue

        # Markdown heading on its own line starts a separate block
        if HEADING_MD_RE.match(stripped) or HEADING_TEX_RE.match(stripped):
            flush()
            blocks.append(stripped)
            continue

        # Markdown table lines stay grouped together
        if stripped.startswith("|") and stripped.endswith("|"):
            if buf and not buf[-1].strip().startswith("|"):
                flush()
            buf.append(line)
            continue
        if buf and buf[-1].strip().startswith("|"):
            flush()

        # Figure / Table caption starts a new block
        if FIG_CAPTION_RE.match(stripped) or TAB_CAPTION_RE.match(stripped):
            flush()
            buf.append(line)
            continue

        buf.append(line)
    flush()
    return blocks


def _should_merge_cross_page(prev_seg: dict[str, Any], next_block_text: str, next_block_type: str) -> bool:
    """Determine if a paragraph at the end of page N continues onto the start of page N+1."""
    if prev_seg["block_type"] != "paragraph" or next_block_type != "paragraph":
        return False
    prev_text = prev_seg["source_text"].rstrip()
    next_text = next_block_text.lstrip()
    if not prev_text or not next_text:
        return False
    if prev_text.endswith("-"):
        return True
    if SENTENCE_END_RE.search(prev_text):
        return False
    # Next block starts with lowercase English letter, comma, closing paren, or Chinese continuation
    if re.match(r"^[a-z,;\)\]]", next_text):
        return True
    if re.match(r"^[\u4e00-\u9fff]", next_text) and not re.match(r"^(?:第[一二三四五六七八九十\d]+[章节]|图\s*\d|表\s*\d)", next_text):
        return True
    return False


def segment_document(
    doc: dict[str, Any],
    scope_sections: list[str] | None = None,
    page_range: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Convert extracted document pages into provenance-indexed, token-masked segments."""
    pages, filtered_artifacts = _filter_running_headers_footers(doc.get("pages", []))
    segments: list[dict[str, Any]] = []
    current_section = "Front Matter"
    in_references = False
    is_first_block = True
    warnings = list(doc.get("warnings", []))

    for p in pages:
        page_num = p["page"]
        if p.get("unreadable"):
            seg_id = f"SEG_{len(segments) + 1:04d}"
            segments.append(
                {
                    "seg_id": seg_id,
                    "block_type": "unreadable_page",
                    "section": current_section,
                    "pages": [page_num],
                    "para_index_in_page": 0,
                    "cross_page_merged": False,
                    "ocr_used": False,
                    "in_scope": True,
                    "source_text": "",
                    "masked_text": "",
                    "token_map": {},
                    "sentences": [],
                    "language_profile": {"primary": "empty", "cjk_chars": 0, "latin_words": 0, "mixed": False},
                    "protected_inventory": extract_protected_inventory(""),
                    "flags": ["[UNREADABLE_SCAN]"],
                }
            )
            continue

        blocks = _split_page_into_blocks(p.get("text", ""))
        for b_idx, raw_block in enumerate(blocks, start=1):
            block_type, _level = _classify_block(raw_block, is_first_block, in_references)
            is_first_block = False

            # Stitch cross-page continuation at top of a new page
            if b_idx == 1 and segments and segments[-1]["pages"][-1] == page_num - 1:
                if _should_merge_cross_page(segments[-1], raw_block, block_type):
                    prev = segments[-1]
                    if prev["source_text"].rstrip().endswith("-") and re.match(r"^[a-z]", raw_block.lstrip()):
                        merged_text = prev["source_text"].rstrip()[:-1] + raw_block.lstrip()
                    else:
                        merged_text = prev["source_text"].rstrip() + " " + raw_block.lstrip()
                    prev["source_text"] = merged_text
                    if page_num not in prev["pages"]:
                        prev["pages"].append(page_num)
                    prev["cross_page_merged"] = True
                    prev["ocr_used"] = prev["ocr_used"] or bool(p.get("ocr_used"))
                    if p.get("ocr_used") and "[OCR_LOW_CONF]" not in prev["flags"]:
                        prev["flags"].append("[OCR_LOW_CONF]")
                    continue

            # Update section tracker
            if block_type == "heading":
                heading_clean = re.sub(r"^#{1,6}\s+", "", raw_block).strip()
                heading_clean = re.sub(r"^\\[a-z]+\*?\{(.+?)\}$", r"\1", heading_clean).strip()
                current_section = heading_clean
                if re.match(r"^(?:\d+\.?\s*)?(?:references|bibliography|参考文献)\s*$", heading_clean, re.IGNORECASE):
                    in_references = True
                elif re.match(r"^(?:\d+\.?\s*)?(?:appendix|supplementary|附录)\b", heading_clean, re.IGNORECASE):
                    in_references = False
            elif block_type == "paragraph" and re.match(r"^(?:Abstract|摘要)\s*[:：]", raw_block, re.IGNORECASE):
                current_section = "Abstract"
                block_type = "abstract"

            # Collapse internal single line breaks within regular prose paragraphs
            if block_type in {"paragraph", "abstract", "figure_caption", "table_caption", "reference"}:
                clean_text = re.sub(r"\s*\n\s*", " ", raw_block).strip()
            else:
                clean_text = raw_block.strip()

            flags: list[str] = []
            if p.get("ocr_used"):
                flags.append("[OCR_LOW_CONF]")
            if "\ufffd" in clean_text or CID_ARTIFACT_RE.search(clean_text):
                flags.append("[SOURCE_TRUNCATED]")

            seg_id = f"SEG_{len(segments) + 1:04d}"
            segments.append(
                {
                    "seg_id": seg_id,
                    "block_type": block_type,
                    "section": current_section,
                    "pages": [page_num],
                    "para_index_in_page": b_idx,
                    "cross_page_merged": False,
                    "ocr_used": bool(p.get("ocr_used")),
                    "in_scope": True,
                    "source_text": clean_text,
                    "flags": flags,
                }
            )

    # Finalize per-segment sentences, language profiles, protected inventories, masks, and scope filtering
    norm_scope = [s.lower().strip() for s in (scope_sections or []) if s.strip()]
    for seg in segments:
        text = seg["source_text"]
        if seg["block_type"] != "unreadable_page":
            masked, token_map = mask_protected_tokens(text)
            seg["masked_text"] = masked
            seg["token_map"] = token_map
            seg["sentences"] = [
                {"sent_id": f"{seg['seg_id']}_S{i:02d}", "text": s}
                for i, s in enumerate(split_sentences(text), start=1)
            ]
            seg["language_profile"] = detect_language_profile(text)
            seg["protected_inventory"] = extract_protected_inventory(text)
            if seg["language_profile"]["mixed"] and "[MIXED_LANGUAGE_KEEP]" not in seg["flags"]:
                seg["flags"].append("[MIXED_LANGUAGE_KEEP]")

        in_scope = True
        if page_range is not None:
            p_lo, p_hi = page_range
            if not any(p_lo <= pg <= p_hi for pg in seg["pages"]):
                in_scope = False
        if norm_scope:
            sec_l = seg["section"].lower()
            bt_l = seg["block_type"].lower()
            if not any(tok in sec_l or tok == bt_l for tok in norm_scope):
                in_scope = False
        seg["in_scope"] = in_scope

    # Aggregate document-level language profile
    all_text = "\n".join(s["source_text"] for s in segments if s["source_text"])
    doc_lang = detect_language_profile(all_text)

    return {
        "schema_version": "1.0",
        "source_path": doc.get("path"),
        "source_format": doc.get("format"),
        "extraction_method": doc.get("extraction_method"),
        "pages_total": len(pages),
        "ocr_pages": doc.get("ocr_pages", []),
        "unreadable_pages": doc.get("unreadable_pages", []),
        "language_profile": doc_lang,
        "filtered_artifacts": filtered_artifacts,
        "warnings": warnings,
        "segments_total": len(segments),
        "segments_in_scope": sum(1 for s in segments if s["in_scope"]),
        "segments": segments,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest and segment scientific papers for faithful translation.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_insp = sub.add_parser("inspect", help="Inspect Harbor /input directory and case.json.")
    p_insp.add_argument("--input-dir", required=True)
    p_insp.add_argument("--out", help="Optional JSON output path.")

    p_seg = sub.add_parser("segment", help="Extract and segment a source paper.")
    p_seg.add_argument("--input", required=True, help="Path to source file (.pdf, .md, .txt, .tex).")
    p_seg.add_argument("--out", required=True, help="Output segments JSON path.")
    p_seg.add_argument("--sections", nargs="*", help="Optional section keywords to mark in_scope.")
    p_seg.add_argument("--pages", help="Optional inclusive page range, e.g. 1-3.")

    args = parser.parse_args()
    if args.cmd == "inspect":
        report = inspect_case(args.input_dir)
        if args.out:
            write_json_utf8(args.out, report)
        else:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    page_range = None
    if args.pages:
        m = re.match(r"^(\d+)-(\d+)$", args.pages.strip())
        if not m:
            raise SystemExit(f"Invalid --pages range: {args.pages!r}; expected e.g. 1-3")
        page_range = (int(m.group(1)), int(m.group(2)))

    doc = extract_document(args.input)
    segmented = segment_document(doc, scope_sections=args.sections, page_range=page_range)
    write_json_utf8(args.out, segmented)
    print(
        json.dumps(
            {
                "status": "ok",
                "out": args.out,
                "pages_total": segmented["pages_total"],
                "segments_total": segmented["segments_total"],
                "segments_in_scope": segmented["segments_in_scope"],
                "warnings": segmented["warnings"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
