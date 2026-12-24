#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Multi-format material path resolution, text extraction, and structural indexing."""
import sys

sys.dont_write_bytecode = True

import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile


def read_text_with_fallback(path):
    """Read text file trying utf-8-sig, utf-8, gb18030, latin-1."""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read(), enc, None
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            return "", None, str(exc)
    return "", None, "unable to decode text file"


def extract_docx_text(path):
    """Extract paragraphs and tables from a .docx file using stdlib zipfile + ElementTree."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", "missing word/document.xml in docx"
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        lines = []
        # Walk body children to preserve paragraph/table order
        ns_w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        body = root.find(f"{ns_w}body")
        target = body if body is not None else root
        for child in target:
            if child.tag == f"{ns_w}p":
                txt = "".join(t.text or "" for t in child.iter(f"{ns_w}t")).strip()
                if txt:
                    lines.append(txt)
            elif child.tag == f"{ns_w}tbl":
                for tr in child.findall(f".//{ns_w}tr"):
                    cells = []
                    for tc in tr.findall(f"{ns_w}tc"):
                        c_txt = " ".join(
                            "".join(t.text or "" for t in p.iter(f"{ns_w}t")).strip()
                            for p in tc.findall(f"{ns_w}p")
                        ).strip()
                        cells.append(c_txt)
                    row = " | ".join(cells).strip()
                    if row.strip("| "):
                        lines.append(row)
        return "\n".join(lines), None
    except (OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        return "", str(exc)


def _extract_pdf_pdftotext(path):
    exe = shutil.which("pdftotext")
    if not exe:
        return None, "pdftotext not found"
    try:
        proc = subprocess.run(
            [exe, "-enc", "UTF-8", path, "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if proc.returncode != 0:
            return None, proc.stderr.strip() or f"pdftotext exited {proc.returncode}"
        raw = proc.stdout or ""
        pages = raw.split("\x0c")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        return pages, None
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)


def _extract_pdf_python(path):
    try:
        import fitz  # type: ignore

        doc = fitz.open(path)
        pages = [page.get_text("text") or "" for page in doc]
        doc.close()
        return pages, "pymupdf", None
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(path)
        pages = [(p.extract_text() or "") for p in reader.pages]
        return pages, "pypdf", None
    except Exception as exc:
        return None, None, str(exc)


def _ocr_pdf_pages(path):
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm or not tesseract:
        return None, "OCR tools (pdftoppm/tesseract) unavailable"
    tmp = tempfile.mkdtemp(prefix="ocr-pdf-")
    try:
        prefix = os.path.join(tmp, "page")
        proc = subprocess.run(
            [pdftoppm, "-png", "-r", "150", path, prefix],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if proc.returncode != 0:
            return None, proc.stderr.strip() or "pdftoppm failed"
        imgs = sorted(
            os.path.join(tmp, fn)
            for fn in os.listdir(tmp)
            if fn.lower().endswith(".png")
        )
        if not imgs:
            return None, "no rendered PNG pages produced"
        pages = []
        for img in imgs:
            # Try chi_sim+eng if available, else default eng
            ocr = subprocess.run(
                [tesseract, img, "stdout", "-l", "chi_sim+eng"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
            if ocr.returncode != 0:
                ocr = subprocess.run(
                    [tesseract, img, "stdout"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=45,
                )
            pages.append(ocr.stdout or "")
        return pages, None
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extract_pdf_text(path):
    """Extract PDF text with page markers; detect scanned PDFs and attempt OCR if available."""
    pages, err = _extract_pdf_pdftotext(path)
    method = "pdftotext"
    if pages is None:
        pages, py_method, py_err = _extract_pdf_python(path)
        method = py_method or "none"
        if pages is None:
            err = f"{err}; {py_err}"
    if pages is None:
        ocr_pages, ocr_err = _ocr_pdf_pages(path)
        if ocr_pages is not None:
            pages = ocr_pages
            method = "ocr"
        else:
            return "", {"status": "unreadable_pdf", "method": method, "pages": 0, "error": f"{err}; {ocr_err}"}

    total_chars = sum(len(re.sub(r"\s+", "", p)) for p in pages)
    if pages and total_chars / max(len(pages), 1) < 25:
        ocr_pages, ocr_err = _ocr_pdf_pages(path)
        if ocr_pages is not None and sum(len(re.sub(r"\s+", "", p)) for p in ocr_pages) > total_chars:
            pages = ocr_pages
            method = "ocr"
            total_chars = sum(len(re.sub(r"\s+", "", p)) for p in pages)

    chunks = []
    unreadable_pages = []
    for idx, ptxt in enumerate(pages, 1):
        stripped = ptxt.strip()
        if not stripped:
            unreadable_pages.append(idx)
            chunks.append(f"[PAGE {idx}]\n[UNREADABLE_OR_SCANNED: page {idx} yielded 0 text characters]")
        else:
            chunks.append(f"[PAGE {idx}]\n{stripped}")
    status = "ok"
    if not pages or total_chars == 0:
        status = "scanned_unreadable"
    elif unreadable_pages:
        status = "partial_ocr_or_blank_pages"
    return "\n\n".join(chunks), {
        "status": status,
        "method": method,
        "pages": len(pages),
        "chars": total_chars,
        "blank_pages": unreadable_pages,
    }


def resolve_material_entries(case, case_path):
    """Return list of dicts: {material_id, raw_ref, resolved_path}."""
    base_dir = os.path.dirname(os.path.abspath(case_path)) if case_path else os.getcwd()
    raw_list = []
    for key in ("materials", "files", "inputs", "attachments", "documents"):
        val = case.get(key)
        if isinstance(val, list) and val:
            raw_list = val
            break
    entries = []
    for idx, item in enumerate(raw_list, 1):
        if isinstance(item, str):
            ref = item
            mid = os.path.basename(item) or f"M{idx}"
        elif isinstance(item, dict):
            ref = item.get("path") or item.get("file") or item.get("uri") or item.get("name") or ""
            mid = item.get("material_id") or item.get("id") or item.get("name") or os.path.basename(ref) or f"M{idx}"
        else:
            continue
        if not ref:
            continue
        candidates = [
            ref if os.path.isabs(ref) else os.path.join(base_dir, ref),
            os.path.join(base_dir, "materials", ref),
            os.path.join(base_dir, os.path.basename(ref)),
            os.path.join("/input", ref) if not os.path.isabs(ref) else ref,
            os.path.join(os.getcwd(), ref) if not os.path.isabs(ref) else ref,
        ]
        resolved = next((p for p in candidates if os.path.isfile(p)), None)
        entries.append({"material_id": str(mid), "raw_ref": ref, "resolved_path": resolved})
    return entries


def extract_material(entry):
    """Extract text and metadata from one resolved material entry."""
    path = entry.get("resolved_path")
    mid = entry.get("material_id", "unknown")
    if not path or not os.path.isfile(path):
        return {
            "material_id": mid,
            "raw_ref": entry.get("raw_ref"),
            "resolved_path": path,
            "status": "missing",
            "text": f"[MATERIAL: {mid} | MISSING: {entry.get('raw_ref')}]",
            "meta": {"error": "file not found"},
        }
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        text, meta = extract_pdf_text(path)
        if not text:
            text = f"[MATERIAL: {mid} | UNREADABLE_PDF: {meta.get('error', 'unknown error')}]"
        return {
            "material_id": mid,
            "raw_ref": entry.get("raw_ref"),
            "resolved_path": path,
            "status": meta.get("status", "ok"),
            "text": text,
            "meta": meta,
        }
    if ext == ".docx":
        text, err = extract_docx_text(path)
        status = "ok" if not err and text.strip() else "unreadable"
        if not text.strip():
            text = f"[MATERIAL: {mid} | UNREADABLE_DOCX: {err or 'empty'}]"
        return {
            "material_id": mid,
            "raw_ref": entry.get("raw_ref"),
            "resolved_path": path,
            "status": status,
            "text": text,
            "meta": {"method": "docx_xml", "error": err},
        }
    if ext in {".txt", ".md", ".tex", ".csv", ".tsv", ".json", ".log", ".yaml", ".yml", ".html", ".xml"}:
        text, enc, err = read_text_with_fallback(path)
        if err:
            return {
                "material_id": mid,
                "raw_ref": entry.get("raw_ref"),
                "resolved_path": path,
                "status": "unreadable",
                "text": f"[MATERIAL: {mid} | UNREADABLE: {err}]",
                "meta": {"error": err},
            }
        if ext == ".json":
            try:
                obj = json.loads(text)
                text = json.dumps(obj, ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                pass
        status = "ok" if text.strip() else "empty"
        return {
            "material_id": mid,
            "raw_ref": entry.get("raw_ref"),
            "resolved_path": path,
            "status": status,
            "text": text,
            "meta": {"method": f"text({enc})", "chars": len(text)},
        }
    return {
        "material_id": mid,
        "raw_ref": entry.get("raw_ref"),
        "resolved_path": path,
        "status": "unsupported_format",
        "text": f"[MATERIAL: {mid} | UNSUPPORTED_BINARY: {ext}]",
        "meta": {"ext": ext},
    }


_HEADING_RE = re.compile(
    r"^(?:"
    r"#{1,4}\s+\S+"
    r"|\d+(?:\.\d+){0,3}\s+[\u4e00-\u9fffA-Za-z].*"
    r"|(?:摘要|引言|前言|背景|材料与方法|研究方法|方法|统计分析|结果|讨论|结论|参考文献|致谢)"
    r"|(?:Abstract|Introduction|Background|Methods?|Materials and Methods|Statistical Analysis|Results?|Discussion|Conclusions?|References?)"
    r")\s*$",
    re.I,
)
_TABLE_RE = re.compile(r"^(?:表\s*\d+|Table\s*\d+|Supplementary Table\s*\d+|附表\s*\d+)", re.I)
_FIG_RE = re.compile(r"^(?:图\s*\d+|Figure\s*\d+|Fig\.\s*\d+|附图\s*\d+)", re.I)
_PAGE_RE = re.compile(r"^\[PAGE\s+(\d+)\]$")


def index_material_text(material_id, text):
    """Split extracted text into located chunks (section, paragraph, page, table/figure)."""
    lines = str(text).splitlines()
    current_page = None
    current_section = "未分段/开头"
    para_num = 0
    chunks = []
    buf = []

    def flush_buf():
        nonlocal para_num
        joined = "\n".join(buf).strip()
        buf.clear()
        if not joined:
            return
        para_num += 1
        kind = "paragraph"
        table_id = None
        figure_id = None
        m_tbl = _TABLE_RE.match(joined)
        m_fig = _FIG_RE.match(joined)
        if m_tbl:
            kind = "table"
            table_id = m_tbl.group(0).strip()
        elif m_fig:
            kind = "figure"
            figure_id = m_fig.group(0).strip()
        chunks.append({
            "material_id": material_id,
            "page": current_page,
            "section": current_section,
            "paragraph": f"第{para_num}段",
            "kind": kind,
            "table": table_id,
            "figure": figure_id,
            "text": joined,
        })

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            flush_buf()
            continue
        m_page = _PAGE_RE.match(line)
        if m_page:
            flush_buf()
            current_page = int(m_page.group(1))
            continue
        if len(line) <= 90 and _HEADING_RE.match(line):
            flush_buf()
            current_section = line.lstrip("#").strip()
            para_num = 0
            chunks.append({
                "material_id": material_id,
                "page": current_page,
                "section": current_section,
                "paragraph": "标题",
                "kind": "heading",
                "table": None,
                "figure": None,
                "text": line,
            })
            continue
        # If line starts a Table/Figure caption after existing buffer, split cleanly
        if buf and (_TABLE_RE.match(line) or _FIG_RE.match(line)):
            flush_buf()
        buf.append(line)
    flush_buf()
    return chunks
