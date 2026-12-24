"""Shared constants, UTF-8 I/O helpers, regex extractors, and provenance utilities."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

# Canonical uncertainty / exception tags used across translation and QA
UNCERTAINTY_TAGS: dict[str, str] = {
    "[UNRESOLVED_TERM]": "Term has no authoritative target equivalent or has conflicting domain senses; kept original in parentheses for review.",
    "[OCR_LOW_CONF]": "Extracted via OCR from a low-quality or scanned PDF page; verify glyphs, subscripts, and numbers against original page image.",
    "[VISUAL_ONLY_FORMULA]": "Formula appears only as an embedded image or unreadable graphic; cannot be faithfully transcribed from text layer.",
    "[VISUAL_ONLY_TABLE]": "Table appears only as an image or severely broken layout without recoverable cell structure.",
    "[AMBIGUOUS_REF]": "Pronoun, cross-reference, or citation anchor in source is ambiguous and requires human confirmation.",
    "[SOURCE_TRUNCATED]": "Source text is cut off, corrupted, or missing pages/characters in the provided input.",
    "[UNREADABLE_SCAN]": "Page lacks a usable text layer and OCR was unavailable or failed to produce legible text.",
    "[CONFLICTING_SOURCE]": "Metadata, label, caption, or duplicated passage conflicts with primary source text.",
    "[MIXED_LANGUAGE_KEEP]": "Embedded non-source language segment or code/proper-noun span preserved intentionally.",
}

VALID_STATUSES = {
    "success",
    "partial",
    "needs_review",
    "cannot_determine",
    "failed",
}

PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b"),
    re.compile(r"\bTBD\b"),
    re.compile(r"\bPLACEHOLDER\b", re.IGNORECASE),
    re.compile(r"\[FILL[_\s-]?IN\]", re.IGNORECASE),
    re.compile(r"<\s*INSERT\b", re.IGNORECASE),
    re.compile(r"待补充|占位符|此处填写"),
]

# Unrestored internal mask tokens (should never leak into final translation)
MASK_TOKEN_RE = re.compile(r"⟦(?:EQ|MATH|CODE|URL|CIT)_\d{3,}⟧")

# Math & formula extractors
DISPLAY_MATH_PATTERNS = [
    re.compile(r"\$\$(.+?)\$\$", re.DOTALL),
    re.compile(r"\\\[(.+?)\\\]", re.DOTALL),
    re.compile(
        r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?)\}(.+?)\\end\{\1\}",
        re.DOTALL,
    ),
]

INLINE_MATH_PATTERNS = [
    re.compile(r"\\\((.+?)\\\)", re.DOTALL),
    # Inline $...$ avoiding bare currency like "$100" or "$5.2 million"
    re.compile(r"(?<!\\)\$(?!\s)(?!\d+(?:[.,]\d+)?(?:\s*(?:million|billion|thousand|k|M|B|%|\b))?\$)([^$\n]+?)(?<!\s)(?<!\\)\$"),
]

INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
URL_DOI_RE = re.compile(
    r"(?:https?://[^\s<>)\]]+|doi:\s*10\.\d{4,9}/[-._;()/:A-Za-z0-9]+|\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)",
    re.IGNORECASE,
)

# Citations: LaTeX \cite{...}, numeric brackets [1], [1-3, 5], author-year (Smith et al., 2020)
LATEX_CITE_RE = re.compile(r"\\cite[a-zA-Z*]*\s*(?:\[[^\]]*\]\s*)*\{[^}]+\}")
BRACKET_CITE_RE = re.compile(
    r"(?<!\!)\[(?:\d+(?:\s*[-–—]\s*\d+)?(?:\s*,\s*\d+(?:\s*[-–—]\s*\d+)?)*)\](?!\()"
)
AUTHOR_YEAR_CITE_RE = re.compile(
    r"\((?:[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|&\s+[A-Z][A-Za-z\-]+|and\s+[A-Z][A-Za-z\-]+))?,?\s+(?:19|20)\d{2}[a-z]?(?:;\s*)?)+\)"
)

# Cross-references (Fig. 1, Table 2a, Eq. (3), Section 4.1, Supplementary Fig. S2)
CROSS_REF_RE = re.compile(
    r"\b(?P<kind>Supplementary\s+(?:Fig\.?|Figure|Table|Note|Data|Movie|Method)|"
    r"Extended\s+Data\s+(?:Fig\.?|Figure|Table)|"
    r"Figs?\.?|Figures?|Tables?|Tabs?\.?|Eqs?\.?|Equations?|Sections?|Secs?\.?|Algorithm|Appendix)"
    r"\s*\(?(?P<num>[S]?\d+(?:\.\d+)*[a-zA-Z]?(?:\s*[-–—]\s*[S]?\d+(?:\.\d+)*[a-zA-Z]?)?)\)?",
    re.IGNORECASE,
)

# Scientific numbers, p-values, error bars, scientific notation, percentages
SCI_NUM_RE = re.compile(
    r"(?<![A-Za-z_])"
    r"(?:"
    r"[+-]?\d+(?:\.\d+)?\s*[×xX*]\s*10\s*(?:\^\{?[+-]?\d+\}?|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)"
    r"|[+-]?\d+(?:\.\d+)?[eE][+-]?\d+"
    r"|[+-]?\d+(?:,\d{3})*(?:\.\d+)?%?"
    r")"
    r"(?![A-Za-z_])"
)

# Units (case-sensitive for accuracy: mM vs MM, nm vs nM, K vs k)
SCI_UNIT_TOKENS = [
    "mg/mL", "μg/mL", "ug/mL", "ng/mL", "mg/kg", "μg/kg", "mol/L", "mmol/L",
    "m/s", "km/h", "J/mol", "kJ/mol", "kcal/mol", "W/m", "mA/cm", "V/s",
    "GPa", "MPa", "kPa", "Pa", "MeV", "keV", "eV",
    "GHz", "MHz", "kHz", "Hz",
    "nm", "μm", "um", "mm", "cm", "km",
    "mL", "μL", "uL", "nL", "pL",
    "kg", "mg", "μg", "ug", "ng", "pg",
    "mM", "μM", "uM", "nM", "pM", "fM",
    "mmol", "μmol", "umol", "nmol", "mol",
    "wt%", "vol%", "at%", "mol%",
    "°C", "℃", "°F",
    "mA", "μA", "uA", "mV", "kV", "mW", "kW", "MW",
    "ms", "μs", "us", "ns", "ps", "fs",
    "kDa", "Da", "bp", "kb", "Mb", "Gb", "rpm", "ppm", "ppb",
]

# Special math/scientific symbols to verify parity
SPECIAL_SYMBOLS = ["±", "≤", "≥", "≠", "≈", "×", "÷", "→", "←", "↔", "∞", "°C", "℃", "Ω", "μ", "α", "β", "γ", "δ", "Δ", "ε", "λ", "σ", "τ", "θ", "φ", "ψ", "ω", "π"]

# Unicode superscript normalization map
SUPERSCRIPT_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")


def read_text_utf8(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def write_text_utf8(path: str | Path, content: str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8", newline="\n")
    return p


def read_json_utf8(path: str | Path) -> Any:
    return json.loads(read_text_utf8(path))


def write_json_utf8(path: str | Path, data: Any) -> Path:
    assert_no_non_finite(data)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    return write_text_utf8(path, text)


def assert_no_non_finite(obj: Any, path: str = "$") -> None:
    """Reject NaN/Inf floats anywhere in JSON payloads."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            assert_no_non_finite(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            assert_no_non_finite(v, f"{path}[{i}]")


