"""Schema-agnostic input discovery, multi-format parsing, glossary conflict detection,
structural segmentation, and reversible token masking for academic language editing.

Pure Python 3 stdlib-first (with optional pymupdf/pypdf/pdftotext fallback for PDFs).
Never fabricates missing files, text, or bibliographic/scientific data.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv
import io
import json
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
JP_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
CID_RE = re.compile(r"\(cid:\d+\)")

# Protected span patterns (order matters: longest / most specific first)
MATH_PATTERNS = [
    re.compile(r"\$\$[\s\S]+?\$\$"),
    re.compile(r"\\\[[\s\S]+?\\\]"),
    re.compile(r"\\\([\s\S]+?\\\)"),
    re.compile(r"(?<!\\)\$(?!\s)([^\n$]+?)(?<!\s)(?<!\\)\$"),
]

CIT_PATTERNS = [
    re.compile(r"\\cite[a-zA-Z*]*\s*(?:\[[^\]]*\]\s*)*\{[^}]+\}"),
    re.compile(r"\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]"),
    re.compile(
        r"\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?(?:;\s*[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?)*\)"
    ),
]

REF_PATTERNS = [
    re.compile(r"\\(?:eq)?ref\{[^}]+\}"),
    re.compile(r"\\label\{[^}]+\}"),
    re.compile(r"\b(?:Figs?|Figures?|Tables?|Tabs?|Eqs?|Equations?|Secs?|Sections?|S\d+)\.?\s*\(?\d+[A-Za-z]?(?:\s*[-–,]\s*\d+[A-Za-z]?)*\)?"),
    re.compile(r"(?:图|表|式|公式|第\s*[0-9一二三四五六七八九十]+\s*节)\s*\(?\d+[A-Za-z]?\)?"),
]

CODE_PATTERN = re.compile(r"`[^`\n]+`|\\texttt\{[^}]+\}")
URL_PATTERN = re.compile(r"https?://[^\s\)\]>\"']+")

# Abbreviations (case-insensitive) or single uppercase initial (case-sensitive) that should NOT trigger sentence split
ABBREV_END_RE = re.compile(
    r"(?:(?i:\b(?:Fig|Figs|Eq|Eqs|Tab|Table|Sec|Ref|Refs|Vol|No|Dr|Prof|Mr|Ms|vs|approx|ca|e\.g|i\.e|etc|al))|\b[A-Z])\.$"
)

ACRONYM_DEF_RE = re.compile(r"([A-Za-z][A-Za-z0-9\-/\s]{3,65}?)\s*\(([A-Z][A-Z0-9\-]{1,11})\)")
BARE_ACRONYM_RE = re.compile(r"\b([A-Z]{2,}[A-Z0-9\-]{0,8})\b")
COMMON_UPPER_IGNORE = {
    "AI", "ML", "DL", "NLP", "LLM", "LLMS", "DNA", "RNA", "PCR", "MRI", "CT",
    "CPU", "GPU", "API", "URL", "PDF", "CSV", "JSON", "XML", "HTML", "UTF",
    "USA", "UK", "EU", "CN", "EN", "ZH", "II", "III", "IV", "VI", "VII", "VIII",
    "IX", "XI", "XII", "SD", "SE", "CI", "OR", "HR", "RR", "IQ", "PH", "UV",
    "IR", "NMR", "XRD", "SEM", "TEM", "XPS", "FTIR", "AUC", "ROC", "RMSE", "MAE",
    "ANOVA", "ELISA", "QPCR", "RT", "FIG", "EQ", "TAB", "SEC", "DOI", "PMID",
    "ARXIV", "IEEE", "ACM", "NSFC", "NIH", "NSF", "WHO", "FDA",
}


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def has_japanese(text: str) -> bool:
    return bool(JP_RE.search(text or ""))


def detect_language(text: str) -> str:
    if not text or not text.strip():
        return "unknown"
    cjk_cnt = len(CJK_RE.findall(text))
    latin_cnt = len(re.findall(r"[A-Za-z]", text))
    jp_cnt = len(JP_RE.findall(text))
    if jp_cnt > 3 and (cjk_cnt > 0 or latin_cnt > 0):
        return "mixed_cjk_jp_en"
    if cjk_cnt > 10 and latin_cnt > 30:
        ratio = cjk_cnt / max(1, cjk_cnt + latin_cnt)
        if 0.12 <= ratio <= 0.85:
            return "bilingual_zh_en"
    if cjk_cnt > latin_cnt:
        return "zh"
    if latin_cnt > 0:
        return "en"
    return "unknown"


def read_text_safe(path: Path) -> Tuple[str, List[str]]:
    """Read text or extract from .docx/.pdf safely with honest degradation warnings."""
    warnings: List[str] = []
    if not path.exists():
        return "", [f"MISSING_FILE: {path}"]
    suffix = path.suffix.lower()

    if suffix == ".docx":
        return _read_docx_stdlib(path)
    if suffix == ".pdf":
        return _read_pdf_safe(path)

    try:
        raw = path.read_bytes()
    except OSError as exc:
        return "", [f"UNREADABLE_INPUT: failed reading {path.name}: {exc}"]

    if not raw:
        return "", [f"EMPTY_INPUT: {path.name} is 0 bytes"]

    if b"\x00" in raw[:4096]:
        return "", [f"UNREADABLE_INPUT: binary NUL bytes detected in {path.name}"]

    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc not in ("utf-8-sig", "utf-8"):
                warnings.append(f"ENCODING_FALLBACK: decoded {path.name} with {enc}")
            if "\ufffd" in text:
                warnings.append(f"ENCODING_REPLACEMENT: U+FFFD replacement chars present in {path.name}")
            if CID_RE.search(text):
                warnings.append(f"GARBLED_CID_TOKENS: (cid:...) artifacts detected in {path.name}")
            return text, warnings
        except UnicodeDecodeError:
            continue

    text = raw.decode("utf-8", errors="replace")
    warnings.append(f"ENCODING_LOSSY: decoded {path.name} with errors='replace'")
    return text, warnings


def _read_docx_stdlib(path: Path) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", [f"UNREADABLE_INPUT: {path.name} missing word/document.xml"]
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        lines: List[str] = []
        body = root.find("w:body", ns)
        if body is None:
            return "", [f"EMPTY_INPUT: {path.name} has empty body"]
        for child in body:
            tag = child.tag.split("}")[-1]
            if tag == "p":
                txt = "".join(t.text or "" for t in child.findall(".//w:t", ns)).strip()
                if txt:
                    lines.append(txt)
            elif tag == "tbl":
                for row in child.findall(".//w:tr", ns):
                    cells = []
                    for tc in row.findall("./w:tc", ns):
                        c_txt = " ".join(
                            "".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
                            for p in tc.findall(".//w:p", ns)
                        ).strip()
                        cells.append(c_txt)
                    if any(cells):
                        lines.append("| " + " | ".join(cells) + " |")
        text = "\n\n".join(lines)
        if not text.strip():
            warnings.append(f"EMPTY_INPUT: {path.name} extracted 0 characters")
        return text, warnings
    except Exception as exc:
        return "", [f"UNREADABLE_INPUT: failed to parse docx {path.name}: {exc}"]


def _read_pdf_safe(path: Path) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    # Tier 1: PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        pages = [page.get_text("text") for page in doc]
        text = "\n\n".join(p.strip() for p in pages if p and p.strip())
        if text.strip():
            if CID_RE.search(text):
                warnings.append(f"GARBLED_CID_TOKENS: (cid:...) detected in PDF {path.name}")
            return text, warnings
    except Exception:
        pass

    # Tier 2: pypdf
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
        text = "\n\n".join(p for p in pages if p)
        if text.strip():
            return text, warnings
    except Exception:
        pass

    # Tier 3: pdftotext CLI
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout, warnings
        except Exception:
            pass

    return "", [f"UNREADABLE_INPUT: PDF {path.name} yielded no extractable text layer (OCR or text source required)"]


def parse_output_contract(case_data: Dict[str, Any]) -> Dict[str, Any]:
    """Schema-agnostic parser for Harbor case.json output_contract."""
    raw = (
        case_data.get("output_contract")
        or case_data.get("contract")
        or (case_data.get("evaluation") or {}).get("output_contract")
        or case_data.get("schema")
        or {}
    )
    required_fields: List[str] = []
    required_files: List[str] = []
    field_schemas: Dict[str, Any] = {}

    def _add_field(name: str) -> None:
        n = str(name).strip()
        if n and n not in required_fields:
            required_fields.append(n)

    def _add_file(name: str) -> None:
        n = str(name).strip()
        if n and n not in required_files:
            required_files.append(n)

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                if "." in item and "/" in item or item.endswith((".json", ".md", ".txt", ".tex", ".csv", ".docx", ".pdf")):
                    _add_file(item)
                else:
                    _add_field(item)
            elif isinstance(item, dict) and item.get("name"):
                _add_field(item["name"])
    elif isinstance(raw, dict):
        # Explicit lists
        for key in ("required_fields", "fields", "required"):
            val = raw.get(key)
            if isinstance(val, list):
                for f in val:
                    _add_field(f)
        for key in ("required_files", "files", "artifacts"):
            val = raw.get(key)
            if isinstance(val, list):
                for f in val:
                    if isinstance(f, str):
                        _add_file(f)
                    elif isinstance(f, dict) and f.get("path"):
                        _add_file(f["path"])
                    elif isinstance(f, dict) and f.get("name"):
                        _add_file(f["name"])
            elif isinstance(val, dict):
                for fname in val.keys():
                    _add_file(fname)

        # JSON Schema properties
        props = raw.get("properties")
        if isinstance(props, dict):
            for k, v in props.items():
                field_schemas[str(k)] = v
                if not raw.get("required"):
                    _add_field(k)

        # Direct dict mapping (ignoring meta keys)
        meta_keys = {
            "type", "properties", "required", "required_fields", "fields",
            "required_files", "files", "artifacts", "description", "title",
            "$schema", "additionalProperties", "format", "notes",
        }
        for k, v in raw.items():
            if k in meta_keys:
                continue
            field_schemas[str(k)] = v
            _add_field(k)

    return {
        "required_fields": required_fields,
        "required_files": required_files,
        "field_schemas": field_schemas,
        "raw_contract": raw,
    }


def detect_register_and_scope(case_data: Dict[str, Any], task_md: str) -> Dict[str, Any]:
    """Detect target academic register/genre, language, and editing scope."""
    explicit_reg = str(
        case_data.get("register")
        or case_data.get("genre")
        or case_data.get("document_type")
        or case_data.get("style")
        or case_data.get("venue_type")
        or ""
    ).strip().lower()

    combined = " ".join([
        explicit_reg,
        str(case_data.get("venue") or ""),
        str(case_data.get("audience") or ""),
        str(case_data.get("instructions") or ""),
        str(case_data.get("task") or ""),
        task_md or "",
    ]).lower()

    reg_map = [
        ("rebuttal", ("rebuttal", "response to reviewer", "reviewer response", "审稿回复", "返修", "修回")),
        ("grant_proposal", ("grant", "proposal", "nsfc", "nih ", "nsf ", "基金", "标书", "项目申请")),
        ("thesis", ("thesis", "dissertation", "学位论文", "硕士论文", "博士论文")),
        ("abstract", ("abstract only", "structured abstract", "英文摘要", "中文摘要", "润色摘要")),
        ("journal_article", ("journal", "manuscript", "paper", "nature", "science", "ieee", "springer", "elsevier", "期刊论文", "论文正文", "引言", "方法")),
    ]

    detected_reg = ""
    if explicit_reg in {"journal_article", "grant_proposal", "rebuttal", "thesis", "abstract"}:
        detected_reg = explicit_reg
    else:
        for reg_key, hints in reg_map:
            if any(h in combined for h in hints):
                detected_reg = reg_key
                break

    if detected_reg:
        register = detected_reg
        register_status = "specified"
    else:
        register = "journal_article"
        register_status = "unspecified"

    target_lang = str(
        case_data.get("target_language")
        or case_data.get("language")
        or ""
    ).strip().lower()
    if not target_lang:
        if any(k in combined for k in ("中译英", "translate to english", "into english", "english polishing", "英文润色")):
            target_lang = "en"
        elif any(k in combined for k in ("中文润色", "chinese polishing", "改写为规范中文")):
            target_lang = "zh"
        elif any(k in combined for k in ("bilingual", "双语", "中英对照")):
            target_lang = "bilingual"
        else:
            target_lang = "auto"

    minimal_edit = True
    if any(k in combined for k in ("rewrite heavily", "restructure freely", "深度改写")):
        minimal_edit = False

    return {
        "register": register,
        "register_status": register_status,
        "target_language": target_lang,
        "minimal_edit_mode": minimal_edit,
        "venue": str(case_data.get("venue") or ""),
        "audience": str(case_data.get("audience") or ""),
    }


def _extract_embedded_text(case_data: Dict[str, Any]) -> Tuple[Optional[str], str]:
    """Check if manuscript text is directly embedded inside case.json."""
    for key in (
        "manuscript", "manuscript_text", "source_text", "draft", "draft_text",
        "text", "content", "input_text", "document", "passage", "abstract",
    ):
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            return val, f"case.json#{key}"
        if isinstance(val, list) and val:
            parts = []
            for item in val:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    parts.append(str(item.get("text") or item.get("content") or item.get("body") or ""))
            joined = "\n\n".join(p for p in parts if p.strip())
            if joined.strip():
                return joined, f"case.json#{key}"
        if isinstance(val, dict):
            sub_txt = val.get("text") or val.get("content") or val.get("body")
            if isinstance(sub_txt, str) and sub_txt.strip():
                return sub_txt, f"case.json#{key}"

    sections = case_data.get("sections") or case_data.get("paragraphs")
    if isinstance(sections, list) and sections:
        parts = []
        for idx, sec in enumerate(sections, 1):
            if isinstance(sec, str) and sec.strip():
                parts.append(sec.strip())
            elif isinstance(sec, dict):
                heading = str(sec.get("title") or sec.get("heading") or sec.get("section") or "").strip()
                body = str(sec.get("text") or sec.get("content") or sec.get("body") or "").strip()
                if heading:
                    parts.append(f"## {heading}")
                if body:
                    parts.append(body)
        joined = "\n\n".join(parts)
        if joined.strip():
            return joined, "case.json#sections"
    elif isinstance(sections, dict) and sections:
        parts = []
        for k, v in sections.items():
            if isinstance(v, str) and v.strip():
                parts.append(f"## {k}\n\n{v.strip()}")
        if parts:
            return "\n\n".join(parts), "case.json#sections"

    inp = case_data.get("input")
    if isinstance(inp, dict):
        for key in ("text", "manuscript", "content", "draft"):
            if isinstance(inp.get(key), str) and inp[key].strip():
                return inp[key], f"case.json#input.{key}"
    elif isinstance(inp, str) and inp.strip():
        return inp, "case.json#input"

    return None, ""


def _parse_glossary_entries_from_obj(obj: Any, origin: str, priority: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    if isinstance(obj, dict):
        # Could be {"terms": [...]} or {"source_term": "target_term"} or {"source_term": {"target": ...}}
        if any(k in obj for k in ("terms", "glossary", "entries", "items")) and isinstance(
            obj.get("terms") or obj.get("glossary") or obj.get("entries") or obj.get("items"), list
        ):
            lst = obj.get("terms") or obj.get("glossary") or obj.get("entries") or obj.get("items")
            return _parse_glossary_entries_from_obj(lst, origin, priority)
        for k, v in obj.items():
            if isinstance(v, str) and v.strip():
                entries.append({
                    "source_term": str(k).strip(),
                    "target_term": v.strip(),
                    "forbidden_variants": [],
                    "priority": priority,
                    "source_origin": origin,
                    "notes": "",
                })
            elif isinstance(v, dict):
                tgt = str(v.get("target") or v.get("target_term") or v.get("preferred") or v.get("translation") or "").strip()
                forb = v.get("forbidden") or v.get("forbidden_variants") or v.get("avoid") or []
                if isinstance(forb, str):
                    forb = [x.strip() for x in re.split(r"[;,|、]", forb) if x.strip()]
                if tgt or forb:
                    entries.append({
                        "source_term": str(v.get("source") or v.get("source_term") or v.get("term") or k).strip(),
                        "target_term": tgt,
                        "forbidden_variants": [str(x).strip() for x in forb if str(x).strip()],
                        "priority": priority,
                        "source_origin": origin,
                        "notes": str(v.get("notes") or v.get("rationale") or "").strip(),
                    })
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict):
                src = str(
                    item.get("source_term")
                    or item.get("source")
                    or item.get("term")
                    or item.get("en")
                    or item.get("preferred")
                    or ""
                ).strip()
                tgt = str(
                    item.get("target_term")
                    or item.get("target")
                    or item.get("preferred")
                    or item.get("translation")
                    or item.get("zh")
                    or item.get("canonical")
                    or ""
                ).strip()
                if not src and tgt:
                    src = tgt
                forb = item.get("forbidden_variants") or item.get("forbidden") or item.get("avoid") or item.get("variants") or []
                if isinstance(forb, str):
                    forb = [x.strip() for x in re.split(r"[;,|、]", forb) if x.strip()]
                if src:
                    entries.append({
                        "source_term": src,
                        "target_term": tgt or src,
                        "forbidden_variants": [str(x).strip() for x in forb if str(x).strip()],
                        "priority": priority,
                        "source_origin": origin,
                        "notes": str(item.get("notes") or item.get("rationale") or "").strip(),
                    })
    return entries


def parse_glossaries(
    case_data: Dict[str, Any],
    task_md: str,
    glossary_files: List[Path],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """Parse glossaries from case.json, external files, and task.md, detecting conflicts."""
    raw_entries: List[Dict[str, Any]] = []
    warnings: List[str] = []

    # 1. From case.json
    for key in ("glossary", "terminology", "terms", "term_table", "locked_terms"):
        if key in case_data and case_data[key]:
            raw_entries.extend(_parse_glossary_entries_from_obj(case_data[key], f"case.json#{key}", "case"))
    if isinstance(case_data.get("style_guide"), dict) and case_data["style_guide"].get("glossary"):
        raw_entries.extend(
            _parse_glossary_entries_from_obj(case_data["style_guide"]["glossary"], "case.json#style_guide.glossary", "case")
        )

    # 2. From external glossary files
    for gf in glossary_files:
        txt, warns = read_text_safe(gf)
        warnings.extend(warns)
        if not txt.strip():
            continue
        suf = gf.suffix.lower()
        if suf == ".json":
            try:
                raw_entries.extend(_parse_glossary_entries_from_obj(json.loads(txt), gf.name, "file"))
            except Exception as exc:
                warnings.append(f"GLOSSARY_PARSE_ERROR: {gf.name}: {exc}")
        elif suf == ".csv":
            try:
                reader = csv.DictReader(io.StringIO(txt))
                for row in reader:
                    norm_row = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
                    src = norm_row.get("source") or norm_row.get("source_term") or norm_row.get("term") or norm_row.get("en") or ""
                    tgt = norm_row.get("target") or norm_row.get("target_term") or norm_row.get("preferred") or norm_row.get("zh") or src
                    forb_raw = norm_row.get("forbidden") or norm_row.get("forbidden_variants") or norm_row.get("avoid") or ""
                    forb = [x.strip() for x in re.split(r"[;|、,]", forb_raw) if x.strip()]
                    if src:
                        raw_entries.append({
                            "source_term": src,
                            "target_term": tgt,
                            "forbidden_variants": forb,
                            "priority": "file",
                            "source_origin": gf.name,
                            "notes": norm_row.get("notes", ""),
                        })
            except Exception as exc:
                warnings.append(f"GLOSSARY_PARSE_ERROR: {gf.name}: {exc}")
        else:
            raw_entries.extend(_parse_markdown_glossary_lines(txt, gf.name, "file"))

    # 3. From task.md markdown tables or bullet arrows
    if task_md:
        raw_entries.extend(_parse_markdown_glossary_lines(task_md, "task.md", "task"))

    # Merge & detect conflicts
    by_key: Dict[str, List[Dict[str, Any]]] = {}
    for e in raw_entries:
        src = e["source_term"].strip()
        if not src:
            continue
        by_key.setdefault(src.lower(), []).append(e)

    merged: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    prio_rank = {"case": 3, "file": 2, "task": 1, "mined": 0}

    for norm_src, group in by_key.items():
        distinct_targets = []
        seen_t = set()
        for g in group:
            t_norm = g["target_term"].strip()
            if t_norm and t_norm.lower() not in seen_t:
                seen_t.add(t_norm.lower())
                distinct_targets.append((t_norm, g["source_origin"], g["priority"]))

        # Sort group by priority descending
        group_sorted = sorted(group, key=lambda x: prio_rank.get(x["priority"], 0), reverse=True)
        chosen = dict(group_sorted[0])
        all_forb = []
        for g in group_sorted:
            for fv in g.get("forbidden_variants", []):
                if fv not in all_forb and fv.lower() != chosen["target_term"].lower():
                    all_forb.append(fv)
        chosen["forbidden_variants"] = all_forb

        if len(distinct_targets) > 1:
            chosen["conflict"] = True
            chosen["conflicting_candidates"] = [
                {"target_term": t, "origin": o, "priority": p} for t, o, p in distinct_targets
            ]
            conflicts.append({
                "code": "GLOSSARY_CONFLICT",
                "source_term": chosen["source_term"],
                "candidates": chosen["conflicting_candidates"],
                "default_selected": chosen["target_term"],
                "message": f"Conflicting glossary targets for '{chosen['source_term']}': {[t for t, _, _ in distinct_targets]}",
            })
        else:
            chosen["conflict"] = False
        merged.append(chosen)

    return merged, conflicts, warnings


def _parse_markdown_glossary_lines(text: str, origin: str, priority: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|") and "---" not in s:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 2:
                h0 = cells[0].lower()
                if h0 in ("term", "source", "source_term", "英文", "原文", "术语", "原词"):
                    continue
                if cells[0] and cells[1]:
                    forb = []
                    if len(cells) >= 3 and cells[2]:
                        forb = [x.strip() for x in re.split(r"[;,|、]", cells[2]) if x.strip()]
                    entries.append({
                        "source_term": cells[0],
                        "target_term": cells[1],
                        "forbidden_variants": forb,
                        "priority": priority,
                        "source_origin": origin,
                        "notes": cells[3] if len(cells) >= 4 else "",
                    })
        else:
            m = re.match(r"^(?:[-*]\s*)?`?([^`:\->=]{2,50})`?\s*(?:->|=>|→)\s*([^\n(;]+)(?:\(([^)]+)\))?$", s)
            if m:
                src = m.group(1).strip()
                tgt = m.group(2).strip()
                if src and tgt and len(src.split()) <= 6:
                    entries.append({
                        "source_term": src,
                        "target_term": tgt,
                        "forbidden_variants": [],
                        "priority": priority,
                        "source_origin": origin,
                        "notes": (m.group(3) or "").strip(),
                    })
    return entries


def discover_inputs(input_dir: Path, explicit_manuscript: Optional[Path] = None) -> Dict[str, Any]:
    """Discover and inspect case.json, task.md, manuscript source(s), and glossaries."""
    warnings: List[str] = []
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"

    case_data: Dict[str, Any] = {}
    if case_path.exists():
        raw_c, w_c = read_text_safe(case_path)
        warnings.extend(w_c)
        if raw_c.strip():
            try:
                loaded = json.loads(raw_c)
                if isinstance(loaded, dict):
                    case_data = loaded
                else:
                    warnings.append("MALFORMED_CASE_JSON: root is not a JSON object")
            except Exception as exc:
                warnings.append(f"MALFORMED_CASE_JSON: {exc}")
    else:
        warnings.append("MISSING_CASE_JSON: /input/case.json not found; using defaults")

    task_md = ""
    if task_path.exists():
        task_md, w_t = read_text_safe(task_path)
        warnings.extend(w_t)

    case_id = str(case_data.get("case_id") or case_data.get("id") or case_data.get("task_id") or input_dir.name or "unknown_case")
    contract = parse_output_contract(case_data)
    reg_info = detect_register_and_scope(case_data, task_md)

    # Scan files in input_dir
    all_files: List[Path] = []
    if input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if p.is_file() and not p.name.startswith("."):
                all_files.append(p)

    glossary_files: List[Path] = []
    candidate_manuscripts: List[Path] = []

    # Check explicit paths in case.json
    explicit_paths: List[Path] = []
    for k in ("manuscript_path", "input_file", "source_file", "file", "document_path"):
        val = case_data.get(k)
        if isinstance(val, str) and val.strip():
            p = Path(val) if Path(val).is_absolute() else (input_dir / val)
            if p.exists() and p.is_file():
                explicit_paths.append(p)
    for k in ("input_files", "files", "materials", "documents"):
        val = case_data.get(k)
        if isinstance(val, list):
            for item in val:
                rel = item.get("path") if isinstance(item, dict) else (item if isinstance(item, str) else "")
                if rel:
                    p = Path(rel) if Path(rel).is_absolute() else (input_dir / rel)
                    if p.exists() and p.is_file():
                        explicit_paths.append(p)

    for k in ("glossary_path", "glossary_file", "terminology_file"):
        val = case_data.get(k)
        if isinstance(val, str) and val.strip():
            p = Path(val) if Path(val).is_absolute() else (input_dir / val)
            if p.exists() and p.is_file() and p not in glossary_files:
                glossary_files.append(p)

    for p in all_files:
        if p.name in ("case.json", "task.md"):
            continue
        low = p.name.lower()
        if any(tok in low for tok in ("glossary", "terminology", "term_table", "vocab", "术语")):
            if p not in glossary_files:
                glossary_files.append(p)
        elif p.suffix.lower() in (".md", ".txt", ".tex", ".docx", ".pdf", ".json", ".csv"):
            candidate_manuscripts.append(p)

    # Order manuscript candidates: explicit_manuscript > explicit_paths > non-glossary files
    manuscript_text = ""
    manuscript_source = ""
    source_format = "txt"
    sources_used: List[Dict[str, Any]] = []

    ordered_ms: List[Path] = []
    if explicit_manuscript is not None:
        ordered_ms.append(explicit_manuscript)
    for p in explicit_paths:
        if p not in ordered_ms and p not in glossary_files and p.name not in ("case.json", "task.md"):
            ordered_ms.append(p)
    for p in candidate_manuscripts:
        if p not in ordered_ms and p not in glossary_files:
            ordered_ms.append(p)

    if ordered_ms:
        primary = ordered_ms[0]
        raw_txt, w_ms = read_text_safe(primary)
        warnings.extend(w_ms)
        if primary.suffix.lower() == ".json" and raw_txt.strip():
            try:
                j_obj = json.loads(raw_txt)
                if isinstance(j_obj, dict):
                    emb, emb_src = _extract_embedded_text(j_obj)
                    manuscript_text = emb if emb is not None else raw_txt
                    manuscript_source = f"{primary.name}" + (f"#{emb_src.split('#',1)[1]}" if emb else "")
                else:
                    manuscript_text = raw_txt
                    manuscript_source = primary.name
            except Exception:
                manuscript_text = raw_txt
                manuscript_source = primary.name
        else:
            manuscript_text = raw_txt
            manuscript_source = primary.name
        source_format = primary.suffix.lower().lstrip(".") or "txt"
        sources_used.append({"source": manuscript_source, "role": "primary_manuscript", "chars": len(manuscript_text)})
    else:
        emb, emb_src = _extract_embedded_text(case_data)
        if emb is not None:
            manuscript_text = emb
            manuscript_source = emb_src
            source_format = "tex" if ("\\begin{" in emb or "\\cite{" in emb) else "md"
            sources_used.append({"source": emb_src, "role": "embedded_manuscript", "chars": len(manuscript_text)})

    if not manuscript_text.strip():
        warnings.append("EMPTY_INPUT: no readable manuscript text discovered in /input/")

    for gf in glossary_files:
        sources_used.append({"source": gf.name, "role": "glossary"})
    if case_path.exists():
        sources_used.append({"source": "case.json", "role": "task_contract"})
    if task_path.exists():
        sources_used.append({"source": "task.md", "role": "task_instructions"})

    glossary, glossary_conflicts, g_warns = parse_glossaries(case_data, task_md, glossary_files)
    warnings.extend(g_warns)

    # Check source truncation hints
    if manuscript_text and re.search(r"(\[\s*truncated\s*\]|\[内容截断\]|…\s*$)", manuscript_text, re.IGNORECASE):
        warnings.append("SOURCE_TRUNCATED: manuscript text contains explicit truncation marker")

    return {
        "case_id": case_id,
        "case_data": case_data,
        "task_md": task_md,
        "output_contract": contract,
        "register_info": reg_info,
        "manuscript_text": manuscript_text,
        "manuscript_source": manuscript_source,
        "source_format": source_format,
        "detected_language": detect_language(manuscript_text),
        "glossary": glossary,
        "glossary_conflicts": glossary_conflicts,
        "sources_used": sources_used,
        "warnings": list(dict.fromkeys(warnings)),
    }


def _mask_sentence_spans(text: str) -> Tuple[str, Dict[str, str]]:
    """Mask protected formulas, citations, cross-references, code, and URLs deterministically."""
    mask_map: Dict[str, str] = {}
    counters = {"MATH": 0, "CIT": 0, "REF": 0, "CODE": 0, "URL": 0}
    working = text

    def _replace(pattern: re.Pattern[str], kind: str, src: str) -> str:
        def _sub(m: re.Match[str]) -> str:
            counters[kind] += 1
            tok = f"⟦{kind}_{counters[kind]:03d}⟧"
            mask_map[tok] = m.group(0)
            return tok

        return pattern.sub(_sub, src)

    working = _replace(URL_PATTERN, "URL", working)
    working = _replace(CODE_PATTERN, "CODE", working)
    for pat in MATH_PATTERNS:
        working = _replace(pat, "MATH", working)
    for pat in CIT_PATTERNS:
        working = _replace(pat, "CIT", working)
    for pat in REF_PATTERNS:
        working = _replace(pat, "REF", working)

    return working, mask_map


def restore_masks(text: str, mask_map: Dict[str, str]) -> Tuple[str, List[str]]:
    """Restore ⟦KIND_xxx⟧ tokens back to exact original spans and detect leaks."""
    out = text
    for tok, orig in mask_map.items():
        if tok in out:
            out = out.replace(tok, orig)
    leaked = re.findall(r"⟦[A-Z]+_\d{3}⟧", out)
    return out, leaked


def split_sentences(paragraph: str) -> List[str]:
    """Split a prose paragraph into sentences while protecting abbreviations, decimals, and math."""
    s = paragraph.strip()
    if not s:
        return []

    # Temporarily protect masked tokens & decimals during splitting
    masked, mmap = _mask_sentence_spans(s)
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", masked)

    units: List[str] = []
    buf: List[str] = []
    i = 0
    n = len(protected)
    while i < n:
        ch = protected[i]
        buf.append(ch)
        if ch in ("。", "！", "？"):
            # Consume closing quotes/parens if right after
            while i + 1 < n and protected[i + 1] in ('"', "'", "”", "’", ")", "）"):
                i += 1
                buf.append(protected[i])
            units.append("".join(buf).strip())
            buf = []
        elif ch in (".", "!", "?") and (i + 1 == n or protected[i + 1].isspace() or protected[i + 1] in ('"', "'", ")", "]", "”")):
            cur = "".join(buf)
            if ch == "." and ABBREV_END_RE.search(cur):
                i += 1
                continue
            while i + 1 < n and protected[i + 1] in ('"', "'", "”", "’", ")", "）"):
                i += 1
                buf.append(protected[i])
            units.append("".join(buf).strip())
            buf = []
        i += 1

    tail = "".join(buf).strip()
    if tail:
        units.append(tail)

    restored_units: List[str] = []
    for u in units:
        u_clean = u.replace("<DOT>", ".")
        u_restored, _ = restore_masks(u_clean, mmap)
        if u_restored.strip():
            restored_units.append(u_restored.strip())
    return restored_units


def segment_manuscript(text: str, source_format: str = "md") -> Dict[str, Any]:
    """Segment manuscript into structural blocks and editable sentences with provenance."""
    blocks: List[Dict[str, Any]] = []
    sentences: List[Dict[str, Any]] = []

    if not text or not text.strip():
        return {"blocks": [], "sentences": [], "acronym_audit": {"definitions": {}, "issues": []}}

    # Normalize line endings
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = norm.split("\n")

    # Group into blocks preserving exact separators for lossless reconstruction
    current_lines: List[str] = []
    current_type = "paragraph"
    in_code_fence = False
    in_latex_math_env = False
    para_idx = 0
    sent_idx = 0
    current_section = "Document"

    def _flush_block() -> None:
        nonlocal para_idx, sent_idx, current_lines, current_type
        if not current_lines:
            return
        block_text = "\n".join(current_lines)
        para_idx += 1
        pid = f"P{para_idx:04d}"

        if current_type in ("blank", "code_fence", "latex_math_env"):
            blocks.append({
                "para_id": pid,
                "block_type": current_type,
                "section": current_section,
                "raw_text": block_text,
                "sent_ids": [],
                "editable": False,
            })
        elif current_type in ("heading", "table_row"):
            sent_idx += 1
            sid = f"S{sent_idx:04d}"
            masked, mmap = _mask_sentence_spans(block_text)
            sentences.append({
                "sent_id": sid,
                "para_id": pid,
                "section": current_section,
                "block_type": current_type,
                "original": block_text,
                "masked_text": masked,
                "mask_map": mmap,
                "separator_after": "",
            })
            blocks.append({
                "para_id": pid,
                "block_type": current_type,
                "section": current_section,
                "raw_text": block_text,
                "sent_ids": [sid],
                "editable": True,
            })
        else:
            # Prose / caption / list item
            s_list = split_sentences(block_text)
            sids: List[str] = []
            for idx_s, s_raw in enumerate(s_list):
                sent_idx += 1
                sid = f"S{sent_idx:04d}"
                masked, mmap = _mask_sentence_spans(s_raw)
                sep = " " if (idx_s < len(s_list) - 1 and not has_cjk(s_raw[-2:])) else ""
                sentences.append({
                    "sent_id": sid,
                    "para_id": pid,
                    "section": current_section,
                    "block_type": current_type,
                    "original": s_raw,
                    "masked_text": masked,
                    "mask_map": mmap,
                    "separator_after": sep,
                })
                sids.append(sid)
            blocks.append({
                "para_id": pid,
                "block_type": current_type,
                "section": current_section,
                "raw_text": block_text,
                "sent_ids": sids,
                "editable": True,
            })
        current_lines = []

    for line in raw_lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            if not in_code_fence:
                _flush_block()
                in_code_fence = True
                current_type = "code_fence"
                current_lines = [line]
            else:
                current_lines.append(line)
                _flush_block()
                in_code_fence = False
                current_type = "paragraph"
            continue

        if in_code_fence:
            current_lines.append(line)
            continue

        if re.match(r"^\\begin\{(?:equation|align|gather|multline|eqnarray)\*?\}", stripped):
            _flush_block()
            in_latex_math_env = True
            current_type = "latex_math_env"
            current_lines = [line]
            if re.search(r"\\end\{(?:equation|align|gather|multline|eqnarray)\*?\}", stripped):
                _flush_block()
                in_latex_math_env = False
                current_type = "paragraph"
            continue

        if in_latex_math_env:
            current_lines.append(line)
            if re.search(r"\\end\{(?:equation|align|gather|multline|eqnarray)\*?\}", stripped):
                _flush_block()
                in_latex_math_env = False
                current_type = "paragraph"
            continue

        if not stripped:
            _flush_block()
            current_type = "blank"
            current_lines = [line]
            _flush_block()
            current_type = "paragraph"
            continue

        # Headings (Markdown or LaTeX)
        is_md_heading = bool(re.match(r"^#{1,6}\s+\S", stripped))
        is_tex_heading = bool(re.match(r"^\\(?:section|subsection|subsubsection|chapter|paragraph)\*?\{", stripped))
        if is_md_heading or is_tex_heading:
            _flush_block()
            sec_title = re.sub(r"^#{1,6}\s+", "", stripped)
            sec_title = re.sub(r"^\\(?:section|subsection|subsubsection|chapter|paragraph)\*?\{([^}]*)\}.*$", r"\1", sec_title)
            current_section = sec_title.strip() or current_section
            current_type = "heading"
            current_lines = [line]
            _flush_block()
            current_type = "paragraph"
            continue

        # Markdown table row
        if stripped.startswith("|") and stripped.endswith("|"):
            _flush_block()
            current_type = "table_row"
            current_lines = [line]
            _flush_block()
            current_type = "paragraph"
            continue

        # Figure / Table caption
        if re.match(r"^(?:\*\*)?(?:Fig(?:ure)?|Table|图|表)\s*\d+[A-Za-z]?\s*[:：.]", stripped, re.IGNORECASE):
            _flush_block()
            current_type = "caption"
            current_lines = [line]
            continue

        # List item
        if re.match(r"^(?:[-*+]|\d+[.)])\s+\S", stripped):
            _flush_block()
            current_type = "list_item"
            current_lines = [line]
            continue

        if current_type in ("caption", "list_item") and current_lines:
            current_lines.append(line)
        else:
            current_type = "paragraph"
            current_lines.append(line)

    _flush_block()

    acronym_audit = _audit_acronyms_across_sentences(sentences)
    return {
        "blocks": blocks,
        "sentences": sentences,
        "acronym_audit": acronym_audit,
    }


def _audit_acronyms_across_sentences(sentences: List[Dict[str, Any]]) -> Dict[str, Any]:
    definitions: Dict[str, List[Dict[str, Any]]] = {}
    first_bare_use: Dict[str, Dict[str, Any]] = {}

    for idx, sent in enumerate(sentences):
        if sent.get("block_type") == "heading":
            continue
        txt = sent["original"]
        for m in ACRONYM_DEF_RE.finditer(txt):
            expansion = " ".join(m.group(1).split())
            acr = m.group(2).strip()
            if acr in COMMON_UPPER_IGNORE:
                continue
            definitions.setdefault(acr, []).append({
                "sent_id": sent["sent_id"],
                "order": idx,
                "expansion": expansion,
            })
        for m in BARE_ACRONYM_RE.finditer(txt):
            acr = m.group(1).strip()
            if acr in COMMON_UPPER_IGNORE or len(acr) < 2:
                continue
            if acr not in first_bare_use:
                first_bare_use[acr] = {"sent_id": sent["sent_id"], "order": idx}

    issues: List[Dict[str, Any]] = []
    for acr, defs in definitions.items():
        first_def = defs[0]
        bare = first_bare_use.get(acr)
        if bare and bare["order"] < first_def["order"]:
            issues.append({
                "code": "ACRONYM_ORDER",
                "acronym": acr,
                "used_before_def_at": bare["sent_id"],
                "defined_at": first_def["sent_id"],
                "message": f"Acronym '{acr}' appears at {bare['sent_id']} before its first expansion at {first_def['sent_id']}.",
            })
        distinct_exp = {d["expansion"].lower() for d in defs}
        if len(distinct_exp) > 1:
            issues.append({
                "code": "ACRONYM_INCONSISTENT_EXPANSION",
                "acronym": acr,
                "expansions": defs,
                "message": f"Acronym '{acr}' has inconsistent expansions across the manuscript.",
            })
    return {"definitions": definitions, "issues": issues}


def reconstruct_manuscript(
    blocks: List[Dict[str, Any]],
    sentence_map: Dict[str, str],
) -> str:
    """Reconstruct complete editable manuscript from blocks and revised sentences."""
    out_parts: List[str] = []
    for blk in blocks:
        if not blk.get("editable") or not blk.get("sent_ids"):
            out_parts.append(blk.get("raw_text", ""))
        else:
            sids = blk["sent_ids"]
            joined = ""
            for i, sid in enumerate(sids):
                piece = sentence_map.get(sid, "").strip()
                if i == 0:
                    joined = piece
                else:
                    # Smart space between EN/latin sentences vs CJK
                    prev_end = joined[-1:] if joined else ""
                    cur_start = piece[:1] if piece else ""
                    need_space = not (CJK_RE.match(prev_end) and CJK_RE.match(cur_start))
                    joined += (" " if need_space else "") + piece
            out_parts.append(joined)
    return "\n".join(out_parts)
