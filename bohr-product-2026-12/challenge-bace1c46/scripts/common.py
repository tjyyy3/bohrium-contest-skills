#!/usr/bin/env python3
"""Shared stdlib helpers for literature quality appraisal and source-bound screening."""

import json
import math
import os
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent

VALID_BIAS_LABELS = {
    "明确存在",
    "可能存在",
    "未见迹象",
    "证据不足",
    "confirmed_present",
    "possible_concern",
    "no_indication",
    "insufficient_evidence",
    "high_risk",
    "some_concerns",
    "low_risk",
    "not_evaluable",
    "unclear",
}

ABSTENTION_MARKERS = {
    "证据不足",
    "不可评价",
    "insufficient_evidence",
    "not_evaluable",
    "indeterminate",
    "unavailable",
    "abstract_only",
    "not_reported",
}

PLACEHOLDER_STRINGS = {
    "todo",
    "tbd",
    "placeholder",
    "<case_id>",
    "<doc_id>",
    "<title>",
    "<quote>",
    "fill_me",
    "n/a_placeholder",
}

SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{30,}\b"),
    re.compile(r"(?i)(api_key|secret_key|access_token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}['\"]"),
]


def load_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    """Load JSON safely, returning (data, error_message)."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except Exception as exc:
        return None, f"Failed to read {path}: {exc}"
    if not raw.strip():
        return None, f"Empty JSON file: {path}"
    try:
        data = json.loads(raw)
        return data, None
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON in {path}: {exc}"


def sanitize_finite(obj: Any) -> Any:
    """Recursively ensure all floats are finite (replacing NaN/Inf with None)."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): sanitize_finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_finite(v) for v in obj]
    if isinstance(obj, tuple):
        return [sanitize_finite(v) for v in obj]
    return obj


def find_non_finite(obj: Any, path: str = "$") -> List[str]:
    """Return JSON paths containing NaN or Inf values."""
    bad: List[str] = []
    if isinstance(obj, float) and not math.isfinite(obj):
        bad.append(path)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            bad.extend(find_non_finite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            bad.extend(find_non_finite(v, f"{path}[{idx}]"))
    return bad


def dump_json_finite(obj: Any, path: Path) -> None:
    """Write strictly finite UTF-8 JSON with allow_nan=False."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = sanitize_finite(obj)
    text = json.dumps(cleaned, ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def normalize_for_match(text: str) -> str:
    """Normalize NFKC, de-hyphenate line breaks, and collapse whitespace."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", text)
    # Remove soft hyphens and join PDF line-break hyphens
    norm = norm.replace("\u00ad", "")
    norm = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm


def _alnum_tokens(text: str) -> List[str]:
    norm = normalize_for_match(text).lower()
    return re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", norm)


def verify_quote_in_text(quote: str, full_text: str) -> Dict[str, Any]:
    """Verify whether quote appears verbatim (or whitespace/token-equivalent) in full_text."""
    if not quote or not isinstance(quote, str) or not quote.strip():
        return {"matched": False, "match_type": "empty_quote", "offset": None}
    if not full_text:
        return {"matched": False, "match_type": "empty_source", "offset": None}

    idx = full_text.find(quote)
    if idx != -1:
        return {"matched": True, "match_type": "exact", "offset": idx}

    q_norm = normalize_for_match(quote)
    t_norm = normalize_for_match(full_text)
    if not q_norm:
        return {"matched": False, "match_type": "empty_quote", "offset": None}

    idx_norm = t_norm.find(q_norm)
    if idx_norm != -1:
        return {"matched": True, "match_type": "normalized", "offset": idx_norm}

    idx_ci = t_norm.lower().find(q_norm.lower())
    if idx_ci != -1:
        return {"matched": True, "match_type": "case_insensitive_normalized", "offset": idx_ci}

    q_toks = _alnum_tokens(quote)
    t_toks = _alnum_tokens(full_text)
    if q_toks and len(q_toks) <= len(t_toks):
        q_joined = " ".join(q_toks)
        t_joined = " ".join(t_toks)
        if q_joined in t_joined:
            return {"matched": True, "match_type": "token_sequence", "offset": None}

    return {"matched": False, "match_type": "unmatched", "offset": None}


