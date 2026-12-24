#!/usr/bin/env python3
"""Shared stdlib-first utilities for Research Frontier & Trend Analysis."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


STOPWORDS_EN = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can",
    "could", "did", "do", "does", "done", "due", "during", "each", "either",
    "et", "al", "for", "from", "further", "had", "has", "have", "having", "he",
    "her", "here", "hers", "herself", "him", "himself", "his", "how", "however",
    "i", "if", "in", "into", "is", "it", "its", "itself", "may", "might",
    "more", "most", "much", "must", "no", "nor", "not", "now", "of", "on",
    "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own",
    "paper", "papers", "propose", "proposed", "provide", "result", "results",
    "same", "she", "should", "show", "shows", "shown", "since", "so", "some",
    "study", "studies", "such", "than", "that", "the", "their", "theirs",
    "them", "themselves", "then", "there", "these", "they", "this", "those",
    "through", "thus", "to", "too", "toward", "towards", "under", "until",
    "up", "use", "used", "using", "various", "very", "was", "we", "were",
    "what", "when", "where", "which", "while", "who", "whom", "why", "will",
    "with", "within", "without", "work", "would", "you", "your", "yours",
    "method", "methods", "approach", "approaches", "analysis", "review",
    "based", "via", "across", "among", "between", "new", "novel", "recent",
}

YEAR_MIN = 1900
YEAR_MAX = 2035


def read_text_utf8(path: Path) -> str:
    """Read a UTF-8 text file (stripping optional BOM)."""
    return path.read_text(encoding="utf-8-sig")


def write_text_utf8(path: Path, text: str) -> None:
    """Write a UTF-8 text file, creating parent directories if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def read_json(path: Path) -> Any:
    """Read and parse a JSON file as UTF-8."""
    return json.loads(read_text_utf8(path))


def write_json(path: Path, data: Any) -> None:
    """Write deterministic UTF-8 JSON with allow_nan=False."""
    issues = find_non_finite(data)
    if issues:
        raise ValueError(f"Non-finite numeric values found in JSON payload: {issues[:5]}")
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    write_text_utf8(path, text)