def contains_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def cjk_char_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def latin_word_count(text: str) -> int:
    return len(re.findall(r"\b[A-Za-z][A-Za-z0-9\-']*\b", text))


def detect_language_profile(text: str) -> dict[str, Any]:
    """Detect whether a text is English, Chinese, mixed bilingual, or empty."""
    stripped = text.strip()
    if not stripped:
        return {"primary": "empty", "cjk_chars": 0, "latin_words": 0, "mixed": False}
    cjk = cjk_char_count(stripped)
    lat = latin_word_count(stripped)
    total_units = cjk + lat
    if total_units == 0:
        return {"primary": "non_linguistic", "cjk_chars": 0, "latin_words": 0, "mixed": False}
    cjk_ratio = cjk / total_units
    lat_ratio = lat / total_units
    mixed = cjk >= 6 and lat >= 6 and min(cjk_ratio, lat_ratio) >= 0.12
    if mixed:
        primary = "mixed"
    elif cjk_ratio >= 0.5:
        primary = "zh"
    else:
        primary = "en"
    return {
        "primary": primary,
        "cjk_chars": cjk,
        "latin_words": lat,
        "cjk_ratio": round(cjk_ratio, 4),
        "latin_ratio": round(lat_ratio, 4),
        "mixed": mixed,
    }


