#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared stdlib utilities for Systematic Literature Review Skill."""

import json
import math
import os
import re
import sys
import unicodedata

sys.dont_write_bytecode = True

STATUS_CODES = {"success", "partial", "unable_to_determine", "refused", "failed"}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "in", "is", "it", "its", "of", "on", "or", "that", "the", "to", "was",
    "were", "will", "with", "using", "via", "based", "study", "analysis",
}

PLACEHOLDER_RE = re.compile(
    r"(?:^|[\s\[\(\{,;:])(todo|tbd|placeholder|lorem\s+ipsum|fixme|xxx)(?:$|[\s\]\)\},;:.!?])",
    re.IGNORECASE,
)

PREPRINT_DOI_PREFIXES = (
    "10.48550/arxiv",
    "10.1101/",
    "10.21203/rs.",
    "10.2139/ssrn.",
    "10.31219/osf.io",
    "10.26434/chemrxiv",
    "10.20944/preprints",
)

PREPRINT_KEYWORDS = (
    "preprint",
    "arxiv",
    "biorxiv",
    "medrxiv",
    "chemrxiv",
    "ssrn",
    "research square",
    "osf preprints",
    "preprints.org",
)


def configure_stdio():
    """Ensure UTF-8 stdout/stderr when supported by the runtime."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _reject_nonfinite(token):
    raise ValueError("Non-finite JSON constant not allowed: %s" % token)


def load_json(path):
    """Load UTF-8 JSON file while strictly rejecting NaN/Infinity constants."""
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f, parse_constant=_reject_nonfinite)


def check_finite(obj, path="root"):
    """Verify recursively that no float is NaN or Inf."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise ValueError("Non-finite float at %s: %r" % (path, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            check_finite(v, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            check_finite(item, "%s[%d]" % (path, idx))


def write_json(path, data):
    """Write deterministic UTF-8 JSON with finiteness enforcement."""
    check_finite(data)
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def is_non_empty_str(val):
    return isinstance(val, str) and bool(val.strip())


def is_non_neg_int(val):
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


def is_finite_number(val):
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def normalize_doi(raw):
    if not is_non_empty_str(raw):
        return ""
    s = raw.strip().lower()
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    ):
        if s.startswith(prefix):
            s = s[len(prefix):].strip()
    return s


def normalize_pmid(raw):
    if raw is None or isinstance(raw, bool):
        return ""
    s = str(raw).strip()
    if s.lower().startswith("pmid:"):
        s = s[5:].strip()
    return s if s.isdigit() else ""


def normalize_arxiv_id(raw):
    """Normalize arXiv identifier stripping version suffix (e.g. arXiv:2401.12345v2 -> 2401.12345)."""
    if not is_non_empty_str(raw):
        return ""
    s = raw.strip().lower()
    for prefix in ("https://arxiv.org/abs/", "http://arxiv.org/abs/", "https://arxiv.org/pdf/", "arxiv:"):
        if s.startswith(prefix):
            s = s[len(prefix):].strip()
    if s.endswith(".pdf"):
        s = s[:-4]
    m = re.match(r"^(\d{4}\.\d{4,5})(?:v\d+)?$", s)
    if m:
        return m.group(1)
    m_old = re.match(r"^([a-z\-]+(?:\.[a-z\-]+)?/\d{7})(?:v\d+)?$", s)
    if m_old:
        return m_old.group(1)
    return ""


def is_preprint_record(rec):
    """Detect whether a bibliographic record represents a non-peer-reviewed preprint."""
    if not isinstance(rec, dict):
        return False
    pub_status = str(rec.get("publication_status") or "").strip().lower()
    if pub_status in {"preprint", "working_paper", "unpublished_preprint"}:
        return True
    if pub_status in {"published", "peer_reviewed", "journal_article", "conference_paper"}:
        return False
    if rec.get("is_preprint") is True:
        return True
    if rec.get("is_preprint") is False:
        return False
    doi = normalize_doi(rec.get("doi"))
    if doi and any(doi.startswith(pref) for pref in PREPRINT_DOI_PREFIXES):
        return True
    blob = " ".join(
        str(rec.get(k) or "") for k in ("source_db", "venue", "journal", "study_type")
    ).lower()
    return any(kw in blob for kw in PREPRINT_KEYWORDS)


def strip_accents(text):
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def normalize_title(raw):
    if not is_non_empty_str(raw):
        return ""
    s = strip_accents(raw).lower()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def title_tokens(raw):
    norm = normalize_title(raw)
    if not norm:
        return set()
    return {tok for tok in norm.split() if tok and tok not in STOPWORDS}


def title_jaccard(t1, t2):
    a = title_tokens(t1)
    b = title_tokens(t2)
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def extract_year(raw):
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 1800 <= raw <= 2100 else None
    m = re.search(r"(1[89]\d{2}|20\d{2}|2100)", str(raw))
    return int(m.group(1)) if m else None


def extract_author_surnames(authors):
    """Extract normalized lowercase author surnames from strings or Crossref dicts."""
    surnames = set()
    if not authors:
        return surnames
    if isinstance(authors, str):
        items = [x.strip() for x in re.split(r"[;|]", authors) if x.strip()]
    elif isinstance(authors, list):
        items = authors
    else:
        return surnames
    for item in items:
        if isinstance(item, dict):
            fam = item.get("family") or item.get("last") or item.get("surname") or ""
            if is_non_empty_str(fam):
                surnames.add(strip_accents(fam).lower().strip())
        elif is_non_empty_str(item):
            txt = strip_accents(item).strip()
            if "," in txt:
                fam = txt.split(",", 1)[0].strip().lower()
            else:
                parts = txt.split()
                fam = parts[-1].lower() if parts else ""
            fam = re.sub(r"[^\w\-]", "", fam)
            if fam:
                surnames.add(fam)
    return surnames


def has_placeholder_text(val):
    if not isinstance(val, str):
        return False
    return bool(PLACEHOLDER_RE.search(val.strip()))


def resolve_dotted_path(obj, path):
    """Resolve a dotted path (e.g. 'result.prisma_flow.studies_included') in nested dicts.

    Returns (found: bool, value).
    """
    if not isinstance(obj, dict) or not is_non_empty_str(path):
        return False, None
    if path in obj:
        return True, obj[path]
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def set_dotted_path(obj, path, value):
    """Set a value at a dotted path inside nested dicts, creating intermediate dicts as needed."""
    parts = [p for p in str(path).split(".") if p]
    if not parts:
        return
    cur = obj
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value
