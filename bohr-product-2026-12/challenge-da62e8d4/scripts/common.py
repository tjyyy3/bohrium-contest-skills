#!/usr/bin/env python3
"""Shared utilities for paper reproduction & numerical method verification."""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

ASCII_PLACEHOLDER_RE = re.compile(
    r"\b(?:todo|tbd|xxx|placeholder|none_provided|dummy|lorem\s+ipsum)\b",
    re.IGNORECASE,
)
CJK_PLACEHOLDERS: Tuple[str, ...] = ("待补充", "待定", "占位符", "未填写")

VALID_STATUSES: Set[str] = {"complete", "partial", "insufficient_evidence", "failed"}
VALID_VERDICTS: Set[str] = {
    "reproducible",
    "partially_reproducible",
    "not_reproducible",
    "insufficient_evidence",
    "failed",
}
VALID_DISCREPANCY_CLASSES: Set[str] = {
    "exact",
    "within_tolerance",
    "divergent",
    "unreproducible",
}
VALID_PARAM_PROVENANCE: Set[str] = {
    "paper_explicit",
    "inferred_from_code",
    "self_set",
}

CORE_RESERVED_KEYS: Set[str] = {
    "case_id",
    "status",
    "verdict",
    "summary",
    "claim_inventory",
    "parameter_audit",
    "environment_audit",
    "artifact_inventory",
    "candidate_runs",
    "metric_comparisons",
    "candidate_pairwise_comparisons",
    "discrepancy_attributions",
    "ablation_and_sanity_checks",
    "sources",
    "uncertainty",
    "change_records",
    "output_contract",
    "delivered_files",
}


def as_text(val: Any) -> str:
    """Convert arbitrary JSON values into a clean single string."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (int, float, bool)):
        return str(val)
    if isinstance(val, list):
        return "; ".join(part for part in (as_text(v) for v in val) if part)
    if isinstance(val, dict):
        return "; ".join(
            f"{k}: {as_text(v)}" for k, v in val.items() if as_text(v)
        )
    return str(val).strip()


def read_utf8_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Read a UTF-8 text file safely, returning (content, error)."""
    try:
        return path.read_text(encoding="utf-8"), None
    except FileNotFoundError:
        return None, f"File not found: {path}"
    except UnicodeDecodeError as exc:
        return None, f"Invalid UTF-8 encoding in {path}: {exc}"
    except OSError as exc:
        return None, f"OS error reading {path}: {exc}"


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
        return (
            None,
            f"Malformed JSON in {path} (line {exc.lineno}, col {exc.colno}): {exc.msg}",
        )
    finite_err = check_finite(data)
    if finite_err:
        return None, f"Non-finite numeric value in {path}: {finite_err}"
    return data, None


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


def sha256_file(path: Path) -> Optional[str]:
    """Compute SHA-256 hex digest of a file, or None if unreadable."""
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def contains_placeholder(text: str) -> Optional[str]:
    """Return matched placeholder token if text contains forbidden placeholders."""
    if not text:
        return None
    m = ASCII_PLACEHOLDER_RE.search(text)
    if m:
        return m.group(0)
    for token in CJK_PLACEHOLDERS:
        if token in text:
            return token
    return None


def resolve_case_contract(case_data: Dict[str, Any]) -> Tuple[str, Dict[str, str]]:
    """Extract case_id and normalized deliverable output_contract mapping."""
    raw_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    case_id = str(raw_id).strip() or "unknown_case"

    contract: Dict[str, str] = {}
    raw_contract = case_data.get("output_contract")
    if isinstance(raw_contract, dict):
        for k, v in raw_contract.items():
            key = str(k).strip()
            if not key:
                continue
            if isinstance(v, str) and v.strip():
                val = v.strip()
                # If value looks like a filename with extension, use it directly
                if "." in Path(val).name and "/" not in val and "\\" not in val:
                    contract[key] = val
                elif "/" in val or "\\" in val:
                    contract[key] = val.lstrip("/\\")
                else:
                    contract[key] = f"{key}.json"
            elif isinstance(v, dict):
                rel = v.get("path") or v.get("filename") or v.get("file")
                if isinstance(rel, str) and rel.strip():
                    contract[key] = rel.strip().lstrip("/\\")
    elif isinstance(raw_contract, list):
        for idx, item in enumerate(raw_contract):
            if isinstance(item, str) and item.strip():
                name = item.strip().lstrip("/\\")
                stem = Path(name).stem or f"deliverable_{idx}"
                contract[stem] = name
            elif isinstance(item, dict):
                key = str(item.get("key") or item.get("name") or f"deliverable_{idx}").strip()
                rel = item.get("path") or item.get("filename") or item.get("file")
                if isinstance(rel, str) and rel.strip():
                    contract[key] = rel.strip().lstrip("/\\")
    return case_id, contract


def safe_float(val: Any) -> Optional[float]:
    """Convert value to finite float if possible; otherwise return None."""
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    if isinstance(val, str):
        cleaned = val.strip().rstrip("%")
        if not cleaned:
            return None
        try:
            fval = float(cleaned)
            return fval if math.isfinite(fval) else None
        except ValueError:
            return None
    return None


def extract_pdf_text(pdf_path: Path) -> Tuple[Optional[str], str, Optional[str]]:
    """Attempt offline PDF text extraction via available tools/libraries."""
    if not pdf_path.exists():
        return None, "none", f"PDF not found: {pdf_path}"

    # 1. Try pdftotext CLI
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
        except (OSError, subprocess.SubprocessError):
            pass

    # 2. Try PyMuPDF (fitz)
    try:
        fitz = importlib.import_module("fitz")
        doc = fitz.open(str(pdf_path))
        pages = [f"--- Page {i + 1} ---\n{page.get_text()}" for i, page in enumerate(doc)]
        text = "\n".join(pages).strip()
        if text:
            return text, "pymupdf", None
    except Exception:
        pass

    # 3. Try pypdf / PyPDF2
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = importlib.import_module(mod_name)
            reader = mod.PdfReader(str(pdf_path))
            pages = [
                f"--- Page {i + 1} ---\n{page.extract_text() or ''}"
                for i, page in enumerate(reader.pages)
            ]
            text = "\n".join(pages).strip()
            if text:
                return text, mod_name, None
        except Exception:
            pass

    return (
        None,
        "unavailable",
        f"PDF text extraction unavailable for {pdf_path.name} (no pdftotext/pymupdf/pypdf yielded text).",
    )


def first_present(mapping: Dict[str, Any], keys: Iterable[str], default: Any = None) -> Any:
    """Return the first non-None value matching keys in mapping."""
    for k in keys:
        if k in mapping and mapping[k] is not None:
            return mapping[k]
    return default
