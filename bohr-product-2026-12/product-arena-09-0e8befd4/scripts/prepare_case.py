#!/usr/bin/env python3
"""Schema-agnostic Harbor case inspector and multi-format literature indexer.

Reads /input/case.json, /input/task.md, and all attached/discovered source materials
(.pdf, .json, .md, .txt, .csv, .html), segments them into locatable units with
exact source_id/page/paragraph_id/section provenance, detects scanned/encrypted/garbled
PDFs, isolates per-source metadata, and mines assertion/citation/condition cues.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import shutil
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    extract_contract_fields,
    extract_numbers,
    load_json,
    normalize_ws,
    save_json,
)

SUPPORTED_EXTS = {".pdf", ".json", ".md", ".txt", ".csv", ".html", ".htm"}

CITATION_CUE_RE = re.compile(
    r"\b(?:et\s+al\.|previously\s+(?:reported|shown|demonstrated)|prior\s+(?:work|stud(?:y|ies))|"
    r"earlier\s+(?:report|stud(?:y|ies))|literature\s+reports)\b|\[\d+(?:\s*[-–,]\s*\d+)*\]",
    re.IGNORECASE,
)
HEDGING_CUE_RE = re.compile(
    r"\b(?:may|might|could|suggest(?:s|ed)?|speculate|hypothesize|likely|possibly|putative)\b|"
    r"(?:可能|推测|假设|或许|提示)",
    re.IGNORECASE,
)
COMPOUND_CUE_RE = re.compile(
    r"(?:;\s+|；|\bwhereas\b|\bwhile\b|\brespectively\b|\bin\s+contrast\b|\bconversely\b)",
    re.IGNORECASE,
)
FLOAT_REF_RE = re.compile(r"\b(?:Table|Fig\.?|Figure|Scheme)\s*\d+[A-Za-z]?\b", re.IGNORECASE)
GARBLE_RE = re.compile(r"\(cid:\d+\)|\ufffd|[\ue000-\uf8ff]")
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")


def _clean_text(text: str) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def _stdlib_pdf_extract_pages(pdf_bytes: bytes) -> Tuple[List[str], Optional[str]]:
    """Pure-stdlib fallback PDF text extractor for uncompressed or FlateDecode streams."""
    if b"/Encrypt" in pdf_bytes[:4096] or b"/Encrypt" in pdf_bytes[-4096:]:
        return [], "encrypted_pdf"
    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        return [], "invalid_or_empty_input"

    pages_text: List[str] = []
    stream_re = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
    for match in stream_re.finditer(pdf_bytes):
        raw = match.group(1)
        decoded: Optional[bytes] = None
        for candidate in (raw,):
            try:
                decoded = zlib.decompress(candidate)
                break
            except Exception:
                decoded = raw
        if not decoded:
            continue
        txt_bytes = decoded.decode("latin-1", errors="ignore")
        if "BT" not in txt_bytes and "Tj" not in txt_bytes and "TJ" not in txt_bytes:
            continue
        chunks: List[str] = []
        # Extract literal strings inside (...) before Tj or inside [...] TJ
        for tj in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", txt_bytes):
            s = tj.group(1).replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
            chunks.append(s)
        for tj_arr in re.finditer(r"\[(.*?)\]\s*TJ", txt_bytes, re.DOTALL):
            parts = re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", tj_arr.group(1))
            if parts:
                s = "".join(parts).replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
                chunks.append(s)
        joined = normalize_ws(" ".join(chunks))
        if joined:
            pages_text.append(joined)
    if not pages_text:
        return [""], None
    return pages_text, None


def _run_tesseract_on_image(img_path: Path) -> Optional[str]:
    if not shutil.which("tesseract"):
        return None
    try:
        res = subprocess.run(
            ["tesseract", str(img_path), "stdout", "--psm", "6"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        return None
    return None


def parse_pdf_file(path: Path) -> Dict[str, Any]:
    """Extract per-page text with backend cascade and scanned/encrypted/garble detection."""
    raw_bytes = path.read_bytes() if path.exists() else b""
    if len(raw_bytes) == 0 or not raw_bytes.lstrip().startswith(b"%PDF-"):
        return {
            "source_status": "failed",
            "error_code": "invalid_or_empty_input",
            "backend": "none",
            "pages": [],
            "warnings": ["File is empty or does not have a valid %PDF- header."],
            "pdf_page_available": False,
        }

    pages: List[Dict[str, Any]] = []
    warnings: List[str] = []
    backend_used = "none"

    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        if doc.is_encrypted:
            return {
                "source_status": "refused",
                "error_code": "encrypted_pdf",
                "backend": "pymupdf",
                "pages": [],
                "warnings": ["PDF is encrypted; do not bypass or guess contents."],
                "pdf_page_available": False,
            }
        backend_used = "pymupdf"
        for idx, page in enumerate(doc, start=1):
            text = _clean_text(page.get_text("text") or "")
            non_ws = len(re.sub(r"\s+", "", text))
            has_images = len(page.get_images()) > 0
            ocr_used = False
            if non_ws < 25 and has_images:
                # Attempt OCR if tesseract exists
                if shutil.which("tesseract"):
                    import tempfile

                    with tempfile.TemporaryDirectory() as td:
                        img_p = Path(td) / f"page_{idx}.png"
                        pix = page.get_pixmap(dpi=200)
                        pix.save(str(img_p))
                        ocr_txt = _run_tesseract_on_image(img_p)
                        if ocr_txt:
                            text = _clean_text(ocr_txt)
                            ocr_used = True
                            warnings.append(f"Page {idx} appeared scanned; OCR applied (verify numeric values).")
                if not ocr_used:
                    warnings.append(f"Page {idx} has minimal text layer ({non_ws} chars) and contains images (scanned_no_text_layer).")
            pages.append(
                {
                    "page": idx,
                    "text": text,
                    "non_ws_chars": len(re.sub(r"\s+", "", text)),
                    "has_images": has_images,
                    "ocr_used": ocr_used,
                }
            )
    except ImportError:
        pass
    except Exception as exc:
        warnings.append(f"PyMuPDF failed ({exc}); falling back to next PDF backend.")

    # 2. Try pdftotext if PyMuPDF unavailable or failed
    if not pages and shutil.which("pdftotext"):
        try:
            res = subprocess.run(
                ["pdftotext", "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if res.returncode == 0:
                backend_used = "pdftotext"
                raw_pages = res.stdout.split("\x0c")
                if raw_pages and not raw_pages[-1].strip() and len(raw_pages) > 1:
                    raw_pages = raw_pages[:-1]
                for idx, ptxt in enumerate(raw_pages, start=1):
                    text = _clean_text(ptxt)
                    pages.append(
                        {
                            "page": idx,
                            "text": text,
                            "non_ws_chars": len(re.sub(r"\s+", "", text)),
                            "has_images": False,
                            "ocr_used": False,
                        }
                    )
            elif "password" in (res.stderr or "").lower() or "encrypt" in (res.stderr or "").lower():
                return {
                    "source_status": "refused",
                    "error_code": "encrypted_pdf",
                    "backend": "pdftotext",
                    "pages": [],
                    "warnings": ["PDF requires password / is encrypted."],
                    "pdf_page_available": False,
                }
        except Exception as exc:
            warnings.append(f"pdftotext failed ({exc}); falling back.")

    # 3. Try pypdf / PyPDF2
    if not pages:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                if getattr(reader, "is_encrypted", False):
                    return {
                        "source_status": "refused",
                        "error_code": "encrypted_pdf",
                        "backend": mod_name,
                        "pages": [],
                        "warnings": ["PDF is encrypted; do not guess contents."],
                        "pdf_page_available": False,
                    }
                backend_used = mod_name
                for idx, page in enumerate(reader.pages, start=1):
                    text = _clean_text(page.extract_text() or "")
                    pages.append(
                        {
                            "page": idx,
                            "text": text,
                            "non_ws_chars": len(re.sub(r"\s+", "", text)),
                            "has_images": False,
                            "ocr_used": False,
                        }
                    )
                break
            except ImportError:
                continue
            except Exception as exc:
                warnings.append(f"{mod_name} failed ({exc}); falling back.")

    # 4. Stdlib fallback
    if not pages:
        page_texts, err = _stdlib_pdf_extract_pages(raw_bytes)
        if err == "encrypted_pdf":
            return {
                "source_status": "refused",
                "error_code": "encrypted_pdf",
                "backend": "stdlib_pdf",
                "pages": [],
                "warnings": ["PDF appears encrypted."],
                "pdf_page_available": False,
            }
        if err:
            return {
                "source_status": "failed",
                "error_code": err,
                "backend": "stdlib_pdf",
                "pages": [],
                "warnings": ["Failed to decode PDF."],
                "pdf_page_available": False,
            }
        backend_used = "stdlib_pdf"
        warnings.append("Used pure-stdlib PDF stream fallback; complex layouts/fonts may require external PDF tools.")
        for idx, ptxt in enumerate(page_texts, start=1):
            pages.append(
                {
                    "page": idx,
                    "text": ptxt,
                    "non_ws_chars": len(re.sub(r"\s+", "", ptxt)),
                    "has_images": b"/Image" in raw_bytes,
                    "ocr_used": False,
                }
            )

    total_chars = sum(p["non_ws_chars"] for p in pages)
    garble_hits = sum(len(GARBLE_RE.findall(p["text"])) for p in pages)
    if total_chars > 0 and (garble_hits / max(total_chars, 1)) > 0.03:
        warnings.append(f"High CID/garbled character count detected ({garble_hits} hits); verify affected passages visually.")

    if total_chars < 25:
        return {
            "source_status": "scanned_no_text_layer",
            "error_code": "scanned_no_text_layer",
            "backend": backend_used,
            "pages": pages,
            "warnings": warnings + ["PDF contains virtually no extractable text layer; OCR or manual visual inspection required."],
            "pdf_page_available": True,
        }

    return {
        "source_status": "ok",
        "error_code": None,
        "backend": backend_used,
        "pages": pages,
        "warnings": warnings,
        "pdf_page_available": True,
    }


def _segment_text_to_units(
    source_id: str,
    text: str,
    page: Optional[int] = None,
    default_section: str = "Body",
    start_idx: int = 1,
) -> List[Dict[str, Any]]:
    """Split raw text into indexed paragraph/caption/table units while tracking sections."""
    units: List[Dict[str, Any]] = []
    current_section = default_section
    blocks = re.split(r"\n\s*\n", _clean_text(text))
    u_counter = start_idx

    for raw_block in blocks:
        block = raw_block.strip()
        if not block:
            continue
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        first = lines[0]
        # Detect Markdown or numbered section heading
        if first.startswith("#"):
            current_section = first.lstrip("#").strip() or current_section
            if len(lines) == 1:
                continue
            block = "\n".join(lines[1:]).strip()
        elif len(lines) == 1 and len(first) <= 80 and re.match(
            r"^(?:\d+(?:\.\d+)*\.?\s+[A-Z\u4e00-\u9fff]|Abstract|Introduction|Methods?|Results?|Discussion|Conclusion|References|摘要|引言|方法|结果|讨论|结论)\b",
            first,
            re.IGNORECASE,
        ):
            current_section = first
            continue

        unit_type = "paragraph"
        float_label = None
        m_float = re.match(r"^(Table\s*\d+|Fig\.?\s*\d+|Figure\s*\d+)\b", block, re.IGNORECASE)
        if m_float:
            float_label = normalize_ws(m_float.group(1))
            unit_type = "table_or_caption" if float_label.lower().startswith("table") else "figure_caption"
        elif "|" in block and block.count("|") >= 2:
            unit_type = "table"

        pid = f"p{page}_u{u_counter:02d}" if page is not None else f"u{u_counter:03d}"
        units.append(
            {
                "unit_id": pid,
                "source_id": source_id,
                "page": page,
                "paragraph_id": pid,
                "section": current_section,
                "unit_type": unit_type,
                "table_or_figure": float_label,
                "text": normalize_ws(block),
            }
        )
        u_counter += 1
    return units


def _extract_metadata_from_text(text: str, fallback_title: str = "not_reported") -> Dict[str, Any]:
    """Conservatively extract title/year/doi from document header text; never guess missing values."""
    head = (text or "")[:3000]
    doi_m = DOI_RE.search(head)
    doi = doi_m.group(1).rstrip(".,;)") if doi_m else "not_reported"
    year_m = YEAR_RE.search(head)
    year: Any = int(year_m.group(1)) if year_m else "not_reported"
    lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
    title = fallback_title
    if title == "not_reported" and lines:
        cand = lines[0].lstrip("#").strip()
        if 8 <= len(cand) <= 220:
            title = cand
    return {
        "title": title,
        "authors": ["not_reported"],
        "year": year,
        "doi": doi,
        "version": "not_reported",
    }


def _extract_json_document(data: Any, source_id: str, raw_path: Optional[str]) -> Dict[str, Any]:
    """Adaptively extract units & isolated metadata from diverse paper JSON structures."""
    units: List[Dict[str, Any]] = []
    meta = {
        "title": str(data.get("title") or "not_reported") if isinstance(data, dict) else "not_reported",
        "authors": data.get("authors") if isinstance(data, dict) and isinstance(data.get("authors"), list) and data.get("authors") else ["not_reported"],
        "year": data.get("year") if isinstance(data, dict) and data.get("year") else "not_reported",
        "doi": str(data.get("doi") or "not_reported") if isinstance(data, dict) else "not_reported",
        "version": str(data.get("version") or "not_reported") if isinstance(data, dict) else "not_reported",
    }
    u_idx = 1

    def add_unit(text_val: str, section: str = "Body", pid: Optional[str] = None, page: Any = None, utype: str = "paragraph", tbl_fig: Optional[str] = None) -> None:
        nonlocal u_idx
        clean = normalize_ws(text_val)
        if not clean:
            return
        unit_id = str(pid or f"u{u_idx:03d}")
        units.append(
            {
                "unit_id": unit_id,
                "source_id": source_id,
                "page": page if isinstance(page, int) else None,
                "paragraph_id": unit_id,
                "section": section,
                "unit_type": utype,
                "table_or_figure": tbl_fig,
                "text": clean,
            }
        )
        u_idx += 1

    if isinstance(data, dict):
        if isinstance(data.get("abstract"), str) and data["abstract"].strip():
            add_unit(data["abstract"], section="Abstract", pid="abstract_01")
        for key in ("paragraphs", "sections", "body", "body_text", "blocks", "passages"):
            val = data.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        add_unit(item, section=key.capitalize())
                    elif isinstance(item, dict):
                        sec = str(item.get("section") or item.get("heading") or item.get("title") or key.capitalize())
                        pid = item.get("paragraph_id") or item.get("id") or item.get("unit_id")
                        pg = item.get("page")
                        txt = item.get("text") or item.get("content") or item.get("body")
                        if isinstance(txt, str) and txt.strip():
                            add_unit(txt, section=sec, pid=str(pid) if pid else None, page=pg)
                        elif isinstance(item.get("paragraphs"), list):
                            for sub in item["paragraphs"]:
                                if isinstance(sub, str):
                                    add_unit(sub, section=sec)
                                elif isinstance(sub, dict) and isinstance(sub.get("text"), str):
                                    add_unit(sub["text"], section=sec, pid=sub.get("paragraph_id") or sub.get("id"), page=sub.get("page"))
        for float_key, utype in (("tables", "table"), ("figures", "figure_caption")):
            fval = data.get(float_key)
            if isinstance(fval, list):
                for idx, item in enumerate(fval, start=1):
                    if isinstance(item, dict):
                        lbl = str(item.get("label") or item.get("id") or f"{float_key[:-1].capitalize()} {idx}")
                        cap = item.get("caption") or item.get("text") or json.dumps(item, ensure_ascii=False)
                        add_unit(str(cap), section=float_key.capitalize(), pid=f"{float_key}_{idx}", page=item.get("page"), utype=utype, tbl_fig=lbl)
                    elif isinstance(item, str):
                        add_unit(item, section=float_key.capitalize(), pid=f"{float_key}_{idx}", utype=utype)
        if not units:
            for key in ("text", "content", "passage", "full_text"):
                if isinstance(data.get(key), str) and data[key].strip():
                    units.extend(_segment_text_to_units(source_id, data[key]))
    elif isinstance(data, list):
        for idx, item in enumerate(data, start=1):
            if isinstance(item, str):
                add_unit(item, pid=f"item_{idx}")
            elif isinstance(item, dict):
                txt = item.get("text") or item.get("content") or item.get("statement")
                if isinstance(txt, str):
                    add_unit(txt, section=str(item.get("section") or "Body"), pid=str(item.get("paragraph_id") or item.get("id") or f"item_{idx}"), page=item.get("page"))

    return {
        "source_id": source_id,
        "file_path": raw_path,
        "format": "json",
        "source_status": "ok" if units else "empty_or_no_text",
        "pdf_page_available": any(u.get("page") is not None for u in units),
        "metadata": meta,
        "units": units,
        "warnings": [] if units else ["JSON file contained no recognized text units."],
    }


IGNORED_DISCOVERY_NAMES = {
    "case.json",
    "result.json",
    "task.md",
    "prepared_case.json",
    "prepared_text.md",
    "draft_nanopubs.json",
    "nanopublications.json",
    "audit_report.md",
    "validation_report.json",
}


def _discover_files(case_data: Dict[str, Any], case_path: Path, out_dir: Optional[Path] = None) -> List[Path]:
    """Discover document files referenced in case.json or present in the input directory."""
    found: List[Path] = []
    seen_res: set[str] = set()
    base_dir = case_path.parent
    case_resolved = case_path.resolve()
    out_resolved = out_dir.resolve() if out_dir else None

    def add_path(p: Path) -> None:
        if not p.exists() or not p.is_file():
            return
        rp_path = p.resolve()
        if rp_path == case_resolved:
            return
        if out_resolved and (out_resolved == rp_path or out_resolved in rp_path.parents):
            return
        if p.name in IGNORED_DISCOVERY_NAMES:
            return
        if p.suffix.lower() not in SUPPORTED_EXTS:
            return
        rp = str(rp_path)
        if rp not in seen_res:
            seen_res.add(rp)
            found.append(p)

    def walk(obj: Any) -> None:
        if isinstance(obj, str):
            low = obj.lower()
            if any(low.endswith(ext) for ext in SUPPORTED_EXTS):
                p = Path(obj)
                if p.exists():
                    add_path(p)
                elif (base_dir / obj).exists():
                    add_path(base_dir / obj)
        elif isinstance(obj, dict):
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(case_data)
    for p in sorted(base_dir.rglob("*")):
        if p.is_file():
            add_path(p)
    return found


def _mine_candidate_cues(units: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Surface sentences with quantitative claims, compound split cues, citation markers, or hedging."""
    cues: List[Dict[str, Any]] = []
    for u in units:
        text = u["text"]
        sents = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", text) if len(s.strip()) >= 15]
        for s_idx, sent in enumerate(sents, start=1):
            flags: List[str] = []
            nums = extract_numbers(sent)
            if nums:
                flags.append("quantitative")
            if CITATION_CUE_RE.search(sent):
                flags.append("citation_attribution_cue")
            if HEDGING_CUE_RE.search(sent):
                flags.append("hedging_speculation_cue")
            if COMPOUND_CUE_RE.search(sent):
                flags.append("compound_split_recommended")
            if FLOAT_REF_RE.search(sent):
                flags.append("cross_float_reference")
            if flags:
                cues.append(
                    {
                        "source_id": u["source_id"],
                        "unit_id": u["unit_id"],
                        "page": u.get("page"),
                        "section": u.get("section"),
                        "sentence_idx": s_idx,
                        "flags": flags,
                        "sentence": sent,
                    }
                )
    return cues


