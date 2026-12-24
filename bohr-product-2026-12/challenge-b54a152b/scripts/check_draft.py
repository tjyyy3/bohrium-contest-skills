#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bilingual evidence inspector and advisory auditor for scientific Discussion drafting.

Usage:
  1. Inspect inputs & build reproducible evidence/outline inventory before drafting:
     python3 -B -X utf8 scripts/check_draft.py --inspect input.json [--json /app/work/evidence_inventory.json]

  2. Audit a drafted Discussion against materials & anti-defensiveness rules:
     python3 -B -X utf8 scripts/check_draft.py --input input.json --draft /app/work/draft.txt [--json /app/work/audit_report.json]

Exit codes:
  0 = readable input (and non-empty draft in audit mode); advisory warnings allowed
  1 = structural error (e.g. non-object input.json or empty draft)
  2 = unreadable/malformed file or invalid CLI arguments

Standard library only; zero local imports; sys.dont_write_bytecode = True.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
import re

ADVISORY = (
    "Advisory only. Judge each warning against the primary research records; "
    "true design limits, negative results, power-targeted effect scopes, "
    "scale-up/validation scopes, and correlational mechanistic ceilings must remain preserved."
)

DESCRIPTIVE_BASE_PATTERNS = [
    re.compile(r"相对.*(?:input|case)\.json", re.I),
    re.compile(r"^(?:同目录|当前目录|与.*同目录)$"),
    re.compile(r"relative\s+to\s+(?:this\s+)?(?:input|case)\.json", re.I),
    re.compile(r"^same\s+dir(?:ectory)?$", re.I),
]

EN_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "onto",
    "over", "under", "about", "above", "below", "between", "through",
    "were", "was", "are", "been", "being", "have", "has", "had", "does",
    "did", "not", "but", "can", "could", "may", "might", "will", "would",
    "shall", "should", "our", "their", "its", "these", "those", "such",
    "also", "more", "most", "some", "other", "than", "then", "when",
    "where", "which", "while", "what", "who", "how", "both", "each",
    "very", "only", "still", "here", "there", "study", "results",
}

TAG_GROUP = (
    r"事实|已确立|结果|核心发现|边界|限制|设计边界|阴性结果|功效范围|机制|解释|"
    r"待核实|待验证|未验证|尚未验证|疑问|假设|建议|后续|下一步|展望|"
    r"fact|established|finding|result|boundary|design\s+limit|limitation|"
    r"negative\s+result|null\s+result|power\s+scope|mechanism|interpretation|"
    r"unverified|to\s+be\s+verified|open\s+question|hypothesis|"
    r"recommendation|future\s+work|future|next\s+step|planned"
)

OUTLINE_PREFIX_RE = re.compile(
    r"^[\[\(【（]?(?P<tag>" + TAG_GROUP + r")[\]\)】）]?\s*[:：\-—]\s*",
    re.I,
)
OUTLINE_SUFFIX_RE = re.compile(
    r"\s*[\[\(【（]\s*(?P<tag>" + TAG_GROUP + r")\s*[\]\)】）]\s*$",
    re.I,
)

UNVERIFIED_TAGS = {
    "待核实", "待验证", "未验证", "尚未验证", "疑问", "假设",
    "unverified", "to be verified", "open question", "hypothesis",
}
RECOMMENDATION_TAGS = {
    "建议", "后续", "下一步", "展望",
    "recommendation", "future work", "future", "next step", "planned",
}
BOUNDARY_TAGS = {
    "边界", "限制", "设计边界", "阴性结果", "功效范围",
    "boundary", "design limit", "limitation", "negative result",
    "null result", "power scope",
}
MECHANISM_TAGS = {
    "机制", "解释", "mechanism", "interpretation",
}
FACT_TAGS = {
    "事实", "已确立", "结果", "核心发现", "fact", "established", "finding", "result",
}

UNVERIFIED_CUES = [
    "待核实", "待验证", "未验证", "尚未验证", "是否", "会不会", "未知",
    "未测量", "尚不清楚", "有无其他",
    "unverified", "to be verified", "unknown", "unclear", "whether",
    "untested", "not tested", "could ", "might ", "open question",
]
RECOMMENDATION_CUES = [
    "建议", "下一步", "后续将", "后续在", "未来将", "作者拟", "拟在", "计划",
    "next step", "future work", "planned", "follow-up", "recommend",
]
BOUNDARY_HEADING_CUES = [
    "边界", "限制", "局限", "阴性", "功效", "设计",
    "boundary", "limitation", "negative", "null", "power", "design",
]
MECHANISM_HEADING_CUES = ["机制", "机理", "解释", "mechanism", "interpretation"]
FACT_HEADING_CUES = ["事实", "核心发现", "主要发现", "结果", "fact", "finding", "result"]

EXPLICIT_DEFECT_CUES = [
    "本研究的局限", "研究局限", "局限在于", "局限性", "局限", "缺陷",
    "不足在于", "存在不足", "主要不足", "明显不足", "研究不足",
    "限制在于", "未能测量", "未能控制", "短板", "结果存疑", "存在偏倚",
    "limitation of", "limitations of", "limitation is", "a limitation",
    "limitation", "limitations", "weakness", "drawback", "shortcoming",
    "flaw", "failed to measure", "failed to control",
    "failure to measure", "failure to control",
    "casts doubt", "undermines", "compromises",
]

