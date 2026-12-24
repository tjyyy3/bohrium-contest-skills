#!/usr/bin/env python3
"""Shared utilities for SciKB-Trace indexing, retrieval, packaging, and validation."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
CONFIG_DIR = SKILL_ROOT / "config"

PLACEHOLDER_PATTERNS = (
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bPLACEHOLDER\b", re.IGNORECASE),
    re.compile(r"\{\{[^}]+\}\}"),
)

_EN_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*")
_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")
_IDENT_RE = re.compile(
    r"\b(?:[A-Z]{2,}[A-Za-z0-9_-]*\d+[A-Za-z0-9_-]*|"
    r"[A-Za-z0-9_.-]+\.(?:md|txt|json|xml|csv|tsv|tex|pdf)|"
    r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b"
)

_VERSION_TAG_RE = re.compile(
    r"(?:^|[_\-.])v(\d+(?:\.\d+)*)(?:$|[_\-.])", re.IGNORECASE
)
_COPY_MARKER_RE = re.compile(
    r"(?:[_\-. ](?:copy|dup|duplicate|backup|bak|alias)\d*|\(\d+\))$",
    re.IGNORECASE,
)
_STATUS_MARKER_RE = re.compile(
    r"(?:^|[_\-. ])(active|latest|current|final|deprecated|superseded|obsolete|archived|draft)(?:$|[_\-. ])",
    re.IGNORECASE,
)


def utcnow_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: Path) -> Any:
    """Load UTF-8 JSON file."""
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, data: Any) -> None:
    """Write UTF-8 formatted JSON file, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 text file, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def load_kb_schema() -> Dict[str, Any]:
    """Load config/kb_schema.json."""
    return load_json(CONFIG_DIR / "kb_schema.json")


def load_result_schema() -> Dict[str, Any]:
    """Load config/result_schema.json."""
    return load_json(CONFIG_DIR / "result_schema.json")


def sha256_bytes(raw: bytes) -> str:
    """Compute lowercase SHA-256 hex digest for bytes."""
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest for a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def normalize_ws(text: str) -> str:
    """Collapse consecutive whitespace to single spaces and strip ends."""
    return re.sub(r"\s+", " ", text or "").strip()


def verify_quote_in_text(quote: str, chunk_text: str) -> Tuple[bool, str]:
    """Verify whether quote occurs verbatim (or whitespace-normalized) in chunk_text."""
    q = (quote or "").strip()
    if not q:
        return False, "empty_quote"
    if q in (chunk_text or ""):
        return True, "exact"
    nq = normalize_ws(q)
    nc = normalize_ws(chunk_text or "")
    if nq and nq in nc:
        return True, "whitespace_normalized"
    return False, "not_found"


def tokenize_text(text: str) -> List[str]:
    """Tokenize mixed English/chemical/numeric and CJK text into lexical terms."""
    if not text:
        return []
    tokens: List[str] = []
    for m in _EN_TOKEN_RE.finditer(text):
        tok = m.group(0).lower()
        tokens.append(tok)
        if any(sep in tok for sep in ("_", "-", "/", ".")):
            for part in re.split(r"[_\-/.]+", tok):
                if len(part) >= 2:
                    tokens.append(part)
    for m in _CJK_SEQ_RE.finditer(text):
        seq = m.group(0)
        for ch in seq:
            tokens.append(ch)
        for idx in range(len(seq) - 1):
            tokens.append(seq[idx : idx + 2])
    return tokens


def extract_identifiers(text: str) -> List[str]:
    """Extract salient document filenames, DOIs, sample IDs, and alphanumeric codes."""
    if not text:
        return []
    seen: set[str] = set()
    out: List[str] = []
    for m in _IDENT_RE.finditer(text):
        val = m.group(0).strip(".,;:()[]{}")
        if len(val) >= 3 and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def parse_version_hints(rel_path: str, explicit_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Infer logical family stem, version label, numeric tuple, and status hints."""
    meta = explicit_meta or {}
    p = Path(rel_path)
    stem = p.stem

    explicit_status = str(meta.get("version_status") or meta.get("status") or "").strip().lower()
    explicit_version = str(meta.get("version") or "").strip()
    explicit_family = str(meta.get("doc_family") or meta.get("family") or "").strip()

    ver_match = _VERSION_TAG_RE.search(stem)
    inferred_ver = f"v{ver_match.group(1)}" if ver_match else ""
    version_label = explicit_version or inferred_ver or "v1"

    ver_tuple: Tuple[int, ...] = (0,)
    m_num = re.search(r"(\d+(?:\.\d+)*)", version_label)
    if m_num:
        ver_tuple = tuple(int(x) for x in m_num.group(1).split("."))

    status_hint = ""
    if explicit_status in {"active", "superseded", "deprecated", "draft", "archived", "unknown"}:
        status_hint = explicit_status
    elif explicit_status in {"current", "latest", "final"}:
        status_hint = "active"
    elif explicit_status == "obsolete":
        status_hint = "deprecated"
    else:
        sm = _STATUS_MARKER_RE.search(stem)
        if sm:
            raw = sm.group(1).lower()
            if raw in {"active", "latest", "current", "final"}:
                status_hint = "active"
            elif raw == "obsolete":
                status_hint = "deprecated"
            else:
                status_hint = raw
        elif any(part.lower() in {"archive", "archived", "legacy", "old", "deprecated"} for part in p.parts[:-1]):
            status_hint = "archived"

    is_copy_name = bool(_COPY_MARKER_RE.search(stem))

    clean_stem = stem
    clean_stem = _COPY_MARKER_RE.sub("", clean_stem)
    clean_stem = _STATUS_MARKER_RE.sub("_", clean_stem)
    clean_stem = _VERSION_TAG_RE.sub("_", clean_stem)
    clean_stem = re.sub(r"[_\-\s]+", "_", clean_stem).strip("_").lower()
    family_key = explicit_family.lower() if explicit_family else (clean_stem or stem.lower())

    return {
        "family_key": family_key,
        "version_label": version_label,
        "version_tuple": list(ver_tuple),
        "status_hint": status_hint or "unknown",
        "is_copy_name": is_copy_name,
    }


def scan_hygiene(obj: Any, path: str = "$") -> List[Dict[str, str]]:
    """Recursively check JSON-serializable object for NaN/Inf and placeholder tokens."""
    issues: List[Dict[str, str]] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            issues.append({"path": path, "issue": f"non_finite_float:{obj}"})
    elif isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                issues.append({"path": path, "issue": f"placeholder_match:{pat.pattern}"})
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            issues.extend(scan_hygiene(item, f"{path}[{idx}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(scan_hygiene(v, f"{path}.{k}"))
    return issues


def extract_case_contract(case_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Extract case_id and output_contract specification from case.json if present."""
    if not isinstance(case_data, dict):
        return {"case_id": "unknown_case", "output_contract": {}, "questions": []}
    case_id = str(case_data.get("case_id") or case_data.get("id") or "unknown_case")
    contract = case_data.get("output_contract")
    if not isinstance(contract, dict):
        contract = {}
    questions = case_data.get("questions") or case_data.get("queries") or []
    if not isinstance(questions, list):
        questions = []
    return {
        "case_id": case_id,
        "output_contract": contract,
        "questions": questions,
    }


def safe_relpath(path: Path, root: Path) -> str:
    """Return POSIX-style relative path from root."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:
        return path.as_posix()


def chunk_list(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    """Yield slices of size from items."""
    for i in range(0, len(items), max(1, size)):
        yield items[i : i + size]
