"""Dependency-light feasibility review core for experimental plans.

The module deliberately reports what the supplied plan does and does not say.
It never treats an unstated resource, approval, parameter, or duration as met.
All evidence carries a source name and line (when the source is text).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

CATEGORIES = [
    ("hypotheses_variables", "假设与变量", ["hypothesis", "hypotheses", "variable", "endpoint", "假设", "变量", "指标", "研究问题"], ["假设", "变量"]),
    ("control", "对照组", ["control", "placebo", "blank", "sham", "comparator", "对照", "阴性", "阳性", "空白"], ["对照"]),
    ("equipment_materials", "设备材料", ["equipment", "instrument", "reagent", "material", "catalog", "设备", "仪器", "试剂", "耗材", "材料"], ["设备", "材料"]),
    ("time_cost", "时间成本", ["week", "day", "hour", "month", "schedule", "duration", "timeline", "周", "天", "小时", "月", "工期", "排期", "耗时"], ["时间", "耗时"]),
    ("parameter_range", "参数范围", ["temperature", "pressure", "concentration", "dose", "range", "tolerance", "±", "温度", "压力", "浓度", "剂量", "范围", "容差", "参数"], ["参数", "范围"]),
    ("risk_exception", "风险与异常", ["risk", "failure", "fallback", "contingency", "troubleshoot", "风险", "异常", "故障", "降级", "备用", "处置"], ["风险", "异常"]),
    ("ethics_safety", "伦理与安全", ["ethic", "IRB", "IACUC", "consent", "biosafety", "safety", "hazard", "伦理", "审批", "知情同意", "生物安全", "安全"], ["伦理", "安全"]),
]

NEGATING = [
    "未提供", "未说明", "未注明", "未给出", "尚未", "待确认", "待定", "不详", "缺失", "无法确认",
    "not specified", "not provided", "not reported", "not available", "to be determined", "tbd",
    "unknown", "missing", "pending", "unclear",
]

UNANCHORED = re.compile(
    r"(?i)(will|shall|should|must|plan to|intend to|预计|计划|拟|将会|需要安排|需采购|待采购|待审批|申请中)")
DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(分钟|小时|天|周|月|年|min(?:ute)?s?|hours?|days?|weeks?|months?|years?)", re.I)
SAMPLE_RE = re.compile(r"(?:n\s*=\s*|样本量\s*[为:：]?\s*)(\d+)", re.I)
NUM_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(°?C|K|mM|µM|uM|mg|g|kg|mL|L|Pa|kPa|MPa|rpm|%|小时|天|周|h)\b")


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _sentences(text):
    """Split but keep line numbers so evidence is reviewable."""
    out = []
    for lineno, line in enumerate(str(text or "").splitlines(), 1):
        for part in re.split(r"(?<=[。！？!?；;.])\s*", line):
            p = _norm(part)
            if p:
                out.append((lineno, p))
    return out


def text_from_value(value, locator="case", depth=0):
    """Yield (locator, text) from nested case metadata without touching secrets."""
    if depth > 8:
        return
    if isinstance(value, str):
        if value.strip():
            yield locator, value
    elif isinstance(value, (int, float, bool)) or value is None:
        return
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from text_from_value(item, f"{locator}[{i}]", depth + 1)
    elif isinstance(value, dict):
        for k, item in value.items():
            kl = str(k).lower()
            if any(s in kl for s in ("passwd", "api_key", "token", "secret")):
                continue
            yield from text_from_value(item, f"{locator}.{k}", depth + 1)


def read_document(path):
    """Read text-like files; optional PDF/office readers are used only if installed."""
    p = Path(path)
    suffix = p.suffix.lower()
    try:
        if suffix in (".txt", ".md", ".markdown", ".json", ".jsonl", ".yaml", ".yml", ".xml", ".html", ".htm", ".csv", ".tsv", ".log"):
            return p.read_text(encoding="utf-8-sig", errors="replace")
        if suffix == ".xlsx":
            import pandas as pd
            xl = pd.ExcelFile(p)
            return "\n".join(f"## sheet {s}\n" + xl.parse(s).to_csv(index=False) for s in xl.sheet_names[:8])
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except Exception:
                from PyPDF2 import PdfReader
            reader = PdfReader(str(p))
            return "\n".join(f"## page {i+1}\n{(page.extract_text() or '')}" for i, page in enumerate(reader.pages[:80]))
        if suffix == ".docx":
            from zipfile import ZipFile
            import xml.etree.ElementTree as ET
            with ZipFile(str(p)) as z:
                xml = z.read("word/document.xml")
            root = ET.fromstring(xml)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            return "\n".join("".join(t.text or "" for t in para.findall(".//w:t", ns)) for para in root.findall(".//w:p", ns))
    except Exception:
        return ""
    return ""


def collect_materials(input_dir):
    """Return list of dicts with source_id, path, kind, text."""
    input_dir = Path(input_dir)
    out = []
    skip = {"result.json", "task.json"}
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix.lower() in (".pyc", ".zip", ".png", ".jpg", ".jpeg", ".tif", ".tiff"):
            continue
        if p.name.lower() in skip:
            continue
        text = read_document(p)
        if not text.strip() and p.suffix.lower() not in (".json", ".yaml", ".yml"):
            # Keep an explicit gap for unreadable binary materials rather than fabricating content.
            text = ""
        rel = p.relative_to(input_dir).as_posix()
        out.append({"source_id": rel, "path": str(p), "kind": p.suffix.lower().lstrip(".") or "file", "text": text})
    return out


def plan_sources(case, task_md, materials, input_dir):
    """Prefer explicit plans/versions; fall back to task.md and material text."""
    blocks = []
    for src, text in text_from_value(case, "case"):
        if re.search(r"(?i)plan|version|protocol|procedure|方案|版本|候选", src) and len(text) > 20:
            blocks.append({"source_id": src, "text": text, "kind": "case"})
    if isinstance(case, dict):
        for key in ("plans", "versions", "candidate_plans", "plan_versions", "proposals", "workorder", "work_order"):
            if key in case:
                for i, item in enumerate(case[key] if isinstance(case[key], list) else [case[key]]):
                    for sub, text in text_from_value(item, f"case.{key}[{i}]"):
                        blocks.append({"source_id": sub, "text": text, "kind": "plan"})
    if task_md.strip():
        blocks.append({"source_id": "task.md", "text": task_md, "kind": "task"})
    for m in materials:
        if m["text"].strip() and m["source_id"].lower() not in ("task.md",) and not m["source_id"].lower().endswith("case.json"):
            blocks.append({"source_id": m["source_id"], "text": m["text"], "kind": m["kind"], "path": m["path"]})
    # If everything is tiny/empty, still make the absence explicit.
    return blocks


def _find_evidence(blocks, keywords, max_hits=8):
    hits = []
    for b in blocks:
        for lineno, sent in _sentences(b["text"]):
            low = sent.lower()
            if any(str(k).lower() in low for k in keywords):
                hits.append({
                    "source_id": b["source_id"],
                    "locator": f"line {lineno}",
                    "quote": sent[:600],
                    "coverage": sum(1 for k in keywords if str(k).lower() in low),
                })
                if len(hits) >= max_hits:
                    return hits
    return hits


def _declared_missing(hits):
    return [h["quote"] for h in hits if any(n in h["quote"].lower() for n in NEGATING)][:6]


def _available_resources(case, blocks):
    names = []
    def visit(obj):
        if isinstance(obj, str):
            for name in re.findall(r"[A-Za-z0-9_\-\u4e00-\u9fff]{2,40}", obj):
                if len(name) >= 3:
                    names.append(name)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if re.search(r"(?i)equipment|resource|inventory|supply|设备|资源|现有|库存", str(k)):
                    visit(v)
                else:
                    visit(v)
        elif isinstance(obj, list):
            for x in obj:
                visit(x)
    if isinstance(case, dict):
        for k in ("available_resources", "resources", "equipment", "inventory", "existing_conditions", "constraints", "resource_conditions"):
            if k in case:
                visit(case[k])
    return sorted(set(names))[:120]


def _mentions_in(blocks, name):
    for b in blocks:
        if name and name.lower() in b["text"].lower():
            return True
    return False


def review_plan(case, task_md, input_dir):
    input_dir = Path(input_dir)
    materials = collect_materials(input_dir)
    blocks = plan_sources(case, task_md, materials, input_dir)
    plan_blocks = [b for b in blocks if b["kind"] in ("plan", "case")] or blocks
    plan_text = "\n".join(b["text"] for b in plan_blocks)
    all_text = "\n".join(b["text"] for b in blocks)
    findings = []
    evidence_all = []
    missing_core = []

    has_plan = bool(re.sub(r"\s+", "", plan_text))
    if not has_plan:
        missing_core.append("plan text")

    declared_resources = _available_resources(case, blocks)
    for key, label, kws, required in CATEGORIES:
        hits = _find_evidence(plan_blocks or blocks, kws)
        missing_phrases = _declared_missing(hits)
        # A category with a keyword but only "TBD/pending" is not actually covered.
        substantive = [h for h in hits if not any(n in h["quote"].lower() for n in NEGATING)]
        if not hits:
            state = "missing"
            gap = f"方案文本未出现“{label}”相关表述；不能据此认定已满足。"
        elif not substantive:
            state = "missing"
            gap = f"方案只给出“{label}”的待定/未说明表述，需补充后方可判定。"
        elif len(substantive) >= 2 or any(h["coverage"] >= 2 for h in substantive):
            state = "covered"
            gap = ""
        else:
            state = "partial"
            gap = f"方案仅有“{label}”的部分表述，关键条件仍需原文核对。"
        if state == "missing":
            missing_core.append(label)
        evidence = [{"source_id": h["source_id"], "locator": h["locator"], "quote": h["quote"]} for h in hits[:4]]
        evidence_all.extend(evidence)
        findings.append({
            "category": key,
            "label": label,
            "requirement": "方案必须明确且可复核；未写明不得视为满足",
            "status": state,
            "evidence": evidence,
            "declared_gaps": missing_phrases,
            "gap": gap,
            "action": "" if state == "covered" else f"由课题组补充或确认：{label}",
            "needs_expert_confirmation": state != "covered" or any(UNANCHORED.search(h["quote"]) for h in hits),
        })

    # Resource / equipment check: a name in the plan that is not in the supplied inventory is not assumed available.
    plan_device_terms = []
    for b in plan_blocks:
        for m in re.finditer(r"(?i)(?:设备|仪器|equipment|instrument|试剂|reagent)\s*[：:为]?\s*([A-Za-z0-9_\-\u4e00-\u9fff]{2,30})", b["text"]):
            plan_device_terms.append(m.group(1))
    unmatched = []
    for term in sorted(set(plan_device_terms))[:80]:
        if declared_resources and not any(term.lower() in r.lower() or r.lower() in term.lower() for r in declared_resources) and not _mentions_in([b for b in blocks if b["kind"] not in ("plan", "case")], term):
            unmatched.append(term)
    resource_findings = {
        "declared_resources": declared_resources,
        "plan_terms": sorted(set(plan_device_terms))[:80],
        "not_found_in_inventory": unmatched,
        "interpretation": "not_found_in_inventory 表示文本对照未找到，不等同于设备不存在；需人工确认。",
    }

    # Time arithmetic is only performed when both an estimate and a limit are explicit.
    estimates = []
    for b in plan_blocks:
        for m in DURATION_RE.finditer(b["text"]):
            estimates.append({"value": float(m.group(1)), "unit": m.group(2), "source_id": b["source_id"], "quote": _norm(b["text"][max(0, m.start()-80):m.end()+80])})
    time_limits = []
    if isinstance(case, dict):
        for k, v in text_from_value(case, "case"):
            if re.search(r"(?i)(deadline|limit|max_.*time|总时长|工期|时限|截止|预算周期)", k):
                for m in DURATION_RE.finditer(v):
                    time_limits.append({"value": float(m.group(1)), "unit": m.group(2), "field": k})
    time_assessment = {
        "estimates": estimates[:30],
        "explicit_limits": time_limits[:30],
        "assessment": "unable_to_determine" if not estimates or not time_limits else "requires_unit_normalization_before_arithmetic",
    }

    # Sample size and approval status are reported, never inferred from topic labels.
    sample_sizes = SAMPLE_RE.findall(all_text)
    approval_terms = [k for k in ("伦理审批", "IRB", "IACUC", "伦理委员会", "知情同意", "生物安全审批", "safety approval") if k.lower() in all_text.lower()]
    ethics = {
        "sample_sizes_in_text": sorted(set(sample_sizes))[:20],
        "approval_terms_in_text": approval_terms,
        "status": "covered" if approval_terms else "missing_or_not_stated",
        "note": "未写明审批级别/状态时不得写成已获批准。",
    }

    overall = "success"
    if not has_plan:
        overall = "unable_to_determine"
    elif missing_core:
        overall = "partial"
    elif any(f["status"] != "covered" for f in findings):
        overall = "partial"
    decision = "insufficient_information" if not has_plan else ("conditionally_feasible" if overall == "success" else "needs_more_information_or_conditions")
    sources = [{"source_id": b["source_id"], "kind": b["kind"]} for b in blocks if b["source_id"] != "case"]
    return {
        "status": overall,
        "decision": decision,
        "findings": findings,
        "review_matrix": findings,
        "missing_information": missing_core,
        "confirmation_items": [
            {"item": f["label"], "reason": f["gap"] or "依据需人工/原文复核", "evidence": f["evidence"]}
            for f in findings if f["needs_expert_confirmation"]
        ],
        "risks": [f["gap"] for f in findings if f["gap"]],
        "resource_check": resource_findings,
        "time_assessment": time_assessment,
        "ethics_safety": ethics,
        "evidence": evidence_all[:80],
        "sources": sources,
        "assumptions": ["本结果只依据输入文件和 case.json；未提供的信息未被假定为满足。"],
        "limitations": ["文本规则只能定位显式表述；未显示的实验条件需人工复核。", "材料缺页/未读取时，结论应降级为 partial 或 unable_to_determine。"],
    }
