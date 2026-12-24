#!/usr/bin/env python3
"""Shared utilities for research topic selection and novelty evaluation."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

EN_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can",
    "could", "did", "do", "does", "done", "due", "during", "each", "either",
    "for", "from", "further", "had", "has", "have", "having", "how", "however",
    "if", "in", "into", "is", "it", "its", "may", "might", "more", "most",
    "must", "no", "nor", "not", "of", "on", "only", "or", "other", "our",
    "out", "over", "per", "same", "should", "since", "so", "some", "such",
    "than", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "those", "through", "to", "under", "until", "up", "upon", "use",
    "used", "using", "via", "was", "we", "were", "what", "when", "where",
    "which", "while", "who", "will", "with", "within", "without", "would",
}

ZH_STOPCHARS: Set[str] = set("的了和与在是对为及等中将把被由从到以可能并或但而也不无有")

PLACEHOLDER_TOKENS: Set[str] = {
    "todo", "tbd", "xxx", "placeholder", "none_provided", "dummy",
    "待补充", "待定", "占位符",
}


def read_utf8_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Read a UTF-8 text file safely, returning (content, error)."""
    try:
        text = path.read_text(encoding="utf-8")
        return text, None
    except FileNotFoundError:
        return None, f"File not found: {path}"
    except UnicodeDecodeError as exc:
        return None, f"Invalid UTF-8 encoding in {path}: {exc}"
    except OSError as exc:
        return None, f"OS error reading {path}: {exc}"


def read_json_file(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    """Read and parse a UTF-8 JSON file, returning (parsed_obj, error)."""
    text, err = read_utf8_text(path)
    if err is not None or text is None:
        return None, err
    if not text.strip():
        return None, f"Empty JSON file: {path}"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"Malformed JSON in {path} (line {exc.lineno}, col {exc.colno}): {exc.msg}"
    finite_err = check_finite(data)
    if finite_err:
        return None, f"Non-finite numeric value in {path}: {finite_err}"
    return data, None


def check_finite(obj: Any, loc: str = "root") -> Optional[str]:
    """Verify that no float anywhere in obj is NaN or Inf."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return f"Non-finite float {obj!r} at {loc}"
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            err = check_finite(v, f"{loc}.{k}")
            if err:
                return err
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            err = check_finite(item, f"{loc}[{idx}]")
            if err:
                return err
    return None


def write_json_file(path: Path, payload: Any) -> None:
    """Write strictly finite UTF-8 JSON to disk."""
    err = check_finite(payload)
    if err:
        raise ValueError(f"Cannot serialize non-finite JSON: {err}")
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_text(rendered, encoding="utf-8")


def write_utf8_text(path: Path, text: str) -> None:
    """Write UTF-8 text to disk, creating parent directories if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def tokenize(text: str) -> List[str]:
    """Tokenize English/technical terms and Chinese character bigrams/terms."""
    if not text or not isinstance(text, str):
        return []
    tokens: List[str] = []
    # 1. ASCII / Latin alphanumeric and hyphen/underscore technical tokens
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.\-+]*", text.lower()):
        cleaned = raw.strip("._-+")
        if len(cleaned) >= 2 and cleaned not in EN_STOPWORDS:
            tokens.append(cleaned)
    # 2. CJK contiguous sequences -> filtered bigrams (and unigrams for singletons)
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        filtered = [ch for ch in seg if ch not in ZH_STOPCHARS]
        if not filtered:
            continue
        if len(filtered) == 1:
            tokens.append(filtered[0])
        else:
            for i in range(len(filtered) - 1):
                tokens.append(filtered[i] + filtered[i + 1])
            if len(filtered) <= 4:
                tokens.append("".join(filtered))
    return tokens


def token_set(text: str) -> Set[str]:
    """Return unique tokens for text."""
    return set(tokenize(text))