def find_non_finite(obj: Any, path: str = "$") -> List[str]:
    """Return JSON paths of any NaN or Inf float values."""
    issues: List[str] = []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            issues.append(f"{path}={obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(find_non_finite(v, f"{path}.{k}"))
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            issues.extend(find_non_finite(item, f"{path}[{idx}]"))
    return issues


def safe_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """Parse a finite float or return default."""
    if value is None or isinstance(value, bool):
        return default
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return f


def safe_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    """Parse an integer or return default."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if not s:
        return default
    try:
        f = float(s)
        if not math.isfinite(f):
            return default
        return int(f)
    except ValueError:
        return default


def safe_round(value: float, digits: int = 6) -> float:
    """Round finite float cleanly; raises ValueError on NaN/Inf."""
    if not math.isfinite(value):
        raise ValueError(f"Cannot round non-finite value: {value!r}")
    return round(float(value), digits)


def normalize_doi(doi: Any) -> str:
    """Normalize DOI strings by stripping common URL prefixes and lowercasing."""
    if not doi:
        return ""
    s = str(doi).strip().lower()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    return s.strip()


def normalize_title(title: Any) -> str:
    """Normalize title for deduplication."""
    if not title:
        return ""
    s = str(title).strip().lower()
    s = re.sub(r"[\s\-_:/,.;!?\"'()\[\]{}]+", " ", s)
    return " ".join(s.split())


def extract_year_int(val: Any) -> Optional[int]:
    """Extract a plausible 4-digit publication year from int/str."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if YEAR_MIN <= val <= YEAR_MAX else None
    s = str(val).strip()
    if not s:
        return None
    m = re.search(r"\b(19\d{2}|20[0-3]\d)\b", s)
    if not m:
        return None
    y = int(m.group(1))
    return y if YEAR_MIN <= y <= YEAR_MAX else None


def parse_year_with_basis(
    record: Dict[str, Any], raw_text: str = ""
) -> Tuple[Optional[int], str, Dict[str, int]]:
    """Resolve primary year, its provenance basis, and all observed date candidates.

    Returns (primary_year, year_basis, date_candidates).
    """
    candidates: Dict[str, int] = {}

    field_priority = [
        ("published_year", "published_year"),
        ("publication_year", "published_year"),
        ("pub_year", "published_year"),
        ("year", "reported_year"),
        ("publication_date", "published_year"),
        ("published", "published_year"),
        ("date", "reported_year"),
        ("online_year", "online_year"),
        ("epub_year", "online_year"),
        ("online_date", "online_year"),
        ("preprint_year", "preprint_year"),
        ("arxiv_year", "preprint_year"),
        ("preprint_date", "preprint_year"),
        ("submitted_date", "preprint_year"),
        ("created_year", "metadata_year"),
    ]

    for key, basis in field_priority:
        if key in record and record[key] not in (None, ""):
            y = extract_year_int(record[key])
            if y is not None and basis not in candidates:
                candidates[basis] = y

    # Inspect arXiv IDs (YYMM.NNNNN)
    arxiv_val = str(record.get("arxiv_id") or record.get("eprint") or "")
    m_arxiv = re.search(r"\b(\d{2})(0[1-9]|1[0-2])\.\d{4,5}\b", arxiv_val)
    if m_arxiv:
        yy = int(m_arxiv.group(1))
        arxiv_y = 2000 + yy if yy <= 35 else 1900 + yy
        candidates.setdefault("preprint_year", arxiv_y)

    # Check venue/source_type hints if only "reported_year" is present
    venue = str(
        record.get("venue")
        or record.get("journal")
        or record.get("source_type")
        or record.get("source")
        or ""
    ).lower()
    is_preprint_venue = any(
        tag in venue for tag in ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn", "preprint")
    )

    if "published_year" in candidates and not is_preprint_venue:
        return candidates["published_year"], "published_year", candidates
    if "reported_year" in candidates:
        inferred_basis = "preprint_year" if is_preprint_venue else "published_year"
        return candidates["reported_year"], inferred_basis, candidates
    if "published_year" in candidates:
        return candidates["published_year"], "preprint_year" if is_preprint_venue else "published_year", candidates
    if "online_year" in candidates:
        return candidates["online_year"], "online_year", candidates
    if "preprint_year" in candidates:
        return candidates["preprint_year"], "preprint_year", candidates
    if "metadata_year" in candidates:
        return candidates["metadata_year"], "metadata_year", candidates

    # Last resort: infer from raw text citation / arXiv string
    if raw_text:
        m_arx_txt = re.search(r"arXiv:\s*(\d{2})(0[1-9]|1[0-2])\.\d{4,5}", raw_text, re.I)
        if m_arx_txt:
            yy = int(m_arx_txt.group(1))
            y = 2000 + yy if yy <= 35 else 1900 + yy
            candidates["inferred_preprint_year"] = y
            return y, "inferred_from_text", candidates
        m_txt = re.search(r"\b(19\d{2}|20[0-3]\d)\b", raw_text[:1500])
        if m_txt:
            y = int(m_txt.group(1))
            candidates["inferred_year"] = y
            return y, "inferred_from_text", candidates

    return None, "missing", candidates


def tokenize_terms(text: str) -> List[str]:
    """Tokenize English/alphanumeric technical terms and CJK segments."""
    if not text:
        return []
    tokens: List[str] = []
    # Capture hyphenated/alphanumeric words or CJK sequences
    raw_parts = re.findall(r"[A-Za-z][A-Za-z0-9\-/+]{1,35}|[\u4e00-\u9fff]{2,8}", text)
    for part in raw_parts:
        if re.match(r"^[\u4e00-\u9fff]+$", part):
            tokens.append(part)
            continue
        low = part.lower().strip("-+/")
        if len(low) < 2 or low in STOPWORDS_EN:
            continue
        if low.isdigit():
            continue
        tokens.append(low)
    return tokens


def extract_pdf_text(pdf_path: Path) -> Tuple[str, str]:
    """Extract text from a PDF using pdftotext CLI or optional Python PDF libs.

    Returns (extracted_text, status_note). Never raises on missing tools.
    """
    if not pdf_path.exists():
        return "", "pdf_file_not_found"

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-enc", "UTF-8", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0:
                txt = (proc.stdout or "").strip()
                if txt:
                    return txt, "ok_pdftotext"
                return "", "pdf_empty_or_scanned_needs_ocr"
        except (OSError, subprocess.SubprocessError):
            pass

    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(pdf_path))
            pages = [(p.extract_text() or "") for p in reader.pages]
            txt = "\n\n".join(pages).strip()
            if txt:
                return txt, f"ok_{mod_name}"
            return "", "pdf_empty_or_scanned_needs_ocr"
        except Exception:
            continue

    try:
        fitz = __import__("fitz")
        doc = fitz.open(str(pdf_path))
        pages = [page.get_text("text") for page in doc]
        txt = "\n\n".join(pages).strip()
        if txt:
            return txt, "ok_pymupdf"
        return "", "pdf_empty_or_scanned_needs_ocr"
    except Exception:
        pass

    return "", "pdf_extractor_unavailable"


def normalize_list_field(val: Any) -> List[str]:
    """Convert string/list/None metadata fields into a clean list of strings."""
    if val is None:
        return []
    if isinstance(val, list):
        out: List[str] = []
        for item in val:
            s = str(item).strip()
            if s:
                out.append(s)
        return out
    s = str(val).strip()
    if not s:
        return []
    if ";" in s:
        parts = [p.strip() for p in s.split(";")]
    elif "|" in s:
        parts = [p.strip() for p in s.split("|")]
    elif "," in s and len(s) < 300:
        parts = [p.strip() for p in s.split(",")]
    else:
        parts = [s]
    return [p for p in parts if p]
