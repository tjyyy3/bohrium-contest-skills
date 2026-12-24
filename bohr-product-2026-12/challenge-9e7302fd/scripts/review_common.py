#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared constants, normalization, and contract helpers for methods-statistics-review-sheet."""
import sys

sys.dont_write_bytecode = True

import copy
import json
import re

TYPE_ALLOWED = {
    "fact_error",
    "insufficient_evidence",
    "methodological",
    "statistical",
    "reporting",
    "citation",
    "norm",
    "suggestion",
    "other",
    "事实错误",
    "证据不足",
    "方法设计",
    "统计报告",
    "报告规范",
    "引用支持",
    "学术规范",
    "建议",
    "其他",
}

SEVERITY_ALLOWED = {
    "critical",
    "major",
    "moderate",
    "minor",
    "info",
    "严重",
    "重要",
    "一般",
    "轻微",
    "提示",
}

FINDING_STATUS_ALLOWED = {
    "confirmed",
    "needs_review",
    "unchecked",
    "已确认",
    "待复核",
    "未检查",
}

OVERALL_STATUS_ALLOWED = {
    "success",
    "partial",
    "unable_to_determine",
    "refused",
    "failed",
}

SUMMARY_RESULT_ALLOWED = {
    "pass",
    "issues",
    "needs_review",
    "unchecked",
    "inconclusive",
}

CORE_FACETS_5 = [
    "研究设计",
    "变量定义",
    "统计方法",
    "样本量与效能",
    "结果报告",
]

REVIEW_FACETS_6 = [
    "事实核验",
    "引用支持",
    "方法设计",
    "统计报告",
    "论证链",
    "学术规范",
]

CONTRACT_KEYS = (
    "output_contract",
    "output_contract_fields",
    "required_fields",
    "required_output_fields",
)

_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
}

_FULLWIDTH_PUNCT = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2010": "-",
    "\u2011": "-",
    "\uff0c": ",",
    "\u3002": ".",
    "\uff1a": ":",
    "\uff1b": ";",
    "\uff08": "(",
    "\uff09": ")",
    "\uff05": "%",
    "\u3001": ",",
    "\xa0": " ",
})


def load_json_safe(path):
    """Load UTF-8/UTF-8-SIG JSON safely, returning (data, error_message)."""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f), None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, str(exc)


def norm_basic(text):
    """Basic quote/dash/whitespace normalization matching legacy behavior."""
    s = str(text)
    s = s.replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    return re.sub(r"\s+", " ", s).strip()


def norm_pdf(text):
    """PDF-friendly normalization: ligatures, fullwidth punctuation, line-break hyphenation."""
    s = str(text)
    for k, v in _LIGATURES.items():
        s = s.replace(k, v)
    s = s.replace("\u200b", "").replace("\ufeff", "")
    # De-hyphenate words broken across line breaks in PDF text extraction
    s = re.sub(r"([A-Za-z])-\s*\r?\n\s*([A-Za-z])", r"\1\2", s)
    s = s.translate(_FULLWIDTH_PUNCT)
    return re.sub(r"\s+", " ", s).strip()


def norm_cjk_compact(text):
    """Collapse spurious spaces inserted between CJK characters by PDF extractors."""
    s = norm_pdf(text)
    return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", s)


def quote_in_source(quote, source_text):
    """Check whether quote occurs verbatim (modulo PDF/whitespace normalization) in source_text.

    Returns (matched: bool, mode: str) where mode is 'basic', 'pdf_norm', 'cjk_compact', or 'none'.
    """
    if not isinstance(quote, str) or not quote.strip() or not source_text:
        return False, "none"
    q_basic = norm_basic(quote)
    if not q_basic:
        return False, "none"
    if q_basic in norm_basic(source_text):
        return True, "basic"
    q_pdf = norm_pdf(quote)
    if q_pdf and q_pdf in norm_pdf(source_text):
        return True, "pdf_norm"
    q_cjk = norm_cjk_compact(quote)
    # Require >= 6 non-space chars for CJK compact fallback to avoid trivial matches
    if len(q_cjk) >= 6 and q_cjk in norm_cjk_compact(source_text):
        return True, "cjk_compact"
    return False, "none"


def has_locator(loc):
    """Return True if finding.location contains at least one non-empty locator field."""
    if isinstance(loc, str):
        return bool(loc.strip())
    if isinstance(loc, dict):
        for k, v in loc.items():
            if k == "quote" or v is None:
                continue
            if isinstance(v, str) and v.strip():
                return True
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return True
    return False


def extract_quote(finding):
    """Extract finding.quote or finding.location.quote."""
    if not isinstance(finding, dict):
        return None
    q = finding.get("quote")
    if isinstance(q, str) and q.strip():
        return q
    loc = finding.get("location")
    if isinstance(loc, dict):
        lq = loc.get("quote")
        if isinstance(lq, str) and lq.strip():
            return lq
    return q


def extract_contract_fields(case):
    """Extract top-level field names from output_contract or related contract keys."""
    if not isinstance(case, dict):
        return []
    names = []
    for key in CONTRACT_KEYS:
        oc = case.get(key)
        if isinstance(oc, dict):
            names.extend([str(k) for k in oc.keys()])
        elif isinstance(oc, list):
            for item in oc:
                if isinstance(item, str) and item.strip():
                    names.append(item.strip())
                elif isinstance(item, dict):
                    n = item.get("name") or item.get("field") or item.get("key")
                    if n:
                        names.append(str(n))
    out, seen = [], set()
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def extract_nested_result_fields(case):
    """Extract expected keys inside case.output_contract['result'] if present."""
    if not isinstance(case, dict):
        return []
    oc = case.get("output_contract")
    if isinstance(oc, dict) and isinstance(oc.get("result"), dict):
        return [str(k) for k in oc["result"].keys()]
    return []


def default_from_contract_value(val):
    """Return a clean deep-copied default from an output_contract template value."""
    if isinstance(val, (dict, list, str, int, float, bool)):
        return copy.deepcopy(val)
    return None
