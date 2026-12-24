#!/usr/bin/env python3
"""Shared stdlib-first utilities for Paper Summaries & Structured Notes Skill."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Any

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
    ".toml", ".ini", ".cfg", ".log", ".html", ".htm", ".py", ".r", ".bib",
}

OFFICE_DIAGRAM_EXTS: set[str] = {".docx", ".pptx", ".xlsx", ".drawio", ".odp", ".odt"}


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
    except PermissionError:
        return None, None, "permission_or_read_error", False
    except OSError:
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
                if isinstance(v, list):
                    for item in v:
                        if isinstance(item, str) and item.strip():
                            name = item.strip().replace("\\", "/")
                            if name.startswith("/app/output/"):
                                name = name[len("/app/output/"):]
                            if name != "result.json" and name not in out:
                                out.append(name)
                elif isinstance(v, str) and v.strip():
                    name = v.strip().replace("\\", "/")
                    if name.startswith("/app/output/"):
                        name = name[len("/app/output/"):]
                    if name != "result.json" and name not in out:
                        out.append(name)
            _collect_output_filenames(v, out)


def extract_output_contract(case_obj: dict[str, Any], task_text: str = "") -> dict[str, Any]:
    """Parse dynamic output_contract across flat dict, list, or JSON Schema shapes."""
    case_id = case_obj.get("case_id") or case_obj.get("id") or "unknown_case"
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
        if n not in field_specs:
            field_specs[n] = spec

    def add_opt(name: str, spec: Any = "any") -> None:
        n = name.strip()
        if not n or n in required_fields:
            return
        if n not in optional_fields:
            optional_fields.append(n)
        if n not in field_specs:
            field_specs[n] = spec

    oc = case_obj.get("output_contract")
    if isinstance(oc, dict):
        # JSON Schema form: properties + required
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
        # Flat dict form: {"case_id": "string", "answer": "string", ...}
        for k, v in oc.items():
            if k in CONTRACT_META_KEYS:
                continue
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

    # Top-level fallback keys in case_obj
    if isinstance(case_obj.get("required_fields"), list):
        for fname in case_obj["required_fields"]:
            if isinstance(fname, str):
                add_req(fname)

    if "case_id" not in required_fields:
        required_fields.insert(0, "case_id")
        field_specs.setdefault("case_id", "string")

    _collect_output_filenames(case_obj, expected_output_files)
    if task_text:
        for m in re.finditer(r"/app/output/([A-Za-z0-9_.\-/]+\.[A-Za-z0-9]{1,8})", task_text):
            fname = m.group(1).strip().rstrip(".,;:)`\"'")
            if fname and fname != "result.json" and fname not in expected_output_files:
                expected_output_files.append(fname)

    return {
        "case_id": str(case_id),
        "required_fields": required_fields,
        "optional_fields": optional_fields,
        "field_specs": field_specs,
        "expected_output_files": expected_output_files,
    }


def _unescape_pdf_literal(raw: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 92 and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            esc_map = {110: 10, 114: 13, 116: 9, 98: 8, 102: 12, 40: 40, 41: 41, 92: 92}
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
            if 48 <= nxt <= 55:  # octal
                oct_digits = raw[i + 1 : i + 4]
                m = re.match(rb"[0-7]{1,3}", oct_digits)
                if m:
                    out.append(int(m.group(0), 8) & 0xFF)
                    i += 1 + len(m.group(0))
                    continue
        out.append(b)
        i += 1
    if out.startswith(b"\xfe\xff"):
        return out[2:].decode("utf-16-be", errors="replace")
    return out.decode("utf-8", errors="replace")


def _extract_pdf_streams_stdlib(data: bytes) -> list[str]:
    """Pure-Python fallback to extract literal text from uncompressed or FlateDecode PDF content streams."""
    # Split candidate pages by /Type /Page occurrences or stream blocks
    streams: list[bytes] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, flags=re.DOTALL):
        body = m.group(1)
        header_window = data[max(0, m.start() - 256) : m.start()]
        if b"/FlateDecode" in header_window:
            try:
                body = zlib.decompress(body)
            except zlib.error:
                continue
        if b"BT" in body and (b"Tj" in body or b"TJ" in body):
            streams.append(body)

    pages: list[str] = []
    for st in streams:
        lines: list[str] = []
        for bt in re.finditer(rb"BT(.*?)ET", st, flags=re.DOTALL):
            blk = bt.group(1)
            parts: list[str] = []
            for tok in re.finditer(rb"\((?:\\.|[^\\)])*\)\s*(?=Tj|['\"])|\[(.*?)\]\s*TJ", blk, flags=re.DOTALL):
                if tok.group(1) is not None:
                    arr = tok.group(1)
                    for sub in re.finditer(rb"\(((?:\\.|[^\\)])*)\)", arr, flags=re.DOTALL):
                        parts.append(_unescape_pdf_literal(sub.group(1)))
                else:
                    lit = tok.group(0)
                    lit_inner = lit[1 : lit.rfind(b")")]
                    parts.append(_unescape_pdf_literal(lit_inner))
            joined = "".join(parts).strip()
            if joined:
                lines.append(joined)
        if lines:
            pages.append("\n".join(lines))
    return pages


def _detect_two_column_risk(layout_text: str, flow_text: str) -> bool:
    layout_lines = [ln for ln in layout_text.splitlines() if ln.strip()]
    if len(layout_lines) < 12:
        return False
    split_gap_lines = sum(1 for ln in layout_lines if re.search(r"\S\s{6,}\S", ln))
    ratio = split_gap_lines / max(1, len(layout_lines))
    if ratio >= 0.22:
        return True
    # Also check high fraction of very short lines in flow mode compared to wide layout
    flow_lines = [ln.strip() for ln in flow_text.splitlines() if ln.strip()]
    if len(flow_lines) >= 20:
        short_frac = sum(1 for ln in flow_lines if 5 <= len(ln) <= 45) / len(flow_lines)
        if short_frac >= 0.72 and ratio >= 0.12:
            return True
    return False


def _meaningful_char_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]", text))


def extract_pdf_pages(path: Path, max_ocr_pages: int = 8) -> dict[str, Any]:
    """Extract PDF page-by-page with honest detection of scanned, encrypted, corrupt, and two-column PDFs."""
    result: dict[str, Any] = {
        "pages": [],
        "method": "none",
        "needs_ocr": False,
        "ocr_confidence_warning": False,
        "encrypted_or_restricted": False,
        "two_column_order_risk": False,
        "has_image_objects": False,
        "error": None,
    }
    if not path.exists():
        result["error"] = "missing_material"
        return result

    try:
        raw_bytes = path.read_bytes()
    except PermissionError:
        result["error"] = "permission_or_read_error"
        return result
    except OSError:
        result["error"] = "permission_or_read_error"
        return result

    if not raw_bytes:
        result["error"] = "empty_file"
        return result

    if b"%PDF" not in raw_bytes[:1024]:
        result["error"] = "malformed_pdf"
        return result

    encrypted_hint = b"/Encrypt" in raw_bytes
    result["has_image_objects"] = (b"/Subtype /Image" in raw_bytes or b"/Subtype/Image" in raw_bytes)

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc_flow = subprocess.run(
                [pdftotext, str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                check=False,
            )
            stderr_low = (proc_flow.stderr or "").lower()
            if "password" in stderr_low or "encrypt" in stderr_low or "permission" in stderr_low:
                result["encrypted_or_restricted"] = True
                result["error"] = "encrypted_or_restricted"
                return result
            if proc_flow.returncode == 0:
                flow_raw = proc_flow.stdout or ""
                pages = flow_raw.split("\x0c")
                if pages and not pages[-1].strip():
                    pages = pages[:-1]
                # Check layout mode for two-column detection
                layout_raw = ""
                proc_layout = subprocess.run(
                    [pdftotext, "-layout", str(path), "-"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=45,
                    check=False,
                )
                if proc_layout.returncode == 0:
                    layout_raw = proc_layout.stdout or ""
                if _detect_two_column_risk(layout_raw, flow_raw):
                    result["two_column_order_risk"] = True
                if _meaningful_char_count(flow_raw) >= 40:
                    result["pages"] = pages or [flow_raw]
                    result["method"] = "pdftotext"
                    return result
        except (OSError, subprocess.SubprocessError) as exc:
            result["error"] = f"pdftotext_failed: {exc}"

    for mod_name in ("pypdf", "PyPDF2", "fitz"):
        try:
            if mod_name in ("pypdf", "PyPDF2"):
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                if getattr(reader, "is_encrypted", False):
                    result["encrypted_or_restricted"] = True
                    result["error"] = "encrypted_or_restricted"
                    return result
                pages = [(p.extract_text() or "") for p in reader.pages]
                joined = "\n".join(pages)
                if _detect_two_column_risk(joined, joined):
                    result["two_column_order_risk"] = True
                if _meaningful_char_count(joined) >= 40:
                    result["pages"] = pages
                    result["method"] = mod_name
                    return result
            elif mod_name == "fitz":
                fitz = __import__("fitz")
                doc = fitz.open(str(path))
                if getattr(doc, "needs_pass", False) or getattr(doc, "is_encrypted", False):
                    doc.close()
                    result["encrypted_or_restricted"] = True
                    result["error"] = "encrypted_or_restricted"
                    return result
                pages = [page.get_text("text") for page in doc]
                doc.close()
                joined = "\n".join(pages)
                if _detect_two_column_risk(joined, joined):
                    result["two_column_order_risk"] = True
                if _meaningful_char_count(joined) >= 40:
                    result["pages"] = pages
                    result["method"] = "pymupdf"
                    return result
        except Exception:
            continue

    # Stdlib PDF stream fallback (when external tools are not installed)
    if encrypted_hint:
        result["encrypted_or_restricted"] = True
        result["error"] = "encrypted_or_restricted"
        return result

    stdlib_pages = _extract_pdf_streams_stdlib(raw_bytes)
    if stdlib_pages and _meaningful_char_count("\n".join(stdlib_pages)) >= 20:
        result["pages"] = stdlib_pages
        result["method"] = "stdlib_pdf_stream"
        # Simple two-column check for stdlib output if many short interleaved lines
        joined = "\n".join(stdlib_pages)
        if _detect_two_column_risk(joined, joined):
            result["two_column_order_risk"] = True
        return result

    # Scanned / image-only PDF: try optional pdftoppm + tesseract OCR if available
    result["needs_ocr"] = True
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if pdftoppm and tesseract and max_ocr_pages > 0:
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                prefix = tmp / "page"
                subprocess.run(
                    [pdftoppm, "-png", "-f", "1", "-l", str(max_ocr_pages), str(path), str(prefix)],
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
                pngs = sorted(tmp.glob("page-*.png"))
                ocr_pages: list[str] = []
                for png in pngs:
                    ocr_proc = subprocess.run(
                        [tesseract, str(png), "stdout"],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=45,
                        check=False,
                    )
                    ocr_pages.append(ocr_proc.stdout or "")
                if _meaningful_char_count("\n".join(ocr_pages)) >= 30:
                    result["pages"] = ocr_pages
                    result["method"] = "tesseract_ocr"
                    result["ocr_confidence_warning"] = True
                    return result
        except (OSError, subprocess.SubprocessError):
            pass

    result["error"] = "ocr_required"
    return result


def normalize_for_match(text: str) -> str:
    """Normalize whitespace and punctuation variants for deterministic snippet checks."""
    s = re.sub(r"\s+", " ", text.strip().lower())
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    s = s.replace("–", "-").replace("—", "-")
    return s