def split_sentences(text: str) -> list[str]:
    """Split English or Chinese academic prose into sentences while respecting abbreviations and decimals."""
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    # Protect common academic abbreviations from false sentence splits
    abbrevs = [
        "Fig.", "Figs.", "Eq.", "Eqs.", "Tab.", "Tabs.", "Sec.", "Secs.",
        "Ref.", "Refs.", "et al.", "e.g.", "i.e.", "vs.", "Dr.", "Prof.",
        "No.", "Vol.", "pp.", "ca.", "approx.", "Suppl.", "St.", "Mr.", "Ms.",
    ]
    protected = clean
    markers: list[tuple[str, str]] = []
    for idx, ab in enumerate(abbrevs):
        token = f"@@ABBR{idx}@@"
        if ab in protected:
            protected = protected.replace(ab, token)
            markers.append((token, ab))
    # Protect math spans from splitting on internal punctuation
    math_spans: list[tuple[str, str]] = []
    def _save_math(match: re.Match[str]) -> str:
        tok = f"@@MATHS{len(math_spans)}@@"
        math_spans.append((tok, match.group(0)))
        return tok

    protected = re.sub(r"\$\$.+?\$\$|\$[^$\n]+\$|\\\(.+?\\\)|\\\[.+?\\\]", _save_math, protected)
    # Split on English terminal punctuation followed by whitespace+capital/bracket/quote, or Chinese terminal punctuation
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[\(\"“‘@])|(?<=[。！？])\s*", protected)
    result: list[str] = []
    for part in parts:
        s = part.strip()
        if not s:
            continue
        for tok, val in math_spans:
            s = s.replace(tok, val)
        for tok, val in markers:
            s = s.replace(tok, val)
        result.append(s)
    return result


def normalize_number_token(raw: str) -> str:
    """Canonicalize a scientific number string for parity comparison."""
    s = raw.strip().replace(",", "")
    s = s.translate(SUPERSCRIPT_MAP)
    s = re.sub(r"\s+", "", s)
    # Normalize scientific notation variants: 1.5×10^-3, 1.5x10^{-3}, 1.5e-3 -> 1.5e-3
    m = re.match(r"^([+-]?\d+(?:\.\d+)?)[×xX*]10\^?\{?([+-]?\d+)\}?$", s)
    if m:
        return f"{m.group(1)}e{int(m.group(2))}"
    m2 = re.match(r"^([+-]?\d+(?:\.\d+)?)[eE]([+-]?\d+)$", s)
    if m2:
        return f"{m2.group(1)}e{int(m2.group(2))}"
    return s


def extract_protected_inventory(text: str) -> dict[str, Any]:
    """Extract formulas, citations, cross-references, numbers, units, and special symbols."""
    display_math: list[str] = []
    working = text
    for pat in DISPLAY_MATH_PATTERNS:
        for m in pat.finditer(working):
            display_math.append(m.group(0).strip())
        working = pat.sub(" ", working)

    inline_math: list[str] = []
    for pat in INLINE_MATH_PATTERNS:
        for m in pat.finditer(working):
            inline_math.append(m.group(0).strip())
        working = pat.sub(" ", working)

    code_spans = [m.group(0) for m in INLINE_CODE_RE.finditer(working)]
    working_no_code = INLINE_CODE_RE.sub(" ", working)

    urls = [m.group(0) for m in URL_DOI_RE.finditer(working_no_code)]
    working_no_url = URL_DOI_RE.sub(" ", working_no_code)

    citations: list[str] = []
    for pat in (LATEX_CITE_RE, BRACKET_CITE_RE, AUTHOR_YEAR_CITE_RE):
        for m in pat.finditer(working_no_url):
            citations.append(m.group(0).strip())

    cross_refs: list[dict[str, str]] = []
    for m in CROSS_REF_RE.finditer(working_no_url):
        cross_refs.append({"raw": m.group(0).strip(), "kind": m.group("kind"), "num": re.sub(r"\s+", "", m.group("num"))})

    # Remove citations before extracting measurement numbers so citation numbers aren't double-counted as data
    num_text = LATEX_CITE_RE.sub(" ", working_no_url)
    num_text = BRACKET_CITE_RE.sub(" ", num_text)
    num_text = AUTHOR_YEAR_CITE_RE.sub(" ", num_text)
    numbers = [normalize_number_token(m.group(0)) for m in SCI_NUM_RE.finditer(num_text)]

    units_found: list[str] = []
    for unit in SCI_UNIT_TOKENS:
        if re.search(rf"(?<![A-Za-z]){re.escape(unit)}(?![A-Za-z])", working_no_url):
            units_found.append(unit)

    symbols_found = [sym for sym in SPECIAL_SYMBOLS if sym in text]

    return {
        "display_math": display_math,
        "inline_math": inline_math,
        "code_spans": code_spans,
        "urls": urls,
        "citations": citations,
        "cross_refs": cross_refs,
        "numbers": numbers,
        "units": units_found,
        "symbols": symbols_found,
    }


def mask_protected_tokens(text: str) -> tuple[str, dict[str, str]]:
    """Replace rigid syntax tokens (math, code, URLs, LaTeX/bracket citations) with reversible mask tokens."""
    token_map: dict[str, str] = {}
    counters = {"EQ": 0, "MATH": 0, "CODE": 0, "URL": 0, "CIT": 0}

    def _replace_with(prefix: str, pattern: re.Pattern[str], s: str) -> str:
        def _sub(match: re.Match[str]) -> str:
            counters[prefix] += 1
            key = f"⟦{prefix}_{counters[prefix]:03d}⟧"
            token_map[key] = match.group(0)
            return key
        return pattern.sub(_sub, s)

    masked = text
    for pat in DISPLAY_MATH_PATTERNS:
        masked = _replace_with("EQ", pat, masked)
    for pat in INLINE_MATH_PATTERNS:
        masked = _replace_with("MATH", pat, masked)
    masked = _replace_with("CODE", INLINE_CODE_RE, masked)
    masked = _replace_with("URL", URL_DOI_RE, masked)
    masked = _replace_with("CIT", LATEX_CITE_RE, masked)
    masked = _replace_with("CIT", BRACKET_CITE_RE, masked)
    return masked, token_map


def restore_protected_tokens(text: str, token_map: dict[str, str]) -> tuple[str, list[str]]:
    """Restore masked tokens into translated text and report any missing token keys."""
    restored = text
    missing: list[str] = []
    for key, original in token_map.items():
        if key in restored:
            restored = restored.replace(key, original)
        else:
            # Also tolerate minor whitespace inserted around brackets by an LLM
            loose_pat = re.compile(r"⟦\s*" + re.escape(key[1:-1]) + r"\s*⟧")
            if loose_pat.search(restored):
                restored = loose_pat.sub(lambda _: original, restored)
            else:
                missing.append(key)
    return restored, missing