def similarity_score(text_a: str, text_b: str) -> float:
    """Compute a bounded [0.0, 1.0] lexical similarity blending Jaccard and overlap."""
    sa = token_set(text_a)
    sb = token_set(text_b)
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    if inter == 0:
        return 0.0
    jaccard = inter / len(sa | sb)
    overlap = inter / min(len(sa), len(sb))
    return round(0.55 * jaccard + 0.45 * overlap, 4)


def shared_terms(text_a: str, text_b: str, limit: int = 10) -> List[str]:
    """Return sorted representative shared terms between two texts."""
    sa = token_set(text_a)
    sb = token_set(text_b)
    common = sorted(sa & sb, key=lambda x: (-len(x), x))
    return common[:limit]


def as_text(val: Any) -> str:
    """Normalize string, list of strings, or scalar values to clean text."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (list, tuple)):
        parts = [as_text(x) for x in val]
        return "; ".join(p for p in parts if p)
    if isinstance(val, dict):
        parts = [f"{k}: {as_text(v)}" for k, v in val.items() if as_text(v)]
        return "; ".join(parts)
    return str(val).strip()


def as_list(val: Any) -> List[str]:
    """Normalize a string or list into a non-empty list of stripped strings."""
    if val is None:
        return []
    if isinstance(val, str):
        s = val.strip()
        return [s] if s else []
    if isinstance(val, (list, tuple)):
        out: List[str] = []
        for item in val:
            s = as_text(item)
            if s:
                out.append(s)
        return out
    s = as_text(val)
    return [s] if s else []


def contains_placeholder(text: str) -> bool:
    """Detect forbidden placeholder markers in deliverables."""
    low = text.strip().lower()
    if not low:
        return False
    for tok in PLACEHOLDER_TOKENS:
        if low == tok or re.search(rf"(?<![a-z0-9_]){re.escape(tok)}(?![a-z0-9_])", low):
            return True
    return False


def extract_pdf_text(pdf_path: Path) -> Tuple[Optional[str], str, Optional[str]]:
    """Best-effort offline PDF text extraction using local tools/packages."""
    if not pdf_path.exists():
        return None, "none", f"PDF not found: {pdf_path}"
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout, "pdftotext", None
        except Exception as exc:  # pragma: no cover - environment dependent
            last_err = str(exc)
        else:
            last_err = f"pdftotext exited with code {proc.returncode}"
    else:
        last_err = "pdftotext not installed"

    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(pdf_path))
            pages = []
            for idx, page in enumerate(reader.pages, start=1):
                txt = page.extract_text() or ""
                pages.append(f"[Page {idx}]\n{txt}")
            joined = "\n".join(pages).strip()
            if joined:
                return joined, mod_name, None
        except Exception as exc:
            last_err = f"{mod_name}: {exc}"

    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = [f"[Page {idx + 1}]\n{page.get_text()}" for idx, page in enumerate(doc)]
        joined = "\n".join(pages).strip()
        if joined:
            return joined, "pymupdf", None
    except Exception as exc:
        last_err = f"pymupdf: {exc}"

    return None, "unavailable", f"Could not extract text from {pdf_path.name}: {last_err}"


def resolve_case_contract(case_obj: Dict[str, Any]) -> Tuple[str, Dict[str, str]]:
    """Extract case_id and normalized output_contract mapping from case.json."""
    case_id = as_text(case_obj.get("case_id") or case_obj.get("id") or "unknown_case")
    raw_contract = case_obj.get("output_contract")
    contract: Dict[str, str] = {}
    if isinstance(raw_contract, dict):
        for k, v in raw_contract.items():
            key = str(k).strip()
            if not key:
                continue
            if isinstance(v, str) and v.strip():
                contract[key] = v.strip()
            elif isinstance(v, dict) and as_text(v.get("path") or v.get("filename")):
                contract[key] = as_text(v.get("path") or v.get("filename"))
            else:
                contract[key] = f"{key}.json"
    return case_id, contract


def iter_unique(items: Iterable[str]) -> List[str]:
    """Preserve order while deduplicating strings."""
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out