PREEMPTIVE_APOLOGIES = [
    "不可避免地存在", "存在诸多局限", "存在诸多不足", "诚然", "必须承认",
    "尽管存在上述不足", "尽管存在局限", "尽管结果令人鼓舞，但",
    "虽有一定局限，但仍具", "仍属初步", "极为谨慎", "不无遗憾",
    "admittedly", "inevitably suffers from", "several limitations must be acknowledged",
    "must be interpreted with extreme caution", "although our findings are encouraging",
    "although preliminary", "we acknowledge that our study has",
    "despite these shortcomings", "despite these limitations", "not without limitations",
]

THROAT_CLEARING = [
    "需要指出的是", "值得注意的是", "应当看到的是", "不可否认的是",
    "必须指出的是", "在此需要强调的是", "客观而言", "平心而论",
    "it should be noted that", "it is worth noting that",
    "it is important to note that", "it is important to emphasize that",
    "needless to say", "it must be acknowledged that", "it bears mentioning that",
]

BLANKET_CAVEATS = [
    "可能受未知因素影响", "可能受到未知", "未知混杂", "潜在混杂因素",
    "其他潜在混杂", "尚不能排除其他潜在", "不能排除其他潜在", "不能排除其他未知",
    "可能存在未观察到的", "需谨慎解读", "谨慎解读", "谨慎看待", "外推需谨慎",
    "仍需更多研究", "仍需更大规模", "有待更大规模研究",
    "unmeasured confounders", "unknown confounders", "unknown factors",
    "confounding cannot be ruled out", "confounding cannot be excluded",
    "unknown factors cannot be ruled out", "other confounders cannot be ruled out",
    "should be interpreted with caution", "must be interpreted with caution",
    "interpreted cautiously", "warrants caution",
    "further research is needed", "larger studies are needed",
    "remains to be fully elucidated", "residual confounding",
    "it is possible that unknown",
]

EPISTEMIC_DILUTION = [
    "似乎可能", "某种程度上可能", "在一定程度上可能", "或许在某种程度上",
    "似乎在一定程度上", "可能略微", "或许可能",
    "may possibly", "might potentially", "somewhat appears to",
    "appears to possibly", "could potentially suggest a modest",
    "may somewhat", "seemingly may",
]

LIMITATION_SCATTER_CUES = [
    "局限", "受限", "限制", "谨慎", "未知因素", "未知混杂", "潜在混杂",
    "存在不足", "不足在于", "非随机", "单中心", "观察性", "回顾性",
    "外推受限", "外推需谨慎", "样本量有限", "样本量较小", "不能排除其他",
    "limitation", "limitations", "caution", "cautiously",
    "confounder", "confounding", "non-randomized", "nonrandomized",
    "single-center", "single center", "observational", "retrospective",
    "limited generalizability", "generalizability is limited",
    "underpowered", "small sample size",
]

NEUTRAL_OPEN_OR_MECH_CUES = [
    "尚待验证", "尚待后续", "有待后续", "尚未检验", "尚未测量",
    "尚不能确立因果", "尚不足以确立因果", "不足以确立因果", "不足以证明因果",
    "仅支持相关性", "下一步", "后续将",
    "was not tested", "was not assessed", "was not measured",
    "remains to be tested", "remains to be examined",
    "remains an open question", "open question", "associative",
    "correlational", "rather than causality", "rather than established causality",
    "next steps", "future work", "planned follow-up",
]

META_LABELS = [
    "来源表", "证据台账", "自评表", "自评说明", "自评结果", "自评：", "自评:",
    "改动清单", "修订说明", "核对清单", "字数统计",
    "source table", "evidence ledger", "self-assessment:", "self-assessment table",
    "change log", "revision notes", "word count:",
]

INLINE_TAG_RE = re.compile(
    r"(?:[\[\【]\s*(?:事实|待核实|未验证|建议|边界|机制|局限|"
    r"fact|unverified|recommendation|boundary|mechanism|limitation)\s*[\]\】])",
    re.I,
)

PREAMBLE_LINE_RE = re.compile(
    r"^\s*(?:以下为.*讨论|以下是.*讨论|讨论正文如下|字数[:：]|"
    r"here\s+is\s+the\s+discussion|below\s+is\s+the\s+discussion|total\s+words\s*:)",
    re.I | re.M,
)

MD_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")

