#!/usr/bin/env python3
"""Shared utilities for research topic selection, multi-format ingestion, and contract parsing."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
import io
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
    "todo", "tbd", "xxx", "placeholder", "none_provided", "dummy", "lorem ipsum",
    "待补充", "待定", "占位符",
}

LIVE_WEB_FABRICATION_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:searched|queried|browsed|crawled)\s+(?:google\s+scholar|pubmed|arxiv|semantic\s+scholar|the\s+live\s+web|online\s+databases?)\s+(?:in\s+real[\s-]*time|live|today)\b", re.I),
    re.compile(r"\bretrieved\s+via\s+live\s+(?:web|internet|online)\s+(?:browsing|search)\b", re.I),
    re.compile(r"\baccessed\s+live\s+(?:web|internet|api)\s+during\s+offline\b", re.I),
)

JSON_SCHEMA_KEYWORDS: Set[str] = {
    "$schema", "$id", "$defs", "definitions", "type", "properties", "required",
    "additionalProperties", "items", "description", "title", "allOf", "anyOf",
    "oneOf", "enum", "default", "format", "minimum", "maximum", "minItems",
    "maxItems", "minLength", "maxLength", "pattern", "nullable",
}

KNOWN_DELIVERABLE_EXTS: Set[str] = {
    ".json", ".jsonl", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".html", ".tex",
}

CORPUS_LIST_KEYS: Tuple[str, ...] = (
    "records", "prior_art", "corpus", "literature", "literature_records",
    "literature_corpus", "sources", "references", "papers", "articles",
    "documents", "evidence", "evidence_records", "candidate_sources",
    "retrieved_records", "items",
)


def read_utf8_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Read a UTF-8 text file safely (stripping UTF-8 BOM if present), returning (content, error)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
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


def strip_xml_tags(text: str) -> str:
    """Remove JATS/HTML markup tags (common in Crossref/EuropePMC abstracts)."""
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_year(val: Any) -> Optional[int]:
    """Extract a 4-digit publication year (1900-2099) from int, float, date string, or Crossref dict."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if 1900 <= val <= 2099 else None
    if isinstance(val, float):
        if math.isfinite(val):
            iv = int(round(val))
            if abs(val - iv) < 1e-6 and 1900 <= iv <= 2099:
                return iv
        return None
    if isinstance(val, dict):
        dp = val.get("date-parts")
        if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
            return extract_year(dp[0][0])
        for k in ("year", "pubYear", "published", "date"):
            if k in val:
                y = extract_year(val[k])
                if y is not None:
                    return y
        return None
    if isinstance(val, str):
        m = re.search(r"\b(19\d{2}|20\d{2})\b", val)
        if m:
            return int(m.group(1))
    return None


def _normalize_en_token(tok: str) -> str:
    """Lightweight morphological normalization for English technical tokens."""
    if len(tok) >= 5 and tok.endswith("ies") and tok[-4].isalpha():
        return tok[:-3] + "y"
    if len(tok) >= 5 and tok.endswith("s") and not tok.endswith(("ss", "us", "is", "as", "os")):
        return tok[:-1]
    return tok


def tokenize(text: str) -> List[str]:
    """Tokenize English/technical terms (with compound sub-parts) and Chinese bigrams/terms."""
    if not text or not isinstance(text, str):
        return []
    tokens: List[str] = []
    # 1. ASCII / Latin alphanumeric and hyphen/underscore/slash technical tokens
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.\-+/]*", text.lower()):
        cleaned = raw.strip("._-+/")
        if len(cleaned) < 2 or cleaned in EN_STOPWORDS:
            continue
        norm = _normalize_en_token(cleaned)
        if norm not in EN_STOPWORDS:
            tokens.append(norm)
        # Emit sub-parts for compound terms like split-conformal, scaffold-split, Li-electrolyte
        if any(sep in cleaned for sep in ("-", "_", "/")):
            for part in re.split(r"[-_/]+", cleaned):
                p = part.strip(".+")
                if len(p) >= 2 and p not in EN_STOPWORDS:
                    p_norm = _normalize_en_token(p)
                    if len(p_norm) >= 2 and p_norm not in EN_STOPWORDS and p_norm != norm:
                        tokens.append(p_norm)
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
    if re.search(r"\[(?:insert|fill|add)\s+[^\]]{1,40}\]", low):
        return True
    return False


def contains_live_web_claim(text: str) -> bool:
    """Detect fabricated live-web browsing claims during offline execution."""
    if not text or not isinstance(text, str):
        return False
    return any(pat.search(text) for pat in LIVE_WEB_FABRICATION_PATTERNS)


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
            last_err = f"pdftotext exited with code {proc.returncode}"
        except Exception as exc:  # pragma: no cover - environment dependent
            last_err = str(exc)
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


