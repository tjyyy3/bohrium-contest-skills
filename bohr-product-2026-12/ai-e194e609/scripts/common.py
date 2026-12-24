"""Shared UTF-8 I/O, hashing, rule loading, and bilingual anchor extraction utilities."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES_PATH = PACKAGE_ROOT / "config" / "rewrite_rules.json"

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Numeric values including signs, decimals, scientific notation, ranges, percentages, and comparators.
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?:[<>≤≥≈±]\s*)?"
    r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
    r"(?:\s*[–—\-~±]\s*[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)?"
    r"(?:\s*%)?"
    r"(?![A-Za-z0-9_])"
)

# Academic citations: [1], [1, 2], [1-3], (Smith, 2020), (Smith & Lee, 2021; Chen et al., 2022),
# Smith (2020), Smith et al. (2021), and Chinese parenthetical citations （张三，2020）.
CITATION_RE = re.compile(
    r"\[\s*\d+(?:\s*[-–,，]\s*\d+)*\s*\]"
    r"|"
    r"[(\（][^()\）\n]{1,90}?(?:19|20)\d{2}[a-z]?(?:\s*[;；]\s*[^()\）\n]{1,90}?(?:19|20)\d{2}[a-z]?)*[)\）]"
    r"|"
    r"\b[A-Z][A-Za-z\-]+(?:\s+(?:and|&)\s+[A-Z][A-Za-z\-]+|\s+et\s+al\.?)?\s*\(\s*(?:19|20)\d{2}[a-z]?\s*\)"
)

TARGET_ID_RE = re.compile(r"^(?:[\[【(]?\s*)?(E\d{2})(?:[\]】)]?\s*[:：.\-]?\s*)(.*)$", re.DOTALL)
TARGET_MENTION_RE = re.compile(r"\b(E\d{2})\b")


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Return lowercase hex SHA-256 digest of UTF-8 encoded text."""
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_text_utf8(path: Path) -> str:
    """Read a text file strictly as UTF-8, raising ValueError on decoding failure."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Non-UTF-8 file rejected: {path} ({exc})") from exc


def load_json_utf8(path: Path) -> Any:
    """Load JSON strictly from a UTF-8 file."""
    text = read_text_utf8(path)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON in {path}: {exc}") from exc


def write_json_utf8(path: Path, data: Any) -> None:
    """Write JSON cleanly as UTF-8 with stable formatting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.write_text(content, encoding="utf-8")


def load_rules(rules_path: Path | None = None) -> dict[str, Any]:
    """Load rewrite rules configuration JSON."""
    target = rules_path or DEFAULT_RULES_PATH
    data = load_json_utf8(target)
    if not isinstance(data, dict):
        raise ValueError(f"Rules file must be a JSON object: {target}")
    return data


def detect_language(text: str, preferred: str = "auto") -> str:
    """Detect primary language ('zh' or 'en') unless explicitly pinned."""
    if preferred in ("zh", "en"):
        return preferred
    if not text:
        return "en"
    cjk_count = len(CJK_RE.findall(text))
    non_ws = len(re.sub(r"\s+", "", text))
    if non_ws == 0:
        return "en"
    return "zh" if (cjk_count / non_ws) >= 0.15 else "en"


def normalize_number_token(token: str) -> str:
    """Normalize internal whitespace around operators/ranges for exact comparison."""
    return re.sub(r"\s+", "", token.strip())


def extract_numbers(text: str) -> list[str]:
    """Extract normalized numeric/percentage/comparator tokens in order of appearance."""
    # Avoid matching citation bracket contents like [1] or [1, 2] as standalone numbers.
    cleaned = re.sub(r"\[\s*\d+(?:\s*[-–,，]\s*\d+)*\s*\]", " ", text)
    # Also avoid matching target IDs like E01..E99.
    cleaned = re.sub(r"\bE\d{2}\b", " ", cleaned)
    matches = NUMBER_RE.findall(cleaned)
    return [normalize_number_token(m) for m in matches if m.strip()]


def extract_citations(text: str) -> list[str]:
    """Extract citation tokens in order of appearance."""
    found: list[str] = []
    for match in CITATION_RE.finditer(text):
        token = re.sub(r"\s+", " ", match.group(0).strip())
        # Filter out pure numeric parentheticals without author/semicolon like (2020) when standalone year
        # unless preceded by author or containing semicolon/comma.
        if token.startswith("(") and re.fullmatch(r"\((?:19|20)\d{2}[a-z]?\)", token):
            continue
        found.append(token)
    return found


def split_sentences(text: str) -> list[str]:
    """Split bilingual academic prose into sentences while avoiding common abbreviation splits."""
    if not text or not text.strip():
        return []
    protected = text
    for abbr in ("et al.", "e.g.", "i.e.", "vs.", "Fig.", "Eq.", "Dr.", "Prof.", "No.", "cf."):
        protected = protected.replace(abbr, abbr.replace(".", "<DOT>"))
    parts = re.split(r"(?<=[。！？!?]|(?<!\d)\.(?!\d))\s*", protected.strip())
    sentences = [p.replace("<DOT>", ".").strip() for p in parts if p and p.strip()]
    return sentences