BOUNDARY_CONCEPTS = {
    "non_randomized": {
        "evidence_cues": ["非随机", "non-random", "nonrandom"],
        "draft_cues": ["非随机", "未随机", "非随机化", "non-random", "nonrandom", "without randomization"],
    },
    "observational": {
        "evidence_cues": ["观察性", "回顾性", "observational", "retrospective"],
        "draft_cues": ["观察性", "回顾性", "观测", "observational", "retrospective"],
    },
    "single_center": {
        "evidence_cues": ["单中心", "single-center", "single center", "single-site", "single site"],
        "draft_cues": ["单中心", "单一中心", "single-center", "single center", "single-site", "single site"],
    },
    "negative_result": {
        "evidence_cues": [
            "无显著差异", "未达显著", "未达到统计学显著", "阴性结果", "无统计学差异",
            "no significant difference", "not statistically significant",
            "null result", "did not differ significantly", "non-significant",
        ],
        "draft_cues": [
            "无显著差异", "未达显著", "未达到统计学显著", "未见显著", "阴性",
            "无统计学差异", "差异不显著", "未观察到显著",
            "no significant difference", "not statistically significant",
            "did not differ significantly", "non-significant", "null", "no evidence of",
        ],
    },
    "power_scope": {
        "evidence_cues": [
            "功效", "检验效能", "统计效能", "效应范围", "最小可检测",
            "statistical power", "powered to detect", "detectable effect",
        ],
        "draft_cues": [
            "功效", "效能", "效应范围", "可检测", "阈值",
            "power", "powered", "detectable", "threshold",
        ],
    },
    "correlational_ceiling": {
        "evidence_cues": [
            "仅支持相关性", "仅提示相关", "非因果", "尚不能确立因果", "不足以确立因果",
            "correlational", "associative only", "not causal", "cannot establish causality",
        ],
        "draft_cues": [
            "相关性", "相关", "非因果", "尚不能确立因果", "尚不足以确立因果", "不足以确立因果",
            "correlational", "correlation", "associative", "association",
            "rather than causality", "not causal", "cannot establish causality",
        ],
    },
    "scale_up_scope": {
        "evidence_cues": [
            "放大验证", "中试", "实验室规模", "工艺规模",
            "scale-up", "pilot scale", "pilot-scale", "bench scale", "lab scale",
        ],
        "draft_cues": [
            "放大", "中试", "实验室", "工艺", "规模",
            "scale-up", "pilot", "bench", "lab scale", "laboratory scale", "scale",
        ],
    },
    "independent_validation": {
        "evidence_cues": ["独立验证", "外部验证", "independent validation", "external validation"],
        "draft_cues": ["独立验证", "外部验证", "验证", "independent validation", "external validation", "replicated"],
    },
}

ABBREV_RE = re.compile(
    r"\b(?:et\s+al|e\.g|i\.e|vs|Fig|Figs|Table|Dr|Prof|No|Ref|Refs|"
    r"Eq|Eqs|Sec|Vol|Suppl|approx|min|max|cf)\.",
    re.I,
)

JSON_META_KEYS = {
    "date", "version", "case_version", "case_id", "question_id",
    "permission", "nature", "source", "schema_version", "id",
    "stage", "phase", "index", "order", "step", "rank", "tier",
}

CITATION_PATTERNS = [
    re.compile(r"[\[\【]\s*\d+(?:\s*[-–,，]\s*\d+)*\s*[\]\】]"),
    re.compile(
        r"[\(（]\s*[A-Z][A-Za-z-]+(?:\s+et\s+al\.)?(?:\s*(?:&|and)\s*[A-Z][A-Za-z-]+)?[,，]\s*(?:19|20)\d{2}[a-z]?\s*[\)）]"
    ),
    re.compile(
        r"\b[A-Z][A-Za-z-]+\s+et\s+al\.\s*[\(（]\s*(?:19|20)\d{2}[a-z]?\s*[\)）]"
    ),
    re.compile(r"[\(（]\s*[\u4e00-\u9fff]{2,4}等?[,，]\s*(?:19|20)\d{2}[a-z]?\s*[\)）]"),
    re.compile(r"[\u4e00-\u9fff]{2,4}等\s*[\(（]\s*(?:19|20)\d{2}[a-z]?\s*[\)）]"),
]


