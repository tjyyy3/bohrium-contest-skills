#!/usr/bin/env python3
"""Shared utilities for paper-to-academic-PPT Harbor Skill."""
import sys

sys.dont_write_bytecode = True

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ALLOWED_PACKAGE_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml",
    ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}

PLACEHOLDER_PATTERNS = [
    re.compile(r"\b(?:TODO|TBD|FIXME|LOREM IPSUM)\b", re.IGNORECASE),
    re.compile(r"\bPLACEHOLDER\b"),
    re.compile(r"\{\{[A-Za-z0-9_.-]+\}\}"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_finite(obj: Any, path: str = "root") -> None:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise ValueError(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            ensure_finite(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            ensure_finite(v, f"{path}[{i}]")


def write_json(path: Path, data: Any) -> None:
    ensure_finite(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text_safe(path: Path) -> Tuple[str, List[str]]:
    """Read UTF-8 text with fallback decoding and corruption warnings."""
    warnings: List[str] = []
    raw = path.read_bytes()
    if not raw:
        return "", ["empty_file"]
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc != "utf-8" and enc != "utf-8-sig":
                warnings.append(f"decoded_with_fallback:{enc}")
            return text, warnings
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), ["utf8_replacement_chars"]


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def estimate_text_units(text: str) -> float:
    """Estimate visual width units (CJK ~ 1.85x narrow Latin)."""
    units = 0.0
    for ch in text:
        code = ord(ch)
        if 0x4E00 <= code <= 0x9FFF or 0x3000 <= code <= 0x30FF or 0xFF00 <= code <= 0xFFEF:
            units += 1.85
        elif ch in "MW@#%&":
            units += 1.25
        elif ch in "iljt.,;:'\"!|()[] ":
            units += 0.55
        else:
            units += 0.95
    return units


def estimate_wrapped_lines(text: str, box_width_pt: float, font_pt: float) -> int:
    if not text or not text.strip():
        return 0
    usable_w = max(box_width_pt - 14.0, font_pt * 2.0)
    # Average narrow glyph ~0.52 * font_pt
    units_per_line = max(usable_w / max(font_pt * 0.52, 1.0), 4.0)
    total_lines = 0
    for para in text.splitlines():
        p = para.strip()
        if not p:
            total_lines += 1
            continue
        u = estimate_text_units(p)
        total_lines += max(1, math.ceil(u / units_per_line))
    return total_lines


def estimate_textbox_height_pt(
    paragraphs: List[str],
    box_width_pt: float,
    font_pt: float,
    line_spacing: float = 1.22,
    para_gap_pt: float = 4.0,
) -> float:
    if not paragraphs:
        return 0.0
    total_lines = sum(estimate_wrapped_lines(p, box_width_pt, font_pt) for p in paragraphs)
    gaps = max(0, len(paragraphs) - 1) * para_gap_pt
    return total_lines * font_pt * line_spacing + gaps + 10.0


def discover_system_fonts() -> Dict[str, Any]:
    fc = shutil.which("fc-list")
    if not fc:
        return {"tool": "fc-list", "available": False, "families": []}
    try:
        proc = subprocess.run(
            [fc, ":", "family"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
        )
        if proc.returncode != 0:
            return {"tool": fc, "available": False, "families": [], "error": proc.stderr.strip()[:200]}
        families = set()
        for line in proc.stdout.splitlines():
            for part in line.split(","):
                name = part.strip()
                if name:
                    families.add(name)
        return {"tool": fc, "available": True, "families": sorted(families)}
    except Exception as exc:
        return {"tool": fc, "available": False, "families": [], "error": str(exc)}


def parse_output_contract(case_obj: Dict[str, Any], task_md: str) -> Dict[str, Any]:
    case_id = str(
        case_obj.get("case_id")
        or case_obj.get("id")
        or case_obj.get("caseId")
        or "unknown_case"
    )
    oc = case_obj.get("output_contract")
    required_fields: List[str] = []
    required_files: List[str] = []
    meta_keys = {
        "required_fields", "fields", "required_files", "files", "artifacts",
        "expected_files", "description", "notes", "format", "schema",
        "properties", "required", "type", "additionalProperties",
    }

    if isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                if "." in item and "/" not in item and " " not in item and item.lower().endswith((".pptx", ".pdf", ".png", ".json", ".md", ".csv")):
                    required_files.append(item)
                else:
                    required_fields.append(item)
    elif isinstance(oc, dict):
        for k in ("required_fields", "fields", "required"):
            if isinstance(oc.get(k), list):
                required_fields.extend(str(x) for x in oc[k] if isinstance(x, str))
        if isinstance(oc.get("properties"), dict):
            if not isinstance(oc.get("required"), list):
                required_fields.extend(str(k) for k in oc["properties"].keys())
        for k in ("required_files", "files", "artifacts", "expected_files"):
            val = oc.get(k)
            if isinstance(val, list):
                required_files.extend(str(x) for x in val if isinstance(x, str))
            elif isinstance(val, dict):
                required_files.extend(str(x) for x in val.keys())
        for k in oc.keys():
            if k not in meta_keys:
                required_fields.append(str(k))

    # Deduplicate preserving order
    seen_f = set()
    req_fields_clean: List[str] = []
    for f in required_fields:
        if f not in seen_f:
            seen_f.add(f)
            req_fields_clean.append(f)

    seen_files = set()
    req_files_clean: List[str] = []
    for f in required_files:
        if f not in seen_files:
            seen_files.add(f)
            req_files_clean.append(f)

    # Extract presentation constraints from case.json & task.md
    constraints: Dict[str, Any] = {}
    for key in (
        "audience", "target_audience", "duration_minutes", "duration_min", "time_limit_min",
        "max_slides", "slide_limit", "slide_count", "target_slides", "language", "target_language",
        "output_pptx", "pptx_filename", "template", "starting_deck",
    ):
        if key in case_obj and case_obj[key] is not None:
            constraints[key] = case_obj[key]

    if "max_slides" not in constraints:
        for k in ("slide_limit", "slide_count", "target_slides"):
            if k in constraints and isinstance(constraints[k], int):
                constraints["max_slides"] = constraints[k]
                break

    if "max_slides" not in constraints and task_md:
        m = re.search(r"(?:max(?:imum)?|up to|at most|不超过|最多|限制)\s*(\d{1,2})\s*(?:slides?|页)", task_md, re.IGNORECASE)
        if m:
            constraints["max_slides"] = int(m.group(1))
        else:
            m2 = re.search(r"(\d{1,2})\s*(?:slides?|页)\s*(?:limit|上限|以内)", task_md, re.IGNORECASE)
            if m2:
                constraints["max_slides"] = int(m2.group(1))

    if "duration_min" not in constraints:
        for k in ("duration_minutes", "time_limit_min"):
            if k in constraints:
                constraints["duration_min"] = constraints[k]
                break
        if "duration_min" not in constraints and task_md:
            m = re.search(r"(\d{1,3})\s*(?:min(?:utes?)?|分钟)", task_md, re.IGNORECASE)
            if m:
                constraints["duration_min"] = int(m.group(1))

    if "language" not in constraints:
        if "target_language" in constraints:
            constraints["language"] = constraints["target_language"]
        elif task_md:
            if re.search(r"中文汇报|用中文|Chinese\s+slides|zh-CN", task_md, re.IGNORECASE):
                constraints["language"] = "zh"
            elif re.search(r"English\s+slides|in\s+English|英文汇报", task_md, re.IGNORECASE):
                constraints["language"] = "en"

    # Determine output pptx filename if requested
    output_pptx = (
        constraints.get("output_pptx")
        or constraints.get("pptx_filename")
        or next((f for f in req_files_clean if f.lower().endswith(".pptx")), None)
        or "presentation.pptx"
    )

    return {
        "case_id": case_id,
        "required_fields": req_fields_clean,
        "required_files": req_files_clean,
        "constraints": constraints,
        "output_pptx_name": Path(output_pptx).name,
        "raw_output_contract": oc,
    }


def extract_fig_table_refs(text: str) -> Dict[str, List[str]]:
    """Extract canonical figure and table identifiers like Fig. 1, Figure 2a, Table 3, 图 1, 表 2."""
    figs = set()
    tables = set()
    for m in re.finditer(r"\b(?:Fig(?:ure)?\.?\s*)(\d+[A-Za-z]?)\b", text, re.IGNORECASE):
        figs.add(f"Fig.{m.group(1).lower()}")
    for m in re.finditer(r"图\s*(\d+[A-Za-z]?)", text):
        figs.add(f"Fig.{m.group(1).lower()}")
    for m in re.finditer(r"\b(?:Table|Tab\.?)\s*(\d+[A-Za-z]?)\b", text, re.IGNORECASE):
        tables.add(f"Table.{m.group(1).lower()}")
    for m in re.finditer(r"表\s*(\d+[A-Za-z]?)", text):
        tables.add(f"Table.{m.group(1).lower()}")
    return {"figures": sorted(figs), "tables": sorted(tables)}


def extract_significant_numbers(text: str) -> List[str]:
    """Extract quantitative measurements/decimals/percents/p-values for grounding audit."""
    nums: List[str] = []
    # Skip slide-like numbering or bare single integers 1..9 unless followed by unit/%
    pattern = re.compile(
        r"(?:[-+]?\d+\.\d+%?|[-+]?\d+(?:\.\d+)?[eE][-+]?\d+|\b\d+(?:\.\d+)?\s*(?:%|ms|s|min|h|Hz|kHz|MHz|GHz|nm|um|µm|mm|cm|m|km|mg|g|kg|mL|L|K|°C|eV|kcal|kJ|GB|MB|KB|x|×)\b)"
    )
    for m in pattern.finditer(text or ""):
        token = re.sub(r"\s+", "", m.group(0))
        if token not in nums:
            nums.append(token)
    return nums


def find_png_jpeg_size(img_path: Path) -> Optional[Tuple[int, int]]:
    """Pure-stdlib image dimensions reader for PNG and JPEG."""
    try:
        data = img_path.read_bytes()
    except OSError:
        return None
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        return (w, h) if w > 0 and h > 0 else None
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        idx = 2
        n = len(data)
        while idx + 4 < n:
            if data[idx] != 0xFF:
                idx += 1
                continue
            marker = data[idx + 1]
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                idx += 2
                continue
            if idx + 4 > n:
                break
            seg_len = int.from_bytes(data[idx + 2:idx + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if idx + 9 <= n:
                    h = int.from_bytes(data[idx + 5:idx + 7], "big")
                    w = int.from_bytes(data[idx + 7:idx + 9], "big")
                    return (w, h) if w > 0 and h > 0 else None
            if seg_len < 2:
                break
            idx += 2 + seg_len
    return None