def _extract_records_from_json_obj(obj: Any, source_name: str) -> List[Any]:
    """Extract literature record items from generic JSON, Crossref, or EuropePMC payloads."""
    if isinstance(obj, list):
        return obj
    if not isinstance(obj, dict):
        return []
    # Crossref API layout: {"status": "ok", "message": {"items": [...]}}
    msg = obj.get("message")
    if isinstance(msg, dict) and isinstance(msg.get("items"), list):
        return msg["items"]
    # EuropePMC API layout: {"resultList": {"result": [...]}}
    rl = obj.get("resultList")
    if isinstance(rl, dict) and isinstance(rl.get("result"), list):
        return rl["result"]
    # Standard list container keys
    for key in CORPUS_LIST_KEYS:
        val = obj.get(key)
        if isinstance(val, list):
            return val
        if isinstance(val, dict):
            for sub in ("records", "items", "result", "results"):
                if isinstance(val.get(sub), list):
                    return val[sub]
    # Single literature record dict
    if any(k in obj for k in ("title", "DOI", "doi", "pmid", "abstract", "abstractText", "method", "conclusion")):
        rec = dict(obj)
        rec.setdefault("locator", f"{source_name}:root")
        return [rec]
    return []


def _parse_bibtex(text: str, filename: str) -> List[Dict[str, Any]]:
    """Lightweight BibTeX parser extracting standard bibliographic fields."""
    entries: List[Dict[str, Any]] = []
    pattern = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)\n\s*\}", re.S)
    for match in pattern.finditer(text):
        entry_type = match.group(1).lower()
        cite_key = match.group(2).strip()
        body = match.group(3)
        fields: Dict[str, str] = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))", body, re.S):
            fk = fm.group(1).lower()
            fv = fm.group(2) if fm.group(2) is not None else (fm.group(3) if fm.group(3) is not None else fm.group(4))
            fields[fk] = re.sub(r"\s+", " ", (fv or "").replace("{", "").replace("}", "")).strip()
        if fields.get("title") or cite_key:
            entries.append(
                {
                    "source_id": cite_key,
                    "title": fields.get("title", cite_key),
                    "year": extract_year(fields.get("year")),
                    "authors": fields.get("author", ""),
                    "venue_or_type": fields.get("journal") or fields.get("booktitle") or entry_type,
                    "doi": fields.get("doi", ""),
                    "abstract_or_text": fields.get("abstract", ""),
                    "locator": f"{filename}:@{cite_key}",
                    "quote_snippet": fields.get("abstract", "")[:280],
                    "quote_provenance": "verbatim_from_source" if fields.get("abstract") else "no_text_available",
                }
            )
    return entries


def _parse_markdown_or_text_record(text: str, path: Path) -> Dict[str, Any]:
    """Parse a Markdown or plain-text source document into a structured record."""
    lines = [ln.rstrip() for ln in text.splitlines()]
    title = path.stem
    for ln in lines[:20]:
        s = ln.strip()
        if s.startswith("#"):
            title = s.lstrip("#").strip() or title
            break
        if s and len(s) >= 8:
            title = s[:140]
            break
    body_lines = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    excerpt = " ".join(body_lines)[:300]
    line_count = max(1, len(lines))
    return {
        "source_id": path.stem,
        "title": title,
        "year": extract_year(text[:600]),
        "venue_or_type": "markdown_document" if path.suffix.lower() == ".md" else "text_document",
        "abstract_or_text": text[:4000],
        "locator": f"{path.name}:L1-L{line_count}",
        "quote_snippet": excerpt,
        "quote_provenance": "verbatim_from_source" if excerpt else "no_text_available",
    }