def read_text(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_descriptive_base(value):
    s = (value or "").strip()
    if not s or s == ".":
        return True
    return any(p.search(s) for p in DESCRIPTIVE_BASE_PATTERNS)


def resolve_material_root(input_path, inp, warnings):
    base = os.path.dirname(os.path.abspath(input_path))
    material_base = inp.get("material_base")
    if material_base is None:
        return base
    if not isinstance(material_base, str):
        warnings.append("material_base is not a string; falling back to input.json directory")
        return base
    mb = material_base.strip()
    if is_descriptive_base(mb):
        return base
    candidate = mb if os.path.isabs(mb) else os.path.normpath(os.path.join(base, mb))
    if os.path.isdir(candidate):
        return candidate
    raw_materials = inp.get("materials", [])
    if isinstance(raw_materials, list):
        for rel in raw_materials:
            if isinstance(rel, str) and rel.strip():
                if os.path.exists(os.path.normpath(os.path.join(base, rel))):
                    return base
    return candidate


def stem_en(word):
    w = word.lower()
    if len(w) > 5 and w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ingly", "edly", "ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def tokens(text):
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if len(w) >= 2 and w not in EN_STOPWORDS:
            out.add(w)
            out.add(stem_en(w))
    cjk = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    for i in range(len(cjk) - 1):
        out.add(cjk[i:i + 2])
    return out


def count_words(text):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z0-9]+(?:[./'-][A-Za-z0-9]+)*", text))
    return cjk + latin, cjk, latin


def word_range(task_text):
    t = task_text or ""
    m = re.search(r"(\d{2,5})\s*(?:—|–|-|~|～|至|到)\s*(\d{2,5})\s*(?:个)?字", t)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return [min(lo, hi), max(lo, hi)]
    m = re.search(r"(\d{2,5})\s*(?:—|–|-|~|to)\s*(\d{2,5})\s*words?\b", t, re.I)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return [min(lo, hi), max(lo, hi)]
    m = re.search(r"(\d{2,5})\s*(?:个)?字(?:左右|以内|以上)?", t)
    if m:
        n = int(m.group(1))
        return [n, n]
    m = re.search(r"(\d{2,5})\s*words?\b", t, re.I)
    if m:
        n = int(m.group(1))
        return [n, n]
    return None


def paragraphs(text):
    return [p.strip() for p in re.split(r"\r?\n+", text) if p.strip()]


def sentences(text):
    out = []
    for para in paragraphs(text):
        protected = ABBREV_RE.sub(lambda m: m.group(0).replace(".", "\x00"), para)
        protected = re.sub(r"(?<=\d)\.(?=\d)", "\x00", protected)
        parts = re.split(r"(?<=[。！？!?])|(?<=\.)(?=\s+[A-Z\u4e00-\u9fff\"“(（\[]|\s*$)", protected)
        for p in parts:
            s = p.replace("\x00", ".").strip()
            if s:
                out.append(s)
    return out


def tag_to_lane(tag):
    t = re.sub(r"\s+", " ", (tag or "").strip().lower())
    if t in UNVERIFIED_TAGS:
        return "unverified"
    if t in RECOMMENDATION_TAGS:
        return "recommendation"
    if t in BOUNDARY_TAGS:
        return "boundary"
    if t in MECHANISM_TAGS:
        return "mechanism"
    if t in FACT_TAGS:
        return "fact"
    return None


def heading_to_lane(heading):
    hl = heading.lstrip("#").strip().lower()
    if any(t in hl for t in UNVERIFIED_TAGS) or "待核实" in hl or "未验证" in hl:
        return "unverified"
    if any(t in hl for t in RECOMMENDATION_TAGS) or "下一步" in hl or "后续" in hl:
        return "recommendation"
    if any(c in hl for c in BOUNDARY_HEADING_CUES):
        return "boundary"
    if any(c in hl for c in MECHANISM_HEADING_CUES):
        return "mechanism"
    if any(c in hl for c in FACT_HEADING_CUES):
        return "fact"
    return None


def parse_outline_items(text):
    items = []
    current_section_lane = None
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("---"):
            continue
        if s.startswith("#"):
            current_section_lane = heading_to_lane(s)
            continue
        if MD_TABLE_SEP_RE.match(s):
            continue

        # Handle Markdown table rows cleanly
        if s.startswith("|") and s.count("|") >= 2:
            cells = [c.strip() for c in s.strip("|").split("|")]
            joined_low = " ".join(cells).lower()
            if any(h in joined_low for h in ("来源状态", "条目", "status", "source status")) and len(cells) >= 2:
                if not any(len(c) > 12 for c in cells):
                    continue
            table_lane = None
            content_cells = []
            for c in cells:
                if not c or re.fullmatch(r"\d+", c):
                    continue
                tl = tag_to_lane(c)
                if tl:
                    table_lane = tl
                else:
                    content_cells.append(c)
            if not content_cells:
                continue
            body = " ".join(content_cells).strip()
            raw_clean = " | ".join(c for c in cells if c)
            lane = table_lane or current_section_lane
            if lane is None:
                low = body.lower()
                if any(c in low for c in UNVERIFIED_CUES):
                    lane = "unverified"
                elif any(c in low for c in RECOMMENDATION_CUES):
                    lane = "recommendation"
                else:
                    lane = "fact"
            items.append({"raw": raw_clean, "body": body, "lane": lane})
            continue

        s = re.sub(r"^[-*•]\s*", "", s)
        s = re.sub(r"^\d+[.、)）]\s*", "", s)
        s = re.sub(r"^[（(]\d+[)）]\s*", "", s)
        if len(s) < 4:
            continue

        lane = None
        body = s
        m = OUTLINE_PREFIX_RE.match(s)
        if m:
            lane = tag_to_lane(m.group("tag"))
            body = s[m.end():].strip() or s
        else:
            ms = OUTLINE_SUFFIX_RE.search(s)
            if ms:
                lane = tag_to_lane(ms.group("tag"))
                body = s[:ms.start()].strip() or s

        if lane is None:
            low = body.lower()
            if any(c in low for c in UNVERIFIED_CUES):
                lane = "unverified"
            elif any(c in low for c in RECOMMENDATION_CUES):
                lane = "recommendation"
            elif current_section_lane is not None:
                lane = current_section_lane
            else:
                lane = "fact"
        items.append({"raw": s, "body": body, "lane": lane})
    return items


def normalize_num(raw):
    try:
        val = float(raw)
    except ValueError:
        return None
    if val == 0.0:
        return "0"
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return ("%g" % val)


def expand_pct_equiv(nums):
    expanded = set(nums)
    for n in nums:
        try:
            v = float(n)
        except ValueError:
            continue
        if 0.0 < v < 1.0:
            pct = normalize_num(round(v * 100.0, 6))
            if pct is not None:
                expanded.add(pct)
        elif 0.0 < v <= 100.0:
            prop = normalize_num(round(v / 100.0, 6))
            if prop is not None:
                expanded.add(prop)
    return expanded


def collect_json_strings(obj):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in JSON_META_KEYS:
                continue
            out.extend(collect_json_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(collect_json_strings(item))
    elif isinstance(obj, str):
        out.append(obj)
    return out


def extract_json_numbers(obj, parent_key=""):
    nums = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in JSON_META_KEYS:
                continue
            nums |= extract_json_numbers(v, kl)
    elif isinstance(obj, list):
        for item in obj:
            nums |= extract_json_numbers(item, parent_key)
    elif isinstance(obj, bool):
        return nums
    elif isinstance(obj, (int, float)):
        n = normalize_num(obj)
        if n is not None:
            if not (n == "95" and "ci" in parent_key):
                nums.add(n)
    elif isinstance(obj, str):
        nums |= extract_text_numbers(obj, strict_quant=True)
    return nums


def extract_text_numbers(text, strict_quant=False):
    cleaned = re.sub(r"\b(?:19|20)\d{2}-\d{1,2}-\d{1,2}\b", " ", text)
    cleaned = re.sub(r"\bv\d+(?:\.\d+)+\b", " ", cleaned, flags=re.I)
    for cp in CITATION_PATTERNS:
        cleaned = cp.sub(" ", cleaned)
    cleaned = re.sub(r"\b95\s*%?\s*(?:CI|置信区间)", " CI", cleaned, flags=re.I)
    cleaned = re.sub(r"\b[A-Za-z]{1,4}\d{1,4}\b", " ", cleaned)

    nums = set()
    for m in re.finditer(r"(?<![A-Za-z0-9_])(\d+\.\d+)(?![A-Za-z0-9_])", cleaned):
        n = normalize_num(m.group(1))
        if n is not None:
            nums.add(n)
    for m in re.finditer(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)\s*%", cleaned):
        n = normalize_num(m.group(1))
        if n is not None:
            nums.add(n)
    for m in re.finditer(
        r"(?<![A-Za-z])(?:[pPnN]\s*[=<>≤≥]|≥|>=|≤|<=|=|±)\s*(\d+(?:\.\d+)?)",
        cleaned,
    ):
        n = normalize_num(m.group(1))
        if n is not None:
            nums.add(n)
    if not strict_quant:
        for m in re.finditer(
            r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)\s*(?:g/L|mg/L|mg|kg|mL|L|h|d|s|mm|cm|m|%|mol|M|°C|天|小时|月|例|人|批|组|厂|个|months?|weeks?|days?|hours?|years?|patients?|samples?|sites?|batches?)\b",
            cleaned,
            re.I,
        ):
            n = normalize_num(m.group(1))
            if n is not None:
                nums.add(n)
        for m in re.finditer(r"(?<![A-Za-z0-9_.])(\d{2,})(?![A-Za-z0-9_.])", cleaned):
            n = normalize_num(m.group(1))
            if n is not None and not (1900 <= int(n) <= 2100):
                nums.add(n)
    return nums


def extract_all_numbers_loose(text):
    cleaned = re.sub(r"\b(?:19|20)\d{2}-\d{1,2}-\d{1,2}\b", " ", text)
    nums = set()
    for m in re.finditer(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)(?![A-Za-z0-9_])", cleaned):
        n = normalize_num(m.group(1))
        if n is not None:
            nums.add(n)
    return nums


def normalize_citation(raw):
    s = re.sub(r"\s+", " ", raw.strip())
    s = s.replace("（", "(").replace("）", ")").replace("【", "[").replace("】", "]").replace("，", ", ")
    s = re.sub(r"\s+", " ", s)
    s = s.replace("( ", "(").replace(" )", ")").replace("[ ", "[").replace(" ]", "]")
    return s


def extract_citations(text):
    found = set()
    for cp in CITATION_PATTERNS:
        for m in cp.finditer(text):
            found.add(normalize_citation(m.group(0)))
    return sorted(found)


def load_case_context(input_path):
    warnings = []
    with open(input_path, "r", encoding="utf-8-sig") as f:
        inp = json.load(f)
    if not isinstance(inp, dict):
        return None, ["input.json must be a JSON object"], warnings

    input_sha256 = sha256_file(input_path)
    material_root = resolve_material_root(input_path, inp, warnings)
    missing = []
    materials_text = {}
    material_hashes = {}
    evidence_json_objs = []
    citation_sources = []

    raw_materials = inp.get("materials", [])
    if not isinstance(raw_materials, list):
        warnings.append("input.materials is not a list; no materials read")
        raw_materials = []

    for rel in raw_materials:
        if not isinstance(rel, str) or not rel.strip():
            warnings.append("material entry is not a non-empty string: %r" % (rel,))
            continue
        p = os.path.normpath(os.path.join(material_root, rel))
        if not os.path.exists(p):
            missing.append(rel)
            continue
        try:
            content = read_text(p)
            materials_text[rel] = content
            material_hashes[rel] = sha256_file(p)
            if rel.lower().endswith(".json"):
                try:
                    parsed = json.loads(content)
                    evidence_json_objs.append(parsed)
                    citation_sources.extend(collect_json_strings(parsed))
                except json.JSONDecodeError:
                    warnings.append("material JSON could not be parsed: %s" % rel)
                    citation_sources.append(content)
            else:
                citation_sources.append(content)
        except (OSError, UnicodeDecodeError) as exc:
            missing.append(rel + " (" + str(exc) + ")")

    for rel in missing:
        warnings.append("material not readable: %s" % rel)

    task_text = inp.get("task", "") if isinstance(inp.get("task", ""), str) else ""
    citation_sources.append(task_text)
    rng = word_range(task_text)

    outline_parts = []
    evidence_parts = []
    for rel, text in materials_text.items():
        bn = os.path.basename(rel).lower()
        if "outline" in bn or "提纲" in bn:
            outline_parts.append(text)
        else:
            evidence_parts.append(text)

    outline_text = "\n".join(outline_parts)
    evidence_corpus = "\n".join(evidence_parts)
    all_materials_corpus = "\n".join([task_text] + list(materials_text.values()))

    items = parse_outline_items(outline_text)
    ev_numbers = set()
    for obj in evidence_json_objs:
        ev_numbers |= extract_json_numbers(obj)
    for rel, text in materials_text.items():
        if not rel.lower().endswith(".json"):
            bn = os.path.basename(rel).lower()
            if "outline" not in bn and "提纲" not in bn:
                ev_numbers |= extract_text_numbers(text, strict_quant=True)

    mat_citations = extract_citations("\n".join(citation_sources))
    ev_lower = evidence_corpus.lower()
    detected_boundaries = []
    if evidence_corpus.strip():
        for concept, spec in BOUNDARY_CONCEPTS.items():
            if any(c.lower() in ev_lower for c in spec["evidence_cues"]):
                detected_boundaries.append(concept)

    ctx = {
        "inp": inp,
        "input_sha256": input_sha256,
        "material_root": material_root,
        "missing": missing,
        "materials_text": materials_text,
        "material_hashes": material_hashes,
        "task_text": task_text,
        "word_range": rng,
        "outline_items": items,
        "evidence_corpus": evidence_corpus,
        "ev_lower": ev_lower,
        "all_materials_corpus": all_materials_corpus,
        "ev_numbers": ev_numbers,
        "mat_citations": mat_citations,
        "detected_boundaries": detected_boundaries,
    }
    return ctx, [], warnings


def inspect_case(input_path):
    ctx, errors, warnings = load_case_context(input_path)
    if errors:
        return {"errors": errors, "warnings": warnings, "advisory": ADVISORY}

    inp = ctx["inp"]
    lane_plan = []
    unverified_guard = []
    for item in ctx["outline_items"]:
        entry = {
            "lane": item["lane"],
            "item": item["raw"],
        }
        if item["lane"] == "unverified":
            entry["drafting_rule"] = "OPEN_QUESTION_ONLY_NEVER_DEFECT"
            unverified_guard.append(item["raw"])
        lane_plan.append(entry)

    return {
        "mode": "inspect",
        "case_id": inp.get("case_id"),
        "question_id": inp.get("question_id"),
        "output_mode": str(inp.get("output_mode") or "natural_text"),
        "input_sha256": ctx["input_sha256"],
        "material_root": ctx["material_root"],
        "loaded_materials": sorted(ctx["materials_text"].keys()),
        "material_hashes": ctx["material_hashes"],
        "missing_materials": ctx["missing"],
        "word_range": ctx["word_range"],
        "outline_items": len(ctx["outline_items"]),
        "outline_lanes": lane_plan,
        "unverified_do_not_frame_as_defect": unverified_guard,
        "evidence_numbers": sorted(ctx["ev_numbers"]),
        "material_citations": ctx["mat_citations"],
        "detected_scientific_boundaries": ctx["detected_boundaries"],
        "warnings": warnings,
        "errors": [],
        "advisory": ADVISORY,
    }


def check(input_path, draft_path):
    ctx, errors, warnings = load_case_context(input_path)
    if errors:
        return {"errors": errors, "warnings": warnings, "advisory": ADVISORY}
    with open(draft_path, "r", encoding="utf-8-sig") as f:
        draft = f.read()
    if not draft.strip():
        return {"errors": ["draft is empty"], "warnings": warnings, "advisory": ADVISORY}

    inp = ctx["inp"]
    draft_sha256 = sha256_file(draft_path)
    wc, cjk, latin = count_words(draft)
    rng = ctx["word_range"]
    in_range = None
    if rng:
        in_range = rng[0] <= wc <= rng[1]
        if not in_range:
            warnings.append("word count %d outside stated range %s (editing target, not a hard error)" % (wc, rng))

    items = ctx["outline_items"]
    draft_tokens = tokens(draft)
    coverage = []
    for item in items:
        it = tokens(item["body"])
        ratio = (len(it & draft_tokens) / len(it)) if it else 0.0
        coverage.append({
            "item": item["raw"],
            "lane": item["lane"],
            "coverage": round(ratio, 3),
            "covered": ratio >= 0.15,
        })
    uncovered = [c["item"] for c in coverage if not c["covered"]]
    if uncovered:
        warnings.append(
            "%d outline item(s) have low term coverage; verify they are represented: %s"
            % (len(uncovered), " | ".join(uncovered[:3]))
        )

    draft_sents = sentences(draft)
    draft_paras = paragraphs(draft)

    # 1. Unverified outline items turned into study defects
    leak = []
    for item in items:
        if item["lane"] != "unverified":
            continue
        it = tokens(item["body"])
        for sentence in draft_sents:
            st = tokens(sentence)
            overlap = (len(it & st) / len(it)) if it else 0.0
            sl = sentence.lower()
            defect_hits = [cue for cue in EXPLICIT_DEFECT_CUES if cue.lower() in sl]
            if (overlap >= 0.15 or len(it & st) >= 2) and defect_hits:
                leak.append({
                    "outline_item": item["raw"],
                    "sentence": sentence[:300],
                    "defect_cues": defect_hits[:5],
                })
                break
    if leak:
        warnings.append("%d unverified outline item(s) may be reframed as study defects" % len(leak))

    # 2. Categorized redundant defensive prose
    preemptive_hits = []
    throat_hits = []
    blanket_hits = []
    dilution_hits = []
    defensive_legacy = []
    ev_lower = ctx["ev_lower"]

    for sentence in draft_sents:
        sl = sentence.lower()
        p_hits = [p for p in PREEMPTIVE_APOLOGIES if p.lower() in sl]
        t_hits = [p for p in THROAT_CLEARING if p.lower() in sl]
        b_hits = [p for p in BLANKET_CAVEATS if p.lower() in sl and p.lower() not in ev_lower]
        d_hits = [p for p in EPISTEMIC_DILUTION if p.lower() in sl]
        if p_hits:
            preemptive_hits.append({"sentence": sentence[:300], "phrases": p_hits})
        if t_hits:
            throat_hits.append({"sentence": sentence[:300], "phrases": t_hits})
        if b_hits:
            blanket_hits.append({"sentence": sentence[:300], "phrases": b_hits})
        if d_hits:
            dilution_hits.append({"sentence": sentence[:300], "phrases": d_hits})
        combined = p_hits + t_hits + b_hits + d_hits
        if combined:
            defensive_legacy.append({"sentence": sentence[:300], "phrases": combined})

    if preemptive_hits:
        warnings.append("%d sentence(s) contain pre-emptive reviewer apologies" % len(preemptive_hits))
    if throat_hits:
        warnings.append("%d sentence(s) contain throat-clearing meta-commentary" % len(throat_hits))
    if blanket_hits:
        warnings.append("%d sentence(s) contain unsupported blanket defensive caveats" % len(blanket_hits))
    if dilution_hits:
        warnings.append("%d sentence(s) contain epistemic dilution / hedge-stacking" % len(dilution_hits))

    # 3. Scattered limitation disclaimers across multiple paragraphs
    lim_para_indices = []
    for idx, para in enumerate(draft_paras):
        para_has_lim = False
        for sent in sentences(para):
            sl = sent.lower()
            if any(nc.lower() in sl for nc in NEUTRAL_OPEN_OR_MECH_CUES):
                if not any(p.lower() in sl for p in PREEMPTIVE_APOLOGIES + BLANKET_CAVEATS):
                    continue
            if any(c.lower() in sl for c in LIMITATION_SCATTER_CUES):
                para_has_lim = True
                break
        if para_has_lim:
            lim_para_indices.append(idx)
    scattered_limitations = len(draft_paras) >= 2 and len(lim_para_indices) >= 2
    if scattered_limitations:
        warnings.append(
            "limitation/caution cues appear across %d separate paragraphs (%s); "
            "consolidate genuine limitations once in a single proportional block"
            % (len(lim_para_indices), ", ".join("P%d" % (i + 1) for i in lim_para_indices))
        )

    # 4. Claim-to-evidence alignment: quantitative numbers (with proportion<->percent equivalence)
    ev_numbers = ctx["ev_numbers"]
    draft_numbers_loose = expand_pct_equiv(extract_all_numbers_loose(draft))
    draft_numbers_strict = extract_text_numbers(draft, strict_quant=True)
    all_mat_numbers_loose = expand_pct_equiv(extract_all_numbers_loose(ctx["all_materials_corpus"]))

    missing_evidence_numbers = sorted(n for n in ev_numbers if n not in draft_numbers_loose)
    ungrounded_draft_numbers = sorted(
        n for n in draft_numbers_strict if n not in all_mat_numbers_loose
    )
    if ev_numbers and missing_evidence_numbers:
        warnings.append(
            "%d key quantitative number(s) from evidence not found in draft: %s"
            % (len(missing_evidence_numbers), ", ".join(missing_evidence_numbers[:8]))
        )
    if ctx["materials_text"] and ungrounded_draft_numbers:
        warnings.append(
            "%d quantitative number(s) in draft not found in provided materials (verify no fabrication): %s"
            % (len(ungrounded_draft_numbers), ", ".join(ungrounded_draft_numbers[:8]))
        )

    # 5. Citation preservation & ungrounded-citation detection
    mat_citations = ctx["mat_citations"]
    draft_citations = extract_citations(draft)
    dropped_citations = [c for c in mat_citations if c not in draft_citations]
    ungrounded_citations = [c for c in draft_citations if c not in mat_citations]
    if dropped_citations:
        warnings.append(
            "%d citation(s) from materials missing in draft: %s"
            % (len(dropped_citations), ", ".join(dropped_citations[:5]))
        )
    if ungrounded_citations:
        warnings.append(
            "%d ungrounded citation(s) introduced in draft (not in provided materials): %s"
            % (len(ungrounded_citations), ", ".join(ungrounded_citations[:5]))
        )

    # 6. Genuine scientific boundary & negative-result preservation (R2 anti-over-deletion)
    missing_boundaries = []
    draft_lower = draft.lower()
    for concept in ctx["detected_boundaries"]:
        spec = BOUNDARY_CONCEPTS[concept]
        if not any(c.lower() in draft_lower for c in spec["draft_cues"]):
            missing_boundaries.append(concept)
    if missing_boundaries:
        warnings.append(
            "genuine boundary/negative-result concept(s) present in evidence appear missing from draft: %s"
            % ", ".join(missing_boundaries)
        )

    # 7. Meta-tag and formatting leakage
    meta = []
    for sentence in draft_sents:
        sl = sentence.lower()
        for label in META_LABELS:
            if label.lower() in sl:
                meta.append({"sentence": sentence[:200], "label": label})
                break
        else:
            m_tag = INLINE_TAG_RE.search(sentence)
            if m_tag:
                meta.append({"sentence": sentence[:200], "label": m_tag.group(0)})
    if PREAMBLE_LINE_RE.search(draft):
        meta.append({"sentence": draft.splitlines()[0][:200], "label": "conversational_preamble"})
    if meta:
        warnings.append("%d meta/epistemic-tag leakage instance(s) found in body" % len(meta))

    return {
        "mode": "audit",
        "case_id": inp.get("case_id"),
        "input_sha256": ctx["input_sha256"],
        "draft_sha256": draft_sha256,
        "material_root": ctx["material_root"],
        "loaded_materials": sorted(ctx["materials_text"].keys()),
        "material_hashes": ctx["material_hashes"],
        "missing_materials": ctx["missing"],
        "word_count": wc,
        "cjk_chars": cjk,
        "latin_words": latin,
        "paragraph_count": len(draft_paras),
        "sentence_count": len(draft_sents),
        "word_range": rng,
        "in_range": in_range,
        "outline_items": len(items),
        "uncovered_items": uncovered,
        "coverage": coverage,
        "unverified_turned_into_defect": leak,
        "defensive_phrases": defensive_legacy,
        "defensive_breakdown": {
            "preemptive_apologies": preemptive_hits,
            "throat_clearing": throat_hits,
            "unsupported_blanket_caveats": blanket_hits,
            "epistemic_dilution": dilution_hits,
            "limitation_paragraphs": [i + 1 for i in lim_para_indices],
            "scattered_limitations": scattered_limitations,
        },
        "evidence_alignment": {
            "evidence_numbers": sorted(ev_numbers),
            "missing_evidence_numbers": missing_evidence_numbers,
            "ungrounded_draft_numbers": ungrounded_draft_numbers,
            "material_citations": mat_citations,
            "dropped_citations": dropped_citations,
            "ungrounded_citations": ungrounded_citations,
            "detected_scientific_boundaries": ctx["detected_boundaries"],
            "missing_scientific_boundaries": missing_boundaries,
        },
        "meta_labels": meta,
        "warnings": warnings,
        "errors": errors,
        "advisory": ADVISORY,
    }


def write_json_out(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect", dest="inspect_path", help="Inspect input.json & materials before drafting")
    ap.add_argument("--input", dest="input_path", help="Path to case input.json (for draft audit)")
    ap.add_argument("--draft", dest="draft_path", help="Path to draft Discussion text file")
    ap.add_argument("--json", dest="json_path", help="Optional path to save JSON report/inventory")
    args = ap.parse_args(argv)

    if args.inspect_path:
        try:
            report = inspect_case(args.inspect_path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print("ERROR: cannot read input as UTF-8 JSON: %s" % exc, file=sys.stderr)
            return 2
    elif args.input_path and args.draft_path:
        try:
            report = check(args.input_path, args.draft_path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print("ERROR: cannot read input/draft as UTF-8: %s" % exc, file=sys.stderr)
            return 2
    else:
        print("ERROR: specify either --inspect <input.json> or both --input <input.json> and --draft <draft.txt>", file=sys.stderr)
        return 2

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_path:
        write_json_out(args.json_path, text)
    print(text)
    if report.get("errors"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
