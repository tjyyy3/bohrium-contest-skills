#!/usr/bin/env python3
"""Shared utilities for the Nanopublication evidence-grounding Skill."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.dont_write_bytecode = True

VALID_STATUSES = {"completed", "partial", "cannot_determine", "refused", "failed"}
VALID_EVIDENCE_TYPES = {
    "direct_finding",
    "cited_prior_work",
    "indirect_inference",
    "table_or_figure_data",
    "unreported_or_unverifiable",
}
VALID_CONFIDENCE = {"high", "medium", "low", "undetermined"}
PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b"),
    re.compile(r"\bTBD\b"),
    re.compile(r"\bFIXME\b"),
    re.compile(r"\blorem ipsum\b", re.IGNORECASE),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
]


def load_json(path: Path) -> Any:
    """Read UTF-8 JSON file cleanly."""
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    """Write finite, UTF-8 JSON without NaN/Infinity."""
    assert_finite_json(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def assert_finite_json(obj: Any, path: str = "$") -> None:
    """Raise ValueError if any float in obj is NaN or Infinity."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise ValueError(f"Non-finite float at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            assert_finite_json(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            assert_finite_json(item, f"{path}[{idx}]")


def find_placeholders(obj: Any, path: str = "$") -> List[str]:
    """Return paths containing banned placeholder strings."""
    hits: List[str] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                hits.append(f"{path}: matched {pat.pattern!r}")
                break
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(find_placeholders(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(find_placeholders(item, f"{path}[{idx}]"))
    return hits


def stable_hash(text: str, length: int = 12) -> str:
    """Deterministic short SHA-256 hex digest."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def normalize_ws(text: str) -> str:
    """Collapse whitespace runs for resilient verbatim substring checks."""
    return re.sub(r"\s+", " ", (text or "").strip())


def normalize_alnum_space(text: str) -> str:
    """Lowercase and normalize punctuation/whitespace for fuzzy anchor comparison."""
    s = normalize_ws(text).lower()
    s = re.sub(r"[\u2010-\u2015]", "-", s)
    s = re.sub(r"[\u2018\u2019]", "'", s)
    s = re.sub(r"[\u201c\u201d]", '"', s)
    return s


def extract_contract_fields(case_data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Dynamically extract output_contract fields regardless of schema style."""
    oc = case_data.get("output_contract")
    fields: Dict[str, Dict[str, Any]] = {}
    if isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                fields[item] = {"required": True, "spec": "any"}
            elif isinstance(item, dict) and "name" in item:
                fields[str(item["name"])] = {
                    "required": bool(item.get("required", True)),
                    "spec": item,
                }
    elif isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            for k in oc["required_fields"]:
                fields[str(k)] = {"required": True, "spec": "required_field"}
        if isinstance(oc.get("optional_fields"), list):
            for k in oc["optional_fields"]:
                fields.setdefault(str(k), {"required": False, "spec": "optional_field"})
        if isinstance(oc.get("properties"), dict):
            req_set = set(str(x) for x in oc.get("required", []))
            for k, v in oc["properties"].items():
                fields[str(k)] = {
                    "required": (str(k) in req_set) if req_set else True,
                    "spec": v,
                }
        elif isinstance(oc.get("fields"), dict):
            for k, v in oc["fields"].items():
                fields[str(k)] = {"required": True, "spec": v}
        elif isinstance(oc.get("fields"), list):
            for item in oc["fields"]:
                if isinstance(item, str):
                    fields[item] = {"required": True, "spec": "any"}
                elif isinstance(item, dict) and "name" in item:
                    fields[str(item["name"])] = {
                        "required": bool(item.get("required", True)),
                        "spec": item,
                    }
        else:
            meta_keys = {"required_fields", "optional_fields", "format", "version", "description"}
            for k, v in oc.items():
                if k not in meta_keys:
                    fields[str(k)] = {"required": True, "spec": v}
    return fields


def tokenize_terms(text: str) -> List[str]:
    """Extract informative alphanumeric/CJK tokens for sufficiency overlap checks."""
    raw = re.findall(r"[A-Za-z0-9][A-Za-z0-9.+\-/%*]*|[\u4e00-\u9fff]{2,}", text or "")
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "were", "was", "are",
        "have", "has", "had", "into", "than", "their", "these", "those", "which",
        "under", "between", "after", "before", "during", "across", "using", "based",
        "study", "showed", "shows", "found", "reported", "result", "results",
    }
    out: List[str] = []
    for tok in raw:
        low = tok.lower()
        if len(low) >= 2 and low not in stop:
            out.append(low)
    return out


def extract_numbers(text: str) -> List[str]:
    """Extract numeric literals (including decimals, percentages, and p-values)."""
    return re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?%?", text or "")


def load_vocabulary(skill_root: Optional[Path] = None) -> Dict[str, Any]:
    """Load references/relation_vocabulary.json relative to scripts/ or skill_root."""
    root = skill_root or Path(__file__).resolve().parent.parent
    vocab_path = root / "references" / "relation_vocabulary.json"
    if vocab_path.exists():
        return load_json(vocab_path)
    return {"predicates": {}, "atomicity_rules": {}}


def normalize_predicate(raw_pred: str, vocab: Dict[str, Any]) -> Tuple[str, str]:
    """Map raw predicate phrase to canonical vocabulary term, returning (canonical, raw)."""
    raw = normalize_ws(raw_pred or "has_property")
    low = raw.lower().replace("-", "_")
    preds = vocab.get("predicates", {})
    if low in preds:
        return low, raw
    low_space = low.replace("_", " ")
    for canon, info in preds.items():
        if canon.replace("_", " ") == low_space:
            return canon, raw
        for alias in info.get("aliases", []):
            a_low = alias.lower().strip()
            if a_low == low_space or a_low == raw.lower():
                return canon, raw
    # Fallback substring alias match for slightly verbose phrases
    for canon, info in preds.items():
        for alias in info.get("aliases", []):
            a_low = alias.lower().strip()
            if len(a_low) >= 4 and a_low in low_space:
                return canon, raw
    return raw.lower().replace(" ", "_") or "has_property", raw