def load_records_from_file(path: Path, extract_dir: Optional[Path] = None) -> Tuple[List[Any], List[str], List[str]]:
    """Load raw prior-art records from JSON/JSONL/CSV/TSV/BibTeX/MD/TXT/PDF.

    Returns (raw_records, warnings, extraction_failures).
    """
    warnings: List[str] = []
    extraction_failures: List[str] = []
    suffix = path.suffix.lower()

    if suffix == ".json":
        obj, err = read_json_file(path)
        if err:
            warnings.append(err)
            extraction_failures.append(err)
            return [], warnings, extraction_failures
        return _extract_records_from_json_obj(obj, path.name), warnings, extraction_failures

    if suffix in {".jsonl", ".ndjson"}:
        txt, err = read_utf8_text(path)
        if err or txt is None:
            msg = err or f"Unreadable JSONL: {path}"
            warnings.append(msg)
            extraction_failures.append(msg)
            return [], warnings, extraction_failures
        out: List[Any] = []
        for idx, line in enumerate(txt.splitlines(), start=1):
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
                if isinstance(rec, dict):
                    rec.setdefault("locator", f"{path.name}:L{idx}")
                out.append(rec)
            except json.JSONDecodeError as exc:
                warnings.append(f"Skipping malformed JSONL line {idx} in {path.name}: {exc.msg}")
        return out, warnings, extraction_failures

    if suffix in {".csv", ".tsv"}:
        txt, err = read_utf8_text(path)
        if err or txt is None:
            msg = err or f"Unreadable table file: {path}"
            warnings.append(msg)
            extraction_failures.append(msg)
            return [], warnings, extraction_failures
        delim = "\t" if suffix == ".tsv" else ","
        reader = csv.DictReader(io.StringIO(txt), delimiter=delim)
        rows: List[Dict[str, Any]] = []
        for idx, row in enumerate(reader, start=1):
            cleaned = {str(k).strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k is not None}
            if any(cleaned.values()):
                cleaned.setdefault("locator", f"{path.name}:row_{idx}")
                rows.append(cleaned)
        return rows, warnings, extraction_failures

    if suffix == ".bib":
        txt, err = read_utf8_text(path)
        if err or txt is None:
            msg = err or f"Unreadable BibTeX file: {path}"
            warnings.append(msg)
            extraction_failures.append(msg)
            return [], warnings, extraction_failures
        return _parse_bibtex(txt, path.name), warnings, extraction_failures

    if suffix in {".md", ".txt"}:
        txt, err = read_utf8_text(path)
        if err or txt is None:
            msg = err or f"Unreadable text file: {path}"
            warnings.append(msg)
            extraction_failures.append(msg)
            return [], warnings, extraction_failures
        if not txt.strip():
            return [], warnings, extraction_failures
        return [_parse_markdown_or_text_record(txt, path)], warnings, extraction_failures

    if suffix == ".pdf":
        extracted, method, pdf_err = extract_pdf_text(path)
        if pdf_err or not extracted:
            msg = pdf_err or f"PDF extraction returned empty text for {path.name}"
            warnings.append(msg)
            extraction_failures.append(msg)
            return [], warnings, extraction_failures
        if extract_dir is not None:
            safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.stem) + ".txt"
            write_utf8_text(extract_dir / safe_name, extracted)
        rec = _parse_markdown_or_text_record(extracted, path)
        rec["venue_or_type"] = "pdf_document"
        rec["locator"] = f"{path.name}:Page 1 ({method})"
        return [rec], warnings, extraction_failures

    return [], warnings, extraction_failures