def tokenize_bilingual(text: str) -> List[str]:
    """Tokenize English/alphanumeric words and CJK unigrams+bigrams."""
    if not text:
        return []
    norm = normalize_for_match(text).lower()
    tokens: List[str] = []
    tokens.extend(re.findall(r"[a-z0-9_]{2,}", norm))
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", norm)
    for run in cjk_runs:
        if len(run) == 1:
            tokens.append(run)
        else:
            for ch in run:
                tokens.append(ch)
            for i in range(len(run) - 1):
                tokens.append(run[i : i + 2])
    return tokens


def score_bm25_light(
    query_tokens: List[str],
    docs_tokens: List[List[str]],
    k1: float = 1.5,
    b: float = 0.75,
) -> List[float]:
    """Compute lightweight BM25 relevance scores across a local document list."""
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    doc_lens = [len(d) for d in docs_tokens]
    avgdl = sum(doc_lens) / max(n_docs, 1)
    if avgdl <= 0:
        return [0.0] * n_docs

    df: Counter = Counter()
    for d in docs_tokens:
        for tok in set(d):
            df[tok] += 1

    unique_q = list(dict.fromkeys(query_tokens))
    scores: List[float] = []
    for idx, d_toks in enumerate(docs_tokens):
        tf = Counter(d_toks)
        dl = doc_lens[idx]
        s = 0.0
        for q in unique_q:
            freq = tf.get(q, 0)
            if freq == 0:
                continue
            n_q = df.get(q, 0)
            idf = math.log(1.0 + (n_docs - n_q + 0.5) / (n_q + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / avgdl))
            s += idf * ((freq * (k1 + 1.0)) / max(denom, 1e-9))
        scores.append(round(s, 6))
    return scores


def parse_output_contract(case_data: Any) -> Dict[str, Any]:
    """Extract required top-level output_contract fields and type hints fault-tolerantly."""
    if not isinstance(case_data, dict):
        return {"fields": {}, "required": [], "raw_contract": None}

    raw = (
        case_data.get("output_contract")
        or case_data.get("contract")
        or case_data.get("expected_output")
    )
    fields: Dict[str, Any] = {}
    required: List[str] = []

    if isinstance(raw, dict):
        # JSON Schema style: {"type": "object", "properties": {...}, "required": [...]}
        if "properties" in raw and isinstance(raw["properties"], dict):
            fields = dict(raw["properties"])
            req = raw.get("required")
            if isinstance(req, list):
                required = [str(x) for x in req]
            else:
                required = list(fields.keys())
        else:
            # Direct mapping {"case_id": "string", "results": [...], ...}
            for k, v in raw.items():
                if k in ("required", "optional", "description", "notes") and isinstance(v, list):
                    if k == "required":
                        required.extend(str(x) for x in v)
                    continue
                fields[str(k)] = v
            if not required:
                required = list(fields.keys())
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                fields[item] = "any"
                required.append(item)
            elif isinstance(item, dict) and "name" in item:
                fname = str(item["name"])
                fields[fname] = item.get("type", "any")
                if item.get("required", True):
                    required.append(fname)

    # Also check top-level required_fields if present
    top_req = case_data.get("required_fields")
    if isinstance(top_req, list):
        for item in top_req:
            s = str(item)
            if s not in required:
                required.append(s)
            if s not in fields:
                fields[s] = "any"

    return {"fields": fields, "required": required, "raw_contract": raw}


