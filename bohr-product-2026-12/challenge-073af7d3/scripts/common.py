#!/usr/bin/env python3
"""Shared stdlib-first utilities for Research Frontier & Trend Analysis."""

from __future__ import annotations

import html
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True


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
    "model", "models", "system", "systems", "data", "performance", "high",
    "low", "large", "small", "two", "three", "one", "first", "second",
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


def strip_markup(text: Any) -> str:
    """Remove JATS/XML/HTML tags (common in Crossref/EuropePMC abstracts) and normalize whitespace."""
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"<[^>]+>", " ", s)
    return " ".join(s.split()).strip()


def reconstruct_openalex_abstract(inverted_index: Any) -> str:
    """Reconstruct readable abstract text from OpenAlex abstract_inverted_index dict."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    pos_map: Dict[int, str] = {}
    for token, positions in inverted_index.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                pos_map[pos] = str(token)
    if not pos_map:
        return ""
    return " ".join(pos_map[i] for i in sorted(pos_map))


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
    s = strip_markup(title).lower()
    s = re.sub(r"[\s\-_:/,.;!?\"'()\[\]{}]+", " ", s)
    return " ".join(s.split())


def extract_year_month(val: Any) -> Tuple[Optional[int], Optional[int]]:
    """Extract (year, optional_month) from int, ISO string, or Crossref date-parts dict."""
    if val is None or isinstance(val, bool):
        return None, None
    if isinstance(val, dict):
        dp = val.get("date-parts") or val.get("date_parts")
        if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
            y = safe_int(dp[0][0])
            m = safe_int(dp[0][1]) if len(dp[0]) >= 2 else None
            if y is not None and YEAR_MIN <= y <= YEAR_MAX:
                return y, (m if m is not None and 1 <= m <= 12 else None)
        if "date-time" in val:
            return extract_year_month(val["date-time"])
        return None, None
    if isinstance(val, int):
        return (val, None) if YEAR_MIN <= val <= YEAR_MAX else (None, None)
    s = str(val).strip()
    if not s:
        return None, None
    m_iso = re.search(r"\b(19\d{2}|20[0-3]\d)[-/.](0?[1-9]|1[0-2])(?:[-/.]\d{1,2})?\b", s)
    if m_iso:
        y = int(m_iso.group(1))
        mo = int(m_iso.group(2))
        if YEAR_MIN <= y <= YEAR_MAX:
            return y, mo
    m_yr = re.search(r"\b(19\d{2}|20[0-3]\d)\b", s)
    if not m_yr:
        return None, None
    y = int(m_yr.group(1))
    return (y, None) if YEAR_MIN <= y <= YEAR_MAX else (None, None)


def extract_year_int(val: Any) -> Optional[int]:
    """Extract a plausible 4-digit publication year from int/str/date-parts."""
    y, _ = extract_year_month(val)
    return y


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
        ("pubYear", "published_year"),
        ("published-print", "published_year"),
        ("published_print", "published_year"),
        ("publication_date", "published_year"),
        ("firstPublicationDate", "published_year"),
        ("published", "published_year"),
        ("issued", "published_year"),
        ("year", "reported_year"),
        ("date", "reported_year"),
        ("online_year", "online_year"),
        ("epub_year", "online_year"),
        ("online_date", "online_year"),
        ("published-online", "online_year"),
        ("published_online", "online_year"),
        ("electronicPublicationDate", "online_year"),
        ("preprint_year", "preprint_year"),
        ("arxiv_year", "preprint_year"),
        ("preprint_date", "preprint_year"),
        ("submitted_date", "preprint_year"),
        ("created_year", "metadata_year"),
        ("created_date", "metadata_year"),
        ("created", "metadata_year"),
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

    # Check venue/source_type/pubType hints for preprints
    pub_types = record.get("pubTypeList")
    pub_type_str = ""
    if isinstance(pub_types, dict):
        pub_type_str = " ".join(str(x) for x in (pub_types.get("pubType") or []))
    elif isinstance(pub_types, list):
        pub_type_str = " ".join(str(x) for x in pub_types)

    venue_parts = [
        record.get("venue"),
        record.get("journal"),
        record.get("journalTitle"),
        record.get("source_type"),
        record.get("type"),
        record.get("source"),
        pub_type_str,
    ]
    container = record.get("container-title")
    if isinstance(container, list) and container:
        venue_parts.append(container[0])
    elif isinstance(container, str):
        venue_parts.append(container)
    venue = " ".join(str(p) for p in venue_parts if p).lower()
    is_preprint_venue = any(
        tag in venue
        for tag in ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn", "preprint", "posted-content")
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


def resolve_observed_month(record: Dict[str, Any], primary_year: Optional[int]) -> Optional[int]:
    """Extract observed publication month for primary_year if present in record date fields."""
    if primary_year is None:
        return None
    for key in (
        "publication_date",
        "firstPublicationDate",
        "published-print",
        "published",
        "issued",
        "date",
        "published-online",
        "online_date",
        "electronicPublicationDate",
        "preprint_date",
        "submitted_date",
        "created_date",
        "created",
    ):
        if key in record and record[key] not in (None, ""):
            y, mo = extract_year_month(record[key])
            if y == primary_year and mo is not None:
                return mo
    arxiv_val = str(record.get("arxiv_id") or record.get("eprint") or "")
    m_arxiv = re.search(r"\b(\d{2})(0[1-9]|1[0-2])\.\d{4,5}\b", arxiv_val)
    if m_arxiv:
        yy = int(m_arxiv.group(1))
        ay = 2000 + yy if yy <= 35 else 1900 + yy
        if ay == primary_year:
            return int(m_arxiv.group(2))
    return None


def extract_verbatim_sentence(text: str, cues: List[str], max_len: int = 260) -> str:
    """Return the verbatim sentence containing the first matched cue, falling back to text prefix."""
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？;；])\s+", cleaned) if s.strip()]
    for sent in sentences:
        for cue in cues:
            try:
                if re.search(cue, sent, re.I):
                    return sent[:max_len]
            except re.error:
                if cue.lower() in sent.lower():
                    return sent[:max_len]
    return cleaned[:max_len]


def tokenize_terms(text: str) -> List[str]:
    """Tokenize English/alphanumeric technical terms and CJK segments."""
    if not text:
        return []
    tokens: List[str] = []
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
    """Convert string/list/dict metadata fields into a clean list of strings."""
    if val is None:
        return []
    if isinstance(val, list):
        out: List[str] = []
        for item in val:
            if isinstance(item, dict):
                # Support Crossref author dicts, OpenAlex concept/topic/authorship dicts
                if "display_name" in item:
                    s = str(item["display_name"]).strip()
                elif isinstance(item.get("author"), dict) and item["author"].get("display_name"):
                    s = str(item["author"]["display_name"]).strip()
                elif item.get("family") or item.get("given"):
                    s = " ".join(p for p in [str(item.get("given") or "").strip(), str(item.get("family") or "").strip()] if p)
                elif item.get("name"):
                    s = str(item["name"]).strip()
                else:
                    s = ""
            else:
                s = str(item).strip()
            if s:
                out.append(s)
        return out
    if isinstance(val, dict):
        # Support EuropePMC keywordList: {"keyword": [...]}
        for sub_key in ("keyword", "keywords", "item", "items", "pubType"):
            if isinstance(val.get(sub_key), list):
                return normalize_list_field(val[sub_key])
        return []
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