def _extract_questions_and_claims(case_data: Dict[str, Any], task_text: str) -> Dict[str, Any]:
    """Detect any case-specific questions, candidate claims to verify, or focus directives."""
    questions: List[Any] = []
    claims_to_verify: List[Any] = []
    for k in ("question", "questions", "queries", "prompts", "tasks"):
        val = case_data.get(k)
        if isinstance(val, str) and val.strip():
            questions.append(val.strip())
        elif isinstance(val, list):
            questions.extend(val)
    for k in ("claims", "claims_to_verify", "assertions_to_check", "candidate_assertions"):
        val = case_data.get(k)
        if isinstance(val, list):
            claims_to_verify.extend(val)
    return {
        "questions": questions,
        "claims_to_verify": claims_to_verify,
        "task_excerpt": task_text[:2500] if task_text else "",
    }


def prepare_case(case_path: Path, task_path: Optional[Path], out_dir: Path) -> Dict[str, Any]:
    """Run full schema-agnostic ingestion and write prepared_case.json + prepared_text.md."""
    out_dir.mkdir(parents=True, exist_ok=True)
    uncertainty: List[Dict[str, Any]] = []

    if not case_path.exists() or case_path.stat().st_size == 0:
        err_doc = {
            "case_id": "unknown_case",
            "status": "failed",
            "error_code": "invalid_or_empty_input",
            "top_level_keys": [],
            "output_contract_fields": {},
            "sources": [],
            "units": [],
            "candidate_cues": [],
            "uncertainty": [
                {
                    "code": "invalid_or_empty_input",
                    "location": str(case_path),
                    "reason": "case.json is missing or empty.",
                    "takeover_action": "Verify /input/case.json path and contents.",
                }
            ],
        }
        save_json(out_dir / "prepared_case.json", err_doc)
        (out_dir / "prepared_text.md").write_text("# Prepared Case\n\nERROR: case.json missing or empty.\n", encoding="utf-8")
        return err_doc

    try:
        case_data = load_json(case_path)
    except Exception as exc:
        err_doc = {
            "case_id": "unknown_case",
            "status": "failed",
            "error_code": "malformed_case_json",
            "top_level_keys": [],
            "output_contract_fields": {},
            "sources": [],
            "units": [],
            "candidate_cues": [],
            "uncertainty": [
                {
                    "code": "malformed_case_json",
                    "location": str(case_path),
                    "reason": f"Invalid JSON in case.json: {exc}",
                    "takeover_action": "Repair malformed JSON syntax in /input/case.json.",
                }
            ],
        }
        save_json(out_dir / "prepared_case.json", err_doc)
        (out_dir / "prepared_text.md").write_text(f"# Prepared Case\n\nERROR: malformed case.json ({exc}).\n", encoding="utf-8")
        return err_doc

    if not isinstance(case_data, dict):
        case_data = {"raw_case": case_data}

    case_id = str(case_data.get("case_id") or case_data.get("id") or "unknown_case")
    task_text = ""
    if task_path and task_path.exists():
        task_text = task_path.read_text(encoding="utf-8", errors="replace")
    elif (case_path.parent / "task.md").exists():
        task_text = (case_path.parent / "task.md").read_text(encoding="utf-8", errors="replace")

    contract_fields = extract_contract_fields(case_data)
    discovered_files = _discover_files(case_data, case_path, out_dir)

    sources: List[Dict[str, Any]] = []
    all_units: List[Dict[str, Any]] = []

    for fidx, fpath in enumerate(discovered_files, start=1):
        ext = fpath.suffix.lower()
        sid = re.sub(r"[^A-Za-z0-9_.-]+", "_", fpath.stem) or f"source_{fidx}"
        # Ensure unique source_id
        existing_ids = {s["source_id"] for s in sources}
        if sid in existing_ids:
            sid = f"{sid}_{fidx}"

        if fpath.stat().st_size == 0:
            sources.append(
                {
                    "source_id": sid,
                    "file_path": str(fpath),
                    "format": ext.lstrip("."),
                    "source_status": "failed",
                    "pdf_page_available": False,
                    "metadata": {"title": "not_reported", "authors": ["not_reported"], "year": "not_reported", "doi": "not_reported", "version": "not_reported"},
                    "unit_count": 0,
                    "warnings": ["File is 0 bytes."],
                }
            )
            uncertainty.append(
                {
                    "code": "invalid_or_empty_input",
                    "location": str(fpath),
                    "reason": "Input file is 0 bytes.",
                    "takeover_action": "Provide a non-empty source document.",
                }
            )
            continue

        if ext == ".pdf":
            parsed = parse_pdf_file(fpath)
            units: List[Dict[str, Any]] = []
            for pinfo in parsed["pages"]:
                if pinfo["text"].strip():
                    units.extend(_segment_text_to_units(sid, pinfo["text"], page=pinfo["page"], start_idx=len(units) + 1))
            full_head = "\n".join(p["text"] for p in parsed["pages"][:2])
            meta = _extract_metadata_from_text(full_head)
            for w in parsed["warnings"]:
                uncertainty.append(
                    {
                        "code": parsed["error_code"] or "pdf_warning",
                        "location": sid,
                        "reason": w,
                        "takeover_action": "Inspect original PDF page visually or via OCR if text layer is incomplete.",
                    }
                )
            sources.append(
                {
                    "source_id": sid,
                    "file_path": str(fpath),
                    "format": "pdf",
                    "backend": parsed["backend"],
                    "source_status": parsed["source_status"],
                    "pdf_page_available": True,
                    "page_count": len(parsed["pages"]),
                    "metadata": meta,
                    "unit_count": len(units),
                    "warnings": parsed["warnings"],
                }
            )
            all_units.extend(units)

        elif ext == ".json":
            try:
                jdata = load_json(fpath)
                # Handle multi-paper bundle JSON cleanly if top-level has papers/materials/documents list
                bundle_list = None
                if isinstance(jdata, dict):
                    for bkey in ("papers", "materials", "documents"):
                        if isinstance(jdata.get(bkey), list) and jdata[bkey] and all(isinstance(x, dict) for x in jdata[bkey]):
                            bundle_list = jdata[bkey]
                            break
                if bundle_list is not None:
                    for pidx, paper in enumerate(bundle_list, start=1):
                        psid = str(paper.get("source_id") or paper.get("id") or f"{sid}_paper{pidx}")
                        res = _extract_json_document(paper, psid, str(fpath))
                        sources.append({k: v for k, v in res.items() if k != "units"} | {"unit_count": len(res["units"])})
                        all_units.extend(res["units"])
                else:
                    res = _extract_json_document(jdata, sid, str(fpath))
                    sources.append({k: v for k, v in res.items() if k != "units"} | {"unit_count": len(res["units"])})
                    all_units.extend(res["units"])
            except Exception as exc:
                sources.append(
                    {
                        "source_id": sid,
                        "file_path": str(fpath),
                        "format": "json",
                        "source_status": "failed",
                        "pdf_page_available": False,
                        "metadata": {"title": "not_reported", "authors": ["not_reported"], "year": "not_reported", "doi": "not_reported", "version": "not_reported"},
                        "unit_count": 0,
                        "warnings": [f"Malformed JSON: {exc}"],
                    }
                )
                uncertainty.append(
                    {
                        "code": "malformed_source_json",
                        "location": str(fpath),
                        "reason": f"Could not parse JSON source: {exc}",
                        "takeover_action": "Fix JSON syntax or exclude corrupted file.",
                    }
                )

        elif ext in (".md", ".txt", ".html", ".htm", ".csv"):
            raw_text = fpath.read_text(encoding="utf-8", errors="replace")
            if ext in (".html", ".htm"):
                raw_text = html.unescape(re.sub(r"<[^>]+>", "\n", raw_text))
            elif ext == ".csv":
                rows = list(csv.reader(io.StringIO(raw_text)))
                raw_text = "\n\n".join(" | ".join(r) for r in rows if any(c.strip() for c in r))
            units = _segment_text_to_units(sid, raw_text)
            meta = _extract_metadata_from_text(raw_text)
            sources.append(
                {
                    "source_id": sid,
                    "file_path": str(fpath),
                    "format": ext.lstrip("."),
                    "source_status": "ok" if units else "empty_or_no_text",
                    "pdf_page_available": False,
                    "metadata": meta,
                    "unit_count": len(units),
                    "warnings": [] if units else ["Document contained no extractable text units."],
                }
            )
            all_units.extend(units)

    # Also inspect inline text inside case.json if case.json embeds passages or inline papers
    inline_bundle = None
    for bkey in ("papers", "materials", "documents"):
        if isinstance(case_data.get(bkey), list) and case_data[bkey] and all(isinstance(x, dict) for x in case_data[bkey]):
            inline_bundle = case_data[bkey]
            break
    if inline_bundle is not None:
        for pidx, paper in enumerate(inline_bundle, start=1):
            psid = str(paper.get("source_id") or paper.get("id") or f"case_inline_{pidx}")
            res = _extract_json_document(paper, psid, str(case_path))
            if res["units"]:
                sources.append({k: v for k, v in res.items() if k != "units"} | {"unit_count": len(res["units"])})
                all_units.extend(res["units"])
    elif any(
        isinstance(case_data.get(k), (str, list, dict))
        for k in ("abstract", "text", "content", "passage", "paragraphs", "sections", "document")
    ):
        doc_obj = case_data["document"] if isinstance(case_data.get("document"), dict) else case_data
        inline_res = _extract_json_document(doc_obj, "case_inline", str(case_path))
        if inline_res["units"]:
            sources.append({k: v for k, v in inline_res.items() if k != "units"} | {"unit_count": len(inline_res["units"])})
            all_units.extend(inline_res["units"])

    # Link root case.json metadata ONLY to a single primary source if its title/doi is missing
    if len(sources) == 1 and sources[0]["source_status"] == "ok":
        m = sources[0]["metadata"]
        if m.get("title") == "not_reported" and isinstance(case_data.get("title"), str):
            m["title"] = case_data["title"]
        if m.get("doi") == "not_reported" and isinstance(case_data.get("doi"), str):
            m["doi"] = case_data["doi"]
        if m.get("year") == "not_reported" and case_data.get("year"):
            m["year"] = case_data["year"]
        if m.get("authors") == ["not_reported"] and isinstance(case_data.get("authors"), list) and case_data["authors"]:
            m["authors"] = case_data["authors"]

    if not sources:
        uncertainty.append(
            {
                "code": "missing_source_materials",
                "location": str(case_path.parent),
                "reason": "No readable source documents or inline text passages were found.",
                "takeover_action": "Attach source paper PDF/JSON/Markdown under /input.",
            }
        )

    cues = _mine_candidate_cues(all_units)
    ok_sources = [s for s in sources if s["source_status"] == "ok"]
    if not sources or (not all_units and all(s["source_status"] in ("failed", "refused", "scanned_no_text_layer") for s in sources)):
        if any(s["source_status"] == "refused" for s in sources):
            overall_status = "refused"
        elif any(s["source_status"] == "scanned_no_text_layer" for s in sources):
            overall_status = "partial"
        else:
            overall_status = "failed"
    elif len(ok_sources) < len(sources) or uncertainty:
        overall_status = "partial"
    else:
        overall_status = "ready"

    prepared = {
        "case_id": case_id,
        "status": overall_status,
        "top_level_keys": sorted(case_data.keys()),
        "output_contract_fields": contract_fields,
        "task_focus": _extract_questions_and_claims(case_data, task_text),
        "sources": sources,
        "units": all_units,
        "candidate_cues": cues[:80],
        "uncertainty": uncertainty,
    }
    save_json(out_dir / "prepared_case.json", prepared)

    # Emit crisp reading-order Markdown with exact locators
    md_lines = [
        f"# Prepared Case: {case_id}",
        f"- Status: `{overall_status}` | Sources: {len(sources)} | Indexed Units: {len(all_units)}",
        f"- Required `output_contract` fields: `{list(contract_fields.keys())}`",
        "",
    ]
    if prepared["task_focus"]["questions"]:
        md_lines.append("## Case Questions / Prompts")
        for idx, q in enumerate(prepared["task_focus"]["questions"], start=1):
            md_lines.append(f"{idx}. {json.dumps(q, ensure_ascii=False) if not isinstance(q, str) else q}")
        md_lines.append("")
    if prepared["task_focus"]["claims_to_verify"]:
        md_lines.append("## Candidate Claims to Verify")
        for idx, c in enumerate(prepared["task_focus"]["claims_to_verify"], start=1):
            md_lines.append(f"{idx}. {json.dumps(c, ensure_ascii=False) if not isinstance(c, str) else c}")
        md_lines.append("")
    if uncertainty:
        md_lines.append("## Input Warnings & Uncertainties")
        for u in uncertainty:
            md_lines.append(f"- **[{u['code']}]** (`{u['location']}`): {u['reason']}")
        md_lines.append("")

    for src in sources:
        meta = src["metadata"]
        md_lines.append(f"## Source `{src['source_id']}` ({src['format']}, status={src['source_status']})")
        md_lines.append(
            f"- Metadata: title={meta.get('title')} | authors={meta.get('authors')} | year={meta.get('year')} | doi={meta.get('doi')}"
        )
        src_units = [u for u in all_units if u["source_id"] == src["source_id"]]
        for u in src_units:
            pg = f"p.{u['page']} | " if u.get("page") is not None else ""
            flt = f" | {u['table_or_figure']}" if u.get("table_or_figure") else ""
            md_lines.append(f"- **[{u['source_id']} | {pg}{u['unit_id']} | {u['section']}{flt}]** {u['text']}")
        md_lines.append("")

    (out_dir / "prepared_text.md").write_text("\n".join(md_lines), encoding="utf-8")
    return prepared


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare Harbor case and index source materials for Nanopublication grounding.")
    parser.add_argument("--case", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--task", default=None, help="Optional path to task.md")
    parser.add_argument("--out-dir", default="/app/work", help="Output working directory")
    args = parser.parse_args()

    res = prepare_case(Path(args.case), Path(args.task) if args.task else None, Path(args.out_dir))
    print(
        json.dumps(
            {
                "case_id": res["case_id"],
                "status": res["status"],
                "source_count": len(res["sources"]),
                "unit_count": len(res["units"]),
                "cue_count": len(res["candidate_cues"]),
                "output_contract_keys": list(res["output_contract_fields"].keys()),
                "uncertainty_count": len(res["uncertainty"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