def default_value_for_spec(spec: Any) -> Any:
    """Create a safe empty/scaffold value matching a contract field specification."""
    if isinstance(spec, dict):
        t = str(spec.get("type", "")).lower()
        if t in ("array", "list"):
            return []
        if t in ("object", "dict"):
            props = spec.get("properties")
            if isinstance(props, dict):
                return {str(k): default_value_for_spec(v) for k, v in props.items()}
            return {}
        if t in ("boolean", "bool"):
            return False
        if t in ("integer", "int"):
            return 0
        if t in ("number", "float"):
            return 0.0
        return ""
    if isinstance(spec, list):
        return []
    if isinstance(spec, str):
        s = spec.lower()
        if s in ("array", "list") or s.startswith("list[") or s.startswith("array"):
            return []
        if s in ("object", "dict", "map"):
            return {}
        if s in ("bool", "boolean"):
            return False
        if s in ("int", "integer"):
            return 0
        if s in ("float", "number"):
            return 0.0
    return ""


def load_scales(skill_root: Path = SKILL_ROOT) -> Dict[str, Any]:
    """Load quality_scales.json from skill root."""
    scales_path = skill_root / "scales" / "quality_scales.json"
    data, err = load_json_safe(scales_path)
    if err or not isinstance(data, dict):
        return {"scales": {}, "error": err or "Invalid scales JSON"}
    return data


