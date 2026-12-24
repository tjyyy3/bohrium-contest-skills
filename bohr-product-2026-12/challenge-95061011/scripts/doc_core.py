"""Read multi-document corpora, align common fields and test comparability.

Design goal: every reported value carries a document id and a paragraph/line
locator. Missing fields are never filled by guessing from domain labels.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TEXT_EXTS = {".txt", ".md", ".markdown", ".csv", ".tsv", ".xml", ".html", ".htm", ".json", ".yaml", ".yml"}
DEFAULT_FIELDS = [
    ("study_object", "研究对象 / study object"),
    ("data_source", "数据来源 / data source"),
    ("method", "方法 / method or model"),
    ("conditions", "实验条件 / experimental conditions"),
    ("metric", "评价指标 / evaluation metric"),
    ("units", "单位 / units"),
    ("conclusion", "主要结论 / main conclusion"),
    ("limitations", "局限性 / limitations"),
]
DIMENSION_ALIASES = {
    "task": ["task", "任务", "research_task", "problem"],
    "metric": ["metric", "指标", "评价指标", "evaluation_metric", "endpoint"],
    "units": ["units", "unit", "单位"],
    "material": ["material", "materials", "材料", "catalyst"],
    "pollutant": ["pollutant", "pollutants", "污染物", "target"],
    "budget": ["budget", "预算", "cost", "cost_limit"],
}


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_pdf(path: Path) -> tuple[str, list[str]]:
    warnings = []
    text = ""
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(path))
        pages = [(p.extract_text() or "") for p in reader.pages]
        text = "\n\n".join(pages)
    except Exception as exc:
        try:
            import fitz  # type: ignore
            doc = fitz.open(str(path))
            text = "\n\n".join(page.get_text() for page in doc)
            warnings.append(f"pypdf failed ({type(exc).__name__}); used PyMuPDF fallback")
        except Exception as exc2:
            warnings.append(f"PDF text extraction failed: {type(exc).__name__}/{type(exc2).__name__}")
    return text, warnings


def document_from_file(path: Path) -> dict:
    suffix = path.suffix.lower()
    warnings = []
    text = ""
    if suffix == ".pdf":
        text, warnings = _extract_pdf(path)
    elif suffix in (".docx",):
        try:
            from docx import Document  # type: ignore
            text = "\n".join(p.text for p in Document(str(path)).paragraphs)
        except Exception as exc:
            warnings.append(f"docx extraction failed: {type(exc).__name__}")
    elif suffix in TEXT_EXTS:
        try:
            text = _read_text(path)
        except Exception as exc:
            warnings.append(f"read failed: {type(exc).__name__}")
    else:
        warnings.append(f"unsupported document extension: {suffix}")
    return {"document_id": path.stem, "path": str(path), "title": _title(text, path), "text": text, "warnings": warnings}


def _title(text: str, path: Path) -> str:
    for line in text.splitlines()[:20]:
        s = line.strip().lstrip("# ").strip()
        if s and not s.startswith("{") and len(s) < 300:
            return s
    return path.stem


def paragraphs(text: str) -> list[dict]:
    # Blank-line paragraphs, falling back to lines for dense extracted PDFs.
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    if len(chunks) <= 2:
        chunks = [line.strip() for line in text.splitlines() if line.strip()]
    out = []
    for i, c in enumerate(chunks, 1):
        out.append({"paragraph_id": f"p{i}", "text": c, "locator": f"paragraph {i}"})
    return out


def load_workorder(input_dir: Path) -> tuple[dict, str | None]:
    candidates = [
        input_dir / "comparison-workorder.json",
        input_dir / "workorder.json",
        input_dir / "case.json",
    ]
    for p in candidates:
        if p.exists():
            try:
                obj = json.loads(_read_text(p))
            except Exception:
                continue
            if isinstance(obj, dict):
                wo = obj.get("workorder") or obj.get("comparison_workorder")
                if isinstance(wo, dict):
                    return wo, str(p)
                if p.name != "case.json":
                    return obj, str(p)
    return {}, None


def field_specs(workorder: dict) -> list[dict]:
    raw = None
    for key in ("fields", "common_fields", "field_definitions", "field_dictionary", "comparison_fields"):
        if key in workorder:
            raw = workorder[key]
            break
    specs = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                specs.append({"name": item.strip(), "aliases": []})
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("id") or item.get("key")
                if name:
                    aliases = item.get("aliases") or item.get("synonyms") or []
                    if isinstance(aliases, str):
                        aliases = [aliases]
                    specs.append({"name": str(name), "aliases": [str(x) for x in aliases], "definition": item.get("definition")})
    if not specs:
        specs = [{"name": a, "aliases": []} for a, _ in DEFAULT_FIELDS]
    return specs


def dimension_specs(workorder: dict) -> list[str]:
    raw = None
    for key in ("comparability_dimensions", "dimensions", "comparison_dimensions", "alignment_dimensions"):
        if key in workorder:
            raw = workorder[key]
            break
    if isinstance(raw, list):
        vals = []
        for x in raw:
            if isinstance(x, str):
                vals.append(x)
            elif isinstance(x, dict) and (x.get("name") or x.get("field")):
                vals.append(str(x.get("name") or x.get("field")))
        if vals:
            return vals
    return ["task", "metric", "units", "material", "pollutant", "budget"]


def _documents_from_workorder(wo: dict, input_dir: Path) -> list[tuple[dict, list[dict]]]:
    items = []
    for key in ("documents", "corpus", "papers", "source_documents"):
        if isinstance(wo.get(key), list):
            items = wo[key]
            break
    out = []
    for i, item in enumerate(items, 1):
        if isinstance(item, str):
            p = (input_dir / item).resolve()
            if p.exists():
                out.append(({"document_id": p.stem, "title": p.stem, "text": "", "fields": {}}, [{"path": p}]))
        elif isinstance(item, dict):
            fields = item.get("fields") if isinstance(item.get("fields"), dict) else {}
            text = item.get("text") or item.get("full_text") or item.get("content") or ""
            if not text and isinstance(item.get("sections"), list):
                text = "\n\n".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in item["sections"])
            doc = {
                "document_id": str(item.get("document_id") or item.get("id") or f"doc{i}"),
                "title": str(item.get("title") or item.get("document_id") or f"document {i}"),
                "text": text,
                "fields": fields,
                "warnings": [],
            }
            paths = []
            for k in ("path", "file", "filename"):
                if item.get(k):
                    p = (input_dir / str(item[k])).resolve()
                    if p.exists():
                        paths.append(p)
            out.append((doc, [{"path": p} for p in paths]))
    return out


def discover_documents(input_dir: Path, workorder: dict) -> list[dict]:
    docs = []
    # 1) explicit workorder entries
    for base, refs in _documents_from_workorder(workorder, input_dir):
        for ref in refs:
            p = ref["path"]
            d = document_from_file(p)
            d["document_id"] = base.get("document_id") or d["document_id"]
            d["title"] = base.get("title") or d["title"]
            if base.get("fields"):
                d["fields"] = base["fields"]
            if base.get("text"):
                d["text"] = base["text"]
                d["paragraphs"] = paragraphs(d["text"])
            docs.append(d)
        if not refs and (base.get("text") or base.get("fields")):
            if base.get("text"):
                base["paragraphs"] = paragraphs(base["text"])
                if "paragraphs" not in base:
                    base["paragraphs"] = paragraphs(base["text"])
            docs.append(base)
    # 2) files under materials/ or corpus/ (and any PDF/text not fetched above)
    seen = {Path(d.get("path", "")).resolve() for d in docs if d.get("path")}
    for sub in ("materials", "corpus", "docs", "papers", "documents"):
        folder = input_dir / sub
        if not folder.is_dir():
            continue
        for p in sorted(folder.rglob("*")):
            if not p.is_file() or p.resolve() in seen:
                continue
            if p.name.lower() in {"case.json", "task.md", "comparison-workorder.json", "workorder.json", "output-contract.md", "environment.yaml", "resources.yaml"}:
                continue
            if p.suffix.lower() not in TEXT_EXTS | {".pdf", ".docx"}:
                continue
            d = document_from_file(p)
            d["path"] = str(p)
            docs.append(d)
    # 3) standalone JSON corpora: split into document objects
    expanded = []
    for d in docs:
        raw = d.get("text", "")
        if d.get("path", "").lower().endswith(".json") and raw:
            try:
                obj = json.loads(raw)
            except Exception:
                obj = None
            if isinstance(obj, dict):
                for key in ("documents", "corpus", "papers", "source_documents"):
                    if isinstance(obj.get(key), list):
                        for i, item in enumerate(obj[key], 1):
                            if isinstance(item, dict):
                                text = item.get("text") or item.get("full_text") or item.get("content") or ""
                                doc = {
                                    "document_id": str(item.get("document_id") or item.get("id") or f"{d['document_id']}-{i}"),
                                    "title": str(item.get("title") or ""),
                                    "text": text,
                                    "fields": item.get("fields") if isinstance(item.get("fields"), dict) else {},
                                    "path": d.get("path"),
                                    "warnings": list(d.get("warnings", [])),
                                }
                                if text:
                                    doc["paragraphs"] = paragraphs(text)
                                expanded.append(doc)
                        d = None
                        break
            elif isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
                for i, item in enumerate(obj, 1):
                    text = item.get("text") or item.get("full_text") or item.get("content") or ""
                    doc = {
                        "document_id": str(item.get("document_id") or item.get("id") or f"{d['document_id']}-{i}"),
                        "title": str(item.get("title") or ""),
                        "text": text,
                        "fields": item.get("fields") if isinstance(item.get("fields"), dict) else {},
                        "path": d.get("path"),
                        "warnings": list(d.get("warnings", [])),
                    }
                    if text:
                        doc["paragraphs"] = paragraphs(text)
                    expanded.append(doc)
                d = None
        if d is not None:
            expanded.append(d)
    docs = expanded
    # 4) assign paragraphs if not present
    for d in docs:
        d.setdefault("document_id", "unknown")
        d.setdefault("title", d["document_id"])
        d.setdefault("fields", {})
        d.setdefault("text", "")
        d.setdefault("warnings", [])
        if "paragraphs" not in d:
            d["paragraphs"] = paragraphs(d["text"])
    # 5) deduplicate by document id (keep the first substantive record)
    unique, seen_ids = [], set()
    for d in docs:
        if d["document_id"] in seen_ids:
            continue
        seen_ids.add(d["document_id"])
        unique.append(d)
    return unique


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-]+", " ", s.strip().lower())


def _cell_from_fields(doc: dict, spec: dict) -> dict | None:
    fields = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
    wanted = [spec.get("name", "")] + list(spec.get("aliases") or [])
    for w in wanted:
        for k, v in fields.items():
            if _norm(str(k)) == _norm(str(w)):
                return {"value": v, "paragraph_id": None, "locator": f"structured field {k}", "quote": None, "status": "reported", "source_document_id": doc["document_id"]}
    return None


def _label_patterns(spec: dict) -> list[str]:
    labels = [spec.get("name", "")] + list(spec.get("aliases") or [])
    # Add stable semantic labels for the common field names.
    aliases = {
        "study_object": ["study object", "研究对象", "研究对象与体系"],
        "data_source": ["data source", "数据来源", "dataset", "数据集"],
        "method": ["method", "方法", "model", "模型"],
        "conditions": ["conditions", "实验条件", "condition", "reaction conditions"],
        "metric": ["metric", "评价指标", "指标", "evaluation metric"],
        "units": ["units", "单位", "unit"],
        "conclusion": ["conclusion", "主要结论", "结论", "main finding"],
        "limitations": ["limitations", "局限性", "limitation", "limitation"],
        "task": ["task", "任务", "research task"],
        "material": ["material", "材料", "catalyst"],
        "pollutant": ["pollutant", "污染物", "target pollutant"],
        "budget": ["budget", "预算", "cost", "成本"],
    }
    for label in list(labels):
        aliases.setdefault(_norm(label).replace(" ", "_"), [label])
    for key, vals in aliases.items():
        if _norm(key) in {_norm(x) for x in labels}:
            labels.extend(vals)
    seen, out = set(), []
    for l in labels:
        if l and l.lower() not in seen:
            seen.add(l.lower())
            out.append(l)
    return out


def extract_cell(doc: dict, spec: dict) -> dict:
    hit = _cell_from_fields(doc, spec)
    if hit:
        return hit
    labels = _label_patterns(spec)
    for para in doc.get("paragraphs", []):
        text = para.get("text", "")
        for line in text.splitlines():
            for label in labels:
                # label followed by colon/equals/dash, optionally in a table row
                pat = re.compile(r"(?i)(?:^|[\s|;；])" + re.escape(label) + r"\s*(?::|：|=|\|)\s*([^\n|]{1,300})")
                m = pat.search(line)
                if m:
                    value = m.group(1).strip().strip("|").strip()
                    if value and value not in {"-", "—", "NA", "N/A", "未报告", "未提及", "not reported", "none"}:
                        return {
                            "value": value,
                            "paragraph_id": para.get("paragraph_id"),
                            "locator": para.get("locator"),
                            "quote": line.strip()[:300],
                            "status": "reported",
                            "source_document_id": doc["document_id"],
                        }
    # Fallback for explicit single-document structured text (JSON key/value lines).
    return {
        "value": None,
        "paragraph_id": None,
        "locator": None,
        "quote": None,
        "status": "unreported",
        "source_document_id": doc["document_id"],
    }


def _dimension_value(doc: dict, dim: str) -> dict:
    spec = {"name": dim, "aliases": DIMENSION_ALIASES.get(dim.lower(), [])}
    cell = extract_cell(doc, spec)
    # Also look in structured fields under the dimension name variants.
    if cell["status"] != "reported":
        for k, v in (doc.get("fields") or {}).items():
            if _norm(str(k)) in {_norm(x) for x in [dim] + DIMENSION_ALIASES.get(dim.lower(), [])}:
                return {"value": v, "paragraph_id": None, "locator": f"structured field {k}", "quote": None, "status": "reported", "source_document_id": doc["document_id"]}
    return cell


def _dimv(v):
    if v is None:
        return ""
    s = str(v).strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def compare_documents(docs: list[dict], dimensions: list[str]) -> list[dict]:
    pair_results = []
    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            a, b = docs[i], docs[j]
            diffs, same, missing = [], [], []
            for dim in dimensions:
                ca, cb = _dimension_value(a, dim), _dimension_value(b, dim)
                if ca["status"] != "reported" or cb["status"] != "reported":
                    missing.append({"dimension": dim, "a": ca["value"], "b": cb["value"], "reason": "unreported in one or both documents"})
                    continue
                if _dimv(ca["value"]) == _dimv(cb["value"]):
                    same.append({"dimension": dim, "value": ca["value"], "a_source": ca["source_document_id"], "b_source": cb["source_document_id"]})
                else:
                    diffs.append({"dimension": dim, "a": ca["value"], "b": cb["value"], "a_source": ca["source_document_id"], "b_source": cb["source_document_id"], "a_quote": ca.get("quote"), "b_quote": cb.get("quote")})
            same_names = {x["dimension"] for x in same}
            if diffs:
                relation = "noncomparable"
            elif "task" in same_names or len(same_names) >= 3:
                relation = "comparable_conditions_observed"
            else:
                relation = "insufficient_information"
            pair_results.append({
                "documents": [a["document_id"], b["document_id"]],
                "relation": relation,
                "matching_dimensions": same,
                "conflicting_dimensions": diffs,
                "unreported_dimensions": missing,
                "note": "Do not pool or quantitatively synthesize across this pair unless conflicting and unreported dimensions are resolved." if relation != "comparable_conditions_observed" else "Observed dimensions match; verify remaining unreported dimensions before pooling.",
            })
    return pair_results


def extract_matrix(docs: list[dict], specs: list[dict]) -> list[dict]:
    matrix = []
    for d in docs:
        cells = {}
        for spec in specs:
            cells[spec["name"]] = extract_cell(d, spec)
        matrix.append({"document_id": d["document_id"], "title": d.get("title"), "cells": cells})
    return matrix


def build_report(workorder: dict, docs: list[dict], specs: list[dict], dimensions: list[str]) -> dict:
    matrix = extract_matrix(docs, specs)
    pairs = compare_documents(docs, dimensions)
    evidence = []
    for row in matrix:
        for field, cell in row["cells"].items():
            evidence.append({
                "document_id": row["document_id"],
                "field": field,
                "value": cell.get("value"),
                "paragraph_id": cell.get("paragraph_id"),
                "locator": cell.get("locator"),
                "quote": cell.get("quote"),
                "status": cell.get("status"),
            })
    unreported = [{"document_id": r["document_id"], "field": f} for r in matrix for f, c in r["cells"].items() if c["status"] != "reported"]
    conflicts = []
    for p in pairs:
        for d in p["conflicting_dimensions"]:
            conflicts.append({"documents": p["documents"], "dimension": d["dimension"], "values": [d["a"], d["b"]], "sources": [d["a_source"], d["b_source"]]})
    return {
        "workorder": {"task": workorder.get("task") or workorder.get("question") or workorder.get("research_question"), "fields": [s["name"] for s in specs], "comparability_dimensions": dimensions},
        "documents": [{"document_id": d["document_id"], "title": d.get("title"), "n_paragraphs": len(d.get("paragraphs", [])), "warnings": d.get("warnings", [])} for d in docs],
        "field_definitions": [{"name": s.get("name"), "aliases": s.get("aliases", []), "definition": s.get("definition")} for s in specs],
        "comparison_matrix": matrix,
        "comparison_table": [{"document_id": r["document_id"], **{f: c.get("value") for f, c in r["cells"].items()}} for r in matrix],
        "comparability_pairs": pairs,
        "comparability_summary": {
            "comparable": sum(1 for p in pairs if p["relation"] == "comparable_conditions_observed"),
            "noncomparable": sum(1 for p in pairs if p["relation"] == "noncomparable"),
            "insufficient_information": sum(1 for p in pairs if p["relation"] == "insufficient_information"),
        },
        "conflicts": conflicts,
        "noncomparable_conditions": [p for p in pairs if p["relation"] == "noncomparable"],
        "unreported_conditions": unreported,
        "synthesis": {
            "performed": False,
            "reason": "No quantitative pooling performed: the skill reports comparability first and never pools noncomparable datasets, units, materials, pollutants or budgets.",
        },
        "evidence": evidence,
    }