def sanitize_output_relpath(raw_path: str) -> Optional[str]:
    """Normalize a deliverable path relative to /app/output without allowing parent traversal."""
    s = raw_path.strip().replace("\\", "/")
    if not s:
        return None
    for prefix in ("/app/output/", "app/output/", "./"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    s = s.lstrip("/")
    if not s or ".." in Path(s).parts:
        return None
    return s


def _looks_like_filename(val: str) -> bool:
    s = val.strip()
    if not s or "\n" in s or len(s) > 180:
        return False
    p = Path(s)
    if p.suffix.lower() in KNOWN_DELIVERABLE_EXTS:
        return True
    if "/" in s and not s.startswith(("http://", "https://")):
        return True
    return False


def _collect_schema_requirements(
    schema: Dict[str, Any],
    prefix: str,
    required_fields: List[str],
    nested_required: Dict[str, List[str]],
    property_types: Dict[str, str],
    file_deliverables: Dict[str, str],
) -> None:
    """Recursively collect required keys and expected JSON Schema types."""
    req_list = schema.get("required")
    if isinstance(req_list, list):
        clean_req = [str(r).strip() for r in req_list if isinstance(r, str) and r.strip()]
        if not prefix:
            required_fields.extend(clean_req)
        elif clean_req:
            nested_required[prefix] = clean_req

    props = schema.get("properties")
    if isinstance(props, dict):
        for prop_name, prop_def in props.items():
            key = str(prop_name).strip()
            if not key:
                continue
            dot = f"{prefix}.{key}" if prefix else key
            if isinstance(prop_def, dict):
                ptype = prop_def.get("type")
                if isinstance(ptype, str) and ptype.strip():
                    property_types[dot] = ptype.strip().lower()
                elif isinstance(ptype, list):
                    non_null = [t for t in ptype if isinstance(t, str) and t.lower() != "null"]
                    if non_null:
                        property_types[dot] = non_null[0].strip().lower()
                # Check explicit file path hint inside schema property
                for fkey in ("x-file", "file", "filename", "path"):
                    fval = prop_def.get(fkey)
                    if isinstance(fval, str) and _looks_like_filename(fval):
                        rel = sanitize_output_relpath(fval)
                        if rel and rel != "result.json":
                            file_deliverables[key] = rel
                if isinstance(prop_def.get("properties"), dict) or isinstance(prop_def.get("required"), list):
                    _collect_schema_requirements(
                        prop_def, dot, required_fields, nested_required, property_types, file_deliverables
                    )


def parse_output_contract(case_obj: Dict[str, Any]) -> Dict[str, Any]:
    """Parse output_contract supporting JSON Schema, structured contracts, file maps, or lists."""
    raw = case_obj.get("output_contract")
    required_fields: List[str] = []
    nested_required: Dict[str, List[str]] = {}
    property_types: Dict[str, str] = {}
    file_deliverables: Dict[str, str] = {}
    mode = "none"

    if isinstance(raw, list):
        mode = "list"
        for item in raw:
            if isinstance(item, str) and item.strip():
                s = item.strip()
                if _looks_like_filename(s):
                    rel = sanitize_output_relpath(s)
                    if rel and rel != "result.json":
                        file_deliverables[Path(rel).stem] = rel
                else:
                    required_fields.append(s)
    elif isinstance(raw, dict) and raw:
        has_schema_keys = any(k in raw for k in ("properties", "required", "$schema")) or raw.get("type") == "object"
        has_structured_keys = any(k in raw for k in ("required_fields", "fields", "required_files", "files", "artifacts", "deliverables", "schema"))

        if isinstance(raw.get("schema"), dict):
            mode = "json_schema"
            _collect_schema_requirements(
                raw["schema"], "", required_fields, nested_required, property_types, file_deliverables
            )
        if has_schema_keys:
            mode = "json_schema"
            _collect_schema_requirements(
                raw, "", required_fields, nested_required, property_types, file_deliverables
            )
        if has_structured_keys:
            if mode == "none":
                mode = "structured_contract"
            for fk in ("required_fields", "fields"):
                vals = raw.get(fk)
                if isinstance(vals, list):
                    for item in vals:
                        if isinstance(item, str) and item.strip():
                            required_fields.append(item.strip())
            for fk in ("required_files", "files", "artifacts"):
                vals = raw.get(fk)
                if isinstance(vals, list):
                    for item in vals:
                        if isinstance(item, str):
                            rel = sanitize_output_relpath(item)
                            if rel and rel != "result.json":
                                file_deliverables[Path(rel).stem] = rel
                        elif isinstance(item, dict):
                            p_raw = as_text(item.get("path") or item.get("filename") or item.get("file"))
                            k_raw = as_text(item.get("key") or item.get("name") or Path(p_raw).stem)
                            rel = sanitize_output_relpath(p_raw)
                            if rel and rel != "result.json":
                                file_deliverables[k_raw or Path(rel).stem] = rel
            deliv = raw.get("deliverables")
            if isinstance(deliv, dict):
                for dk, dv in deliv.items():
                    if isinstance(dv, str) and _looks_like_filename(dv):
                        rel = sanitize_output_relpath(dv)
                        if rel and rel != "result.json":
                            file_deliverables[str(dk).strip()] = rel
                    elif isinstance(dv, dict):
                        p_raw = as_text(dv.get("path") or dv.get("filename"))
                        rel = sanitize_output_relpath(p_raw)
                        if rel and rel != "result.json":
                            file_deliverables[str(dk).strip()] = rel
        if not has_schema_keys and not has_structured_keys:
            mode = "file_map"
            for k, v in raw.items():
                key = str(k).strip()
                if not key or key in JSON_SCHEMA_KEYWORDS:
                    continue
                if isinstance(v, str) and v.strip():
                    if _looks_like_filename(v):
                        rel = sanitize_output_relpath(v)
                        if rel and rel != "result.json":
                            file_deliverables[key] = rel
                    else:
                        required_fields.append(key)
                elif isinstance(v, dict):
                    p_raw = as_text(v.get("path") or v.get("filename"))
                    if p_raw and _looks_like_filename(p_raw):
                        rel = sanitize_output_relpath(p_raw)
                        if rel and rel != "result.json":
                            file_deliverables[key] = rel
                    elif "type" in v or "properties" in v:
                        required_fields.append(key)
                        if isinstance(v.get("type"), str):
                            property_types[key] = v["type"].strip().lower()
                    else:
                        file_deliverables[key] = f"{key}.json"
                else:
                    file_deliverables[key] = f"{key}.json"

    return {
        "mode": mode,
        "required_fields": iter_unique(required_fields),
        "nested_required": nested_required,
        "property_types": property_types,
        "file_deliverables": file_deliverables,
        "raw": raw if isinstance(raw, (dict, list)) else {},
    }


def resolve_case_contract(case_obj: Dict[str, Any]) -> Tuple[str, Dict[str, str]]:
    """Extract case_id and normalized file deliverable mapping from case.json."""
    case_id = as_text(case_obj.get("case_id") or case_obj.get("id") or "unknown_case")
    parsed = parse_output_contract(case_obj)
    return case_id, dict(parsed["file_deliverables"])


def iter_unique(items: Iterable[str]) -> List[str]:
    """Preserve order while deduplicating strings."""
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out
