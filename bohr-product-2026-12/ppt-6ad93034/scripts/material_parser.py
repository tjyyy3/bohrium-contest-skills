#!/usr/bin/env python3
"""Schema-agnostic input, workorder, PDF, image, and PPTX material parser for ppt-6ad93034."""
import sys

sys.dont_write_bytecode = True

import csv
import io
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ooxml_pptx import inspect_pptx, read_image_size

try:
    import fitz  # type: ignore
    HAS_FITZ = True
except Exception:
    fitz = None
    HAS_FITZ = False

try:
    import pypdf  # type: ignore
    HAS_PYPDF = True
except Exception:
    pypdf = None
    HAS_PYPDF = False

DEFAULT_CONTRACT_FIELDS = [
    "case_id",
    "status",
    "editable_source",
    "export_artifact",
    "content_map",
    "compliance_checks",
    "exceptions",
]

TEXT_EXTS = {".md", ".txt", ".json", ".csv", ".tsv", ".tex", ".bib", ".yaml", ".yml", ".toml", ".html"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg"}

NUM_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(%|ms|s|min|h|Hz|kHz|MHz|GHz|nm|um|µm|mm|cm|m|kg|g|mg|ug|µg|mL|L|K|°C|eV|keV|MeV|GeV|V|mV|A|mA|W|mW|Pa|kPa|MPa|GPa|ppm|ppb|dB|x|×)?(?![A-Za-z0-9_])"
)
FIG_TABLE_RE = re.compile(r"\b(?:Fig(?:ure)?\.?|Table|Tab\.?|Eq\.?|Equation)\s*\d+[A-Za-z]?|图\s*\d+|表\s*\d+|公式\s*\d+", re.IGNORECASE)


def safe_read_json(path: Path) -> Tuple[Any, Optional[str]]:
    if not path.exists():
        return None, f"file_not_found: {path}"
    try:
        text = path.read_text(encoding="utf-8")
    except Exception as exc:
        return None, f"utf8_read_error: {exc}"
    try:
        return json.loads(text), None
    except Exception as exc:
        return None, f"json_parse_error: {exc}"


def extract_case_id(case_obj: Any) -> str:
    if not isinstance(case_obj, dict):
        return "UNKNOWN"
    for k in ("case_id", "id", "task_id"):
        val = case_obj.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return "UNKNOWN"


