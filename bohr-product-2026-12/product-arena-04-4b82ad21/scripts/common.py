"""Shared I/O, hashing, provenance trace, finiteness, and multi-format extraction helpers."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_ROOT / "config" / "writing_rules.json"
SCHEMA_PATH = SKILL_ROOT / "config" / "result_schema.json"

PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b"),
    re.compile(r"\bTBD\b"),
    re.compile(r"\bFIXME\b"),
    re.compile(r"\{\{[^{}]+\}\}"),
    re.compile(r"⟦[^⟦⟧]+⟧"),
]

INTERNAL_TAG_LEAK_PATTERNS = [
    re.compile(r"\[CITE:[^\]]+\]"),
    re.compile(r"\[EVID:[^\]]+\]"),
]


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_rules() -> dict[str, Any]:
    """Load domain writing rules configuration."""
    return load_json(CONFIG_PATH)


def load_schema() -> dict[str, Any]:
    """Load deliverable JSON schema configuration."""
    return load_json(SCHEMA_PATH)


def load_json(path: Path) -> Any:
    """Load JSON strictly using UTF-8."""
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, data: Any) -> None:
    """Write JSON strictly as UTF-8 with allow_nan=False."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def normalize_ws(text: str) -> str:
    """Collapse excessive whitespace while preserving readable spacing."""
    return re.sub(r"\s+", " ", text or "").strip()


def sha256_bytes(data: bytes) -> str:
    """Return SHA-256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def append_trace(
    trace_path: Path,
    stage: str,
    action: str,
    inputs: dict[str, Any],
    status: str,
    message: str,
    artifacts: list[str] | None = None,
) -> dict[str, Any]:
    """Append a structured provenance event to trace.jsonl."""
    trace_path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "timestamp": utc_now_iso(),
        "stage": stage,
        "action": action,
        "inputs": inputs,
        "status": status,
        "message": message,
        "artifacts": artifacts or [],
    }
    with trace_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
    return event


def check_finiteness(obj: Any, loc: str = "root") -> list[str]:
    """Recursively verify all numeric values are finite (no NaN/Inf)."""
    bad: list[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            bad.append(f"{loc}: non-finite float {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            bad.extend(check_finiteness(v, f"{loc}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad.extend(check_finiteness(v, f"{loc}[{i}]"))
    return bad


def check_placeholders(obj: Any, loc: str = "root", check_internal_leaks: bool = False) -> list[str]:
    """Recursively detect unrendered template placeholders or leaked internal tags."""
    hits: list[str] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            m = pat.search(obj)
            if m:
                hits.append(f"{loc}: placeholder {m.group(0)!r}")
        if check_internal_leaks:
            for pat in INTERNAL_TAG_LEAK_PATTERNS:
                m = pat.search(obj)
                if m:
                    hits.append(f"{loc}: unrendered internal anchor {m.group(0)!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            # Allow raw anchor inspection inside provenance/raw fields if explicitly named
            sub_check = check_internal_leaks and k not in ("anchored_text", "raw_draft_sections")
            hits.extend(check_placeholders(v, f"{loc}.{k}", sub_check))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(check_placeholders(v, f"{loc}[{i}]", check_internal_leaks))
    return hits


def safe_read_text(path: Path) -> tuple[str, bool, str | None]:
    """Read UTF-8 text safely, flagging decoding corruption or truncation."""
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        return "", True, f"[UNREADABLE_SOURCE] Binary/NUL bytes detected in text file {path.name}"
    try:
        text = raw.decode("utf-8")
        if "\ufffd" in text:
            return text, True, f"[SOURCE_TRUNCATED] Replacement characters detected in {path.name}"
        return text, False, None
    except UnicodeDecodeError as exc:
        text = raw.decode("utf-8", errors="replace")
        return text, True, f"[SOURCE_TRUNCATED] UTF-8 decode error in {path.name}: {exc}"


def extract_docx_text(path: Path) -> tuple[str, bool, str | None]:
    """Extract text from a .docx archive using stdlib zipfile + ElementTree."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", True, f"[UNREADABLE_SOURCE] Missing word/document.xml in {path.name}"
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs: list[str] = []
        for p in root.iter():
            if p.tag.endswith("}p"):
                texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
        return "\n\n".join(paragraphs), False, None
    except Exception as exc:
        return "", True, f"[UNREADABLE_SOURCE] Failed to parse DOCX {path.name}: {exc}"


def extract_pdf_text(path: Path) -> tuple[str, bool, str | None]:
    """Attempt multi-tier PDF text extraction without fabricating unreadable content."""
    # Tier 1: PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        pages = []
        for idx, page in enumerate(doc, start=1):
            txt = (page.get_text("text") or "").strip()
            if txt:
                pages.append(f"[[PAGE {idx}]]\n{txt}")
        if pages:
            return "\n\n".join(pages), False, None
        return "", True, f"[UNREADABLE_SOURCE] PDF {path.name} has no extractable text layer (may require OCR)"
    except ImportError:
        pass
    except Exception as exc:
        return "", True, f"[UNREADABLE_SOURCE] PyMuPDF error on {path.name}: {exc}"

    # Tier 2: pypdf
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(f"[[PAGE {idx}]]\n{txt}")
        if pages:
            return "\n\n".join(pages), False, None
        return "", True, f"[UNREADABLE_SOURCE] PDF {path.name} yielded empty text via pypdf"
    except ImportError:
        pass
    except Exception as exc:
        return "", True, f"[UNREADABLE_SOURCE] pypdf error on {path.name}: {exc}"

    # Tier 3: pdftotext CLI
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), False, None
        except Exception as exc:
            return "", True, f"[UNREADABLE_SOURCE] pdftotext error on {path.name}: {exc}"

    return "", True, f"[UNREADABLE_SOURCE] No PDF parser available or empty text layer for {path.name}"


def extract_document_text(path: Path) -> tuple[str, bool, str | None]:
    """Read supported text, DOCX, or PDF input files safely."""
    if not path.exists():
        return "", True, f"[UNREADABLE_SOURCE] Missing file: {path}"
    if path.stat().st_size == 0:
        return "", False, None
    ext = path.suffix.lower()
    if ext == ".docx":
        return extract_docx_text(path)
    if ext == ".pdf":
        return extract_pdf_text(path)
    return safe_read_text(path)


def split_sentences(text: str) -> list[str]:
    """Split English/Chinese academic prose into sentences while respecting abbreviations."""
    if not text or not text.strip():
        return []
    protected = text
    for abbr in ("et al.", "Fig.", "Figs.", "Eq.", "Eqs.", "Ref.", "Refs.", "e.g.", "i.e.", "vs.", "No.", "Vol."):
        protected = protected.replace(abbr, abbr.replace(".", "∯"))
    protected = re.sub(r"(\d)\.(\d)", r"\1∯\2", protected)
    parts = re.split(r"(?<=[。！？!?\.])\s*|(?<=[。！？])\s*", protected)
    out: list[str] = []
    for p in parts:
        cleaned = p.replace("∯", ".").strip()
        if cleaned:
            out.append(cleaned)
    return out
