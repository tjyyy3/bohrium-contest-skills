"""Dependency-light feasibility review core for experimental plans.

The module deliberately reports what the supplied plan does and does not say.
It never treats an unstated resource, approval, parameter, or duration as met.
All evidence carries a source name and line (when the source is text).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import sci_core

CATEGORIES = [
    ("hypotheses_variables", "假设与变量", ["hypothesis", "hypotheses", "variable", "endpoint", "假设", "变量", "指标", "研究问题"], ["假设", "变量"]),
    ("control", "对照组", ["control", "placebo", "blank", "sham", "comparator", "对照", "阴性", "阳性", "空白"], ["对照"]),
    ("equipment_materials", "设备材料", ["equipment", "instrument", "reagent", "material", "consumable", "catalog", "设备", "仪器", "试剂", "耗材", "材料"], ["设备", "材料"]),
    ("time_cost", "时间成本", ["week", "day", "hour", "month", "schedule", "duration", "timeline", "cost", "budget", "price", "周", "天", "小时", "月", "工期", "排期", "耗时", "成本", "费用", "预算"], ["时间", "耗时"]),
    ("parameter_range", "参数范围", ["temperature", "pressure", "concentration", "dose", "range", "tolerance", "ph", "rpm", "±", "温度", "压力", "浓度", "剂量", "范围", "容差", "参数"], ["参数", "范围"]),
    ("risk_exception", "风险与异常", ["risk", "failure", "fallback", "contingency", "troubleshoot", "风险", "异常", "故障", "降级", "备用", "处置"], ["风险", "异常"]),
    ("ethics_safety", "伦理与安全", ["ethic", "irb", "iacuc", "consent", "biosafety", "safety", "hazard", "伦理", "审批", "知情同意", "生物安全", "安全"], ["伦理", "安全"]),
]

NEGATING = [
    "未提供", "未说明", "未注明", "未给出", "尚未", "待确认", "待定", "不详", "缺失", "无法确认",
    "not specified", "not provided", "not reported", "not available", "to be determined", "tbd",
    "unknown", "missing", "pending", "unclear",
]

UNANCHORED = re.compile(
    r"(?i)(will|shall|should|must|plan to|intend to|预计|计划|拟|将会|需要安排|需采购|待采购|待审批|申请中)"
)
DURATION_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(分钟|小时|天|周|月|年|min(?:ute)?s?|hrs?|hours?|days?|weeks?|months?|years?)\b",
    re.I,
)
TOTAL_HINT_RE = re.compile(r"(?i)(total|in total|for a total of|合计|总计|总耗时|总工期|共需)")
SAMPLE_RE = re.compile(r"(?:n\s*=\s*|样本量\s*[为:：]?\s*|sample\s*size\s*[=:：]?\s*)(\d+)", re.I)
TOLERANCE_PARAM_RE = re.compile(
    r"(?i)(?:([A-Za-z\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]{0,24})\s*(?:is|为|=|:|：)?\s*)?"
    r"(\d+(?:\.\d+)?)\s*(?:±|\+/-)\s*(\d+(?:\.\d+)?)\s*(°?C|℃|K|mM|µM|uM|M|mg|g|kg|mL|L|µL|uL|Pa|kPa|MPa|rpm|%|h|hr|hours?|min|days?|pH)?"
)
RANGE_PARAM_RE = re.compile(
    r"(?i)([A-Za-z\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]{1,24})\s*(?:is|为|=|:|：|in|范围)?\s*"
    r"(\d+(?:\.\d+)?)\s*(?:-|~|–|to|至)\s*(\d+(?:\.\d+)?)\s*(°?C|℃|K|mM|µM|uM|M|mg|g|kg|mL|L|µL|uL|Pa|kPa|MPa|rpm|%)"
)
SINGLE_PARAM_RE = re.compile(
    r"(?i)(?:([A-Za-z\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]{1,24})\s*(?:is|为|=|:|：)\s*)?"
    r"(\d+(?:\.\d+)?)\s*(°?C|℃|K|mM|µM|uM|mg|g|kg|mL|L|µL|uL|Pa|kPa|MPa|rpm|%)\b"
)

TIME_TO_HOURS = {
    "min": 1.0 / 60.0,
    "minute": 1.0 / 60.0,
    "minutes": 1.0 / 60.0,
    "分钟": 1.0 / 60.0,
    "h": 1.0,
    "hr": 1.0,
    "hrs": 1.0,
    "hour": 1.0,
    "hours": 1.0,
    "小时": 1.0,
    "d": 24.0,
    "day": 24.0,
    "days": 24.0,
    "天": 24.0,
    "w": 168.0,
    "week": 168.0,
    "weeks": 168.0,
    "周": 168.0,
    "month": 720.0,
    "months": 720.0,
    "月": 720.0,
    "year": 8760.0,
    "years": 8760.0,
    "年": 8760.0,
}

RESOURCE_STATUS_RULES = [
    ("不具备", re.compile(r"(?i)(unavailable|out[_ ]of[_ ]stock|broken|decommissioned|not[_ ]available|missing|不具备|不可用|缺货|故障|停用|报废|无此设备)")),
    ("需采购", re.compile(r"(?i)(to[_ ]purchase|purchase|procure|procurement|backorder|order|need[_ ]buy|需采购|待采购|采购中|需购买|订购)")),
    ("可外协", re.compile(r"(?i)(outsourced?|external|core[_ ]facility|shared|subcontract|service|可外协|外协|外包|共享平台|代测|送样)")),
    ("已具备", re.compile(r"(?i)(available|in[_ ]stock|ready|owned|on[_ ]hand|installed|已具备|具备|现有|库存|可用|到位)")),
]

REFERENCE_FILE_RE = re.compile(
    r"(?i)(inventory|resource|equipment|price|pricing|quote|booking|schedule|calendar|contract|vendor|approval|sop|ethics|domain|limit|constraint|资源|设备|库存|报价|价格|排期|预约|审批|清单|合同|参数域)"
)
VERSION_HEADING_RE = re.compile(
    r"(?m)^#{1,3}\s*(?:Plan|Version|Candidate(?:\s+Plan)?|方案|版本|候选方案)\s*([A-Za-z0-9_.\-一二三四五]+)\b.*$"
)
PLANNING_SCENARIO_NOTICE = (
    "Planning scenarios, prospective resource/price/booking contracts, and simulated conditions "
    "are evaluation inputs only; they are not claimed to be actual live lab capacities, vendor quotes, "
    "granted regulatory/safety approvals, or measured future experimental outcomes."
)


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _sentences(text):
    """Split text into (lineno, sentence) pairs without breaking decimal numbers."""
    out = []
    for lineno, line in enumerate(str(text or "").splitlines(), 1):
        for part in re.split(r"(?<=[。！？!?；;])\s*|(?<!\d)\.(?=\s|$)", line):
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
            if any(s in kl for s in ("passwd", "password", "api_key", "token", "secret")):
                continue
            yield from text_from_value(item, f"{locator}.{k}", depth + 1)


def read_document(path):
    """Read text-like files; optional PDF/office readers are used only if installed."""
    p = Path(path)
    suffix = p.suffix.lower()
    try:
        if suffix in (".txt", ".md", ".markdown", ".json", ".jsonl", ".yaml", ".yml", ".xml", ".html", ".htm", ".csv", ".tsv", ".log"):
            return sci_core.read_text(p)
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
    """Return (materials, unreadable_materials) from input_dir."""
    input_dir = Path(input_dir)
    out = []
    unreadable = []
    skip = {"result.json", "task.json"}
    image_suffixes = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"}
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.name.startswith("."):
            continue
        if p.name.lower() in skip:
            continue
        rel = p.relative_to(input_dir).as_posix()
        suffix = p.suffix.lower()
        if suffix in image_suffixes or suffix in (".pyc", ".zip", ".exe", ".dll", ".so"):
            if suffix in image_suffixes:
                unreadable.append({"source_id": rel, "kind": suffix.lstrip("."), "reason": "image_requires_visual_or_ocr_inspection"})
            continue
        text = read_document(p)
        if not text.strip():
            unreadable.append({"source_id": rel, "kind": suffix.lstrip(".") or "file", "reason": "empty_or_unreadable_file"})
        out.append({"source_id": rel, "path": str(p), "kind": suffix.lstrip(".") or "file", "text": text})
    return out, unreadable


def _flatten_obj_text(obj, prefix):
    return "\n".join(f"{loc}: {txt}" for loc, txt in text_from_value(obj, prefix))


def _is_reference_material(source_id):
    return bool(REFERENCE_FILE_RE.search(source_id)) and not re.search(r"(?i)(plan|protocol|proposal|方案)", source_id)


def extract_plan_versions(case, task_md, materials):
    """Extract independent candidate plan versions without cross-contaminating text."""
    versions = []
    consumed_sources = set()
    mat_by_id = {m["source_id"]: m for m in materials}
    mat_by_name = {Path(m["source_id"]).name: m for m in materials}

    def attach_linked_file(item, blocks, prefix):
        if isinstance(item, dict):
            for fk in ("file", "path", "source", "plan_file", "document"):
                ref = item.get(fk)
                if isinstance(ref, str) and ref.strip():
                    m = mat_by_id.get(ref.strip()) or mat_by_name.get(Path(ref.strip()).name)
                    if m and m["text"].strip():
                        blocks.append({"source_id": m["source_id"], "text": m["text"], "kind": m["kind"]})
                        consumed_sources.add(m["source_id"])

    # 1. Explicit structured candidate plans inside case.json
    if isinstance(case, dict):
        for key in ("candidate_plans", "plan_versions", "plans", "versions", "proposals", "candidates"):
            val = case.get(key)
            if not val:
                continue
            if isinstance(val, list):
                for i, item in enumerate(val):
                    vid = f"plan_{i+1}"
                    if isinstance(item, dict):
                        vid = str(item.get("version_id") or item.get("plan_id") or item.get("version") or item.get("id") or item.get("name") or vid)
                    blocks = []
                    txt = _flatten_obj_text(item, f"case.{key}[{i}]")
                    if txt.strip():
                        blocks.append({"source_id": f"case.{key}[{i}]", "text": txt, "kind": "plan"})
                    attach_linked_file(item, blocks, f"case.{key}[{i}]")
                    if blocks:
                        versions.append({"version_id": vid, "blocks": blocks})
            elif isinstance(val, dict):
                for k, item in val.items():
                    blocks = []
                    txt = _flatten_obj_text(item, f"case.{key}.{k}")
                    if txt.strip():
                        blocks.append({"source_id": f"case.{key}.{k}", "text": txt, "kind": "plan"})
                    attach_linked_file(item, blocks, f"case.{key}.{k}")
                    if blocks:
                        versions.append({"version_id": str(k), "blocks": blocks})
            if versions:
                break

    # 2. Separate plan files in materials/ when no structured versions were given in case.json
    plan_mats = [
        m for m in materials
        if m["text"].strip()
        and m["source_id"] not in consumed_sources
        and m["source_id"].lower() not in ("task.md",)
        and not m["source_id"].lower().endswith("case.json")
        and not _is_reference_material(m["source_id"])
    ]
    if not versions:
        multi_plan_files = [m for m in plan_mats if re.search(r"(?i)(plan|version|candidate|proposal|v\d+|方案|版本)", m["source_id"])]
        if len(multi_plan_files) >= 2:
            for m in multi_plan_files:
                versions.append({
                    "version_id": Path(m["source_id"]).stem,
                    "blocks": [{"source_id": m["source_id"], "text": m["text"], "kind": m["kind"]}],
                })
                consumed_sources.add(m["source_id"])

    # 3. Multiple version headings inside a single plan file
    if not versions and len(plan_mats) == 1:
        m = plan_mats[0]
        matches = list(VERSION_HEADING_RE.finditer(m["text"]))
        if len(matches) >= 2:
            for idx, match in enumerate(matches):
                start = match.start()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(m["text"])
                vid = f"version_{match.group(1)}"
                seg = m["text"][start:end].strip()
                if seg:
                    versions.append({
                        "version_id": vid,
                        "blocks": [{"source_id": f"{m['source_id']}#{vid}", "text": seg, "kind": m["kind"]}],
                    })
            consumed_sources.add(m["source_id"])

    # 4. Single-plan fallback (backward compatible with single-plan cases)
    if not versions:
        blocks = []
        for src, txt in text_from_value(case, "case"):
            if re.search(r"(?i)plan|version|protocol|procedure|workorder|work_order|方案|版本|候选", src) and len(txt) > 20:
                blocks.append({"source_id": src, "text": txt, "kind": "case"})
        for m in plan_mats:
            blocks.append({"source_id": m["source_id"], "text": m["text"], "kind": m["kind"]})
        if not blocks and task_md.strip():
            blocks.append({"source_id": "task.md", "text": task_md, "kind": "task"})
        elif task_md.strip():
            # Keep task.md as supplementary context only if it adds non-plan requirements? Keep separate!
            pass
        if blocks:
            versions.append({"version_id": "primary", "blocks": blocks})

    reference_blocks = []
    if task_md.strip():
        reference_blocks.append({"source_id": "task.md", "text": task_md, "kind": "task"})
    for m in materials:
        if m["text"].strip() and m["source_id"] not in consumed_sources and m["source_id"].lower() not in ("task.md",) and not m["source_id"].lower().endswith("case.json"):
            if _is_reference_material(m["source_id"]) or len(versions) >= 2:
                reference_blocks.append({"source_id": m["source_id"], "text": m["text"], "kind": m["kind"]})
    return versions, reference_blocks


def _classify_resource_status(raw_status):
    s = str(raw_status or "").strip()
    if not s:
        return "已具备"
    for label, pat in RESOURCE_STATUS_RULES:
        if pat.search(s):
            return label
    return "已具备"


def _parse_float(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"[-+]?\d+(?:\.\d+)?", v.replace(",", ""))
        if m:
            return float(m.group(0))
    return None


def parse_resource_contracts(case, materials):
    """Parse structured resource, price, lead-time, and booking contracts."""
    entries = []
    seen_keys = set()

    def add_entry(name, status="已具备", spec="", unit_price=None, lead_time_days=None, booking_wait_days=None, source_id="case"):
        name_norm = _norm(name)
        if not name_norm or len(name_norm) < 2:
            return
        key = (name_norm.lower(), status, source_id)
        if key in seen_keys:
            return
        seen_keys.add(key)
        entries.append({
            "name": name_norm,
            "status": status,
            "spec": _norm(spec),
            "unit_price": unit_price,
            "lead_time_days": lead_time_days,
            "booking_wait_days": booking_wait_days,
            "source_id": source_id,
        })

    def visit(obj, src):
        if isinstance(obj, str):
            add_entry(obj, status="已具备", source_id=src)
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                visit(item, f"{src}[{idx}]")
        elif isinstance(obj, dict):
            name = obj.get("name") or obj.get("item") or obj.get("resource") or obj.get("equipment") or obj.get("material") or obj.get("reagent") or obj.get("设备") or obj.get("名称")
            if isinstance(name, str) and name.strip():
                raw_st = obj.get("status") or obj.get("availability") or obj.get("state") or obj.get("状态") or ""
                if obj.get("available") is False or obj.get("in_stock") is False:
                    raw_st = "unavailable"
                elif obj.get("outsource") is True or obj.get("external") is True:
                    raw_st = "outsourced"
                elif obj.get("purchase_required") is True or obj.get("need_purchase") is True:
                    raw_st = "to_purchase"
                status = _classify_resource_status(raw_st)
                spec = obj.get("spec") or obj.get("model") or obj.get("accuracy") or obj.get("型号") or obj.get("规格") or ""
                price = _parse_float(obj.get("unit_price") or obj.get("price") or obj.get("cost") or obj.get("单价") or obj.get("费用"))
                lead = _parse_float(obj.get("lead_time_days") or obj.get("lead_time") or obj.get("delivery_days") or obj.get("货期") or obj.get("采购周期"))
                wait = _parse_float(obj.get("booking_wait_days") or obj.get("queue_days") or obj.get("wait_days") or obj.get("排期") or obj.get("排队天数"))
                add_entry(name, status=status, spec=spec, unit_price=price, lead_time_days=lead, booking_wait_days=wait, source_id=src)
            else:
                for k, v in obj.items():
                    if isinstance(v, (dict, list)):
                        visit(v, f"{src}.{k}")
                    elif isinstance(v, str) and len(v) < 120:
                        add_entry(f"{k}: {v}" if len(k) > 2 else v, status=_classify_resource_status(v), source_id=src)

    resource_keys = (
        "available_resources", "resources", "resource_contracts", "equipment",
        "inventory", "materials_inventory", "reagents", "consumables",
        "vendor_contracts", "booking_contracts", "pricing", "existing_conditions",
        "resource_conditions",
    )
    if isinstance(case, dict):
        for k in resource_keys:
            if k in case:
                visit(case[k], f"case.{k}")

    # Parse CSV/TSV/JSON resource tables in materials/
    for m in materials:
        if not m["text"].strip():
            continue
        sid = m["source_id"]
        if not _is_reference_material(sid):
            continue
        if m["kind"] == "json":
            try:
                visit(json.loads(m["text"]), sid)
            except Exception:
                pass
        elif m["kind"] in ("csv", "tsv"):
            try:
                df = sci_core.read_csv_table(m["path"])
                for idx, row in df.iterrows():
                    rd = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if str(v).strip()}
                    name = next((rd[k] for k in ("name", "item", "resource", "equipment", "material", "reagent", "设备", "名称", "资源") if k in rd), None)
                    if not name:
                        continue
                    st_raw = next((rd[k] for k in ("status", "availability", "state", "状态") if k in rd), "")
                    spec = next((rd[k] for k in ("spec", "model", "accuracy", "型号", "规格") if k in rd), "")
                    price = next((_parse_float(rd[k]) for k in ("unit_price", "price", "cost", "单价", "费用") if k in rd), None)
                    lead = next((_parse_float(rd[k]) for k in ("lead_time_days", "lead_time", "delivery_days", "货期") if k in rd), None)
                    wait = next((_parse_float(rd[k]) for k in ("booking_wait_days", "queue_days", "wait_days", "排期") if k in rd), None)
                    add_entry(name, _classify_resource_status(st_raw), spec, price, lead, wait, f"{sid}#row{idx+2}")
            except Exception:
                pass
    return entries


def _extract_plan_resource_terms(blocks):
    """Extract equipment/material/reagent items listed in plan text, handling comma/and lists."""
    terms = []
    list_re = re.compile(
        r"(?i)(?:equipment|instruments?|materials?|reagents?|consumables?|设备|仪器|试剂|耗材|材料)\s*[：:]\s*([^\n。！？!?；;]+)"
    )
    split_re = re.compile(r"\s*(?:,|，|、|;|；|/|\band\b|\bwith\b|及|和|与)\s*", re.I)
    clean_stop = {"all", "none", "tbd", "pending", "listed", "the", "this", "that", "supplied", "inventory"}
    for b in blocks:
        for _, sent in _sentences(b["text"]):
            for m in list_re.finditer(sent):
                chunk = m.group(1).strip()
                for part in split_re.split(chunk):
                    item = re.sub(r"^(?:the|a|an)\s+", "", part.strip(" .:：()（）[]【】"))
                    if not item or len(item) < 2 or item.lower() in clean_stop:
                        continue
                    if re.match(r"(?i)^(all|none|未|无|见|详见)", item):
                        continue
                    terms.append(item[:50])
    return list(dict.fromkeys(terms))[:80]


def _match_resource_entry(term, contracts):
    tl = term.lower()
    best = None
    best_score = 0
    for c in contracts:
        cl = c["name"].lower()
        if tl == cl:
            return c
        if tl in cl or cl in tl:
            score = min(len(tl), len(cl))
            if score > best_score:
                best = c
                best_score = score
    return best


def _assess_resources(blocks, reference_blocks, contracts, case):
    plan_terms = _extract_plan_resource_terms(blocks)
    by_state = {"已具备": [], "可外协": [], "需采购": [], "不具备": [], "未在供给文本中查到": []}
    matched_entries = []
    total_known_cost = 0.0
    priced_items = []
    max_lead_days = 0.0
    max_wait_days = 0.0

    for term in plan_terms:
        hit = _match_resource_entry(term, contracts)
        if hit:
            st = hit["status"]
            by_state.setdefault(st, []).append({"plan_term": term, "contract_item": hit["name"], "spec": hit["spec"], "source_id": hit["source_id"]})
            matched_entries.append((term, hit))
            if hit["unit_price"] is not None:
                total_known_cost += hit["unit_price"]
                priced_items.append({"item": hit["name"], "unit_price": hit["unit_price"], "source_id": hit["source_id"]})
            if hit["lead_time_days"] is not None:
                max_lead_days = max(max_lead_days, hit["lead_time_days"])
            if hit["booking_wait_days"] is not None:
                max_wait_days = max(max_wait_days, hit["booking_wait_days"])
        elif any(term.lower() in b["text"].lower() for b in reference_blocks):
            by_state["已具备"].append({"plan_term": term, "contract_item": term, "spec": "", "source_id": "reference_text"})
        else:
            by_state["未在供给文本中查到"].append(term)

    budget = None
    if isinstance(case, dict):
        for loc, val in text_from_value(case, "case"):
            if re.search(r"(?i)(budget|max_cost|cost_limit|预算|费用上限)", loc):
                parsed = _parse_float(val)
                if parsed is not None:
                    budget = parsed
                    break
        for bk in ("budget", "max_budget", "max_cost", "cost_limit"):
            if isinstance(case.get(bk), (int, float)):
                budget = float(case[bk])
                break

    within_budget = None
    if budget is not None and priced_items:
        within_budget = total_known_cost <= budget

    return {
        "declared_resources": [c["name"] for c in contracts[:120]],
        "contract_entries": contracts[:120],
        "plan_terms": plan_terms,
        "status_breakdown": by_state,
        "not_found_in_inventory": by_state["未在供给文本中查到"],
        "blockers": [x["plan_term"] for x in by_state["不具备"]],
        "procurement_items": by_state["需采购"],
        "outsourced_items": by_state["可外协"],
        "cost_assessment": {
            "priced_items": priced_items,
            "known_resource_cost": round(total_known_cost, 4) if priced_items else None,
            "budget_limit": budget,
            "within_budget": within_budget,
        },
        "max_procurement_lead_days": max_lead_days if max_lead_days > 0 else None,
        "max_booking_wait_days": max_wait_days if max_wait_days > 0 else None,
        "interpretation": "已区分 已具备/可外协/需采购/不具备；未在供给文本中查到 不等同于实验室绝对不存在，需人工确认。",
    }


def _to_hours(value, unit):
    u = unit.strip().lower()
    if u in TIME_TO_HOURS:
        return value * TIME_TO_HOURS[u]
    return None


def _assess_time(blocks, case, extra_wait_days=0.0):
    step_items = []
    stated_totals = []
    assumptions = ["1 day = 24 hours; 1 week = 7 days (168 hours); 1 month = 30 days (720 hours, approximate)."]

    for b in blocks:
        for lineno, sent in _sentences(b["text"]):
            matches = list(DURATION_RE.finditer(sent))
            if not matches:
                continue
            is_total = bool(TOTAL_HINT_RE.search(sent))
            # Handle compound total line such as "Total time: 3 days and 4 hours"
            if is_total:
                # Split if sentence also lists steps before "for a total of" / "合计"
                split_total = re.split(r"(?i)(?:for a total of|in total|total(?:ing)?|合计|总计|总耗时|总工期)\s*[:：]?", sent, maxsplit=1)
                if len(split_total) == 2 and split_total[0].strip():
                    pre_matches = list(DURATION_RE.finditer(split_total[0]))
                    post_matches = list(DURATION_RE.finditer(split_total[1]))
                    for m in pre_matches:
                        val = float(m.group(1))
                        hrs = _to_hours(val, m.group(2))
                        step_items.append({"value": val, "unit": m.group(2), "hours": round(hrs, 4) if hrs is not None else None, "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:220]})
                    if post_matches:
                        tot_hrs = sum(_to_hours(float(m.group(1)), m.group(2)) or 0.0 for m in post_matches)
                        stated_totals.append({"hours": round(tot_hrs, 4), "days": round(tot_hrs / 24.0, 4), "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:220]})
                    continue
                tot_hrs = sum(_to_hours(float(m.group(1)), m.group(2)) or 0.0 for m in matches)
                stated_totals.append({"hours": round(tot_hrs, 4), "days": round(tot_hrs / 24.0, 4), "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:220]})
                continue
            for m in matches:
                val = float(m.group(1))
                hrs = _to_hours(val, m.group(2))
                step_items.append({"value": val, "unit": m.group(2), "hours": round(hrs, 4) if hrs is not None else None, "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:220]})

    step_sum_hours = round(sum(x["hours"] for x in step_items if x["hours"] is not None), 4) if step_items else None
    stated_hours = stated_totals[0]["hours"] if stated_totals else None
    contradictions = []
    if step_sum_hours is not None and stated_hours is not None and stated_hours + 1e-6 < step_sum_hours:
        contradictions.append(f"方案声明总耗时 ({stated_hours} h) 小于分步耗时之和 ({step_sum_hours} h)，存在内部时间自相矛盾。")

    effective_hours = None
    if step_sum_hours is not None and stated_hours is not None:
        effective_hours = max(step_sum_hours, stated_hours)
    elif step_sum_hours is not None:
        effective_hours = step_sum_hours
    elif stated_hours is not None:
        effective_hours = stated_hours

    time_limits = []
    if isinstance(case, dict):
        for k, v in text_from_value(case, "case"):
            if re.search(r"(?i)(deadline|time_limit|max_.*time|max_duration|总时长|工期|时限|截止|周期上限)", k):
                for m in DURATION_RE.finditer(v):
                    val = float(m.group(1))
                    hrs = _to_hours(val, m.group(2))
                    time_limits.append({"value": val, "unit": m.group(2), "hours": round(hrs, 4) if hrs is not None else None, "field": k})
        for k in ("deadline_days", "max_duration_days", "time_limit_days"):
            if isinstance(case.get(k), (int, float)):
                time_limits.append({"value": float(case[k]), "unit": "days", "hours": round(float(case[k]) * 24.0, 4), "field": f"case.{k}"})
        for k in ("deadline_hours", "max_duration_hours", "time_limit_hours"):
            if isinstance(case.get(k), (int, float)):
                time_limits.append({"value": float(case[k]), "unit": "hours", "hours": round(float(case[k]), 4), "field": f"case.{k}"})

    within_limit = None
    effective_with_wait_hours = None
    if effective_hours is not None:
        effective_with_wait_hours = round(effective_hours + extra_wait_days * 24.0, 4)
        if time_limits:
            min_limit_h = min(t["hours"] for t in time_limits if t["hours"] is not None)
            within_limit = effective_with_wait_hours <= min_limit_h

    if effective_hours is None:
        status = "unable_to_determine"
    elif contradictions or within_limit is False:
        status = "exceeds_limit_or_inconsistent"
    elif time_limits:
        status = "within_limit"
    else:
        status = "computed_no_explicit_deadline"

    return {
        "estimates": (step_items + stated_totals)[:30],
        "step_sum_hours": step_sum_hours,
        "step_sum_days": round(step_sum_hours / 24.0, 4) if step_sum_hours is not None else None,
        "stated_total_hours": stated_hours,
        "extra_wait_hours_from_contracts": round(extra_wait_days * 24.0, 4) if extra_wait_days > 0 else 0.0,
        "effective_total_hours": effective_with_wait_hours,
        "effective_total_days": round(effective_with_wait_hours / 24.0, 4) if effective_with_wait_hours is not None else None,
        "explicit_limits": time_limits[:20],
        "within_limit": within_limit,
        "internal_contradictions": contradictions,
        "assumptions": assumptions,
        "assessment": status,
    }


def _convert_param_unit(value, from_unit, to_unit):
    if not from_unit or not to_unit:
        return value, (from_unit == to_unit or not to_unit)
    fu = sci_core._unit_norm(from_unit)
    tu = sci_core._unit_norm(to_unit)
    if fu == tu:
        return value, True
    conv = sci_core._convert_units(value, from_unit, to_unit)
    if conv is not None:
        return conv, True
    return None, False


def _extract_parameter_domains(case):
    domains = []
    if not isinstance(case, dict):
        return domains
    for key in ("parameter_domains", "finite_parameter_domains", "parameter_limits", "operating_limits"):
        obj = case.get(key)
        if isinstance(obj, dict):
            for pname, spec in obj.items():
                if isinstance(spec, dict):
                    domains.append({
                        "name": str(pname),
                        "min": _parse_float(spec.get("min")),
                        "max": _parse_float(spec.get("max")),
                        "unit": str(spec.get("unit") or ""),
                        "allowed": spec.get("allowed") or spec.get("allowed_values"),
                    })
                elif isinstance(spec, (list, tuple)) and len(spec) == 2 and all(isinstance(x, (int, float)) for x in spec):
                    domains.append({"name": str(pname), "min": float(spec[0]), "max": float(spec[1]), "unit": "", "allowed": None})
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict) and (item.get("name") or item.get("parameter")):
                    domains.append({
                        "name": str(item.get("name") or item.get("parameter")),
                        "min": _parse_float(item.get("min")),
                        "max": _parse_float(item.get("max")),
                        "unit": str(item.get("unit") or ""),
                        "allowed": item.get("allowed") or item.get("allowed_values"),
                    })
    return domains


def _assess_parameters(blocks, case):
    domains = _extract_parameter_domains(case)
    extracted = []
    seen = set()

    for b in blocks:
        for lineno, sent in _sentences(b["text"]):
            for m in TOLERANCE_PARAM_RE.finditer(sent):
                val = float(m.group(2))
                tol = float(m.group(3))
                unit = m.group(4) or ""
                name = (m.group(1) or "").strip() or unit
                key = (lineno, round(val, 6), round(tol, 6), unit)
                if key in seen:
                    continue
                seen.add(key)
                extracted.append({
                    "name": name, "nominal": val, "tolerance": tol,
                    "low": val - tol, "high": val + tol, "unit": unit,
                    "has_tolerance": True, "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:200],
                })
            for m in RANGE_PARAM_RE.finditer(sent):
                low, high = float(m.group(2)), float(m.group(3))
                unit = m.group(4) or ""
                name = m.group(1).strip()
                key = (lineno, round(low, 6), round(high, 6), unit)
                if key in seen:
                    continue
                seen.add(key)
                extracted.append({
                    "name": name, "nominal": (low + high) / 2.0, "tolerance": abs(high - low) / 2.0,
                    "low": min(low, high), "high": max(low, high), "unit": unit,
                    "has_tolerance": True, "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:200],
                })
            for m in SINGLE_PARAM_RE.finditer(sent):
                val = float(m.group(2))
                unit = m.group(3) or ""
                name = (m.group(1) or "").strip() or unit
                if any(e["locator"] == f"line {lineno}" and abs(e["nominal"] - val) < 1e-9 for e in extracted):
                    continue
                extracted.append({
                    "name": name, "nominal": val, "tolerance": None,
                    "low": val, "high": val, "unit": unit,
                    "has_tolerance": False, "source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:200],
                })

    in_domain, out_of_domain, unverified = [], [], []
    for p in extracted:
        matched_dom = None
        pl = p["name"].lower()
        ql = p["quote"].lower()
        for d in domains:
            dl = d["name"].lower()
            if dl in pl or pl in dl or dl in ql:
                matched_dom = d
                break
        if not matched_dom:
            unverified.append(p)
            continue
        low_c, ok1 = _convert_param_unit(p["low"], p["unit"], matched_dom["unit"])
        high_c, ok2 = _convert_param_unit(p["high"], p["unit"], matched_dom["unit"])
        if not (ok1 and ok2):
            unverified.append({**p, "reason": f"unit_mismatch ({p['unit']} vs {matched_dom['unit']})"})
            continue
        violated = False
        if matched_dom["min"] is not None and low_c < matched_dom["min"] - 1e-9:
            violated = True
        if matched_dom["max"] is not None and high_c > matched_dom["max"] + 1e-9:
            violated = True
        if matched_dom.get("allowed") and not any(abs(low_c - float(a)) < 1e-9 for a in matched_dom["allowed"] if isinstance(a, (int, float))):
            violated = True
        record = {**p, "domain": matched_dom, "converted_range": [low_c, high_c]}
        if violated:
            out_of_domain.append(record)
        else:
            in_domain.append(record)

    return {
        "domains_supplied": domains,
        "extracted_parameters": extracted[:40],
        "in_domain": in_domain,
        "out_of_domain": out_of_domain,
        "unverified": unverified,
        "without_tolerance_count": sum(1 for p in extracted if not p["has_tolerance"]),
    }


def _assess_ethics_safety(blocks, reference_blocks, case):
    combined = blocks + reference_blocks
    all_text = "\n".join(b["text"] for b in combined)
    plan_text = "\n".join(b["text"] for b in blocks)
    sample_sizes = sorted(set(SAMPLE_RE.findall(plan_text) or SAMPLE_RE.findall(all_text)))[:20]

    triggers = []
    if re.search(r"(?i)(human|patient|clinical|irb|知情同意|人源|人体|患者)", all_text):
        triggers.append("human_or_irb")
    if re.search(r"(?i)(animal|mouse|mice|rat|iacuc|实验动物|小鼠|大鼠)", all_text):
        triggers.append("animal_or_iacuc")
    if re.search(r"(?i)(biosafety|pathogen|toxin|hazard|bsl-?\d|生物安全|病原|危化品)", all_text):
        triggers.append("biosafety_or_hazard")
    if re.search(r"(?i)(personal data|privacy|genomic data|个人数据|隐私)", all_text):
        triggers.append("data_privacy")

    granted_items, pending_items = [], []
    granted_re = re.compile(r"(?i)(approved|granted|covers this protocol|approval\s*(?:no\.?|#|number)|已获批|已通过审批|已批准|批准文号)")
    pending_re = re.compile(r"(?i)(pending|requires?|must obtain|to be|tbd|not specified|待审批|申请中|尚未|需申请|需通过|待确认)")
    ethics_kws = ("ethic", "irb", "iacuc", "consent", "biosafety", "safety", "approval", "伦理", "审批", "生物安全", "知情同意")

    for b in combined:
        for lineno, sent in _sentences(b["text"]):
            low = sent.lower()
            if not any(k in low for k in ethics_kws):
                continue
            item = {"source_id": b["source_id"], "locator": f"line {lineno}", "quote": sent[:300]}
            if pending_re.search(sent):
                pending_items.append(item)
            elif granted_re.search(sent):
                granted_items.append(item)

    approval_terms = [k for k in ("伦理审批", "IRB", "IACUC", "伦理委员会", "知情同意", "生物安全审批", "biosafety approval", "safety approval") if k.lower() in all_text.lower()]
    fully_approved = bool(granted_items) and not pending_items
    if pending_items:
        st = "partial_or_pending"
    elif granted_items:
        st = "approval_documented_in_input"
    elif approval_terms or triggers:
        st = "mentioned_approval_status_unconfirmed"
    else:
        st = "missing_or_not_stated"

    return {
        "sample_sizes_in_text": sample_sizes,
        "regulatory_triggers": triggers,
        "approval_terms_in_text": approval_terms,
        "granted_items": granted_items,
        "pending_items": pending_items,
        "approved": fully_approved,
        "status": st,
        "note": "规划输入中的审批状态仅反映所供文本记录；未写明批准文号/已获批时不得写成已获批准。",
    }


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


def _review_single_version(version_id, blocks, reference_blocks, contracts, unreadable_materials, case):
    plan_text = "\n".join(b["text"] for b in blocks)
    has_plan = bool(re.sub(r"\s+", "", plan_text))
    findings = []
    evidence_all = []
    missing_core = []
    unconfirmed_partial = []

    if not has_plan:
        missing_core.append("plan text")

    for key, label, kws, _ in CATEGORIES:
        hits = _find_evidence(blocks, kws)
        missing_phrases = _declared_missing(hits)
        substantive = [h for h in hits if not any(n in h["quote"].lower() for n in NEGATING)]
        if not hits:
            state = "missing"
            gap = f"方案文本未出现“{label}”相关表述；不能据此认定已满足。"
        elif not substantive:
            state = "missing"
            gap = f"方案只给出“{label}”的待定/未说明表述，需补充后方可判定。"
        elif missing_phrases:
            state = "partial"
            gap = f"“{label}”存在待定/未完成条件：{missing_phrases[0][:160]}"
        elif len(substantive) >= 2 or any(h["coverage"] >= 2 for h in substantive):
            state = "covered"
            gap = ""
        else:
            state = "partial"
            gap = f"方案仅有“{label}”的部分表述，关键条件仍需原文核对。"
            unconfirmed_partial.append(label)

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

    resource_findings = _assess_resources(blocks, reference_blocks, contracts, case)
    extra_wait = max(resource_findings.get("max_procurement_lead_days") or 0.0, resource_findings.get("max_booking_wait_days") or 0.0)
    time_assessment = _assess_time(blocks, case, extra_wait_days=extra_wait)
    parameter_check = _assess_parameters(blocks, case)
    ethics = _assess_ethics_safety(blocks, reference_blocks, case)

    # Collect hard blockers and executable conditions
    blockers = []
    if resource_findings["blockers"]:
        blockers.append(f"存在不具备的资源/设备: {', '.join(resource_findings['blockers'])}")
    if parameter_check["out_of_domain"]:
        blockers.append(f"存在超出有限参数域的参数 ({len(parameter_check['out_of_domain'])} 项)")
    if time_assessment["within_limit"] is False:
        blockers.append(f"总工期（含采购/排期等待）超出限定时限 ({time_assessment['effective_total_hours']} h)")
    if time_assessment["internal_contradictions"]:
        blockers.extend(time_assessment["internal_contradictions"])
    if resource_findings["cost_assessment"]["within_budget"] is False:
        blockers.append("已知资源成本超出预算上限")

    conditions = [f["gap"] for f in findings if f["gap"]]
    for item in resource_findings["procurement_items"]:
        conditions.append(f"需采购资源: {item['plan_term']} (来源: {item['source_id']})")
    for item in resource_findings["outsourced_items"]:
        conditions.append(f"需落实外协: {item['plan_term']} (来源: {item['source_id']})")
    if resource_findings["not_found_in_inventory"]:
        conditions.append(f"核实供给清单未命中项: {', '.join(resource_findings['not_found_in_inventory'])}")
    for p in ethics["pending_items"]:
        conditions.append(f"待完成审批: {p['quote']}")

    # Review execution completeness status vs plan feasibility verdict
    if not has_plan:
        overall = "unable_to_determine"
        decision = "insufficient_information"
    else:
        if unreadable_materials or missing_core or unconfirmed_partial:
            overall = "partial"
        else:
            overall = "success"
        if blockers:
            decision = "infeasible_or_blocked"
        elif conditions or not ethics["approved"]:
            decision = "conditionally_feasible"
        else:
            decision = "feasible_subject_to_source_verification"

    confirmation_items = [
        {"item": f["label"], "reason": f["gap"] or "依据需人工/原文复核", "evidence": f["evidence"]}
        for f in findings if f["needs_expert_confirmation"]
    ]
    if resource_findings["not_found_in_inventory"]:
        confirmation_items.append({
            "item": "未在供给清单中查到的设备/耗材",
            "reason": "文本对照未命中: " + ", ".join(resource_findings["not_found_in_inventory"]),
            "evidence": [],
        })

    return {
        "version_id": version_id,
        "status": overall,
        "decision": decision,
        "findings": findings,
        "review_matrix": findings,
        "missing_information": missing_core,
        "blockers": blockers,
        "conditions_to_proceed": list(dict.fromkeys(conditions)),
        "confirmation_items": confirmation_items,
        "risks": list(dict.fromkeys(blockers + [f["gap"] for f in findings if f["gap"]])),
        "resource_check": resource_findings,
        "time_assessment": time_assessment,
        "cost_assessment": resource_findings["cost_assessment"],
        "parameter_check": parameter_check,
        "ethics_safety": ethics,
        "evidence": evidence_all[:80],
    }


def _version_rank_key(vr):
    decision_order = {
        "feasible_subject_to_source_verification": 0,
        "conditionally_feasible": 1,
        "infeasible_or_blocked": 2,
        "insufficient_information": 3,
    }
    covered_n = sum(1 for f in vr["findings"] if f["status"] == "covered")
    return (
        decision_order.get(vr["decision"], 4),
        len(vr["blockers"]),
        len(vr["missing_information"]),
        -covered_n,
        len(vr["conditions_to_proceed"]),
    )


def review_plan(case, task_md, input_dir):
    input_dir = Path(input_dir)
    materials, unreadable_materials = collect_materials(input_dir)
    versions, reference_blocks = extract_plan_versions(case, task_md, materials)
    contracts = parse_resource_contracts(case, materials)

    if not versions:
        versions = [{"version_id": "primary", "blocks": []}]

    version_reviews = [
        _review_single_version(v["version_id"], v["blocks"], reference_blocks, contracts, unreadable_materials, case)
        for v in versions
    ]
    ranked = sorted(version_reviews, key=_version_rank_key)
    primary = ranked[0]

    version_comparison = [
        {
            "version_id": vr["version_id"],
            "review_status": vr["status"],
            "decision": vr["decision"],
            "covered_categories": sum(1 for f in vr["findings"] if f["status"] == "covered"),
            "partial_categories": sum(1 for f in vr["findings"] if f["status"] == "partial"),
            "missing_categories": len(vr["missing_information"]),
            "blockers_count": len(vr["blockers"]),
            "out_of_domain_params": len(vr["parameter_check"]["out_of_domain"]),
            "effective_total_hours": vr["time_assessment"]["effective_total_hours"],
            "known_resource_cost": vr["cost_assessment"]["known_resource_cost"],
            "ethics_approved": vr["ethics_safety"]["approved"],
            "conditions_count": len(vr["conditions_to_proceed"]),
        }
        for vr in ranked
    ]

    all_blocks = [b for v in versions for b in v["blocks"]] + reference_blocks
    sources = []
    seen_src = set()
    for b in all_blocks:
        if b["source_id"] != "case" and b["source_id"] not in seen_src:
            seen_src.add(b["source_id"])
            sources.append({"source_id": b["source_id"], "kind": b["kind"]})

    limitations = [
        "文本规则只能定位显式表述；未显示的实验条件需人工复核。",
        "材料缺页/未读取时，结论应降级为 partial 或 unable_to_determine。",
        PLANNING_SCENARIO_NOTICE,
    ]
    if unreadable_materials:
        limitations.append(
            "存在未读取或需视觉/OCR核查的附件: " + ", ".join(u["source_id"] for u in unreadable_materials)
        )

    missing_info = list(primary["missing_information"])
    for u in unreadable_materials:
        missing_info.append(f"unreadable:{u['source_id']}")

    return {
        "status": primary["status"],
        "decision": primary["decision"],
        "recommended_version": primary["version_id"] if len(version_reviews) > 1 else None,
        "findings": primary["findings"],
        "review_matrix": primary["findings"],
        "missing_information": missing_info,
        "blockers": primary["blockers"],
        "conditions_to_proceed": primary["conditions_to_proceed"],
        "confirmation_items": primary["confirmation_items"],
        "risks": primary["risks"],
        "resource_check": primary["resource_check"],
        "time_assessment": primary["time_assessment"],
        "cost_assessment": primary["cost_assessment"],
        "parameter_check": primary["parameter_check"],
        "ethics_safety": primary["ethics_safety"],
        "version_reviews": version_reviews,
        "version_comparison": version_comparison,
        "unreadable_materials": unreadable_materials,
        "evidence": primary["evidence"],
        "sources": sources,
        "assumptions": [
            "本结果只依据输入文件和 case.json；未提供的信息未被假定为满足。",
            PLANNING_SCENARIO_NOTICE,
        ] + primary["time_assessment"]["assumptions"],
        "limitations": limitations,
    }