def extract_output_contract(case_obj: Any) -> Tuple[Dict[str, str], str, bool]:
    """Return ({field: description}, raw_kind, is_explicit)."""
    if not isinstance(case_obj, dict) or "output_contract" not in case_obj or case_obj["output_contract"] is None:
        return ({k: "required output field" for k in DEFAULT_CONTRACT_FIELDS}, "default", False)
    oc = case_obj["output_contract"]
    if isinstance(oc, dict):
        fields = {str(k): str(v) for k, v in oc.items()}
        if "case_id" not in fields:
            fields = {"case_id": "case identifier", **fields}
        return fields, "dict", True
    if isinstance(oc, list):
        fields = {}
        for item in oc:
            if isinstance(item, str) and item.strip():
                fields[item.strip()] = "required output field"
            elif isinstance(item, dict) and item.get("name"):
                fields[str(item["name"])] = str(item.get("description", "required output field"))
        if "case_id" not in fields:
            fields = {"case_id": "case identifier", **fields}
        return fields, "list", True
    if isinstance(oc, str):
        # Extract backticked or comma-separated tokens if present
        tokens = re.findall(r"`([A-Za-z0-9_]+)`", oc)
        if not tokens:
            tokens = [t.strip() for t in re.split(r"[,;\n]+", oc) if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", t.strip())]
        if tokens:
            fields = {t: "required output field" for t in tokens}
            if "case_id" not in fields:
                fields = {"case_id": "case identifier", **fields}
            return fields, "str", True
        return ({k: "required output field" for k in DEFAULT_CONTRACT_FIELDS}, "str_fallback", True)
    return ({k: "required output field" for k in DEFAULT_CONTRACT_FIELDS}, "fallback", False)


def _extract_pdf_text(pdf_path: Path) -> Tuple[str, str, Dict[str, Any]]:
    meta: Dict[str, Any] = {"pages": 0, "extractor": None}
    if HAS_FITZ:
        try:
            doc = fitz.open(str(pdf_path))
            pages_txt = []
            for idx, page in enumerate(doc, start=1):
                t = page.get_text("text") or ""
                if t.strip():
                    pages_txt.append(f"[Page {idx}]\n{t.strip()}")
            meta["pages"] = len(doc)
            meta["extractor"] = "pymupdf"
            doc.close()
            joined = "\n\n".join(pages_txt)
            if joined.strip():
                return joined, "ok", meta
            return "", "no_text_layer", meta
        except Exception as exc:
            meta["pymupdf_error"] = str(exc)

    if HAS_PYPDF:
        try:
            reader = pypdf.PdfReader(str(pdf_path))
            pages_txt = []
            for idx, page in enumerate(reader.pages, start=1):
                t = page.extract_text() or ""
                if t.strip():
                    pages_txt.append(f"[Page {idx}]\n{t.strip()}")
            meta["pages"] = len(reader.pages)
            meta["extractor"] = "pypdf"
            joined = "\n\n".join(pages_txt)
            if joined.strip():
                return joined, "ok", meta
            return "", "no_text_layer", meta
        except Exception as exc:
            meta["pypdf_error"] = str(exc)

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            res = subprocess.run([pdftotext, str(pdf_path), "-"], capture_output=True, text=True, timeout=30)
            if res.returncode == 0:
                meta["extractor"] = "pdftotext"
                if res.stdout.strip():
                    return res.stdout, "ok", meta
                return "", "no_text_layer", meta
        except Exception as exc:
            meta["pdftotext_error"] = str(exc)

    return "", "tool_unavailable", meta


def _parse_csv_summary(path: Path) -> Tuple[str, Dict[str, Any]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = list(csv.reader(io.StringIO(raw), delimiter=delim))
    if not reader:
        return "", {"rows": 0, "cols": 0}
    headers = reader[0]
    rows = reader[1:]
    preview_lines = [" | ".join(headers)] + [" | ".join(r) for r in rows[:20]]
    return "\n".join(preview_lines), {"rows": len(rows), "cols": len(headers), "headers": headers}


def _collect_numbers_and_labels(text: str) -> Dict[str, Any]:
    nums: List[str] = []
    for m in NUM_UNIT_RE.finditer(text):
        tok = (m.group(1) + (m.group(2) or "")).strip()
        if tok and tok not in nums:
            nums.append(tok)
            if len(nums) >= 200:
                break
    labels: List[str] = []
    for m in FIG_TABLE_RE.finditer(text):
        lbl = re.sub(r"\s+", " ", m.group(0).strip())
        if lbl not in labels:
            labels.append(lbl)
    return {"numbers": nums, "labels": labels}


def _resolve_input_ref(input_dir: Path, raw_ref: Any) -> Optional[Path]:
    if not isinstance(raw_ref, str) or not raw_ref.strip():
        return None
    p = Path(raw_ref.strip())
    if p.exists():
        return p
    for cand in (input_dir / raw_ref.strip(), input_dir / "artifacts" / raw_ref.strip()):
        if cand.exists():
            return cand
    return None


def parse_input_bundle(input_dir: Path, case_path: Optional[Path] = None, task_path: Optional[Path] = None) -> Dict[str, Any]:
    """Parse /input/ case, task, material.json, slide-workorder.json, PPTX files, PDFs, texts, and images."""
    c_path = case_path or (input_dir / "case.json")
    t_path = task_path or (input_dir / "task.md")
    m_path = input_dir / "material.json"
    w_path = input_dir / "artifacts" / "slide-workorder.json"
    if not w_path.exists() and (input_dir / "slide-workorder.json").exists():
        w_path = input_dir / "slide-workorder.json"

    case_obj, case_err = safe_read_json(c_path)
    case_valid = isinstance(case_obj, dict) and case_err is None
    case_id = extract_case_id(case_obj) if case_valid else "UNKNOWN"
    contract_fields, contract_kind, contract_explicit = extract_output_contract(case_obj)

    task_text = ""
    if t_path.exists():
        task_text = t_path.read_text(encoding="utf-8", errors="replace")

    material_obj, material_err = (safe_read_json(m_path) if m_path.exists() else (None, None))
    workorder_obj, workorder_err = (safe_read_json(w_path) if w_path.exists() else (None, None))

    sources: List[Dict[str, Any]] = []
    all_text_chunks: List[str] = []
    images: List[Dict[str, Any]] = []
    pptx_files: List[Dict[str, Any]] = []

    if task_text.strip():
        all_text_chunks.append(task_text)
        sources.append({"material_id": "task.md", "path": str(t_path), "kind": "markdown", "parse_status": "ok", "chars": len(task_text)})

    if isinstance(case_obj, dict):
        c_dump = json.dumps(case_obj, ensure_ascii=False, indent=2)
        all_text_chunks.append(c_dump)
        sources.append({"material_id": "case.json", "path": str(c_path), "kind": "json", "parse_status": "ok", "chars": len(c_dump)})
    elif case_err:
        sources.append({"material_id": "case.json", "path": str(c_path), "kind": "json", "parse_status": "error", "error": case_err})

    if isinstance(material_obj, (dict, list)):
        m_dump = json.dumps(material_obj, ensure_ascii=False, indent=2)
        all_text_chunks.append(m_dump)
        sources.append({"material_id": "material.json", "path": str(m_path), "kind": "json", "parse_status": "ok", "chars": len(m_dump)})
    elif material_err:
        sources.append({"material_id": "material.json", "path": str(m_path), "kind": "json", "parse_status": "error", "error": material_err})

    if isinstance(workorder_obj, (dict, list)):
        w_dump = json.dumps(workorder_obj, ensure_ascii=False, indent=2)
        all_text_chunks.append(w_dump)
        sources.append({"material_id": "slide-workorder.json", "path": str(w_path), "kind": "json", "parse_status": "ok", "chars": len(w_dump)})
    elif workorder_err:
        sources.append({"material_id": "slide-workorder.json", "path": str(w_path), "kind": "json", "parse_status": "error", "error": workorder_err})

    seen_paths = {p.resolve() for p in (c_path, t_path, m_path, w_path) if p.exists()}

    # Walk all files under input_dir
    if input_dir.exists():
        for fpath in sorted(input_dir.rglob("*")):
            if not fpath.is_file() or fpath.resolve() in seen_paths:
                continue
            rel = fpath.relative_to(input_dir).as_posix()
            ext = fpath.suffix.lower()

            if ext == ".pptx":
                try:
                    info = inspect_pptx(fpath)
                    role = "pptx"
                    lname = fpath.name.lower()
                    if "template" in lname or "master" in lname:
                        role = "template"
                    elif "starting" in lname or "source" in lname or "input" in lname or "draft" in lname or "deck" in lname:
                        role = "starting_deck"
                    pptx_files.append({"path": str(fpath), "rel_path": rel, "role": role, "inspection": info})
                    sources.append({
                        "material_id": rel,
                        "path": str(fpath),
                        "kind": "pptx",
                        "role": role,
                        "parse_status": "ok",
                        "slide_count": info["slide_count"],
                        "layouts": [l["name"] for l in info["layouts"]],
                    })
                    for sl in info["slides"]:
                        for sh in sl["shapes"]:
                            if sh.get("text"):
                                all_text_chunks.append(sh["text"])
                        if sl.get("notes"):
                            all_text_chunks.append(sl["notes"])
                except Exception as exc:
                    sources.append({"material_id": rel, "path": str(fpath), "kind": "pptx", "parse_status": "error", "error": str(exc)})
            elif ext == ".pdf":
                txt, pstatus, pmeta = _extract_pdf_text(fpath)
                if txt:
                    all_text_chunks.append(txt)
                sources.append({
                    "material_id": rel,
                    "path": str(fpath),
                    "kind": "pdf",
                    "parse_status": pstatus,
                    "chars": len(txt),
                    "meta": pmeta,
                    "excerpt": txt[:2000],
                })
            elif ext in IMAGE_EXTS:
                raw = fpath.read_bytes()
                px = read_image_size(raw, ext)
                images.append({"material_id": rel, "path": str(fpath), "rel_path": rel, "pixel_size": list(px) if px else None, "bytes": len(raw)})
                sources.append({"material_id": rel, "path": str(fpath), "kind": "image", "parse_status": "ok" if raw else "error", "pixel_size": list(px) if px else None, "bytes": len(raw)})
            elif ext in (".csv", ".tsv"):
                try:
                    txt, tmeta = _parse_csv_summary(fpath)
                    all_text_chunks.append(txt)
                    sources.append({"material_id": rel, "path": str(fpath), "kind": ext.lstrip("."), "parse_status": "ok", "meta": tmeta, "excerpt": txt[:1500]})
                except Exception as exc:
                    sources.append({"material_id": rel, "path": str(fpath), "kind": ext.lstrip("."), "parse_status": "error", "error": str(exc)})
            elif ext in TEXT_EXTS:
                try:
                    txt = fpath.read_text(encoding="utf-8", errors="replace")
                    all_text_chunks.append(txt)
                    sources.append({"material_id": rel, "path": str(fpath), "kind": ext.lstrip("."), "parse_status": "ok", "chars": len(txt), "excerpt": txt[:2000]})
                except Exception as exc:
                    sources.append({"material_id": rel, "path": str(fpath), "kind": ext.lstrip("."), "parse_status": "error", "error": str(exc)})

    # Identify explicit template_path / starting_deck_path from workorder or case.json
    template_path: Optional[Path] = None
    starting_deck_path: Optional[Path] = None
    for src_obj in (workorder_obj, case_obj, material_obj):
        if not isinstance(src_obj, dict):
            continue
        for k in ("template_path", "target_template", "template"):
            if template_path is None:
                cand = _resolve_input_ref(input_dir, src_obj.get(k))
                if cand and cand.suffix.lower() == ".pptx":
                    template_path = cand
        for k in ("starting_deck_path", "starting_deck", "source_deck", "input_pptx", "deck_path"):
            if starting_deck_path is None:
                cand = _resolve_input_ref(input_dir, src_obj.get(k))
                if cand and cand.suffix.lower() == ".pptx":
                    starting_deck_path = cand

    for pf in pptx_files:
        p = Path(pf["path"])
        if pf["role"] == "template" and template_path is None:
            template_path = p
        elif pf["role"] == "starting_deck" and starting_deck_path is None:
            starting_deck_path = p
    if template_path is None and starting_deck_path is None and len(pptx_files) == 1:
        # Heuristic: if task mentions edit/revise/adapt and slide_count > 0, likely starting_deck; else template
        pf = pptx_files[0]
        if pf["inspection"]["slide_count"] > 1 or re.search(r"\b(edit|revise|adapt|update|compress|expand|修改|编辑|压缩|改写)\b", task_text, re.I):
            starting_deck_path = Path(pf["path"])
        else:
            template_path = Path(pf["path"])

    # Determine requested mode, slide count, audience, duration, language
    combined_meta = {}
    for d in (case_obj, workorder_obj):
        if isinstance(d, dict):
            combined_meta.update(d)

    mode = str(combined_meta.get("mode", "")).strip().lower()
    if not mode:
        if starting_deck_path is not None and template_path is not None:
            mode = "adapt"
        elif starting_deck_path is not None:
            mode = "edit"
        else:
            mode = "generate"

    target_slide_count = combined_meta.get("target_slide_count") or combined_meta.get("slide_count") or combined_meta.get("num_slides")
    audience = combined_meta.get("audience") or combined_meta.get("target_audience") or "academic researchers"
    duration_min = combined_meta.get("duration_minutes") or combined_meta.get("time_limit_minutes") or combined_meta.get("duration")
    language = combined_meta.get("language") or ("zh-CN" if re.search(r"[\u4e00-\u9fff]", task_text) else "en")

    merged_text = "\n\n".join(all_text_chunks)
    fact_index = _collect_numbers_and_labels(merged_text)

    # Check if there is any usable scientific material besides empty/corrupt case.json
    usable_sources = [s for s in sources if s.get("parse_status") == "ok" and s.get("material_id") not in ("case.json",)]
    if isinstance(case_obj, dict) and any(k in case_obj for k in ("paper_text", "abstract", "sections", "content", "slides", "data")):
        usable_sources.append({"material_id": "case.json#inline", "parse_status": "ok"})

    return {
        "case_id": case_id,
        "case_valid": case_valid,
        "case_error": case_err,
        "case_obj": case_obj if isinstance(case_obj, dict) else {},
        "workorder_obj": workorder_obj if isinstance(workorder_obj, dict) else {},
        "material_obj": material_obj if isinstance(material_obj, dict) else {},
        "contract_fields": contract_fields,
        "contract_kind": contract_kind,
        "contract_explicit": contract_explicit,
        "mode": mode,
        "target_slide_count": target_slide_count,
        "audience": audience,
        "duration_minutes": duration_min,
        "language": language,
        "template_path": str(template_path) if template_path else None,
        "starting_deck_path": str(starting_deck_path) if starting_deck_path else None,
        "pptx_files": pptx_files,
        "images": images,
        "sources": sources,
        "fact_index": fact_index,
        "has_usable_material": len(usable_sources) > 0,
        "task_text": task_text,
    }
