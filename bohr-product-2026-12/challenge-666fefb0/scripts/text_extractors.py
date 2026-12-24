#!/usr/bin/env python3
"""Physical file inspection, provenance-anchored text extraction, and metadata parsing.

Pure Python standard library first; gracefully leverages preinstalled PDF/OCR tools
(pdftotext, pdfinfo, pdftoppm, tesseract, pypdf, pymupdf) when available in the
runtime environment, and falls back to built-in pure-Python parsers offline.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Any


TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".rst", ".tex", ".bib", ".ris",
    ".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".xml",
    ".html", ".htm", ".py", ".r", ".sh", ".log", ".ini", ".cfg",
}

OFFICE_ZIP_EXTENSIONS = {".docx", ".xlsx", ".pptx", ".odt"}

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
ARXIV_RE = re.compile(
    r"\b(?:arXiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)?(\d{4}\.\d{4,5}(?:v\d+)?)\b",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-3]\d)\b")

# Common mojibake indicators (e.g., UTF-8 decoded as Latin-1/GBK or replacement chars)
MOJIBAKE_LATIN_RE = re.compile(r"(?:Ã[\x80-\xbf]|Â[\x80-\xbf]|â€[™œ“”–—]|ï»¿)")
MOJIBAKE_GBK_TOKENS = ("Ã", "Â", "â€", "æ–", "çš", "ä¸", "ï¼", "锛", "銆", "鈥", "鍙")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def clean_doi(raw: str) -> str:
    val = raw.strip().rstrip(".,;)]}>\"'")
    return val


def normalize_whitespace(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def snippet(text: str, max_len: int = 180) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


def detect_magic(head: bytes, ext: str) -> tuple[str, str | None]:
    """Return (detected_format, mismatch_warning)."""
    if len(head) == 0:
        return "empty_file", "File has 0 bytes."
    if head.startswith(b"%PDF-"):
        return "pdf", None if ext == ".pdf" else f"Magic bytes indicate PDF, but extension is '{ext}'."
    if head.startswith(b"PK\x03\x04"):
        if ext in OFFICE_ZIP_EXTENSIONS:
            return f"office_{ext.lstrip('.')}", None
        return "zip_archive", None if ext == ".zip" else f"Magic bytes indicate ZIP archive, but extension is '{ext}'."
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png_image", None if ext == ".png" else f"Magic bytes indicate PNG image, but extension is '{ext}'."
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg_image", None if ext in {".jpg", ".jpeg"} else f"Magic bytes indicate JPEG image, but extension is '{ext}'."
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return "gif_image", None if ext == ".gif" else f"Magic bytes indicate GIF image, but extension is '{ext}'."
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole2_binary", None
    if head.startswith(b"\x1f\x8b"):
        return "gzip_archive", None

    # Check if binary vs text
    sample = head[:2048]
    if b"\x00" in sample:
        # Could be UTF-16 with BOM
        if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
            return "text_utf16", f"Extension is '{ext}' but file contains UTF-16 text." if ext == ".pdf" else None
        return "unknown_binary", f"Extension '{ext}' claims text/PDF, but binary NUL bytes detected." if ext in TEXT_EXTENSIONS or ext == ".pdf" else None

    low_head = sample.lstrip()[:256].lower()
    if low_head.startswith((b"<!doctype html", b"<html", b"<head")):
        warn = f"Extension is '{ext}' but content is HTML (possible failed web download)." if ext not in {".html", ".htm"} else None
        return "html", warn

    if ext == ".pdf":
        return "text_spoofed_as_pdf", "File has .pdf extension but lacks %PDF- magic header; content appears to be plain text."

    return "text", None


def decode_text_bytes(raw: bytes) -> tuple[str, str, list[str]]:
    """Decode bytes with ordered encoding fallback and mojibake diagnostics."""
    warnings: list[str] = []
    if not raw:
        return "", "empty", warnings

    if raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig", errors="replace")
        encoding = "utf-8-sig"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
        encoding = "utf-16"
    else:
        text = ""
        encoding = "utf-8"
        decoded = False
        for enc in ("utf-8", "gb18030", "gbk", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                encoding = enc
                decoded = True
                if enc != "utf-8":
                    warnings.append(f"Non-UTF-8 encoding detected; decoded cleanly using {enc}.")
                break
            except UnicodeDecodeError:
                continue
        if not decoded:
            text = raw.decode("utf-8", errors="replace")
            encoding = "utf-8-replace"
            warnings.append("Invalid byte sequences encountered; decoded with UTF-8 replacement characters.")

    # Mojibake check on decoded text
    if "\ufffd" in text:
        warnings.append("Unicode replacement character (U+FFFD) present; source text may be corrupted or mis-encoded.")
    if MOJIBAKE_LATIN_RE.search(text):
        warnings.append("Possible UTF-8-as-Latin-1 mojibake pattern detected.")
    else:
        gbk_hits = sum(text.count(tok) for tok in MOJIBAKE_GBK_TOKENS)
        if gbk_hits >= 3:
            warnings.append("Possible CJK mojibake pattern detected (mixed encoding artifacts).")

    return text, encoding, warnings


def _decode_pdf_literal(s: str) -> str:
    """Decode basic PDF parenthesized string escapes."""
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            nxt = s[i + 1]
            mapping = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
            if nxt in mapping:
                out.append(mapping[nxt])
                i += 2
                continue
            if nxt.isdigit():
                oct_digits = s[i + 1 : i + 4]
                oct_str = ""
                for d in oct_digits:
                    if d in "01234567":
                        oct_str += d
                    else:
                        break
                if oct_str:
                    out.append(chr(int(oct_str, 8)))
                    i += 1 + len(oct_str)
                    continue
            out.append(nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _extract_pdf_text_operators(stream_text: str) -> str:
    """Extract text from PDF Tj / TJ operators in a content stream."""
    chunks: list[str] = []
    # Match (text) Tj
    for m in re.finditer(r"\((?:\\.|[^\\()])*\)\s*Tj", stream_text):
        lit = m.group(0)
        inner = lit[lit.find("(") + 1 : lit.rfind(")")]
        chunks.append(_decode_pdf_literal(inner))
    # Match [(a) -10 (b)] TJ
    for m in re.finditer(r"\[(.*?)\]\s*TJ", stream_text, re.DOTALL):
        arr = m.group(1)
        parts = [_decode_pdf_literal(pm.group(1)) for pm in re.finditer(r"\(([^()]*(?:\\.[^()]*)*)\)", arr)]
        if parts:
            chunks.append("".join(parts))
    return "\n".join(c for c in chunks if c.strip())


def inspect_pdf_pure_python(raw: bytes) -> dict[str, Any]:
    """Pure-Python PDF structure, encryption, /Info metadata, and text stream inspector."""
    info: dict[str, Any] = {
        "valid_header": raw.startswith(b"%PDF-"),
        "has_eof": b"%%EOF" in raw[-4096:] if len(raw) > 0 else False,
        "encrypted": False,
        "page_count": 0,
        "has_images": False,
        "info_dict": {},
        "text": "",
        "corrupted": False,
        "method": "pure_python_pdf",
        "warnings": [],
    }
    if not info["valid_header"]:
        info["corrupted"] = True
        info["warnings"].append("Missing %PDF- header.")
        return info

    # Detect /Encrypt dictionary reference
    if re.search(rb"/Encrypt\s+(\d+\s+\d+\s+R|<<)", raw):
        info["encrypted"] = True
        info["warnings"].append("PDF contains /Encrypt dictionary; content is password-protected or encrypted.")
        return info

    if not info["has_eof"] or b"endobj" not in raw:
        info["corrupted"] = True
        info["warnings"].append("PDF appears truncated or malformed (missing %%EOF or object structure).")

    # Count /Type /Page (excluding /Pages)
    page_matches = re.findall(rb"/Type\s*/Page(?![a-zA-Z])", raw)
    info["page_count"] = len(page_matches)
    if re.search(rb"/Subtype\s*/Image\b", raw):
        info["has_images"] = True

    # Extract /Info metadata fields (/Title, /Author, /Subject, /Keywords, /Creator, /Producer, /CreationDate)
    for key in ("Title", "Author", "Subject", "Keywords", "Creator", "Producer", "CreationDate"):
        m = re.search(
            rb"/" + key.encode("ascii") + rb"\s*\(((?:\\.|[^\\()])*)\)",
            raw,
        )
        if m:
            raw_val = m.group(1)
            val_str, _, _ = decode_text_bytes(raw_val)
            decoded_val = _decode_pdf_literal(val_str).strip()
            if decoded_val:
                info["info_dict"][key.lower()] = decoded_val

    # Extract text from streams (plain or FlateDecode)
    extracted_streams: list[str] = []
    for sm in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        body = sm.group(1)
        if len(body) > 4_000_000:
            continue
        decoded_stream: bytes | None = None
        # Try zlib decompression first (FlateDecode), else raw
        try:
            decoded_stream = zlib.decompress(body)
        except zlib.error:
            decoded_stream = body
        if decoded_stream:
            stext = decoded_stream.decode("latin-1", errors="ignore")
            if "Tj" in stext or "TJ" in stext:
                t = _extract_pdf_text_operators(stext)
                if t.strip():
                    extracted_streams.append(t)

    info["text"] = "\n".join(extracted_streams).strip()
    return info


def extract_pdf(path: Path, raw: bytes, enable_ocr: bool = False) -> dict[str, Any]:
    """Extract PDF text & metadata using preinstalled tools when available, else pure Python."""
    pure = inspect_pdf_pure_python(raw)
    result = {
        "text": pure["text"],
        "page_count": pure["page_count"],
        "encrypted": pure["encrypted"],
        "corrupted": pure["corrupted"],
        "has_images": pure["has_images"],
        "info_dict": dict(pure["info_dict"]),
        "method": pure["method"],
        "warnings": list(pure["warnings"]),
        "ocr_used": False,
        "ocr_needed": False,
    }

    if result["encrypted"]:
        return result

    # Try pdfinfo for reliable page count / encryption / Info dict if installed
    if shutil.which("pdfinfo"):
        try:
            proc = subprocess.run(
                ["pdfinfo", str(path)],
                capture_output=True,
                text=True,
                timeout=15,
                errors="replace",
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if ":" not in line:
                        continue
                    k, v = line.split(":", 1)
                    k_low = k.strip().lower()
                    v_str = v.strip()
                    if k_low == "pages" and v_str.isdigit():
                        result["page_count"] = int(v_str)
                    elif k_low == "encrypted" and v_str.lower().startswith("yes"):
                        result["encrypted"] = True
                    elif k_low in {"title", "author", "subject", "keywords", "creator", "producer"} and v_str:
                        result["info_dict"].setdefault(k_low, v_str)
            else:
                err_low = (proc.stderr or "").lower()
                if "password" in err_low or "encrypt" in err_low:
                    result["encrypted"] = True
                    result["warnings"].append("pdfinfo reported encrypted PDF.")
                elif "syntax error" in err_low or "damaged" in err_low or "couldn't" in err_low:
                    result["corrupted"] = True
                    result["warnings"].append(f"pdfinfo error: {snippet(proc.stderr, 120)}")
        except Exception as exc:  # pragma: no cover - defensive
            result["warnings"].append(f"pdfinfo execution failed: {exc}")

    if result["encrypted"]:
        return result

    # Try pdftotext if installed
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", str(path), "-"],
                capture_output=True,
                timeout=20,
            )
            if proc.returncode == 0 and proc.stdout:
                txt = proc.stdout.decode("utf-8", errors="replace").strip()
                if len(txt) > len(result["text"]):
                    result["text"] = txt
                    result["method"] = "pdftotext"
                    result["corrupted"] = False
        except Exception as exc:  # pragma: no cover - defensive
            result["warnings"].append(f"pdftotext failed: {exc}")

    # Fallback: try pypdf or fitz if installed and text is still short (skip noisy pypdf on truncated PDFs)
    if len(result["text"]) < 40 and not result["corrupted"]:
        for mod_name in ("fitz", "pypdf"):
            try:
                if mod_name == "fitz":
                    import fitz  # type: ignore

                    doc = fitz.open(str(path))
                    if doc.is_encrypted:
                        result["encrypted"] = True
                        doc.close()
                        return result
                    result["page_count"] = max(result["page_count"], len(doc))
                    pages_txt = [page.get_text("text") for page in doc]
                    doc.close()
                    joined = "\n".join(pages_txt).strip()
                    if len(joined) > len(result["text"]):
                        result["text"] = joined
                        result["method"] = "pymupdf"
                        result["corrupted"] = False
                    break
                else:
                    import pypdf  # type: ignore

                    reader = pypdf.PdfReader(str(path))
                    if reader.is_encrypted:
                        result["encrypted"] = True
                        return result
                    result["page_count"] = max(result["page_count"], len(reader.pages))
                    pages_txt = [(p.extract_text() or "") for p in reader.pages]
                    joined = "\n".join(pages_txt).strip()
                    if len(joined) > len(result["text"]):
                        result["text"] = joined
                        result["method"] = "pypdf"
                        result["corrupted"] = False
                    break
            except ImportError:
                continue
            except Exception as exc:
                err_s = str(exc).lower()
                if "encrypt" in err_s or "password" in err_s:
                    result["encrypted"] = True
                    return result
                result["warnings"].append(f"{mod_name} extraction error: {snippet(str(exc), 120)}")

    # Detect scanned PDF with no text layer
    if not result["corrupted"] and result["page_count"] > 0 and len(result["text"].strip()) < 25:
        result["ocr_needed"] = True
        if enable_ocr and shutil.which("pdftoppm") and shutil.which("tesseract"):
            try:
                import tempfile

                with tempfile.TemporaryDirectory() as td:
                    prefix = str(Path(td) / "page")
                    subprocess.run(
                        ["pdftoppm", "-png", "-f", "1", "-l", "3", str(path), prefix],
                        capture_output=True,
                        timeout=30,
                        check=False,
                    )
                    ocr_chunks: list[str] = []
                    for img in sorted(Path(td).glob("page*.png")):
                        tproc = subprocess.run(
                            ["tesseract", str(img), "stdout"],
                            capture_output=True,
                            text=True,
                            timeout=30,
                            errors="replace",
                        )
                        if tproc.returncode == 0 and tproc.stdout.strip():
                            ocr_chunks.append(tproc.stdout.strip())
                    if ocr_chunks:
                        result["text"] = "\n".join(ocr_chunks)
                        result["ocr_used"] = True
                        result["ocr_needed"] = False
                        result["method"] = "tesseract_ocr"
            except Exception as exc:  # pragma: no cover
                result["warnings"].append(f"OCR fallback failed: {exc}")
        if result["ocr_needed"]:
            result["warnings"].append(
                "PDF has page structure but little/no extractable text layer (likely scanned image PDF; OCR required)."
            )

    return result


def extract_office_zip(path: Path, ext: str) -> dict[str, Any]:
    """Pure-Python OpenXML (.docx/.xlsx/.pptx) text & core metadata extractor."""
    out: dict[str, Any] = {"text": "", "info_dict": {}, "warnings": [], "corrupted": False}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            # Core properties
            if "docProps/core.xml" in names:
                root = ET.fromstring(zf.read("docProps/core.xml"))
                for elem in root.iter():
                    tag = elem.tag.split("}")[-1].lower()
                    if elem.text and elem.text.strip():
                        if tag in {"title", "creator", "subject", "keywords", "description", "created"}:
                            out["info_dict"][tag] = elem.text.strip()
            chunks: list[str] = []
            if ext == ".docx" and "word/document.xml" in names:
                root = ET.fromstring(zf.read("word/document.xml"))
                for p in root.iter():
                    if p.tag.endswith("}p"):
                        line = "".join(t.text for t in p.iter() if t.tag.endswith("}t") and t.text)
                        if line.strip():
                            chunks.append(line.strip())
            elif ext == ".pptx":
                slide_files = sorted(n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
                for sf in slide_files:
                    root = ET.fromstring(zf.read(sf))
                    texts = [t.text.strip() for t in root.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
                    if texts:
                        chunks.append(" ".join(texts))
            elif ext == ".xlsx":
                if "xl/sharedStrings.xml" in names:
                    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                    for si in root.iter():
                        if si.tag.endswith("}si"):
                            s = "".join(t.text for t in si.iter() if t.tag.endswith("}t") and t.text)
                            if s.strip():
                                chunks.append(s.strip())
            out["text"] = "\n".join(chunks)
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        out["corrupted"] = True
        out["warnings"].append(f"Corrupted OpenXML archive ({ext}): {exc}")
    return out


def parse_bibtex(text: str) -> list[dict[str, Any]]:
    """Parse BibTeX entries with exact starting line numbers."""
    entries: list[dict[str, Any]] = []
    lines = text.splitlines()
    entry_re = re.compile(r"^\s*@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,")
    cur: dict[str, Any] | None = None
    buf: list[str] = []
    start_line = 1

    def flush() -> None:
        nonlocal cur, buf
        if cur is None:
            return
        body = "\n".join(buf)
        fields: dict[str, str] = {}
        for fm in re.finditer(
            r"([A-Za-z0-9_-]+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))",
            body,
            re.DOTALL,
        ):
            k = fm.group(1).strip().lower()
            v = fm.group(2) if fm.group(2) is not None else (fm.group(3) if fm.group(3) is not None else fm.group(4))
            fields[k] = normalize_whitespace(v.replace("{", "").replace("}", ""))
        cur["fields"] = fields
        entries.append(cur)
        cur = None
        buf = []

    for idx, line in enumerate(lines, start=1):
        m = entry_re.match(line)
        if m:
            flush()
            start_line = idx
            cur = {"entry_type": m.group(1).lower(), "cite_key": m.group(2), "line": start_line, "fields": {}}
            buf = [line[m.end():]]
        elif cur is not None:
            buf.append(line)
    flush()
    return entries


def parse_ris(text: str) -> list[dict[str, Any]]:
    """Parse RIS reference records with exact starting line numbers."""
    records: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for idx, line in enumerate(text.splitlines(), start=1):
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"type": val, "line": idx, "authors": [], "keywords": [], "fields": {}}
        elif tag == "ER":
            if cur is not None:
                records.append(cur)
                cur = None
        elif cur is not None:
            if tag in {"AU", "A1"}:
                cur["authors"].append(val)
            elif tag == "KW":
                cur["keywords"].append(val)
            else:
                cur["fields"][tag] = val
    if cur is not None:
        records.append(cur)
    return records


def parse_yaml_frontmatter(text: str) -> tuple[dict[str, Any], int]:
    """Parse simple YAML frontmatter (key: value and list items) without PyYAML."""
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}, 0
    end_idx = -1
    for i in range(1, min(len(lines), 120)):
        if lines[i].strip() in {"---", "..."}:
            end_idx = i
            break
    if end_idx == -1:
        return {}, 0

    meta: dict[str, Any] = {}
    cur_list_key: str | None = None
    for line in lines[1:end_idx]:
        if not line.strip() or line.strip().startswith("#"):
            continue
        lm = re.match(r"^\s*-\s+(.+)$", line)
        if lm and cur_list_key:
            meta.setdefault(cur_list_key, []).append(lm.group(1).strip().strip("\"'"))
            continue
        km = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if km:
            k = km.group(1).strip().lower()
            v = km.group(2).strip()
            if not v:
                meta[k] = []
                cur_list_key = k
            elif v.startswith("[") and v.endswith("]"):
                items = [x.strip().strip("\"'") for x in v[1:-1].split(",") if x.strip()]
                meta[k] = items
                cur_list_key = None
            else:
                meta[k] = v.strip("\"'")
                cur_list_key = None
    return meta, end_idx + 1


def extract_admin_directives(text: str, relpath: str) -> list[dict[str, Any]]:
    """Extract administrative version notes, aliases, and supersession relations."""
    directives: list[dict[str, Any]] = []
    file_ref_re = re.compile(
        r"([A-Za-z0-9_./-]+\.(?:pdf|md|txt|csv|tsv|json|bib|ris|docx|xlsx|pptx|tex))",
        re.IGNORECASE,
    )
    relation_patterns = [
        ("supersedes", re.compile(r"\b(?:supersedes|replaces|official\s+version\s+of|published\s+version\s+of|替代|取代|正式版对应)\b", re.IGNORECASE)),
        ("alias_of", re.compile(r"\b(?:alias\s+of|renamed\s+from|same\s+as|mirror\s+of|duplicate\s+of|别名|更名自|同文件)\b", re.IGNORECASE)),
        ("supplement_of", re.compile(r"\b(?:supplement(?:ary)?\s+(?:of|for|to)|supporting\s+information\s+for|appendix\s+(?:of|for)|补充材料对应)\b", re.IGNORECASE)),
        ("deprecated", re.compile(r"\b(?:deprecated|obsolete|superseded|do\s+not\s+use|archive\s+only|已废弃|已过时|仅归档)\b", re.IGNORECASE)),
        ("version_note", re.compile(r"\b(?:version\s+note|revision|v[1-9]|preprint|camera[- ]ready|version\s+of\s+record|版本说明|修订版)\b", re.IGNORECASE)),
    ]
    for idx, line in enumerate(text.splitlines(), start=1):
        refs = file_ref_re.findall(line)
        if not refs:
            continue
        for rel_type, pat in relation_patterns:
            if pat.search(line):
                directives.append(
                    {
                        "source_file": relpath,
                        "line": idx,
                        "relation": rel_type,
                        "referenced_files": list(dict.fromkeys(refs)),
                        "quote": snippet(line, 220),
                    }
                )
                break
    return directives


def extract_structured_metadata_from_text(
    text: str,
    relpath: str,
    ext: str,
    info_dict: dict[str, Any],
    extraction_method: str,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]:
    """Extract evidence-anchored metadata fields from actual content only.

    Never fabricates missing fields. Every populated field receives a provenance dict.
    """
    meta: dict[str, Any] = {
        "title": None,
        "authors": None,
        "year": None,
        "venue_or_journal": None,
        "doi": None,
        "arxiv_id": None,
        "keywords": None,
        "abstract_excerpt": None,
        "language": None,
    }
    prov: dict[str, dict[str, Any]] = {}
    headings: list[str] = []

    def set_field(field: str, value: Any, locator: str, quote: str, method: str = extraction_method) -> None:
        if value is None:
            return
        if isinstance(value, str) and not value.strip():
            return
        if isinstance(value, list) and not value:
            return
        if meta.get(field) is None:
            meta[field] = value
            prov[field] = {
                "source_file": relpath,
                "method": method,
                "locator": locator,
                "quote": snippet(quote, 200),
            }

    # 1. YAML frontmatter (Markdown/Text)
    fm, body_start_line = parse_yaml_frontmatter(text)
    if fm:
        if "title" in fm and isinstance(fm["title"], str):
            set_field("title", fm["title"], "yaml_frontmatter:title", f"title: {fm['title']}", "yaml_frontmatter")
        for ak in ("authors", "author"):
            if ak in fm:
                raw_a = fm[ak]
                if isinstance(raw_a, list):
                    alist = [str(x).strip() for x in raw_a if str(x).strip()]
                else:
                    alist = [x.strip() for x in re.split(r";|\band\b|,", str(raw_a)) if x.strip()]
                if alist:
                    set_field("authors", alist, f"yaml_frontmatter:{ak}", f"{ak}: {raw_a}", "yaml_frontmatter")
        for yk in ("year", "date"):
            if yk in fm:
                ym = YEAR_RE.search(str(fm[yk]))
                if ym:
                    set_field("year", int(ym.group(1)), f"yaml_frontmatter:{yk}", f"{yk}: {fm[yk]}", "yaml_frontmatter")
        for vk in ("journal", "venue", "booktitle", "conference", "publisher"):
            if vk in fm and isinstance(fm[vk], str):
                set_field("venue_or_journal", fm[vk], f"yaml_frontmatter:{vk}", f"{vk}: {fm[vk]}", "yaml_frontmatter")
        if "doi" in fm:
            dm = DOI_RE.search(str(fm["doi"]))
            if dm:
                set_field("doi", clean_doi(dm.group(1)), "yaml_frontmatter:doi", f"doi: {fm['doi']}", "yaml_frontmatter")
        for ark in ("arxiv", "arxiv_id", "eprint"):
            if ark in fm:
                am = ARXIV_RE.search(str(fm[ark]))
                if am:
                    set_field("arxiv_id", am.group(1), f"yaml_frontmatter:{ark}", f"{ark}: {fm[ark]}", "yaml_frontmatter")
        for kk in ("keywords", "tags"):
            if kk in fm:
                raw_k = fm[kk]
                klist = raw_k if isinstance(raw_k, list) else [x.strip() for x in re.split(r"[,;]", str(raw_k)) if x.strip()]
                if klist:
                    set_field("keywords", klist, f"yaml_frontmatter:{kk}", f"{kk}: {raw_k}", "yaml_frontmatter")

    # 2. Embedded PDF / Office document properties
    if info_dict:
        if "title" in info_dict and len(info_dict["title"]) >= 4:
            set_field("title", info_dict["title"], "embedded_properties:title", info_dict["title"], "embedded_properties")
        for ak in ("author", "creator"):
            if ak in info_dict and info_dict[ak].lower() not in {"unknown", "user", "admin", "microsoft word", "latex"}:
                alist = [x.strip() for x in re.split(r";|\band\b", info_dict[ak]) if x.strip()]
                if alist:
                    set_field("authors", alist, f"embedded_properties:{ak}", info_dict[ak], "embedded_properties")
        if "keywords" in info_dict:
            klist = [x.strip() for x in re.split(r"[,;]", info_dict["keywords"]) if x.strip()]
            if klist:
                set_field("keywords", klist, "embedded_properties:keywords", info_dict["keywords"], "embedded_properties")

    # 3. Line-by-line body parsing (works on Markdown, TXT, LaTeX, extracted PDF text)
    lines = text.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue

        # Collect Markdown headings
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            h_txt = hm.group(2).strip()
            headings.append(h_txt)
            if len(hm.group(1)) == 1 and idx <= 40:
                set_field("title", h_txt, f"line:{idx}", stripped)

        # LaTeX commands
        if ext == ".tex" or "\\title{" in stripped:
            tm = re.search(r"\\title\{([^}]+)\}", stripped)
            if tm:
                set_field("title", normalize_whitespace(tm.group(1)), f"line:{idx}", stripped, "latex_header")
            am = re.search(r"\\author\{([^}]+)\}", stripped)
            if am:
                alist = [normalize_whitespace(x) for x in re.split(r"\\and|,|;", am.group(1)) if x.strip()]
                if alist:
                    set_field("authors", alist, f"line:{idx}", stripped, "latex_header")

        # Explicit labeled header lines (Title:, Authors:, Year:, Journal:, Venue:, DOI:, Keywords:, Abstract:)
        lm = re.match(
            r"^(?:\*\*)?(Title|标题|Authors?|作者|Year|Date|年份|Published|Journal|Venue|Conference|期刊|会议|DOI|arXiv|Keywords?|关键词|Abstract|摘要)(?:\*\*)?\s*[:：]\s*(.+)$",
            stripped,
            re.IGNORECASE,
        )
        if lm and idx <= 120:
            key_raw = lm.group(1).lower()
            val_raw = lm.group(2).strip().strip("*")
            if key_raw in {"title", "标题"}:
                set_field("title", val_raw, f"line:{idx}", stripped)
            elif key_raw in {"author", "authors", "作者"}:
                alist = [x.strip() for x in re.split(r";|\band\b|、|，", val_raw) if x.strip()]
                if len(alist) == 1 and "," in alist[0]:
                    # Distinguish "Last, First" vs "A. Smith, B. Jones"
                    parts = [p.strip() for p in alist[0].split(",") if p.strip()]
                    if len(parts) >= 2 and all(" " in p or "." in p for p in parts):
                        alist = parts
                set_field("authors", alist, f"line:{idx}", stripped)
            elif key_raw in {"year", "date", "年份", "published"}:
                ym = YEAR_RE.search(val_raw)
                if ym:
                    set_field("year", int(ym.group(1)), f"line:{idx}", stripped)
            elif key_raw in {"journal", "venue", "conference", "期刊", "会议"}:
                set_field("venue_or_journal", val_raw, f"line:{idx}", stripped)
            elif key_raw == "doi":
                dm = DOI_RE.search(val_raw)
                if dm:
                    set_field("doi", clean_doi(dm.group(1)), f"line:{idx}", stripped)
            elif key_raw == "arxiv":
                am = ARXIV_RE.search(val_raw)
                if am:
                    set_field("arxiv_id", am.group(1), f"line:{idx}", stripped)
            elif key_raw in {"keyword", "keywords", "关键词"}:
                klist = [x.strip() for x in re.split(r"[,;；、]", val_raw) if x.strip()]
                set_field("keywords", klist, f"line:{idx}", stripped)
            elif key_raw in {"abstract", "摘要"}:
                set_field("abstract_excerpt", snippet(val_raw, 400), f"line:{idx}", stripped)

        # Inline DOI / arXiv anywhere in first 200 lines
        if idx <= 200:
            if meta["doi"] is None:
                dm = DOI_RE.search(stripped)
                if dm:
                    set_field("doi", clean_doi(dm.group(1)), f"line:{idx}", stripped)
            if meta["arxiv_id"] is None and ("arxiv" in stripped.lower()):
                am = ARXIV_RE.search(stripped)
                if am:
                    set_field("arxiv_id", am.group(1), f"line:{idx}", stripped)

        # Inline Abstract block header (e.g. "## Abstract" followed by paragraph)
        if meta["abstract_excerpt"] is None and re.match(r"^(?:#{1,3}\s*)?(?:abstract|摘要)\s*$", stripped, re.IGNORECASE):
            para_lines: list[str] = []
            for j in range(idx, min(len(lines), idx + 10)):
                nxt = lines[j].strip()
                if not nxt:
                    if para_lines:
                        break
                    continue
                if nxt.startswith("#"):
                    break
                para_lines.append(nxt)
            if para_lines:
                joined_abs = " ".join(para_lines)
                set_field("abstract_excerpt", snippet(joined_abs, 400), f"line:{idx + 1}", joined_abs)

    # 4. Heuristic title from first prominent non-metadata line (only if text looks like a document)
    if meta["title"] is None and ext in {".pdf", ".docx", ".md", ".txt", ".tex"}:
        start = max(body_start_line, 0)
        for idx, line in enumerate(lines[start : start + 15], start=start + 1):
            s = line.strip()
            if not s or len(s) < 8 or len(s) > 220:
                continue
            if re.match(r"^(?:doi|arxiv|http|copyright|©|page\s+\d+|submitted|received|accepted)", s, re.IGNORECASE):
                continue
            if ":" in s[:20] and not s.startswith("#"):
                continue
            set_field("title", s.lstrip("#").strip(), f"line:{idx}", s, "first_heading_line")
            break

    # 5. Heuristic year from publication/copyright/arXiv line if still missing
    if meta["year"] is None:
        if meta["arxiv_id"]:
            y_two = int(meta["arxiv_id"][:2])
            yr = 2000 + y_two if y_two <= 35 else 1900 + y_two
            set_field("year", yr, "derived_from:arxiv_id", f"arXiv:{meta['arxiv_id']}", "arxiv_id_year")
        else:
            for idx, line in enumerate(lines[:120], start=1):
                if re.search(r"\b(?:published|copyright|©|accepted|proceedings|journal|vol\.|volume|preprint|发表|出版)\b", line, re.IGNORECASE):
                    ym = YEAR_RE.search(line)
                    if ym:
                        set_field("year", int(ym.group(1)), f"line:{idx}", line)
                        break

    # 6. Detect primary language from actual extracted text
    if text.strip():
        cjk_chars = sum(1 for ch in text[:4000] if "\u4e00" <= ch <= "\u9fff")
        latin_chars = sum(1 for ch in text[:4000] if ("a" <= ch.lower() <= "z"))
        if cjk_chars >= 20 and latin_chars >= 40:
            lang = "zh-en-mixed"
        elif cjk_chars >= 15:
            lang = "zh"
        elif latin_chars >= 20:
            lang = "en"
        else:
            lang = "unknown"
        set_field("language", lang, "body_char_distribution", f"cjk={cjk_chars}, latin={latin_chars}", "script_detection")

    return meta, prov, headings


def inspect_file(path: Path, root_dir: Path, enable_ocr: bool = False) -> dict[str, Any]:
    """Perform full physical + textual inspection of a single file."""
    relpath = path.relative_to(root_dir).as_posix()
    ext = path.suffix.lower()
    record: dict[str, Any] = {
        "source_relpath": relpath,
        "filename": path.name,
        "extension": ext,
        "permissions_and_provenance": {
            "original_relpath": relpath,
            "mode_octal": None,
            "readable": False,
            "writable": False,
            "is_symlink": path.is_symlink(),
            "symlink_target": None,
            "size_bytes": None,
            "mtime_utc": None,
            "source_origin_hint": "unknown",
            "access_error": None,
        },
        "file_type": {
            "extension": ext or "(none)",
            "detected_magic": "unknown",
            "extension_mismatch_warning": None,
            "page_count": None,
            "encoding": None,
            "encoding_warnings": [],
            "is_empty": False,
            "is_corrupted": False,
            "is_encrypted": False,
            "ocr_needed": False,
            "ocr_used": False,
        },
        "sha256": None,
        "extraction_method": "none",
        "extracted_text": "",
        "text_length": 0,
        "headings": [],
        "raw_metadata": {},
        "raw_provenance": {},
        "structured_records": [],
        "admin_directives": [],
        "csv_columns": [],
        "csv_row_count": None,
        "json_top_keys": [],
        "warnings": [],
    }

    # Stat & permissions
    try:
        if path.is_symlink():
            try:
                record["permissions_and_provenance"]["symlink_target"] = os.readlink(path)
            except OSError:
                record["permissions_and_provenance"]["symlink_target"] = "(unreadable_symlink_target)"
        st = path.stat()
        record["permissions_and_provenance"]["mode_octal"] = oct(stat.S_IMODE(st.st_mode))
        record["permissions_and_provenance"]["size_bytes"] = st.st_size
        record["permissions_and_provenance"]["mtime_utc"] = dt.datetime.fromtimestamp(
            st.st_mtime, tz=dt.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        record["permissions_and_provenance"]["readable"] = os.access(path, os.R_OK)
        record["permissions_and_provenance"]["writable"] = os.access(path, os.W_OK)
    except OSError as exc:
        record["permissions_and_provenance"]["access_error"] = str(exc)
        record["warnings"].append(f"Stat/access error: {exc}")
        return record

    # Read bytes safely
    try:
        raw = path.read_bytes()
        record["permissions_and_provenance"]["readable"] = True
    except OSError as exc:
        record["permissions_and_provenance"]["readable"] = False
        record["permissions_and_provenance"]["access_error"] = str(exc)
        record["warnings"].append(f"Permission denied or read failure: {exc}")
        return record

    record["sha256"] = hashlib.sha256(raw).hexdigest()
    if len(raw) == 0:
        record["file_type"]["detected_magic"] = "empty_file"
        record["file_type"]["is_empty"] = True
        record["warnings"].append("Zero-byte empty file; no content available for classification.")
        return record

    magic, mismatch = detect_magic(raw[:4096], ext)
    record["file_type"]["detected_magic"] = magic
    record["file_type"]["extension_mismatch_warning"] = mismatch
    if mismatch:
        record["warnings"].append(mismatch)

    # Dispatch by magic/format
    info_dict: dict[str, Any] = {}
    text = ""
    method = "none"

    if magic == "pdf":
        pdf_res = extract_pdf(path, raw, enable_ocr=enable_ocr)
        text = pdf_res["text"]
        info_dict = pdf_res["info_dict"]
        method = pdf_res["method"]
        record["file_type"]["page_count"] = pdf_res["page_count"]
        record["file_type"]["is_encrypted"] = pdf_res["encrypted"]
        record["file_type"]["is_corrupted"] = pdf_res["corrupted"]
        record["file_type"]["ocr_needed"] = pdf_res["ocr_needed"]
        record["file_type"]["ocr_used"] = pdf_res["ocr_used"]
        record["warnings"].extend(pdf_res["warnings"])

    elif magic.startswith("office_"):
        off_res = extract_office_zip(path, ext)
        text = off_res["text"]
        info_dict = off_res["info_dict"]
        method = "openxml_xml"
        record["file_type"]["is_corrupted"] = off_res["corrupted"]
        record["warnings"].extend(off_res["warnings"])

    elif magic in {"text", "text_utf16", "html", "text_spoofed_as_pdf"}:
        text, enc, enc_warns = decode_text_bytes(raw)
        record["file_type"]["encoding"] = enc
        record["file_type"]["encoding_warnings"] = enc_warns
        record["warnings"].extend(enc_warns)
        method = "text_decode"
        if magic == "text_spoofed_as_pdf" or (ext == ".pdf" and magic != "pdf"):
            record["file_type"]["is_corrupted"] = True

    elif magic == "unknown_binary":
        record["file_type"]["is_corrupted"] = ext in TEXT_EXTENSIONS or ext == ".pdf"
        record["warnings"].append("Opaque binary file; text extraction skipped.")
        return record
    else:
        record["warnings"].append(f"Non-text binary format ({magic}); metadata limited to filesystem properties.")
        return record

    record["extraction_method"] = method
    record["extracted_text"] = text[:20000]
    record["text_length"] = len(text)

    # Format-specific structured parsers
    if ext == ".bib" and text.strip():
        bib_entries = parse_bibtex(text)
        record["structured_records"] = bib_entries
        if len(bib_entries) == 1:
            f = bib_entries[0]["fields"]
            if "title" in f:
                info_dict["title"] = f["title"]
            if "author" in f:
                info_dict["author"] = f["author"]
            if "keywords" in f:
                info_dict["keywords"] = f["keywords"]
    elif ext == ".ris" and text.strip():
        ris_entries = parse_ris(text)
        record["structured_records"] = ris_entries
    elif ext in {".csv", ".tsv"} and text.strip():
        delim = "\t" if ext == ".tsv" else ","
        try:
            reader = csv.reader(io.StringIO(text))
            rows = list(reader)
            if rows:
                record["csv_columns"] = [c.strip() for c in rows[0]]
                record["csv_row_count"] = max(len(rows) - 1, 0)
        except csv.Error as exc:
            record["warnings"].append(f"CSV parse warning: {exc}")
    elif ext == ".json" and text.strip():
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                record["json_top_keys"] = sorted(str(k) for k in parsed.keys())
                # Populate info_dict from single metadata JSON object if recognizable
                if "title" in parsed and isinstance(parsed["title"], str):
                    info_dict["title"] = parsed["title"]
                if "authors" in parsed and isinstance(parsed["authors"], list):
                    info_dict["author"] = "; ".join(str(x) for x in parsed["authors"])
                elif "author" in parsed and isinstance(parsed["author"], str):
                    info_dict["author"] = parsed["author"]
        except json.JSONDecodeError as exc:
            record["file_type"]["is_corrupted"] = True
            record["warnings"].append(f"Malformed JSON: {exc}")

    # Extract provenance-anchored metadata from text & info_dict
    meta, prov, headings = extract_structured_metadata_from_text(
        text=text,
        relpath=relpath,
        ext=ext,
        info_dict=info_dict,
        extraction_method=method,
    )

    # Supplement JSON/BibTeX/RIS specific fields with exact provenance
    if ext == ".json" and not record["file_type"]["is_corrupted"] and text.strip():
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                for jf, mf in (("year", "year"), ("journal", "venue_or_journal"), ("venue", "venue_or_journal"), ("doi", "doi"), ("arxiv_id", "arxiv_id")):
                    if meta.get(mf) is None and parsed.get(jf) is not None:
                        val = parsed[jf]
                        if mf == "year":
                            ym = YEAR_RE.search(str(val))
                            if ym:
                                meta["year"] = int(ym.group(1))
                                prov["year"] = {"source_file": relpath, "method": "json_key", "locator": f"$.{jf}", "quote": f"{jf}: {val}"}
                        elif mf == "doi":
                            dm = DOI_RE.search(str(val))
                            if dm:
                                meta["doi"] = clean_doi(dm.group(1))
                                prov["doi"] = {"source_file": relpath, "method": "json_key", "locator": f"$.{jf}", "quote": f"{jf}: {val}"}
                        else:
                            meta[mf] = str(val).strip()
                            prov[mf] = {"source_file": relpath, "method": "json_key", "locator": f"$.{jf}", "quote": snippet(str(val), 160)}
                if meta.get("keywords") is None and isinstance(parsed.get("keywords"), list):
                    meta["keywords"] = [str(k).strip() for k in parsed["keywords"] if str(k).strip()]
                    prov["keywords"] = {"source_file": relpath, "method": "json_key", "locator": "$.keywords", "quote": snippet(str(parsed["keywords"]), 160)}
        except json.JSONDecodeError:
            pass

    if ext == ".bib" and len(record["structured_records"]) == 1:
        be = record["structured_records"][0]
        bf = be["fields"]
        bline = be["line"]
        if meta["year"] is None and "year" in bf and YEAR_RE.search(bf["year"]):
            meta["year"] = int(YEAR_RE.search(bf["year"]).group(1))
            prov["year"] = {"source_file": relpath, "method": "bibtex_field", "locator": f"line:{bline}:year", "quote": f"year = {{{bf['year']}}}"}
        for vk in ("journal", "booktitle"):
            if meta["venue_or_journal"] is None and vk in bf:
                meta["venue_or_journal"] = bf[vk]
                prov["venue_or_journal"] = {"source_file": relpath, "method": "bibtex_field", "locator": f"line:{bline}:{vk}", "quote": f"{vk} = {{{bf[vk]}}}"}
        if meta["doi"] is None and "doi" in bf and DOI_RE.search(bf["doi"]):
            meta["doi"] = clean_doi(DOI_RE.search(bf["doi"]).group(1))
            prov["doi"] = {"source_file": relpath, "method": "bibtex_field", "locator": f"line:{bline}:doi", "quote": f"doi = {{{bf['doi']}}}"}

    # Administrative directives
    if text.strip():
        record["admin_directives"] = extract_admin_directives(text, relpath)

    # Infer source origin hint transparently from actual evidence
    low_txt = text[:4000].lower()
    if meta.get("arxiv_id") or "arxiv" in low_txt:
        origin = "arxiv_preprint"
    elif "biorxiv" in low_txt or "medrxiv" in low_txt or "chemrxiv" in low_txt:
        origin = "preprint_server"
    elif meta.get("doi"):
        origin = f"publisher_doi:{meta['doi'].split('/')[0]}"
    elif ext in {".bib", ".ris"}:
        origin = "bibliography_export"
    elif record["admin_directives"]:
        origin = "local_admin_note"
    elif ext in {".csv", ".tsv"}:
        origin = "tabular_data_file"
    else:
        origin = "local_file"
    record["permissions_and_provenance"]["source_origin_hint"] = origin

    record["raw_metadata"] = meta
    record["raw_provenance"] = prov
    record["headings"] = headings[:20]
    return record


def scan_directory(input_dir: Path, enable_ocr: bool = False) -> dict[str, Any]:
    """Scan all files recursively in deterministic sorted order."""
    input_dir = input_dir.resolve()
    files: list[Path] = []
    if input_dir.exists() and input_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(input_dir):
            dirnames.sort()
            # Skip hidden VCS / cache dirs
            dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".ipynb_checkpoints"}]
            for fname in sorted(filenames):
                if fname.endswith(".pyc"):
                    continue
                files.append(Path(dirpath) / fname)

    records = [inspect_file(p, input_dir, enable_ocr=enable_ocr) for p in files]
    return {
        "schema_version": "1.0.0",
        "scanned_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "input_dir": str(input_dir),
        "total_files": len(records),
        "records": records,
    }
