"""Read multi-document corpora, align common fields and test comparability.

Design goal: every reported value carries a document id and a paragraph/line
locator. Missing fields are never filled by guessing from domain labels.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

TEXT_EXTS = {".txt", ".md", ".markdown", ".csv", ".tsv", ".xml", ".html", ".htm", ".json", ".yaml", ".yml"}
METADATA_FILES = {
    "case.json", "task.json", "task.md", "task.txt",
    "comparison-workorder.json", "workorder.json",
    "output-contract.md", "output-requirements.md", "contract.md", "contract.json",
    "environment.yaml", "resources.yaml",
}
MISSING_VALUE_TOKENS = {
    "", "-", "--", "---", "—", "–", "/", "\\", "na", "n/a", "nan", "null", "none",
    "nil", "unknown", "unreported", "not reported", "not mentioned", "not stated",
    "not available", "未报告", "未提及", "未说明", "未给出", "不详", "未知", "无", "缺失",
}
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
    "task": ["task", "任务", "research_task", "research task", "problem", "研究问题"],
    "metric": ["metric", "指标", "评价指标", "evaluation_metric", "evaluation metric", "endpoint"],
    "units": ["units", "unit", "单位"],
    "material": ["material", "materials", "材料", "catalyst", "催化剂"],
    "pollutant": ["pollutant", "pollutants", "污染物", "target", "target pollutant", "dye", "染料"],
    "budget": ["budget", "预算", "cost", "cost_limit", "成本"],
}


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_pdf_pages(path: Path) -> tuple[list[str], list[str]]:
    warnings = []
    pages: list[str] = []
    pypdf_exc = None
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(path))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as exc:
        pypdf_exc = exc
    if not any(p.strip() for p in pages):
        try:
            import fitz  # type: ignore
            doc = fitz.open(str(path))
            fitz_pages = [page.get_text() or "" for page in doc]
            if any(p.strip() for p in fitz_pages):
                pages = fitz_pages
                if pypdf_exc is not None:
                    warnings.append(f"pypdf failed ({type(pypdf_exc).__name__}); used PyMuPDF fallback")
                else:
                    warnings.append("pypdf extracted empty text; used PyMuPDF fallback")
            elif pypdf_exc is not None:
                warnings.append(f"pypdf failed ({type(pypdf_exc).__name__}) and PyMuPDF extracted empty text")
        except Exception as exc2:
            if pypdf_exc is not None:
                warnings.append(f"PDF text extraction failed: {type(pypdf_exc).__name__}/{type(exc2).__name__}")
            elif not any(p.strip() for p in pages):
                warnings.append(f"PyMuPDF fallback failed ({type(exc2).__name__}) after empty pypdf extraction")
    if not any(p.strip() for p in pages):
        warnings.append("PDF contains no extractable text layer (scanned/image-only PDF or empty pages)")
    return pages, warnings


def _paragraphs_from_pages(pages: list[str]) -> list[dict]:
    out = []
    p_idx = 0
    for page_no, page_text in enumerate(pages, 1):
        if not page_text or not page_text.strip():
            continue
        chunks = [c.strip() for c in re.split(r"\n\s*\n", page_text) if c.strip()]
        if len(chunks) <= 1:
            chunks = [line.strip() for line in page_text.splitlines() if line.strip()]
        for c in chunks:
            p_idx += 1
            out.append({
                "paragraph_id": f"p{p_idx}",
                "page": page_no,
                "text": c,
                "locator": f"page {page_no}, paragraph {p_idx}",
            })
    return out


def _clean_markup_text(text: str, suffix: str) -> str:
    if suffix not in (".html", ".htm", ".xml"):
        return text
    cleaned = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    cleaned = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|tr|h[1-6])>", "\n", cleaned)
    cleaned = re.sub(r"(?i)</(?:td|th)>", " | ", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"[ \t]+", " ", cleaned)


def document_from_file(path: Path) -> dict:
    suffix = path.suffix.lower()
    warnings = []
    text = ""
    paras: list[dict] | None = None
    unreadable = False
    if suffix == ".pdf":
        pages, warnings = _extract_pdf_pages(path)
        text = "\n\n".join(pages)
        paras = _paragraphs_from_pages(pages)
        if not paras:
            unreadable = True
    elif suffix in (".docx",):
        try:
            from docx import Document  # type: ignore
            text = "\n".join(p.text for p in Document(str(path)).paragraphs)
            if not text.strip():
                warnings.append("DOCX contains no extractable text")
                unreadable = True
        except Exception as exc:
            warnings.append(f"docx extraction failed: {type(exc).__name__}")
            unreadable = True
    elif suffix in TEXT_EXTS:
        try:
            text = _clean_markup_text(_read_text(path), suffix)
        except Exception as exc:
            warnings.append(f"read failed: {type(exc).__name__}")
            unreadable = True
    else:
        warnings.append(f"unsupported document extension: {suffix}")
        unreadable = True
    doc = {
        "document_id": path.stem,
        "path": str(path),
        "title": _title(text, path),
        "text": text,
        "warnings": warnings,
        "unreadable": unreadable,
    }
    if paras is not None:
        doc["paragraphs"] = paras
    return doc


def _title(text: str, path: Path) -> str:
    for line in text.splitlines()[:20]:
        s = line.strip().lstrip("# ").strip()
        if s and not s.startswith("{") and len(s) < 300:
            return s
    return path.stem


def paragraphs(text: str) -> list[dict]:
    # Blank-line paragraphs, falling back to lines for dense extracted texts.
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    if len(chunks) <= 2:
        chunks = [line.strip() for line in text.splitlines() if line.strip()]
    out = []
    for i, c in enumerate(chunks, 1):
        out.append({"paragraph_id": f"p{i}", "text": c, "locator": f"paragraph {i}"})
    return out


def _structured_paragraphs(raw_paragraphs) -> list[dict]:
    out = []
    if not isinstance(raw_paragraphs, list):
        return out
    for i, item in enumerate(raw_paragraphs, 1):
        if isinstance(item, str) and item.strip():
            out.append({"paragraph_id": f"p{i}", "text": item.strip(), "locator": f"paragraph {i}"})
        elif isinstance(item, dict):
            txt = item.get("text") or item.get("content") or item.get("body") or ""
            if str(txt).strip():
                pid = str(item.get("paragraph_id") or item.get("id") or item.get("pid") or f"p{i}")
                page = item.get("page")
                loc = item.get("locator") or (f"page {page}, paragraph {pid}" if page is not None else f"paragraph {pid}")
                entry = {"paragraph_id": pid, "text": str(txt).strip(), "locator": loc}
                if page is not None:
                    entry["page"] = page
                out.append(entry)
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


def _documents_from_workorder(wo: dict, input_dir: Path) -> tuple[list[tuple[dict, list[dict]]], list[str]]:
    items = []
    for key in ("documents", "corpus", "papers", "source_documents"):
        if isinstance(wo.get(key), list):
            items = wo[key]
            break
    out = []
    warnings = []

    def _resolve_path(rel_str: str) -> Path | None:
        raw = Path(rel_str)
        if raw.is_absolute() and raw.exists():
            return raw.resolve()
        direct = (input_dir / raw).resolve()
        if direct.exists():
            return direct
        for sub in ("materials", "corpus", "docs", "papers", "documents"):
            cand = (input_dir / sub / raw).resolve()
            if cand.exists():
                return cand
        return None

    for i, item in enumerate(items, 1):
        if isinstance(item, str):
            p = _resolve_path(item)
            if p is not None:
                out.append(({"document_id": p.stem, "title": p.stem, "text": "", "fields": {}, "warnings": []}, [{"path": p}]))
            else:
                warnings.append(f"Referenced document path not found: {item}")
        elif isinstance(item, dict):
            fields = item.get("fields") if isinstance(item.get("fields"), dict) else {}
            paras = _structured_paragraphs(item.get("paragraphs"))
            text = item.get("text") or item.get("full_text") or item.get("content") or ""
            if not text and isinstance(item.get("sections"), list):
                text = "\n\n".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in item["sections"])
            if not text and paras:
                text = "\n\n".join(p["text"] for p in paras)
            doc = {
                "document_id": str(item.get("document_id") or item.get("id") or f"doc{i}"),
                "title": str(item.get("title") or item.get("document_id") or f"document {i}"),
                "text": text,
                "fields": fields,
                "warnings": [],
            }
            if paras:
                doc["paragraphs"] = paras
            paths = []
            for k in ("path", "file", "filename", "file_path", "filepath"):
                if item.get(k):
                    p = _resolve_path(str(item[k]))
                    if p is not None:
                        paths.append(p)
                    else:
                        warnings.append(f"Referenced document path not found for {doc['document_id']}: {item[k]}")
            out.append((doc, [{"path": p} for p in paths]))
    return out, warnings


def _doc_richness(doc: dict) -> tuple[int, int, int]:
    return (
        len(doc.get("paragraphs") or []),
        len(doc.get("fields") or {}),
        len((doc.get("text") or "").strip()),
    )


def discover_documents(input_dir: Path, workorder: dict) -> list[dict]:
    docs = []
    # 1) explicit workorder entries
    wo_items, wo_warnings = _documents_from_workorder(workorder, input_dir)
    for base, refs in wo_items:
        for ref in refs:
            p = ref["path"]
            d = document_from_file(p)
            d["document_id"] = base.get("document_id") or d["document_id"]
            if base.get("title") and base.get("title") != base.get("document_id"):
                d["title"] = base["title"]
            elif not d.get("title"):
                d["title"] = base.get("title") or d["document_id"]
            if base.get("fields"):
                d["fields"] = base["fields"]
            if base.get("paragraphs"):
                d["paragraphs"] = base["paragraphs"]
                d["unreadable"] = False
            if base.get("text") and not d.get("text"):
                d["text"] = base["text"]
                if "paragraphs" not in d:
                    d["paragraphs"] = paragraphs(d["text"])
                d["unreadable"] = False
            docs.append(d)
        if not refs and (base.get("text") or base.get("fields") or base.get("paragraphs")):
            if base.get("text") and "paragraphs" not in base:
                base["paragraphs"] = paragraphs(base["text"])
            base["unreadable"] = False
            docs.append(base)
    # 2) files under materials/ or corpus/ first, then any other files under input_dir
    seen = {Path(d.get("path", "")).resolve() for d in docs if d.get("path")}
    scan_roots = [input_dir / sub for sub in ("materials", "corpus", "docs", "papers", "documents")] + [input_dir]
    for folder in scan_roots:
        if not folder.is_dir():
            continue
        for p in sorted(folder.rglob("*")):
            if not p.is_file() or p.resolve() in seen:
                continue
            if any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(input_dir).parts):
                continue
            if p.name.lower() in METADATA_FILES:
                continue
            if p.suffix.lower() not in TEXT_EXTS | {".pdf", ".docx"}:
                continue
            seen.add(p.resolve())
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
                matched_list = False
                for key in ("documents", "corpus", "papers", "source_documents"):
                    if isinstance(obj.get(key), list):
                        matched_list = True
                        for i, item in enumerate(obj[key], 1):
                            if isinstance(item, dict):
                                paras = _structured_paragraphs(item.get("paragraphs"))
                                text = item.get("text") or item.get("full_text") or item.get("content") or ""
                                if not text and isinstance(item.get("sections"), list):
                                    text = "\n\n".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in item["sections"])
                                if not text and paras:
                                    text = "\n\n".join(p["text"] for p in paras)
                                doc = {
                                    "document_id": str(item.get("document_id") or item.get("id") or f"{d['document_id']}-{i}"),
                                    "title": str(item.get("title") or ""),
                                    "text": text,
                                    "fields": item.get("fields") if isinstance(item.get("fields"), dict) else {},
                                    "path": d.get("path"),
                                    "warnings": list(d.get("warnings", [])),
                                    "unreadable": False,
                                }
                                if paras:
                                    doc["paragraphs"] = paras
                                elif text:
                                    doc["paragraphs"] = paragraphs(text)
                                expanded.append(doc)
                        d = None
                        break
                if not matched_list and ("fields" in obj or "paragraphs" in obj or "text" in obj or "content" in obj):
                    paras = _structured_paragraphs(obj.get("paragraphs"))
                    text = obj.get("text") or obj.get("full_text") or obj.get("content") or ""
                    if not text and paras:
                        text = "\n\n".join(p["text"] for p in paras)
                    d["document_id"] = str(obj.get("document_id") or obj.get("id") or d["document_id"])
                    if obj.get("title"):
                        d["title"] = str(obj["title"])
                    if isinstance(obj.get("fields"), dict):
                        d["fields"] = obj["fields"]
                    if text:
                        d["text"] = text
                    if paras:
                        d["paragraphs"] = paras
                    elif text:
                        d["paragraphs"] = paragraphs(text)
                    d["unreadable"] = False
            elif isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
                for i, item in enumerate(obj, 1):
                    paras = _structured_paragraphs(item.get("paragraphs"))
                    text = item.get("text") or item.get("full_text") or item.get("content") or ""
                    if not text and paras:
                        text = "\n\n".join(p["text"] for p in paras)
                    doc = {
                        "document_id": str(item.get("document_id") or item.get("id") or f"{d['document_id']}-{i}"),
                        "title": str(item.get("title") or ""),
                        "text": text,
                        "fields": item.get("fields") if isinstance(item.get("fields"), dict) else {},
                        "path": d.get("path"),
                        "warnings": list(d.get("warnings", [])),
                        "unreadable": False,
                    }
                    if paras:
                        doc["paragraphs"] = paras
                    elif text:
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
        d.setdefault("unreadable", False)
        if "paragraphs" not in d:
            d["paragraphs"] = paragraphs(d["text"])
        if wo_warnings and d is docs[0]:
            d["warnings"].extend(wo_warnings)
    if not docs and wo_warnings:
        # Preserve workorder missing-file warnings even when zero documents load.
        docs = []
    # 5) deduplicate by document id (retain the richer record and warn explicitly)
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for d in docs:
        did = d["document_id"]
        if did not in by_id:
            by_id[did] = d
            order.append(did)
        else:
            prev = by_id[did]
            chosen = d if _doc_richness(d) > _doc_richness(prev) else prev
            chosen.setdefault("warnings", []).append(
                f"Duplicate document_id '{did}' encountered; retained the more complete record (possible multiple versions)"
            )
            by_id[did] = chosen
    unique = [by_id[did] for did in order]
    # 6) flag potential duplicate/multi-version papers across distinct document_ids
    seen_hashes: dict[str, str] = {}
    seen_titles: dict[str, str] = {}
    for d in unique:
        norm_text = re.sub(r"\s+", " ", (d.get("text") or "").strip())
        if len(norm_text) >= 40:
            h = hashlib.sha256(norm_text.encode("utf-8", errors="ignore")).hexdigest()
            if h in seen_hashes:
                d["warnings"].append(f"Identical text content to '{seen_hashes[h]}' (possible duplicate or multi-version paper)")
            else:
                seen_hashes[h] = d["document_id"]
        nt = _norm(str(d.get("title") or ""))
        if nt and nt != _norm(d["document_id"]) and len(nt) >= 12:
            if nt in seen_titles:
                d["warnings"].append(f"Identical title to '{seen_titles[nt]}' (possible multiple versions of the same paper)")
            else:
                seen_titles[nt] = d["document_id"]
    return unique


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", str(s))
    return re.sub(r"[\s_\-]+", " ", s.strip().lower())


def _is_missing_value(val) -> bool:
    if val is None:
        return True
    if isinstance(val, (list, dict)):
        return len(val) == 0
    s = unicodedata.normalize("NFKC", str(val)).strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s in MISSING_VALUE_TOKENS


def _find_paragraph_for_value(doc: dict, value) -> tuple[str | None, str | None, str | None]:
    if _is_missing_value(value):
        return None, None, None
    needle = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value)).strip().lower())
    if len(needle) < 2:
        return None, None, None
    for para in doc.get("paragraphs", []):
        txt = para.get("text", "")
        norm_txt = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", txt).lower())
        if needle in norm_txt:
            for line in txt.splitlines():
                if needle in re.sub(r"\s+", " ", unicodedata.normalize("NFKC", line).lower()):
                    return para.get("paragraph_id"), para.get("locator"), line.strip()[:300]
            return para.get("paragraph_id"), para.get("locator"), txt.strip()[:300]
    return None, None, None


def _cell_from_fields(doc: dict, spec: dict) -> dict | None:
    fields = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
    wanted = [spec.get("name", "")] + list(spec.get("aliases") or [])
    for w in wanted:
        for k, v in fields.items():
            if _norm(str(k)) == _norm(str(w)):
                pid = None
                locator = f"structured field {k}"
                quote = None
                val = v
                if isinstance(v, dict) and "value" in v:
                    val = v.get("value")
                    pid = v.get("paragraph_id")
                    locator = v.get("locator") or locator
                    quote = v.get("quote")
                if _is_missing_value(val):
                    continue
                if pid is None:
                    matched_pid, matched_loc, matched_quote = _find_paragraph_for_value(doc, val)
                    if matched_pid is not None:
                        pid = matched_pid
                        locator = matched_loc or locator
                        quote = quote or matched_quote
                return {
                    "value": val,
                    "paragraph_id": pid,
                    "locator": locator,
                    "quote": quote,
                    "status": "reported",
                    "source_document_id": doc["document_id"],
                }
    return None


def _label_patterns(spec: dict) -> list[str]:
    labels = [spec.get("name", "")] + list(spec.get("aliases") or [])
    # Add stable semantic labels for the common field names.
    aliases = {
        "study_object": ["study object", "研究对象", "研究对象与体系", "target system"],
        "data_source": ["data source", "数据来源", "dataset", "数据集"],
        "method": ["method", "方法", "model", "模型", "methodology"],
        "conditions": ["conditions", "实验条件", "condition", "reaction conditions", "experimental conditions"],
        "metric": ["metric", "评价指标", "指标", "evaluation metric"],
        "units": ["units", "单位", "unit"],
        "conclusion": ["conclusion", "主要结论", "结论", "main finding", "findings"],
        "limitations": ["limitations", "局限性", "limitation", "limits"],
        "task": ["task", "任务", "research task", "研究问题"],
        "material": ["material", "材料", "catalyst", "催化剂"],
        "pollutant": ["pollutant", "污染物", "target pollutant", "dye", "染料"],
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


def _clean_extracted_value(raw: str) -> str:
    val = raw.strip().strip("|").strip()
    if len(val) >= 4 and val.startswith("**") and val.endswith("**"):
        val = val[2:-2].strip()
    elif len(val) >= 4 and val.startswith("__") and val.endswith("__"):
        val = val[2:-2].strip()
    return val


def extract_cell(doc: dict, spec: dict) -> dict:
    hit = _cell_from_fields(doc, spec)
    if hit:
        return hit
    labels = _label_patterns(spec)
    for para in doc.get("paragraphs", []):
        text = para.get("text", "")
        for line in text.splitlines():
            for label in labels:
                # label followed by colon/equals/table pipe, allowing Markdown emphasis around label
                pat = re.compile(
                    r"(?i)(?:^|[\s|;；]|[-*+]\s+|\d+[.)]\s+)(?:\*\*|__|\*|`)*"
                    + re.escape(label)
                    + r"(?:(?::|：)\s*(?:\*\*|__|\*|`)+|(?:\*\*|__|\*|`)*\s*(?::|：|=|\|))\s*(?:\*\*|__|\*|`)*([^\n|]{1,300})"
                )
                m = pat.search(line)
                if m:
                    value = _clean_extracted_value(m.group(1))
                    if not _is_missing_value(value):
                        return {
                            "value": value,
                            "paragraph_id": para.get("paragraph_id"),
                            "locator": para.get("locator"),
                            "quote": line.strip()[:300],
                            "status": "reported",
                            "source_document_id": doc["document_id"],
                        }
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
    if cell["status"] != "reported":
        for k, v in (doc.get("fields") or {}).items():
            if _norm(str(k)) in {_norm(x) for x in [dim] + DIMENSION_ALIASES.get(dim.lower(), [])}:
                val = v.get("value") if isinstance(v, dict) and "value" in v else v
                if _is_missing_value(val):
                    continue
                return {
                    "value": val,
                    "paragraph_id": v.get("paragraph_id") if isinstance(v, dict) else None,
                    "locator": (v.get("locator") if isinstance(v, dict) else None) or f"structured field {k}",
                    "quote": v.get("quote") if isinstance(v, dict) else None,
                    "status": "reported",
                    "source_document_id": doc["document_id"],
                }
    return cell


_UNIT_CANON = {
    "percent": "%",
    "percentage": "%",
    "pct": "%",
    "celsius": "°c",
    "deg c": "°c",
    "degc": "°c",
    "hr": "h",
    "hrs": "h",
    "hour": "h",
    "hours": "h",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "min": "min",
    "mins": "min",
    "minute": "min",
    "minutes": "min",
}


def _dimv(v, dim: str = "") -> str:
    if v is None:
        return ""
    s = unicodedata.normalize("NFKC", str(v)).strip().lower()
    s = s.replace("\u03bc", "u").replace("\u00b5", "u")
    s = re.sub(r"\s+", " ", s)
    if dim.lower() in ("units", "unit"):
        s = _UNIT_CANON.get(s, s)
    return s


def _extract_quantities(text: str) -> list[tuple[float, str]]:
    out = []
    for m in re.finditer(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(%|mg/l|mmol/l|umol/l|ug/l|ppm|ppb|min|h|s|°c|c|k|atm|bar)?", text.lower()):
        try:
            out.append((float(m.group(1)), m.group(2) or ""))
        except ValueError:
            pass
    return out


def _direction_cue(text: str) -> str:
    low = unicodedata.normalize("NFKC", text).lower()
    pos = bool(re.search(r"\b(increase[ds]?|improv(?:e|ed|es|ing)|higher|enhance[ds]?|effective|outperform|positive)\b|提高|提升|优于|有效|增强", low))
    neg = bool(re.search(r"\b(decrease[ds]?|lower|reduc(?:e|ed|es)|ineffective|worse|no significant|failed|negative)\b|降低|下降|无效|未显著|差于", low))
    if pos and not neg:
        return "positive"
    if neg and not pos:
        return "negative"
    return "neutral_or_mixed"


def _assess_conclusion_pair(ca: dict, cb: dict, diffs: list[dict], context_diffs: list[dict], missing: list[dict]) -> dict:
    if ca["status"] != "reported" or cb["status"] != "reported":
        return {
            "status": "insufficient_information",
            "reason": "Conclusion is unreported in one or both documents.",
            "attribution_status": "not_applicable",
            "attributed_to": [],
            "unresolved_confounders": [m["dimension"] for m in missing],
        }
    va, vb = str(ca["value"]), str(cb["value"])
    na, nb = _dimv(va), _dimv(vb)
    qa, qb = _extract_quantities(va), _extract_quantities(vb)
    da, db = _direction_cue(va), _direction_cue(vb)
    divergent = False
    reason = "Reported conclusions match."
    if na == nb:
        divergent = False
    elif da != "neutral_or_mixed" and db != "neutral_or_mixed" and da != db:
        divergent = True
        reason = f"Conclusions point in opposing directions ({da} vs {db})."
    elif qa and qb and qa != qb:
        divergent = True
        reason = f"Conclusions report different quantitative values ({va} vs {vb})."
    elif na != nb:
        divergent = True
        reason = "Conclusions differ in wording or reported outcome."
    if not divergent:
        return {
            "status": "consistent",
            "reason": reason,
            "attribution_status": "aligned",
            "attributed_to": [d["dimension"] for d in diffs],
            "unresolved_confounders": [m["dimension"] for m in missing],
        }
    causes = [d["dimension"] for d in diffs] + [c["field"] for c in context_diffs]
    unresolved = [m["dimension"] for m in missing]
    if causes:
        attr_status = "attributed_to_condition_or_method_differences"
        attr_note = f"Divergence co-occurs with observed differences in: {', '.join(causes)}."
    else:
        attr_status = "unattributed_contradiction"
        attr_note = "Conclusions diverge without observed differences in reported comparability/context fields; check unreported confounders or primary sources."
    return {
        "status": "divergent_or_conflicting",
        "reason": f"{reason} {attr_note}",
        "attribution_status": attr_status,
        "attributed_to": causes,
        "unresolved_confounders": unresolved,
    }


def compare_documents(docs: list[dict], dimensions: list[str]) -> list[dict]:
    pair_results = []
    dim_set_lower = {d.lower() for d in dimensions}
    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            a, b = docs[i], docs[j]
            diffs, same, missing = [], [], []
            for dim in dimensions:
                ca, cb = _dimension_value(a, dim), _dimension_value(b, dim)
                if ca["status"] != "reported" or cb["status"] != "reported":
                    missing.append({
                        "dimension": dim,
                        "a": ca["value"],
                        "b": cb["value"],
                        "a_document_id": ca["source_document_id"],
                        "b_document_id": cb["source_document_id"],
                        "a_status": ca["status"],
                        "b_status": cb["status"],
                        "reason": "unreported in one or both documents",
                    })
                    continue
                if _dimv(ca["value"], dim) == _dimv(cb["value"], dim):
                    same.append({
                        "dimension": dim,
                        "value": ca["value"],
                        "a_value": ca["value"],
                        "b_value": cb["value"],
                        "a_source": ca["source_document_id"],
                        "b_source": cb["source_document_id"],
                        "a_paragraph_id": ca.get("paragraph_id"),
                        "b_paragraph_id": cb.get("paragraph_id"),
                        "a_locator": ca.get("locator"),
                        "b_locator": cb.get("locator"),
                        "a_quote": ca.get("quote"),
                        "b_quote": cb.get("quote"),
                    })
                else:
                    diffs.append({
                        "dimension": dim,
                        "a": ca["value"],
                        "b": cb["value"],
                        "a_source": ca["source_document_id"],
                        "b_source": cb["source_document_id"],
                        "a_paragraph_id": ca.get("paragraph_id"),
                        "b_paragraph_id": cb.get("paragraph_id"),
                        "a_locator": ca.get("locator"),
                        "b_locator": cb.get("locator"),
                        "a_quote": ca.get("quote"),
                        "b_quote": cb.get("quote"),
                    })
            # Also check data_source, method, and experimental conditions for context differences.
            context_diffs = []
            for ctx_field in ("data_source", "method", "conditions"):
                if ctx_field in dim_set_lower:
                    continue
                fa = extract_cell(a, {"name": ctx_field, "aliases": []})
                fb = extract_cell(b, {"name": ctx_field, "aliases": []})
                if fa["status"] == "reported" and fb["status"] == "reported" and _dimv(fa["value"]) != _dimv(fb["value"]):
                    context_diffs.append({
                        "field": ctx_field,
                        "a": fa["value"],
                        "b": fb["value"],
                        "a_source": fa["source_document_id"],
                        "b_source": fb["source_document_id"],
                        "a_paragraph_id": fa.get("paragraph_id"),
                        "b_paragraph_id": fb.get("paragraph_id"),
                        "a_locator": fa.get("locator"),
                        "b_locator": fb.get("locator"),
                        "a_quote": fa.get("quote"),
                        "b_quote": fb.get("quote"),
                    })
            same_lower = {x["dimension"].lower() for x in same}
            missing_lower = {x["dimension"].lower() for x in missing}
            required_task_ok = ("task" not in dim_set_lower) or ("task" in same_lower)
            core_metrics_ok = not (({"metric", "units"} & dim_set_lower) & missing_lower)
            min_match = min(3, len(dimensions)) if dimensions else 0
            if diffs:
                relation = "noncomparable"
            elif required_task_ok and core_metrics_ok and len(same) >= min_match and len(same) > 0:
                relation = "comparable_conditions_observed"
            else:
                relation = "insufficient_information"
            conc_a = extract_cell(a, {"name": "conclusion", "aliases": []})
            conc_b = extract_cell(b, {"name": "conclusion", "aliases": []})
            conc_check = _assess_conclusion_pair(conc_a, conc_b, diffs, context_diffs, missing)
            pair_results.append({
                "documents": [a["document_id"], b["document_id"]],
                "relation": relation,
                "matching_dimensions": same,
                "conflicting_dimensions": diffs,
                "unreported_dimensions": missing,
                "context_differences": context_diffs,
                "conclusion_consistency": {
                    **conc_check,
                    "a_conclusion": conc_a.get("value"),
                    "b_conclusion": conc_b.get("value"),
                    "a_paragraph_id": conc_a.get("paragraph_id"),
                    "b_paragraph_id": conc_b.get("paragraph_id"),
                    "a_quote": conc_a.get("quote"),
                    "b_quote": conc_b.get("quote"),
                },
                "note": "Do not pool or quantitatively synthesize across this pair unless conflicting and unreported dimensions are resolved." if relation != "comparable_conditions_observed" else "Observed dimensions match; verify remaining unreported dimensions and dataset boundaries before pooling.",
            })
    return pair_results


def extract_matrix(docs: list[dict], specs: list[dict]) -> list[dict]:
    matrix = []
    for d in docs:
        cells = {}
        for spec in specs:
            cells[spec["name"]] = extract_cell(d, spec)
        matrix.append({"document_id": d["document_id"], "source_document_id": d["document_id"], "title": d.get("title"), "cells": cells})
    return matrix


def build_report(workorder: dict, docs: list[dict], specs: list[dict], dimensions: list[str]) -> dict:
    matrix = extract_matrix(docs, specs)
    pairs = compare_documents(docs, dimensions)
    evidence = []
    seen_ev = set()
    for row in matrix:
        for field, cell in row["cells"].items():
            key = ("field", row["document_id"], field)
            seen_ev.add(key)
            evidence.append({
                "kind": "field",
                "document_id": row["document_id"],
                "source_document_id": row["document_id"],
                "field": field,
                "value": cell.get("value"),
                "paragraph_id": cell.get("paragraph_id"),
                "locator": cell.get("locator"),
                "quote": cell.get("quote"),
                "status": cell.get("status"),
            })
    unreported = [
        {"document_id": r["document_id"], "source_document_id": r["document_id"], "field": f, "kind": "field", "status": "unreported"}
        for r in matrix for f, c in r["cells"].items() if c["status"] != "reported"
    ]
    seen_unrep = {(u["document_id"], u["field"]) for u in unreported}
    for d in docs:
        for dim in dimensions:
            cell = _dimension_value(d, dim)
            if ("comparability_dimension", d["document_id"], dim) not in seen_ev:
                seen_ev.add(("comparability_dimension", d["document_id"], dim))
                evidence.append({
                    "kind": "comparability_dimension",
                    "document_id": d["document_id"],
                    "source_document_id": d["document_id"],
                    "field": dim,
                    "value": cell.get("value"),
                    "paragraph_id": cell.get("paragraph_id"),
                    "locator": cell.get("locator"),
                    "quote": cell.get("quote"),
                    "status": cell.get("status"),
                })
            if cell["status"] != "reported" and (d["document_id"], dim) not in seen_unrep:
                seen_unrep.add((d["document_id"], dim))
                unreported.append({
                    "document_id": d["document_id"],
                    "source_document_id": d["document_id"],
                    "field": dim,
                    "kind": "comparability_dimension",
                    "status": "unreported",
                })
    conflicts = []
    for p in pairs:
        for d in p["conflicting_dimensions"]:
            conflicts.append({
                "documents": p["documents"],
                "dimension": d["dimension"],
                "values": [d["a"], d["b"]],
                "sources": [d["a_source"], d["b_source"]],
                "paragraph_ids": [d.get("a_paragraph_id"), d.get("b_paragraph_id")],
                "locators": [d.get("a_locator"), d.get("b_locator")],
                "quotes": [d.get("a_quote"), d.get("b_quote")],
            })
    comparable_subgroups = []
    blocked_pairs = []
    for p in pairs:
        has_dataset_diff = any(c["field"] == "data_source" for c in p.get("context_differences", []))
        if p["relation"] == "comparable_conditions_observed" and not p["unreported_dimensions"] and not has_dataset_diff:
            comparable_subgroups.append(p["documents"])
        else:
            reasons = [d["dimension"] for d in p["conflicting_dimensions"]]
            if p["unreported_dimensions"]:
                reasons.append("unreported:" + ",".join(u["dimension"] for u in p["unreported_dimensions"]))
            if has_dataset_diff:
                reasons.append("distinct_data_source")
            blocked_pairs.append({"documents": p["documents"], "relation": p["relation"], "blockers": reasons})
    return {
        "workorder": {"task": workorder.get("task") or workorder.get("question") or workorder.get("research_question"), "fields": [s["name"] for s in specs], "comparability_dimensions": dimensions},
        "documents": [{"document_id": d["document_id"], "title": d.get("title"), "n_paragraphs": len(d.get("paragraphs", [])), "unreadable": bool(d.get("unreadable")), "warnings": d.get("warnings", [])} for d in docs],
        "field_definitions": [{"name": s.get("name"), "aliases": s.get("aliases", []), "definition": s.get("definition")} for s in specs],
        "comparison_matrix": matrix,
        "comparison_table": [{"document_id": r["document_id"], **{f: c.get("value") for f, c in r["cells"].items()}} for r in matrix],
        "comparability_pairs": pairs,
        "comparability_summary": {
            "comparable": sum(1 for p in pairs if p["relation"] == "comparable_conditions_observed"),
            "noncomparable": sum(1 for p in pairs if p["relation"] == "noncomparable"),
            "insufficient_information": sum(1 for p in pairs if p["relation"] == "insufficient_information"),
        },
        "conclusion_comparisons": [{"documents": p["documents"], **p["conclusion_consistency"]} for p in pairs],
        "conflicts": conflicts,
        "noncomparable_conditions": [p for p in pairs if p["relation"] == "noncomparable"],
        "unreported_conditions": unreported,
        "synthesis": {
            "performed": False,
            "comparable_subgroups": comparable_subgroups,
            "blocked_pairs": blocked_pairs,
            "reason": "No quantitative pooling performed: the skill reports comparability first and never pools noncomparable datasets, units, materials, pollutants or budgets.",
        },
        "evidence": evidence,
    }