def classify_study_type(text: str, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Classify study design into one of the built-in quality scale IDs."""
    meta = metadata or {}
    combined_meta = " ".join(
        str(meta.get(k, "")) for k in ("title", "study_type", "publication_type", "type", "abstract")
    )
    sample_text = (combined_meta + "\n" + (text[:12000] if text else "")).lower()

    rules: List[Tuple[str, List[Tuple[str, int]]]] = [
        (
            "systematic_review",
            [
                ("systematic review", 5),
                ("meta-analysis", 5),
                ("meta analysis", 5),
                ("prisma", 4),
                ("prospero", 4),
                ("forest plot", 3),
                ("funnel plot", 3),
                ("i^2", 2),
                ("系统综述", 5),
                ("荟萃分析", 5),
                ("meta分析", 5),
            ],
        ),
        (
            "rct",
            [
                ("randomized controlled trial", 6),
                ("randomised controlled trial", 6),
                ("randomly assigned", 4),
                ("allocation concealment", 5),
                ("double-blind", 4),
                ("placebo-controlled", 4),
                ("consort", 4),
                ("intention-to-treat", 3),
                ("clinicaltrials.gov", 3),
                ("随机对照试验", 6),
                ("分配隐藏", 5),
                ("双盲", 4),
            ],
        ),
        (
            "diagnostic_benchmark",
            [
                ("benchmark", 4),
                ("diagnostic accuracy", 5),
                ("stard", 4),
                ("tripod", 4),
                ("sensitivity and specificity", 3),
                ("auroc", 4),
                ("auc", 2),
                ("f1-score", 3),
                ("test set", 3),
                ("external validation", 3),
                ("ablation", 3),
                ("baseline", 2),
                ("诊断试验", 5),
                ("基准测试", 4),
                ("外部验证", 3),
            ],
        ),
        (
            "observational",
            [
                ("cohort study", 5),
                ("retrospective cohort", 5),
                ("prospective cohort", 5),
                ("case-control", 5),
                ("cross-sectional", 5),
                ("strobe", 4),
                ("hazard ratio", 3),
                ("odds ratio", 3),
                ("propensity score", 4),
                ("confounder", 3),
                ("队列研究", 5),
                ("病例对照", 5),
                ("横断面研究", 5),
                ("回顾性", 3),
            ],
        ),
    ]

    scores: Dict[str, int] = {}
    signals: Dict[str, List[str]] = {}
    for stype, kws in rules:
        sc = 0
        hits: List[str] = []
        for kw, weight in kws:
            if kw in sample_text:
                sc += weight
                hits.append(kw)
        scores[stype] = sc
        signals[stype] = hits

    best_type = "general_empirical"
    best_score = 0
    for stype, sc in scores.items():
        if sc > best_score:
            best_score = sc
            best_type = stype

    if best_score < 4:
        best_type = "general_empirical"

    return {
        "study_type": best_type,
        "confidence": "high" if best_score >= 8 else ("medium" if best_score >= 4 else "low"),
        "score": best_score,
        "matched_signals": signals.get(best_type, []),
        "all_scores": scores,
    }


def detect_section_heading(line: str) -> Optional[str]:
    """Detect section or table/figure headings in prose or markdown."""
    s = line.strip()
    if not s or len(s) > 120:
        return None
    if re.match(r"^#{1,4}\s+\S+", s):
        return re.sub(r"^#{1,4}\s+", "", s).strip()
    if re.match(
        r"^(?:\d+(?:\.\d+)*\.?\s+)?(abstract|introduction|background|methods?|materials and methods|"
        r"study design|participants|statistical analysis|results|discussion|limitations|"
        r"conclusions?|references|acknowledgements?|funding|ethics|data availability|"
        r"摘要|引言|背景|方法|研究对象|统计分析|结果|讨论|局限性|结论|参考文献|基金|伦理)\b[:\s]*$",
        s,
        re.IGNORECASE,
    ):
        return s
    if re.match(r"^(Table|Figure|Fig\.|表|图)\s*\d+[A-Za-z]?[\.:：\s]", s, re.IGNORECASE):
        return s[:80]
    return None


def extract_indexed_units(pages_or_blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Split document pages/blocks into sentence- and table-level indexed units."""
    units: List[Dict[str, Any]] = []
    current_section = "FrontMatter / Unheaded"
    unit_idx = 0

    for block in pages_or_blocks:
        page = block.get("page")
        text = block.get("text") or ""
        if block.get("section"):
            current_section = str(block["section"])

        lines = text.splitlines()
        para_buf: List[str] = []
        para_num = 0

        def flush_para() -> None:
            nonlocal unit_idx, para_num
            if not para_buf:
                return
            para_text = normalize_for_match(" ".join(para_buf))
            para_buf.clear()
            if not para_text:
                return
            para_num += 1
            # Split into sentences while keeping decimal numbers intact
            sents = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\u4e00-\u9fff(\[\"'])", para_text)
            for sent in sents:
                s_clean = sent.strip()
                if len(s_clean) < 12:
                    continue
                unit_idx += 1
                units.append(
                    {
                        "unit_id": f"U{unit_idx:04d}",
                        "kind": "sentence",
                        "page": page,
                        "section": current_section,
                        "paragraph_or_table": f"para_{para_num}",
                        "text": s_clean[:1000],
                    }
                )

        for raw_line in lines:
            stripped = raw_line.strip()
            if not stripped:
                flush_para()
                continue
            heading = detect_section_heading(stripped)
            if heading:
                flush_para()
                current_section = heading
                if re.match(r"^(Table|表)\s*\d+", heading, re.IGNORECASE):
                    unit_idx += 1
                    units.append(
                        {
                            "unit_id": f"U{unit_idx:04d}",
                            "kind": "table_caption",
                            "page": page,
                            "section": current_section,
                            "paragraph_or_table": heading.split(":")[0].split(".")[0],
                            "text": stripped[:1000],
                        }
                    )
                continue
            # Table row detection (markdown pipe or multi-column tab/spaced row)
            if "|" in stripped and stripped.count("|") >= 2 and not re.match(r"^\|?[\s:-]+\|?$", stripped):
                flush_para()
                unit_idx += 1
                units.append(
                    {
                        "unit_id": f"U{unit_idx:04d}",
                        "kind": "table_row",
                        "page": page,
                        "section": current_section,
                        "paragraph_or_table": current_section if "table" in current_section.lower() or "表" in current_section else "table",
                        "text": stripped[:1000],
                    }
                )
                continue
            para_buf.append(stripped)

        flush_para()

    return units


def scan_for_secrets(obj: Any) -> List[str]:
    """Detect accidental credential patterns in serialized output."""
    text = json.dumps(obj, ensure_ascii=False)
    hits: List[str] = []
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            hits.append(pat.pattern)
    return hits
