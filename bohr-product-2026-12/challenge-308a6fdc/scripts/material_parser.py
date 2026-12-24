#!/usr/bin/env python3
"""Schema-agnostic material discovery, parsing, and fact/reference/conflict indexing."""
import sys

sys.dont_write_bytecode = True

import csv
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TEXT_EXTS = {
    ".md", ".markdown", ".txt", ".tex", ".latex", ".rst",
    ".log", ".ini", ".cfg", ".toml", ".yaml", ".yml", ".py", ".sh",
}
HTML_EXTS = {".html", ".htm", ".xml"}
JSON_EXTS = {".json", ".jsonl"}
CSV_EXTS = {".csv", ".tsv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}

MATERIAL_KEYS = {
    "materials", "material", "files", "file", "sources", "source",
    "inputs", "input_files", "attachments", "references", "refs",
    "bibliography", "bib", "draft", "manuscript", "paper", "data",
    "tables", "figures", "documents", "docs", "records", "notes",
    "evidence", "background", "context", "template",
}

METADATA_ONLY_KEYS = {
    "case_id", "id", "task_id", "question_id", "output_contract",
    "task_instruction", "instruction", "prompt", "goal", "rubric",
    "material_base", "output_mode", "constraints", "language",
}

UNIT_PATTERN = (
    r"(?:%|mg/mL|ug/mL|µg/mL|ng/mL|mg/L|g/L|mol/L|mmol/L|umol/L|µmol/L|"
    r"mM|uM|µM|nM|pM|kg|mg|ug|µg|ng|pg|km|mm|um|µm|nm|pm|cm|mL|uL|µL|"
    r"L|°C|℃|K|MPa|GPa|kPa|Pa|kV|mV|V|mA|uA|µA|A|Hz|kHz|MHz|GHz|"
    r"ms|min|hr|hrs|h|wk|wks|days?|months?|years?|eV|meV|keV|kJ/mol|kcal/mol|rpm|bp|kb|Mb)"
)

NUM_WITH_UNIT_RE = re.compile(
    rf"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?(?:\s*[±+\-/~–—]\s*\d+(?:\.\d+)?)?)\s*({UNIT_PATTERN})\b"
)
SAMPLE_SIZE_RE = re.compile(r"\b([nN]\s*[=＝]\s*\d+(?:\s*/\s*\d+)?)\b")
P_VAL_RE = re.compile(r"\b(p\s*[<≤>=＝]\s*0?\.\d+(?:e[+-]?\d+)?)\b", re.IGNORECASE)
CI_RE = re.compile(
    r"\b(\d+%\s*CI\s*[:=]?\s*[\[\(]?\s*[+-]?\d+(?:\.\d+)?\s*(?:,|to|[-–—])\s*[+-]?\d+(?:\.\d+)?\s*[\]\)]?)",
    re.IGNORECASE,
)
METRIC_RE = re.compile(
    r"\b(AUC|ROC-AUC|PR-AUC|F1(?:-score)?|RMSE|MAE|R2|R²|accuracy|sensitivity|specificity|precision|recall|OR|HR|RR|ICC)\s*[:=＝]?\s*([+-]?\d+(?:\.\d+)?%?)",
    re.IGNORECASE,
)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
HEADING_RE = re.compile(r"^(#{1,6}\s+.+|\\(?:sub)*section\*?\{[^}]+\})\s*$", re.MULTILINE)
CAPTION_RE = re.compile(
    r"^((?:Figure|Fig\.?|Table|Supplementary\s+(?:Figure|Fig\.?|Table)|图|表)\s*[S]?\d+[A-Za-z]?)\s*[:.：]?\s*(.*)$",
    re.IGNORECASE | re.MULTILINE,
)

OBSERVATIONAL_RE = re.compile(
    r"\b(cross-sectional|cohort|retrospective|observational|case-control|survey|questionnaire)\b|"
    r"(横断面|队列研究|回顾性|观察性|病例对照|问卷调查)",
    re.IGNORECASE,
)
INTERVENTIONAL_RE = re.compile(
    r"\b(randomized|randomised|RCT|interventional|double-blind|placebo|ablation|synthesized|knockout|perturbation|experiment(?:al)?)\b|"
    r"(随机对照|双盲|安慰剂|干预实验|消融实验|合成实验|湿实验|动物实验)",
    re.IGNORECASE,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_read_json(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not path.exists():
        return None, f"file_not_found: {path}"
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        obj = json.loads(raw)
        return obj, None
    except Exception as exc:
        return None, f"json_parse_error: {exc}"


def extract_case_id(case_obj: Any) -> str:
    if isinstance(case_obj, dict):
        for key in ("case_id", "id", "task_id", "question_id"):
            val = case_obj.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
    return "UNKNOWN"


def extract_task_instruction(case_obj: Any, task_md_text: str) -> str:
    parts: List[str] = []
    if isinstance(case_obj, dict):
        for key in ("task_instruction", "instruction", "prompt", "task", "goal", "description"):
            val = case_obj.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
            elif isinstance(val, dict):
                parts.append(json.dumps(val, ensure_ascii=False))
    if task_md_text.strip():
        parts.append(task_md_text.strip())
    return "\n\n".join(parts)


def extract_output_contract(case_obj: Any) -> Tuple[Dict[str, str], str, List[str]]:
    """Normalize output_contract from dict, list, str, or missing into {field: description}."""
    warnings: List[str] = []
    default_contract = {
        "case_id": "Preserve case_id verbatim",
        "deliverable": "Editable manuscript/section/structured academic writing artifact",
        "preserved_facts": "Numbers, conditions, terminology, and sources preserved without fabrication",
        "evidence_map": "Claim-to-source location and citation mapping",
        "change_log": "Actions, rationale, human confirmation items, and unresolved issues",
    }
    if not isinstance(case_obj, dict) or "output_contract" not in case_obj or case_obj["output_contract"] is None:
        warnings.append("output_contract missing from case.json; using baseline academic-writing contract.")
        return default_contract, "missing_defaulted", warnings

    raw = case_obj["output_contract"]
    fields: Dict[str, str] = {}

    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k).strip()
            if not key:
                continue
            if isinstance(v, dict):
                desc = v.get("description") or v.get("desc") or json.dumps(v, ensure_ascii=False)
            elif v is None:
                desc = ""
            else:
                desc = str(v)
            fields[key] = desc
        if not fields:
            warnings.append("output_contract dict was empty; using baseline contract.")
            return default_contract, "empty_dict_defaulted", warnings
        return fields, "dict", warnings

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                fields[item.strip()] = ""
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    fields[str(name).strip()] = str(item.get("description", ""))
        if not fields:
            warnings.append("output_contract list was empty; using baseline contract.")
            return default_contract, "empty_list_defaulted", warnings
        return fields, "list", warnings

    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            warnings.append("output_contract string was empty; using baseline contract.")
            return default_contract, "empty_str_defaulted", warnings
        try:
            parsed = json.loads(text)
            if isinstance(parsed, (dict, list)):
                sub_case = {"output_contract": parsed}
                return extract_output_contract(sub_case)
        except Exception:
            pass
        for line in text.splitlines():
            line = line.strip().lstrip("-*•").strip()
            if not line:
                continue
            m = re.match(r"^`?([A-Za-z0-9_.-]+)`?\s*[:=：]\s*(.*)$", line)
            if m:
                fields[m.group(1)] = m.group(2).strip()
            elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", line):
                fields[line] = ""
        if not fields:
            for tok in re.split(r"[,;\s]+", text):
                tok = tok.strip("`'\"")
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", tok):
                    fields[tok] = ""
        if not fields:
            warnings.append("output_contract string could not be parsed into field names; using baseline contract.")
            return default_contract, "unparsed_str_defaulted", warnings
        return fields, "str", warnings

    warnings.append(f"Unsupported output_contract type ({type(raw).__name__}); using baseline contract.")
    return default_contract, "unsupported_defaulted", warnings


def _resolve_base_dir(case_obj: Any, input_dir: Path) -> Path:
    if isinstance(case_obj, dict):
        mb = case_obj.get("material_base")
        if isinstance(mb, str) and mb.strip():
            cand = (input_dir / mb.strip()).resolve()
            try:
                if cand.is_dir() and (cand == input_dir.resolve() or input_dir.resolve() in cand.parents):
                    return cand
            except OSError:
                pass
    return input_dir


def _is_safe_child(base_dir: Path, target: Path) -> bool:
    try:
        resolved_base = base_dir.resolve()
        resolved_target = target.resolve()
        return resolved_target == resolved_base or resolved_base in resolved_target.parents
    except OSError:
        return False


def _looks_like_path_str(val: str) -> bool:
    s = val.strip()
    if not s or "\n" in s or len(s) > 260:
        return False
    if re.search(r"\.[A-Za-z0-9]{1,8}$", s) or "/" in s or "\\" in s:
        if not re.match(r"^https?://", s, re.I):
            return True
    return False


def discover_materials(
    case_obj: Any,
    input_dir: Path,
    case_path: Optional[Path] = None,
    task_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Discover file and inline materials from case.json and directory scan."""
    base_dir = _resolve_base_dir(case_obj, input_dir)
    items: List[Dict[str, Any]] = []
    seen_paths = set()

    def add_file_candidate(raw_path: str, declared_id: Optional[str], role: str, origin: str) -> None:
        cleaned = raw_path.strip()
        if not cleaned:
            return
        p = Path(cleaned)
        candidates = [p] if p.is_absolute() else [base_dir / p, input_dir / p]
        resolved: Optional[Path] = None
        for c in candidates:
            if c.exists() and c.is_file() and _is_safe_child(input_dir, c):
                resolved = c.resolve()
                break
        if resolved is None:
            # Keep missing file entry so downstream reports gap honestly!
            key = f"missing::{cleaned}"
            if key not in seen_paths:
                seen_paths.add(key)
                items.append({
                    "declared_id": declared_id,
                    "role": role,
                    "origin": origin,
                    "path": cleaned,
                    "resolved_path": None,
                    "inline_content": None,
                    "missing": True,
                })
            return
        if (case_path and resolved == case_path.resolve()) or (task_path and resolved == task_path.resolve()):
            return
        key = str(resolved)
        if key not in seen_paths:
            seen_paths.add(key)
            rel = os.path.relpath(resolved, input_dir.resolve()).replace("\\", "/")
            items.append({
                "declared_id": declared_id,
                "role": role,
                "origin": origin,
                "path": rel,
                "resolved_path": resolved,
                "inline_content": None,
                "missing": False,
            })

    def walk_value(val: Any, key_hint: str, declared_id: Optional[str] = None) -> None:
        if isinstance(val, str):
            if _looks_like_path_str(val):
                add_file_candidate(val, declared_id, key_hint, "case_json")
            elif len(val.strip()) > 0 and key_hint.lower() not in METADATA_ONLY_KEYS:
                items.append({
                    "declared_id": declared_id or key_hint,
                    "role": key_hint,
                    "origin": "case_json_inline",
                    "path": f"<inline:{key_hint}>",
                    "resolved_path": None,
                    "inline_content": val,
                    "missing": False,
                })
        elif isinstance(val, list):
            for idx, elem in enumerate(val):
                walk_value(elem, key_hint, f"{declared_id or key_hint}_{idx+1}")
        elif isinstance(val, dict):
            item_id = str(val.get("material_id") or val.get("id") or declared_id or key_hint)
            role = str(val.get("role") or val.get("kind") or key_hint)
            path_val = val.get("path") or val.get("file") or val.get("filepath") or val.get("filename")
            if isinstance(path_val, str) and path_val.strip():
                add_file_candidate(path_val, item_id, role, "case_json")
                return
            content_val = val.get("content") or val.get("text") or val.get("body")
            if isinstance(content_val, str) and content_val.strip():
                items.append({
                    "declared_id": item_id,
                    "role": role,
                    "origin": "case_json_inline",
                    "path": f"<inline:{item_id}>",
                    "resolved_path": None,
                    "inline_content": json.dumps(val, ensure_ascii=False, indent=2),
                    "missing": False,
                })
                return
            # Preserve structured metadata dicts (e.g., {"title": ..., "doi": null})
            if key_hint.lower() in MATERIAL_KEYS or any(
                k in val for k in ("title", "doi", "authors", "journal", "rows", "data")
            ):
                items.append({
                    "declared_id": item_id,
                    "role": role,
                    "origin": "case_json_inline",
                    "path": f"<inline:{item_id}>",
                    "resolved_path": None,
                    "inline_content": json.dumps(val, ensure_ascii=False, indent=2),
                    "missing": False,
                })

    if isinstance(case_obj, dict):
        for k, v in case_obj.items():
            kl = str(k).lower()
            if kl in METADATA_ONLY_KEYS:
                continue
            if kl in MATERIAL_KEYS or isinstance(v, (list, dict)):
                walk_value(v, str(k))
            elif isinstance(v, str) and _looks_like_path_str(v):
                walk_value(v, str(k))

    # Directory scan of input_dir for any undeclared files
    if input_dir.exists() and input_dir.is_dir():
        for root, dirs, files in os.walk(input_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for fn in sorted(files):
                fp = Path(root) / fn
                if fp.is_symlink():
                    continue
                if not _is_safe_child(input_dir, fp):
                    continue
                resolved = fp.resolve()
                if (case_path and resolved == case_path.resolve()) or (task_path and resolved == task_path.resolve()):
                    continue
                if str(resolved) not in seen_paths:
                    seen_paths.add(str(resolved))
                    rel = os.path.relpath(resolved, input_dir.resolve()).replace("\\", "/")
                    items.append({
                        "declared_id": None,
                        "role": "discovered_file",
                        "origin": "directory_scan",
                        "path": rel,
                        "resolved_path": resolved,
                        "inline_content": None,
                        "missing": False,
                    })
    return items


def _read_docx(path: Path) -> Tuple[str, str, str]:
    docx_err: Optional[str] = None
    try:
        import docx  # type: ignore

        doc = docx.Document(str(path))
        chunks = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                chunks.append(" | ".join(c.text.strip() for c in row.cells))
        text = "\n".join(chunks)
        return text, "python_docx", "ok" if text.strip() else "empty_document"
    except ImportError:
        pass
    except Exception as exc:
        docx_err = str(exc)

    # Stdlib XML fallback for .docx (ZIP archive containing word/document.xml)
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", "stdlib_zip_xml", f"missing_word_document_xml (python_docx: {docx_err})" if docx_err else "missing_word_document_xml"
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs: List[str] = []
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "p":
                texts = [t.text for t in elem.iter() if t.tag.split("}")[-1] == "t" and t.text]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
        text = "\n".join(paragraphs)
        return text, "stdlib_docx_xml", "ok" if text.strip() else "empty_document"
    except Exception as exc:
        return "", "stdlib_docx_xml", f"parse_error: {exc}"


def _read_pdf(path: Path) -> Tuple[str, str, str]:
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        pages = []
        for idx, page in enumerate(doc, 1):
            t = page.get_text("text").strip()
            if t:
                pages.append(f"[Page {idx}]\n{t}")
        text = "\n\n".join(pages)
        if text.strip():
            return text, "pymupdf", "ok"
        return "", "pymupdf", "no_text_layer_or_scanned_pdf"
    except ImportError:
        pass
    except Exception as exc:
        return "", "pymupdf", f"parse_error: {exc}"

    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(path))
            pages = []
            for idx, page in enumerate(reader.pages, 1):
                t = (page.extract_text() or "").strip()
                if t:
                    pages.append(f"[Page {idx}]\n{t}")
            text = "\n\n".join(pages)
            if text.strip():
                return text, mod_name, "ok"
            return "", mod_name, "no_text_layer_or_scanned_pdf"
        except ImportError:
            continue
        except Exception as exc:
            return "", mod_name, f"parse_error: {exc}"

    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            res = subprocess.run(
                [pdftotext_bin, str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout, "pdftotext", "ok"
            return "", "pdftotext", "no_text_layer_or_scanned_pdf"
        except Exception as exc:
            return "", "pdftotext", f"parse_error: {exc}"

    return "", "pdf_parser_unavailable", "unreadable_pdf_no_backend"


def _read_svg(path: Path) -> Tuple[str, str, str]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        root = ET.fromstring(raw)
        texts = [elem.text.strip() for elem in root.iter() if elem.tag.split("}")[-1] in ("text", "tspan", "title") and elem.text and elem.text.strip()]
        summary = f"SVG labels ({len(texts)}): " + " | ".join(texts) if texts else "SVG image (no text labels extracted)"
        return summary + "\n" + raw[:4000], "stdlib_svg_xml", "ok"
    except Exception:
        return raw[:4000], "utf8_text", "ok"


def _image_dimensions(data: bytes) -> Optional[Tuple[int, int]]:
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    return None


def _parse_csv_text(raw: str, delimiter: str) -> Tuple[str, Dict[str, Any]]:
    reader = list(csv.reader(io.StringIO(raw), delimiter=delimiter))
    if not reader:
        return "", {"rows": 0, "columns": []}
    headers = reader[0]
    rows = reader[1:]
    lines = [" | ".join(headers)]
    for idx, row in enumerate(rows[:200], 1):
        lines.append(f"row_{idx}: " + " | ".join(row))
    if len(rows) > 200:
        lines.append(f"... ({len(rows) - 200} more rows truncated from preview)")
    return "\n".join(lines), {"rows": len(rows), "columns": headers}


def _parse_bib_entries(raw: str, material_id: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    chunks = re.split(r"(?=@[A-Za-z]+\s*\{)", raw)
    for chunk in chunks:
        m = re.match(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,", chunk)
        if not m:
            continue
        entry_type = m.group(1).lower()
        key = m.group(2).strip()
        fields: Dict[str, str] = {}
        for fm in re.finditer(r"([A-Za-z_]+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))", chunk, re.DOTALL):
            fk = fm.group(1).lower()
            fv = (fm.group(2) or fm.group(3) or fm.group(4) or "").strip()
            fv = re.sub(r"\s+", " ", fv)
            fields[fk] = fv
        doi = fields.get("doi") or None
        if doi is None:
            dm = DOI_RE.search(chunk)
            if dm:
                doi = dm.group(1)
        entries.append({
            "ref_id": key,
            "entry_type": entry_type,
            "authors": fields.get("author", ""),
            "title": fields.get("title", ""),
            "year": fields.get("year", ""),
            "journal": fields.get("journal") or fields.get("booktitle") or "",
            "volume": fields.get("volume", ""),
            "pages": fields.get("pages", ""),
            "doi": doi,
            "source_id": material_id,
            "missing_fields": [k for k in ("author", "title", "year", "doi") if not fields.get(k) and not (k == "doi" and doi)],
        })
    return entries


def _parse_ris_entries(raw: str, material_id: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {"authors": []}
    for line in raw.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s*(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            current = {"entry_type": val, "authors": []}
        elif tag in ("AU", "A1"):
            current["authors"].append(val)
        elif tag in ("TI", "T1"):
            current["title"] = val
        elif tag in ("PY", "Y1"):
            current["year"] = val[:4]
        elif tag in ("JO", "JF", "T2"):
            current["journal"] = val
        elif tag == "DO":
            current["doi"] = val
        elif tag == "ER":
            if current.get("title") or current.get("doi"):
                idx = len(entries) + 1
                entries.append({
                    "ref_id": str(idx),
                    "entry_type": current.get("entry_type", "ris"),
                    "authors": "; ".join(current.get("authors", [])),
                    "title": current.get("title", ""),
                    "year": current.get("year", ""),
                    "journal": current.get("journal", ""),
                    "doi": current.get("doi"),
                    "source_id": material_id,
                    "missing_fields": [k for k in ("authors", "title", "year", "doi") if not current.get(k)],
                })
            current = {"authors": []}
    return entries


def _parse_inline_references(text: str, material_id: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    # Numbered references like [1] Author ... (2023) ...
    for m in re.finditer(r"^\s*\[(\d+)\]\s+(.+)$", text, re.MULTILINE):
        ref_id = m.group(1)
        body = m.group(2).strip()
        yr_m = re.search(r"\b(19\d{2}|20\d{2})\b", body)
        doi_m = DOI_RE.search(body)
        entries.append({
            "ref_id": ref_id,
            "entry_type": "numbered_ref",
            "authors": body.split(",")[0].strip() if "," in body else "",
            "title": body,
            "year": yr_m.group(1) if yr_m else "",
            "journal": "",
            "doi": doi_m.group(1) if doi_m else None,
            "source_id": material_id,
            "missing_fields": (["year"] if not yr_m else []) + (["doi"] if not doi_m else []),
        })
    return entries


def read_material(item: Dict[str, Any], index: int) -> Dict[str, Any]:
    """Read one discovered material safely without throwing."""
    mat_id = f"M{index}"
    base_record: Dict[str, Any] = {
        "material_id": mat_id,
        "declared_id": item.get("declared_id"),
        "role": item.get("role", "material"),
        "origin": item.get("origin", "unknown"),
        "path": item.get("path", ""),
        "kind": "unknown",
        "bytes": 0,
        "sha256": None,
        "char_length": 0,
        "parse_method": "none",
        "parse_status": "unknown",
        "text": "",
        "table_meta": None,
        "bib_entries": [],
    }

    if item.get("missing"):
        base_record["kind"] = "missing_file"
        base_record["parse_status"] = "missing_file"
        return base_record

    if item.get("inline_content") is not None:
        text = str(item["inline_content"])
        raw_bytes = text.encode("utf-8", errors="replace")
        base_record.update({
            "kind": "inline_json_or_text",
            "bytes": len(raw_bytes),
            "sha256": sha256_bytes(raw_bytes),
            "char_length": len(text),
            "parse_method": "inline",
            "parse_status": "ok" if text.strip() else "empty",
            "text": text,
        })
        return base_record

    path: Path = item["resolved_path"]
    ext = path.suffix.lower()
    raw_bytes = path.read_bytes()
    base_record["bytes"] = len(raw_bytes)
    base_record["sha256"] = sha256_bytes(raw_bytes)

    if ext in TEXT_EXTS:
        text = raw_bytes.decode("utf-8", errors="replace")
        base_record.update({
            "kind": "markdown" if ext in (".md", ".markdown") else ("latex" if ext in (".tex", ".latex") else "text"),
            "char_length": len(text),
            "parse_method": "utf8_text",
            "parse_status": "ok" if text.strip() else "empty",
            "text": text,
        })
    elif ext in JSON_EXTS:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        try:
            if ext == ".jsonl":
                objs = [json.loads(ln) for ln in raw_text.splitlines() if ln.strip()]
                text = json.dumps(objs, ensure_ascii=False, indent=2)
            else:
                obj = json.loads(raw_text)
                text = json.dumps(obj, ensure_ascii=False, indent=2)
            status = "ok" if raw_text.strip() else "empty"
        except Exception as exc:
            text = raw_text
            status = f"json_decode_warning: {exc}"
        base_record.update({
            "kind": "json",
            "char_length": len(text),
            "parse_method": "json",
            "parse_status": status,
            "text": text,
        })
    elif ext in CSV_EXTS:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        delim = "\t" if ext == ".tsv" else ","
        text, meta = _parse_csv_text(raw_text, delim)
        base_record.update({
            "kind": "table",
            "char_length": len(text),
            "parse_method": "csv_reader",
            "parse_status": "ok" if meta["rows"] > 0 or meta["columns"] else "empty",
            "text": text,
            "table_meta": meta,
        })
    elif ext == ".bib":
        text = raw_bytes.decode("utf-8", errors="replace")
        bib_entries = _parse_bib_entries(text, mat_id)
        base_record.update({
            "kind": "bibtex",
            "char_length": len(text),
            "parse_method": "bibtex_parser",
            "parse_status": "ok" if bib_entries else ("empty" if not text.strip() else "no_entries_parsed"),
            "text": text,
            "bib_entries": bib_entries,
        })
    elif ext == ".ris":
        text = raw_bytes.decode("utf-8", errors="replace")
        ris_entries = _parse_ris_entries(text, mat_id)
        base_record.update({
            "kind": "ris",
            "char_length": len(text),
            "parse_method": "ris_parser",
            "parse_status": "ok" if ris_entries else "no_entries_parsed",
            "text": text,
            "bib_entries": ris_entries,
        })
    elif ext == ".docx":
        text, method, status = _read_docx(path)
        base_record.update({
            "kind": "docx",
            "char_length": len(text),
            "parse_method": method,
            "parse_status": status,
            "text": text,
        })
    elif ext == ".pdf":
        text, method, status = _read_pdf(path)
        base_record.update({
            "kind": "pdf",
            "char_length": len(text),
            "parse_method": method,
            "parse_status": status,
            "text": text,
        })
    elif ext == ".svg":
        text, method, status = _read_svg(path)
        base_record.update({
            "kind": "svg",
            "char_length": len(text),
            "parse_method": method,
            "parse_status": status,
            "text": text,
        })
    elif ext in HTML_EXTS:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        stripped = re.sub(r"<[^>]+>", " ", raw_text)
        stripped = re.sub(r"\s+", " ", stripped).strip()
        base_record.update({
            "kind": "markup",
            "char_length": len(stripped),
            "parse_method": "tag_strip",
            "parse_status": "ok" if stripped else "empty",
            "text": stripped,
        })
    elif ext in IMAGE_EXTS:
        dims = _image_dimensions(raw_bytes)
        dim_str = f"{dims[0]}x{dims[1]}" if dims else "unknown_dimensions"
        base_record.update({
            "kind": "image",
            "char_length": 0,
            "parse_method": "binary_image_header",
            "parse_status": f"binary_image_visual_inspection_required ({dim_str})",
            "text": "",
        })
    else:
        # Attempt cautious UTF-8 decode only if no NUL bytes
        if b"\x00" in raw_bytes[:2048]:
            base_record.update({
                "kind": "binary",
                "parse_method": "binary_skip",
                "parse_status": "unreadable_binary_format",
            })
        else:
            text = raw_bytes.decode("utf-8", errors="replace")
            base_record.update({
                "kind": "text_fallback",
                "char_length": len(text),
                "parse_method": "utf8_fallback",
                "parse_status": "ok" if text.strip() else "empty",
                "text": text,
            })

    return base_record


def index_facts_and_conflicts(
    materials: List[Dict[str, Any]],
    case_obj: Any,
    task_text: str,
) -> Dict[str, Any]:
    """Extract numeric/statistical facts, references, sections, design cues, and cross-material conflicts."""
    extracted_facts: List[Dict[str, Any]] = []
    references_inventory: List[Dict[str, Any]] = []
    headings: List[Dict[str, Any]] = []
    captions: List[Dict[str, Any]] = []
    sample_sizes_by_source: Dict[str, List[str]] = {}
    metrics_by_name: Dict[str, List[Dict[str, str]]] = {}
    observational_hits = 0
    interventional_hits = 0

    all_text_blobs: List[Tuple[str, str]] = []
    if isinstance(case_obj, dict):
        all_text_blobs.append(("case_json", json.dumps(case_obj, ensure_ascii=False)))
    if task_text.strip():
        all_text_blobs.append(("task_md", task_text))

    for mat in materials:
        mid = mat["material_id"]
        text = mat.get("text") or ""
        if not text:
            continue
        all_text_blobs.append((mid, text))

        if mat.get("bib_entries"):
            references_inventory.extend(mat["bib_entries"])
        references_inventory.extend(_parse_inline_references(text, mid))

        # JSON reference lists inside source materials
        if mat["kind"] in ("json", "inline_json_or_text"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and (parsed.get("title") or parsed.get("doi")):
                    references_inventory.append({
                        "ref_id": str(mat.get("declared_id") or mid),
                        "entry_type": "json_source_meta",
                        "authors": str(parsed.get("authors") or ""),
                        "title": str(parsed.get("title") or ""),
                        "year": str(parsed.get("year") or ""),
                        "journal": str(parsed.get("journal") or ""),
                        "doi": parsed.get("doi"),
                        "source_id": mid,
                        "missing_fields": [k for k in ("authors", "year", "doi") if not parsed.get(k)],
                    })
            except Exception:
                pass

        observational_hits += len(OBSERVATIONAL_RE.findall(text))
        interventional_hits += len(INTERVENTIONAL_RE.findall(text))

        for hm in HEADING_RE.finditer(text):
            headings.append({"source_id": mid, "heading": hm.group(1).strip()})
        for cm in CAPTION_RE.finditer(text):
            captions.append({"source_id": mid, "label": cm.group(1).strip(), "caption": cm.group(2).strip()})

        for line_no, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            for m in SAMPLE_SIZE_RE.finditer(s):
                val = re.sub(r"\s+", "", m.group(1))
                sample_sizes_by_source.setdefault(mid, []).append(val)
                extracted_facts.append({"type": "sample_size", "value": val, "source_id": mid, "line": line_no, "quote": s[:200]})
            for m in P_VAL_RE.finditer(s):
                extracted_facts.append({"type": "p_value", "value": m.group(1), "source_id": mid, "line": line_no, "quote": s[:200]})
            for m in CI_RE.finditer(s):
                extracted_facts.append({"type": "confidence_interval", "value": m.group(1), "source_id": mid, "line": line_no, "quote": s[:200]})
            for m in NUM_WITH_UNIT_RE.finditer(s):
                extracted_facts.append({"type": "quantity", "value": f"{m.group(1)} {m.group(2)}".strip(), "source_id": mid, "line": line_no, "quote": s[:200]})
            for m in METRIC_RE.finditer(s):
                mname = m.group(1).upper()
                mval = m.group(2)
                metrics_by_name.setdefault(mname, []).append({"value": mval, "source_id": mid, "line": str(line_no)})
                extracted_facts.append({"type": "metric", "value": f"{mname}={mval}", "source_id": mid, "line": line_no, "quote": s[:200]})

    # Deduplicate references by (ref_id, title)
    dedup_refs: List[Dict[str, Any]] = []
    seen_ref_keys = set()
    for r in references_inventory:
        rk = (str(r.get("ref_id", "")), str(r.get("title", ""))[:80])
        if rk not in seen_ref_keys:
            seen_ref_keys.add(rk)
            dedup_refs.append(r)

    # Detect potential cross-material conflicts
    potential_conflicts: List[Dict[str, Any]] = []
    distinct_n_sets = {mid: sorted(set(vals)) for mid, vals in sample_sizes_by_source.items() if vals}
    if len(distinct_n_sets) >= 2:
        # Only flag if single-value sample sizes differ across materials (e.g. M1 says n=30, M2 says n=28)
        per_source_single = {mid: vals[0] for mid, vals in distinct_n_sets.items() if len(vals) == 1}
        if len(per_source_single) >= 2 and len(set(per_source_single.values())) > 1:
            potential_conflicts.append({
                "kind": "sample_size_conflict_across_materials",
                "detail": f"Different sample sizes across materials: {per_source_single}",
                "sources": list(per_source_single.keys()),
            })

    for mname, occs in metrics_by_name.items():
        by_src = {o["source_id"]: o["value"] for o in occs}
        if len(by_src) >= 2 and len(set(by_src.values())) > 1:
            potential_conflicts.append({
                "kind": "metric_value_conflict_across_materials",
                "metric": mname,
                "detail": f"{mname} differs across materials: {by_src}",
                "sources": list(by_src.keys()),
            })

    # Collect all raw numbers present in inputs for numeric grounding audit
    all_raw_numbers: List[str] = []
    for _, blob in all_text_blobs:
        all_raw_numbers.extend(re.findall(r"[+-]?\d+(?:\.\d+)?", blob))

    design_cue = "mixed"
    if observational_hits > 0 and interventional_hits == 0:
        design_cue = "observational_only"
    elif interventional_hits > 0 and observational_hits == 0:
        design_cue = "interventional_or_experimental"
    elif observational_hits == 0 and interventional_hits == 0:
        design_cue = "unspecified"

    return {
        "extracted_facts": extracted_facts[:500],
        "references_inventory": dedup_refs,
        "headings": headings,
        "captions": captions,
        "potential_conflicts": potential_conflicts,
        "design_cue": design_cue,
        "raw_numbers_set": sorted(set(all_raw_numbers)),
    }
