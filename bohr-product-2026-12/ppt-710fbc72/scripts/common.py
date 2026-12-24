#!/usr/bin/env python3
"""Shared stdlib-first utilities for Academic PPT Template & Layout Adaptation Skill."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib
import json
import math
import re
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

EMU_PER_INCH = 914400
EMU_PER_PT = 12700

VALID_STATUSES: set[str] = {"completed", "partial", "failed"}

CONTRACT_META_KEYS: set[str] = {
    "type",
    "title",
    "description",
    "notes",
    "format",
    "version",
    "schema_version",
    "required",
    "required_fields",
    "optional_fields",
    "fields",
    "keys",
    "properties",
    "artifacts",
    "files",
    "expected_files",
    "expected_artifacts",
    "expected_output_files",
    "result_file",
    "additionalProperties",
    "$schema",
    "examples",
}

TEXT_SOURCE_EXTS: set[str] = {
    ".md", ".txt", ".tex", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".log", ".html", ".htm", ".bib",
}

IMAGE_EXTS: set[str] = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg", ".webp", ".tif", ".tiff"}

PLACEHOLDER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:TODO|TBD|FIXME|XXX|Lorem\s+ipsum)\b", re.IGNORECASE),
    re.compile(r"\[(?:FILL_ME|PLACEHOLDER|INSERT_HERE)\]"),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def assert_finite_json(obj: Any, path: str = "$") -> None:
    if isinstance(obj, bool) or obj is None or isinstance(obj, (int, str)):
        return
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float at {path}: {obj!r}")
        return
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            assert_finite_json(item, f"{path}[{idx}]")
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ValueError(f"Non-string dict key at {path}: {k!r}")
            assert_finite_json(v, f"{path}.{k}")
        return
    raise TypeError(f"Unsupported JSON type at {path}: {type(obj).__name__}")


def _reject_non_finite_constant(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant rejected: {token}")


def load_json_strict(path: Path) -> Any:
    raw = path.read_text(encoding="utf-8")
    obj = json.loads(raw, parse_constant=_reject_non_finite_constant)
    assert_finite_json(obj)
    return obj


def dump_json_strict(path: Path, obj: Any) -> None:
    assert_finite_json(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8")


def find_placeholders(obj: Any, path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            m = pat.search(obj)
            if m:
                hits.append(f"{path}: {m.group(0)!r}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            hits.extend(find_placeholders(item, f"{path}[{i}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(find_placeholders(v, f"{path}.{k}"))
    return hits


def read_text_safe(
    path: Path, max_bytes: int = 4_000_000
) -> tuple[str | None, str | None, str | None, bool]:
    """Return (text, encoding, error_code, truncated)."""
    try:
        if not path.exists():
            return None, None, "missing_material", False
        if path.is_dir():
            return None, None, "is_directory", False
        with path.open("rb") as fh:
            raw = fh.read(max_bytes + 1)
    except (PermissionError, OSError):
        return None, None, "permission_or_read_error", False

    if not raw:
        return "", "utf-8", "empty_file", False

    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]

    if b"\x00" in raw[:8192]:
        return None, None, "binary_file", truncated

    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc, None, truncated
        except UnicodeDecodeError:
            continue
    return None, None, "encoding_error", truncated


def _collect_output_filenames(obj: Any, out: list[str]) -> None:
    if isinstance(obj, str):
        for m in re.finditer(
            r"(?:/app/output/|(?<![A-Za-z0-9_.\-/])output/)([A-Za-z0-9_.\-/]+\.(?:md|txt|json|csv|tex|docx|pptx|xlsx|pdf|png|svg|html|yaml|yml))",
            obj,
        ):
            cand = m.group(1).lstrip("/")
            if cand == "result.json" or cand.endswith("/result.json"):
                continue
            if cand not in out:
                out.append(cand)
    elif isinstance(obj, list):
        for x in obj:
            _collect_output_filenames(x, out)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"expected_files", "expected_artifacts", "expected_output_files", "output_files"}:
                items = v if isinstance(v, list) else ([v] if isinstance(v, str) else [])
                for item in items:
                    if isinstance(item, str) and item.strip():
                        name = item.strip().replace("\\", "/")
                        if name.startswith("/app/output/"):
                            name = name[len("/app/output/"):]
                        if name != "result.json" and name not in out:
                            out.append(name)
            _collect_output_filenames(v, out)


def extract_output_contract(case_obj: dict[str, Any], task_text: str = "") -> dict[str, Any]:
    """Parse dynamic output_contract across flat dict, list, or JSON Schema shapes."""
    case_id = str(case_obj.get("case_id") or case_obj.get("id") or "unknown_case")
    required_fields: list[str] = []
    optional_fields: list[str] = []
    field_specs: dict[str, Any] = {}
    expected_output_files: list[str] = []

    def add_req(name: str, spec: Any = "any") -> None:
        n = name.strip()
        if not n:
            return
        if n not in required_fields:
            required_fields.append(n)
        field_specs.setdefault(n, spec)

    def add_opt(name: str, spec: Any = "any") -> None:
        n = name.strip()
        if not n or n in required_fields:
            return
        if n not in optional_fields:
            optional_fields.append(n)
        field_specs.setdefault(n, spec)

    oc = case_obj.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("properties"), dict):
            req_set = set(oc.get("required") or []) if isinstance(oc.get("required"), list) else set()
            for fname, fspec in oc["properties"].items():
                if fname in req_set or not req_set:
                    add_req(fname, fspec)
                else:
                    add_opt(fname, fspec)
        if isinstance(oc.get("required_fields"), list):
            for fname in oc["required_fields"]:
                if isinstance(fname, str):
                    add_req(fname)
        if isinstance(oc.get("optional_fields"), list):
            for fname in oc["optional_fields"]:
                if isinstance(fname, str):
                    add_opt(fname)
        if isinstance(oc.get("fields"), dict):
            for fname, fspec in oc["fields"].items():
                add_req(fname, fspec)
        elif isinstance(oc.get("fields"), list):
            for item in oc["fields"]:
                if isinstance(item, str):
                    add_req(item)
                elif isinstance(item, dict) and isinstance(item.get("name"), str):
                    if item.get("required", True):
                        add_req(item["name"], item)
                    else:
                        add_opt(item["name"], item)
        for k, v in oc.items():
            if k not in CONTRACT_META_KEYS:
                add_req(k, v)
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                add_req(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                if item.get("required", True):
                    add_req(item["name"], item)
                else:
                    add_opt(item["name"], item)

    if isinstance(case_obj.get("required_fields"), list):
        for fname in case_obj["required_fields"]:
            if isinstance(fname, str):
                add_req(fname)

    if "case_id" not in required_fields:
        required_fields.insert(0, "case_id")
        field_specs.setdefault("case_id", "string")

    _collect_output_filenames(case_obj, expected_output_files)
    if task_text:
        _collect_output_filenames(task_text, expected_output_files)

    return {
        "case_id": case_id,
        "required_fields": required_fields,
        "optional_fields": optional_fields,
        "field_specs": field_specs,
        "expected_output_files": expected_output_files,
    }


def parse_task_constraints(task_text: str, case_obj: dict[str, Any]) -> dict[str, Any]:
    """Extract audience, duration, slide count, and template/font rules from task.md & case.json."""
    combined = f"{task_text}\n{json.dumps(case_obj, ensure_ascii=False)}"
    constraints: dict[str, Any] = {
        "audience": case_obj.get("audience"),
        "duration_minutes": case_obj.get("duration_minutes") or case_obj.get("time_limit_minutes"),
        "target_slide_count": case_obj.get("target_slide_count") or case_obj.get("slide_count"),
        "slide_count_range": case_obj.get("slide_count_range"),
        "aspect_ratio": case_obj.get("aspect_ratio"),
        "language": case_obj.get("language"),
        "target_template_hint": case_obj.get("template") or case_obj.get("target_template"),
        "starting_deck_hint": case_obj.get("starting_deck") or case_obj.get("source_deck"),
    }

    if not constraints["audience"]:
        m_aud = re.search(
            r"(?:audience|受众|听众|对象)\s*[:：]\s*([^\n.;；]{2,80})",
            task_text,
            re.IGNORECASE,
        )
        if m_aud:
            constraints["audience"] = m_aud.group(1).strip()

    if constraints["duration_minutes"] is None:
        m_dur = re.search(
            r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|分钟|min)\b",
            task_text,
            re.IGNORECASE,
        )
        if m_dur:
            constraints["duration_minutes"] = float(m_dur.group(1))

    if constraints["target_slide_count"] is None and not constraints["slide_count_range"]:
        m_rng = re.search(r"(\d+)\s*[-–~到至]\s*(\d+)\s*(?:slides?|页|张)", task_text, re.IGNORECASE)
        if m_rng:
            constraints["slide_count_range"] = [int(m_rng.group(1)), int(m_rng.group(2))]
        else:
            m_cnt = re.search(
                r"(?:exactly|total|target|共|约|固定)?\s*(\d+)\s*(?:slides?|页PPT|页幻灯片|页)\b",
                task_text,
                re.IGNORECASE,
            )
            if m_cnt:
                constraints["target_slide_count"] = int(m_cnt.group(1))

    if not constraints["aspect_ratio"]:
        if "16:9" in combined:
            constraints["aspect_ratio"] = "16:9"
        elif "4:3" in combined:
            constraints["aspect_ratio"] = "4:3"

    if not constraints["language"]:
        has_zh = bool(re.search(r"[\u4e00-\u9fff]", task_text))
        constraints["language"] = "zh-CN/en" if has_zh else "en"

    return constraints


def extract_pdf_pages(pdf_path: Path) -> dict[str, Any]:
    """Extract per-page text from PDF with honest encrypted/scanned detection."""
    info: dict[str, Any] = {
        "engine": "none",
        "page_count": 0,
        "pages": [],
        "encrypted": False,
        "ocr_required": False,
        "error": None,
    }
    if not pdf_path.exists():
        info["error"] = "missing_material"
        return info

    # Quick header / encryption check
    try:
        head = pdf_path.read_bytes()
    except OSError as exc:
        info["error"] = f"read_error:{exc}"
        return info

    if not head.startswith(b"%PDF-"):
        info["error"] = "malformed_pdf_header"
        return info

    if b"/Encrypt" in head:
        # Verify with PyMuPDF if installed before concluding encrypted
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
            if doc.needs_pass or getattr(doc, "is_encrypted", False) or len(doc) == 0:
                info["encrypted"] = True
                info["error"] = "encrypted_pdf"
                return info
        except Exception:
            info["encrypted"] = True
            info["error"] = "encrypted_pdf"
            return info

    # Tier 1: PyMuPDF
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        if doc.needs_pass:
            info["encrypted"] = True
            info["error"] = "encrypted_pdf"
            return info
        pages = []
        for idx, page in enumerate(doc, start=1):
            pages.append(page.get_text("text") or "")
        info["engine"] = "pymupdf"
        info["page_count"] = len(pages)
        info["pages"] = pages
    except Exception:
        pass

    # Tier 2: pypdf
    if not info["pages"]:
        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(pdf_path))
            if reader.is_encrypted:
                info["encrypted"] = True
                info["error"] = "encrypted_pdf"
                return info
            pages = [p.extract_text() or "" for p in reader.pages]
            info["engine"] = "pypdf"
            info["page_count"] = len(pages)
            info["pages"] = pages
        except Exception:
            pass

    # Tier 3: pdftotext
    if not info["pages"] and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout:
                pages = proc.stdout.split("\x0c")
                if pages and not pages[-1].strip():
                    pages = pages[:-1]
                info["engine"] = "pdftotext"
                info["page_count"] = len(pages)
                info["pages"] = pages
        except Exception:
            pass

    # Check if scanned / low text layer
    total_chars = sum(len(p.strip()) for p in info["pages"])
    if info["page_count"] == 0 or total_chars < max(30, 15 * max(1, info["page_count"])):
        info["ocr_required"] = True
        if info["engine"] == "none":
            info["error"] = "no_pdf_text_extractor_or_scanned"

    return info


def get_image_dimensions(img_path: Path) -> tuple[int, int] | None:
    """Pure-stdlib pixel/viewport dimension probe for PNG, JPEG, GIF, BMP, SVG, and PDF."""
    if not img_path.exists() or not img_path.is_file():
        return None
    ext = img_path.suffix.lower()
    try:
        data = img_path.read_bytes()
    except OSError:
        return None

    # PNG
    if ext == ".png" or data[:8] == b"\x89PNG\r\n\x1a\n":
        if len(data) >= 24 and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            if w > 0 and h > 0:
                return int(w), int(h)

    # GIF
    if ext == ".gif" or data[:6] in (b"GIF87a", b"GIF89a"):
        if len(data) >= 10:
            w, h = struct.unpack("<HH", data[6:10])
            if w > 0 and h > 0:
                return int(w), int(h)

    # BMP
    if ext == ".bmp" or data[:2] == b"BM":
        if len(data) >= 26:
            w, h = struct.unpack("<ii", data[18:26])
            if w > 0 and abs(h) > 0:
                return int(w), int(abs(h))

    # JPEG
    if ext in {".jpg", ".jpeg"} or data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        while i + 4 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                i += 2
                continue
            if i + 4 > n:
                break
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if seg_len < 2 or i + 2 + seg_len > n:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if i + 9 <= n:
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    if w > 0 and h > 0:
                        return int(w), int(h)
            i += 2 + seg_len

    # SVG
    if ext == ".svg":
        txt = data[:16384].decode("utf-8", errors="ignore")
        m_vb = re.search(r'viewBox\s*=\s*["\']\s*[0-9.\-]+\s+[0-9.\-]+\s+([0-9.]+)\s+([0-9.]+)', txt)
        if m_vb:
            w, h = float(m_vb.group(1)), float(m_vb.group(2))
            if w > 0 and h > 0:
                return max(1, int(round(w))), max(1, int(round(h)))
        m_w = re.search(r'\bwidth\s*=\s*["\']([0-9.]+)', txt)
        m_h = re.search(r'\bheight\s*=\s*["\']([0-9.]+)', txt)
        if m_w and m_h:
            w, h = float(m_w.group(1)), float(m_h.group(1))
            if w > 0 and h > 0:
                return max(1, int(round(w))), max(1, int(round(h)))

    # Pillow fallback if available
    try:
        from PIL import Image  # type: ignore

        with Image.open(img_path) as im:
            return int(im.width), int(im.height)
    except Exception:
        pass

    return None


def probe_installed_fonts() -> dict[str, Any]:
    """Discover installed font families via fc-list when available."""
    fc = shutil.which("fc-list")
    if not fc:
        return {"available": False, "families": [], "tool": None}
    try:
        proc = subprocess.run(
            [fc, ":", "family"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode != 0:
            return {"available": False, "families": [], "tool": fc}
        families: set[str] = set()
        for line in proc.stdout.splitlines():
            for part in line.split(","):
                name = part.strip()
                if name:
                    families.add(name)
        return {"available": True, "families": sorted(families), "tool": fc}
    except Exception:
        return {"available": False, "families": [], "tool": fc}


def probe_runtime_tools() -> dict[str, Any]:
    """Detect optional tools in container without assuming availability."""
    has_pptx = False
    try:
        import pptx  # type: ignore  # noqa: F401
        has_pptx = True
    except Exception:
        pass

    has_fitz = False
    try:
        import fitz  # type: ignore  # noqa: F401
        has_fitz = True
    except Exception:
        pass

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = shutil.which("pdftoppm")
    pdftotext = shutil.which("pdftotext")
    fonts = probe_installed_fonts()

    return {
        "python_pptx": has_pptx,
        "pymupdf": has_fitz,
        "soffice": soffice,
        "pdftoppm": pdftoppm,
        "pdftotext": pdftotext,
        "font_discovery": fonts,
    }


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))


def hex_to_rgb(hex_str: str) -> tuple[int, int, int] | None:
    s = hex_str.strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    def ch(c: int) -> float:
        x = c / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float | None:
    fg = hex_to_rgb(fg_hex)
    bg = hex_to_rgb(bg_hex)
    if not fg or not bg:
        return None
    l1 = _rel_luminance(fg)
    l2 = _rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return round((hi + 0.05) / (lo + 0.05), 2)


def normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()
