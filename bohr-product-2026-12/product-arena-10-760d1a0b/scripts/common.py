"""Shared utilities for LitKG-Trace (pure Python stdlib, UTF-8 safe, deterministic)."""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


SKILL_ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY_PATH = SKILL_ROOT / "config" / "ontology.json"
SCHEMA_PATH = SKILL_ROOT / "config" / "result_schema.json"


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False)
    path.write_text(text + "\n", encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_ontology(path: Optional[Path] = None) -> Dict[str, Any]:
    return read_json(path or ONTOLOGY_PATH)


def normalize_whitespace(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_term(term: str) -> str:
    """Case-insensitive, punctuation-tolerant normalization for alias comparison."""
    s = normalize_whitespace(term).lower()
    s = s.replace("\u2010", "-").replace("\u2011", "-").replace("\u2012", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff+\-/\.]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def slugify(text: str, max_len: int = 36) -> str:
    s = normalize_term(text)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", s).strip("_")
    if not s:
        s = "item"
    return s[:max_len]


def deterministic_id(prefix: str, *parts: str) -> str:
    joined = "|".join(normalize_whitespace(p) for p in parts)
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:10]
    slug = slugify(parts[0] if parts else prefix, max_len=24)
    return f"{prefix}_{slug}_{digest}"


def find_quote_in_text(quote: str, paragraph_text: str) -> Tuple[bool, Optional[int], Optional[int], str]:
    """Verify whether `quote` appears verbatim (or whitespace-normalized) in `paragraph_text`.

    Returns: (matched, start_char, end_char, match_mode)
    """
    if not quote or not paragraph_text:
        return False, None, None, "empty"
    idx = paragraph_text.find(quote)
    if idx != -1:
        return True, idx, idx + len(quote), "exact"

    # Fallback: whitespace & unicode-dash normalized match (still requires identical words/numbers)
    norm_q = normalize_whitespace(quote).replace("\u2013", "-").replace("\u2014", "-").replace("\u2010", "-")
    norm_p = normalize_whitespace(paragraph_text).replace("\u2013", "-").replace("\u2014", "-").replace("\u2010", "-")
    idx2 = norm_p.find(norm_q)
    if idx2 != -1 and len(norm_q) >= 2:
        return True, idx2, idx2 + len(norm_q), "whitespace_normalized"

    # Case-insensitive exact substring fallback ONLY for short entity terms/quotes
    idx3 = norm_p.lower().find(norm_q.lower())
    if idx3 != -1 and len(norm_q) >= 3:
        return True, idx3, idx3 + len(norm_q), "case_insensitive_normalized"

    return False, None, None, "not_found"


def detect_non_finite(obj: Any, path: str = "$") -> List[str]:
    """Recursively detect NaN, Infinity, or placeholder sentinel strings."""
    issues: List[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            issues.append(f"Non-finite float at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(detect_non_finite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            issues.extend(detect_non_finite(v, f"{path}[{i}]"))
    elif isinstance(obj, str):
        stripped = obj.strip()
        if stripped in {"TODO", "TBD", "PLACEHOLDER", "FIXME", "N/A_PLACEHOLDER"}:
            issues.append(f"Placeholder string at {path}: {stripped!r}")
    return issues


def dedupe_preserve_order(items: Iterable[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def is_generic_guard_term(name: str, ontology: Dict[str, Any]) -> bool:
    guards = {normalize_term(x) for x in ontology.get("generic_term_merge_guards", [])}
    return normalize_term(name) in guards
