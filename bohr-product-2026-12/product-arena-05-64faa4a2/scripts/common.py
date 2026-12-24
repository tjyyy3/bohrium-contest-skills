#!/usr/bin/env python3
"""Shared stdlib utilities for Methods & Experiments Writing Skill."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import configparser
import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


SIX_PILLARS: tuple[str, ...] = (
    "method_steps",
    "experimental_setup",
    "parameters_and_provenance",
    "datasets_and_splits",
    "baselines_and_controls",
    "reproducibility_and_limitations",
)

PHASE_PREFIXES: tuple[str, ...] = (
    "train",
    "val",
    "valid",
    "validation",
    "dev",
    "test",
    "eval",
    "evaluation",
    "infer",
    "inference",
    "baseline",
    "control",
    "ablation",
)

CANONICAL_PARAM_ALIASES: dict[str, str] = {
    "lr": "learning_rate",
    "learning_rate": "learning_rate",
    "init_lr": "learning_rate",
    "base_lr": "learning_rate",
    "step_size_lr": "learning_rate",
    "bs": "batch_size",
    "batch_size": "batch_size",
    "train_batch_size": "batch_size",
    "per_device_train_batch_size": "batch_size",
    "eval_batch_size": "eval_batch_size",
    "val_batch_size": "eval_batch_size",
    "test_batch_size": "test_batch_size",
    "epochs": "epochs",
    "epoch": "epochs",
    "num_epochs": "epochs",
    "max_epochs": "epochs",
    "n_epochs": "epochs",
    "train_epochs": "epochs",
    "seed": "random_seed",
    "seeds": "random_seed",
    "random_seed": "random_seed",
    "rng_seed": "random_seed",
    "manual_seed": "random_seed",
    "wd": "weight_decay",
    "weight_decay": "weight_decay",
    "l2_decay": "weight_decay",
    "l2_reg": "weight_decay",
    "dropout": "dropout",
    "dropout_rate": "dropout",
    "p_drop": "dropout",
    "optimizer": "optimizer",
    "opt": "optimizer",
    "scheduler": "lr_scheduler",
    "lr_scheduler": "lr_scheduler",
    "warmup_steps": "warmup_steps",
    "warmup_epochs": "warmup_epochs",
    "warmup_ratio": "warmup_ratio",
    "max_length": "max_seq_len",
    "max_seq_len": "max_seq_len",
    "seq_len": "max_seq_len",
    "context_length": "max_seq_len",
    "grad_clip": "grad_clip",
    "max_grad_norm": "grad_clip",
    "clip_norm": "grad_clip",
    "repeats": "repeats",
    "n_repeats": "repeats",
    "num_runs": "repeats",
    "n_runs": "repeats",
    "replicates": "repeats",
    "n_replicates": "repeats",
    "k_folds": "cv_folds",
    "n_folds": "cv_folds",
    "cv_folds": "cv_folds",
    "folds": "cv_folds",
    "temperature": "temperature",
    "temp": "temperature",
    "temp_c": "temperature",
    "reaction_temp": "temperature",
    "ph": "ph",
    "buffer_ph": "ph",
    "concentration": "concentration",
    "conc": "concentration",
    "molarity": "concentration",
    "dt": "time_step",
    "delta_t": "time_step",
    "timestep": "time_step",
    "time_step": "time_step",
    "mesh_size": "grid_resolution",
    "grid_size": "grid_resolution",
    "resolution": "grid_resolution",
    "split": "split_ratio",
    "split_ratio": "split_ratio",
    "train_val_test_split": "split_ratio",
    "test_size": "test_size",
    "val_size": "val_size",
    "precision": "precision",
    "dtype": "precision",
    "early_stopping_patience": "early_stopping_patience",
    "patience": "early_stopping_patience",
    "hidden_dim": "hidden_dim",
    "hidden_size": "hidden_dim",
    "num_layers": "num_layers",
    "n_layers": "num_layers",
    "num_heads": "num_heads",
    "n_heads": "num_heads",
    "top_k": "top_k",
    "top_p": "top_p",
}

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
    "result_file",
    "additionalProperties",
    "$schema",
    "examples",
}

_NUM_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([a-zA-Z%°µμ/·\-]*)\s*$"
)
_GENERAL_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)(?![A-Za-z0-9_])"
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


def read_text_safe(
    path: Path, max_bytes: int = 2_000_000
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

    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]

    if b"\x00" in raw[:8192]:
        return None, None, "binary_file", truncated

    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw.decode(enc), enc, None, truncated
        except UnicodeDecodeError:
            continue
    return None, None, "encoding_error", truncated


def extract_pdf_text(path: Path) -> dict[str, Any]:
    """Attempt lawful local PDF text extraction via pdftotext or installed Python libs."""
    result: dict[str, Any] = {
        "text": "",
        "method": "none",
        "needs_ocr": False,
        "error": None,
    }
    if not path.exists():
        result["error"] = "missing_material"
        return result

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                text = proc.stdout or ""
                result["text"] = text
                result["method"] = "pdftotext"
                if len(text.strip()) < 40 and path.stat().st_size > 200:
                    result["needs_ocr"] = True
                return result
        except (OSError, subprocess.SubprocessError) as exc:
            result["error"] = f"pdftotext_failed: {exc}"

    for mod_name in ("pypdf", "PyPDF2", "fitz"):
        try:
            if mod_name in ("pypdf", "PyPDF2"):
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                pages = [(p.extract_text() or "") for p in reader.pages]
                text = "\n\n".join(pages)
                result["text"] = text
                result["method"] = mod_name
                if len(text.strip()) < 40 and path.stat().st_size > 200:
                    result["needs_ocr"] = True
                return result
            if mod_name == "fitz":
                fitz = __import__("fitz")
                doc = fitz.open(str(path))
                pages = [page.get_text("text") for page in doc]
                doc.close()
                text = "\n\n".join(pages)
                result["text"] = text
                result["method"] = "pymupdf"
                if len(text.strip()) < 40 and path.stat().st_size > 200:
                    result["needs_ocr"] = True
                return result
        except Exception:
            continue

    # Fallback check: inspect raw header to distinguish corrupted vs scanned/no-extractor PDF
    try:
        head = path.read_bytes()[:16]
    except OSError:
        result["error"] = "permission_or_read_error"
        return result

    if not head.startswith(b"%PDF"):
        result["error"] = "malformed_pdf"
    else:
        result["needs_ocr"] = True
        result["error"] = "pdf_extractor_unavailable_or_scanned"
    return result


def canonicalize_param_name(raw_name: str) -> str:
    cleaned = raw_name.strip().lstrip("-").lower()
    cleaned = re.sub(r"[\s\-]+", "_", cleaned)
    parts = [p for p in cleaned.split(".") if p]
    if not parts:
        return cleaned

    leaf = parts[-1]
    mapped_leaf = CANONICAL_PARAM_ALIASES.get(leaf, leaf)

    # Preserve phase/scope prefix when parent indicates val/test/eval/baseline
    if len(parts) >= 2:
        parent = parts[-2]
        if parent in PHASE_PREFIXES and parent != "train":
            if not mapped_leaf.startswith(parent + "_"):
                return f"{parent}_{mapped_leaf}"
    return mapped_leaf


def parse_numeric_with_unit(raw: Any) -> tuple[float | None, str]:
    if isinstance(raw, bool):
        return None, ""
    if isinstance(raw, (int, float)):
        if math.isfinite(float(raw)):
            return float(raw), ""
        return None, ""
    s = str(raw).strip()
    m = _NUM_UNIT_RE.match(s)
    if not m:
        return None, ""
    num_s = m.group(1).replace(",", "")
    unit = m.group(2).strip().lower()
    try:
        val = float(num_s)
    except ValueError:
        return None, ""
    if not math.isfinite(val):
        return None, ""
    return val, unit


def values_equivalent(v1: Any, v2: Any) -> bool:
    s1 = re.sub(r"\s+", " ", str(v1).strip()).strip("\"'").lower()
    s2 = re.sub(r"\s+", " ", str(v2).strip()).strip("\"'").lower()
    if s1 == s2:
        return True
    # Normalize bracketed lists like "[42, 43]" vs "42, 43"
    if s1.strip("[]()") == s2.strip("[]()"):
        return True
    n1, u1 = parse_numeric_with_unit(s1)
    n2, u2 = parse_numeric_with_unit(s2)
    if n1 is not None and n2 is not None and u1 == u2:
        if n1 == n2:
            return True
        denom = max(abs(n1), abs(n2), 1e-12)
        return abs(n1 - n2) / denom <= 1e-9
    return False


def strip_inline_comment(val: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(val):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or val[idx - 1].isspace():
                return val[:idx].strip()
    return val.strip()


def parse_simple_yaml(text: str) -> list[tuple[str, str, int]]:
    """Stdlib indentation-aware YAML subset parser returning (dotted_key, value_str, line_no)."""
    entries: list[tuple[str, str, int]] = []
    stack: list[tuple[int, str]] = []
    list_buf: dict[str, tuple[int, list[str]]] = {}

    def flush_lists(min_indent: int) -> None:
        to_del = []
        for k, (ln, items) in list_buf.items():
            if not stack or min_indent <= stack[-1][0]:
                entries.append((k, "[" + ", ".join(items) + "]", ln))
                to_del.append(k)
        for k in to_del:
            del list_buf[k]

    lines = text.splitlines()
    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped in ("---", "..."):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if stripped.startswith("- "):
            item = strip_inline_comment(stripped[2:]).strip("\"'")
            if stack:
                cur_key = ".".join(p for _, p in stack)
                if cur_key not in list_buf:
                    list_buf[cur_key] = (line_no, [])
                list_buf[cur_key][1].append(item)
            continue

        m = re.match(r"^([A-Za-z0-9_.\-/]+)\s*:\s*(.*)$", stripped)
        if not m:
            continue
        key = m.group(1).strip()
        val_raw = strip_inline_comment(m.group(2))

        while stack and indent <= stack[-1][0]:
            popped_key = ".".join(p for _, p in stack)
            if popped_key in list_buf:
                ln, items = list_buf.pop(popped_key)
                entries.append((popped_key, "[" + ", ".join(items) + "]", ln))
            stack.pop()

        dotted = ".".join([p for _, p in stack] + [key])
        if val_raw == "" or val_raw in ("|", ">", "|-", ">-"):
            stack.append((indent, key))
        else:
            val_clean = val_raw.strip("\"'")
            entries.append((dotted, val_clean, line_no))

    for k, (ln, items) in list_buf.items():
        entries.append((k, "[" + ", ".join(items) + "]", ln))
    return entries


def parse_toml_entries(text: str) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
            lines = text.splitlines()
            flat: list[tuple[str, Any]] = []
            _flatten_dict(data, "", flat)
            for k, v in flat:
                leaf = k.split(".")[-1]
                ln = _find_key_line(lines, leaf)
                entries.append((k, _scalar_to_str(v), ln))
            return entries
        except Exception:
            pass
    # Fallback regex key=value parser
    section = ""
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        s = strip_inline_comment(raw_line).strip()
        if not s:
            continue
        sec_m = re.match(r"^\[([^\]]+)\]$", s)
        if sec_m:
            section = sec_m.group(1).strip()
            continue
        kv_m = re.match(r"^([A-Za-z0-9_.\-]+)\s*=\s*(.+)$", s)
        if kv_m:
            k = f"{section}.{kv_m.group(1)}" if section else kv_m.group(1)
            entries.append((k, kv_m.group(2).strip().strip("\"'"), line_no))
    return entries


def parse_ini_entries(text: str) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    lines = text.splitlines()
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
        for sec in cp.sections():
            for k, v in cp.items(sec):
                ln = _find_key_line(lines, k)
                entries.append((f"{sec}.{k}", v.strip(), ln))
        if entries:
            return entries
    except Exception:
        pass
    for line_no, raw_line in enumerate(lines, start=1):
        s = strip_inline_comment(raw_line).strip()
        if not s or s.startswith("["):
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)\s*[=:]\s*(.+)$", s)
        if m:
            entries.append((m.group(1).strip(), m.group(2).strip().strip("\"'"), line_no))
    return entries


def _flatten_dict(obj: Any, prefix: str, out: list[tuple[str, Any]]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                _flatten_dict(v, full, out)
            else:
                out.append((full, v))
    elif prefix:
        out.append((prefix, obj))


def _scalar_to_str(val: Any) -> str:
    if isinstance(val, list):
        return "[" + ", ".join(str(x) for x in val) + "]"
    return str(val)


def _find_key_line(lines: list[str], key: str) -> int:
    pat = re.compile(rf'(?:^|["\'\s]){re.escape(key)}(?:["\'\s]*[:=])')
    for idx, line in enumerate(lines, start=1):
        if pat.search(line):
            return idx
    return 1


def parse_json_entries(text: str) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    try:
        data = json.loads(text, parse_constant=_reject_non_finite_constant)
    except Exception:
        return entries
    if not isinstance(data, dict):
        return entries
    lines = text.splitlines()
    flat: list[tuple[str, Any]] = []
    _flatten_dict(data, "", flat)
    for k, v in flat:
        if isinstance(v, (dict,)) or (isinstance(v, list) and len(v) > 20):
            continue
        leaf = k.split(".")[-1]
        ln = _find_key_line(lines, leaf)
        entries.append((k, _scalar_to_str(v), ln))
    return entries


def parse_csv_summary(text: str, delimiter: str = ",") -> dict[str, Any]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    if not rows:
        return {"headers": [], "row_count": 0, "sample_rows": []}
    headers = [h.strip() for h in rows[0]]
    data_rows = rows[1:]
    return {
        "headers": headers[:30],
        "row_count": len(data_rows),
        "sample_rows": data_rows[:5],
    }


def extract_output_contract(case_obj: dict[str, Any] | None) -> dict[str, Any]:
    """Schema-agnostic extraction of case_id, required fields, and artifacts from case.json."""
    plan: dict[str, Any] = {
        "case_id": None,
        "required_fields": [],
        "optional_fields": [],
        "expected_artifacts": [],
        "metadata_labels": {},
        "raw_contract": None,
        "notes": [],
    }
    if not isinstance(case_obj, dict):
        plan["notes"].append("case.json missing or non-object; using default methods-writing contract.")
        plan["required_fields"] = ["case_id", "status"]
        return plan

    for id_key in ("case_id", "id", "task_id", "sample_id"):
        if case_obj.get(id_key):
            plan["case_id"] = str(case_obj[id_key])
            break

    # Record declared labels separately so agent treats them with caution
    for label_key in ("domain", "field", "discipline", "topic", "category", "tags", "language"):
        if label_key in case_obj and case_obj[label_key] is not None:
            plan["metadata_labels"][label_key] = case_obj[label_key]

    contract = case_obj.get("output_contract")
    if contract is None:
        contract = case_obj.get("output_schema") or case_obj.get("expected_output")
    plan["raw_contract"] = contract

    req: list[str] = []
    opt: list[str] = []
    artifacts: list[str] = []

    def add_req(name: str) -> None:
        n = name.strip()
        if n and n not in req:
            req.append(n)

    def add_opt(name: str) -> None:
        n = name.strip()
        if n and n not in req and n not in opt:
            opt.append(n)

    def add_art(item: Any) -> None:
        if isinstance(item, str) and item.strip():
            if item.strip() not in artifacts:
                artifacts.append(item.strip())
        elif isinstance(item, dict):
            for k in ("path", "filename", "file", "name"):
                if isinstance(item.get(k), str) and item[k].strip():
                    if item[k].strip() not in artifacts:
                        artifacts.append(item[k].strip())
                    break

    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                add_req(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                if item.get("required", True):
                    add_req(item["name"])
                else:
                    add_opt(item["name"])
    elif isinstance(contract, dict):
        # 1. JSON Schema style: required + properties
        if isinstance(contract.get("required"), list):
            for k in contract["required"]:
                if isinstance(k, str):
                    add_req(k)
        if isinstance(contract.get("properties"), dict):
            for k in contract["properties"]:
                if isinstance(k, str):
                    if k in req or not contract.get("required"):
                        add_req(k)
                    else:
                        add_opt(k)

        # 2. Explicit required_fields / fields / keys
        for list_key in ("required_fields", "fields", "keys"):
            val = contract.get(list_key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        add_req(item)
                    elif isinstance(item, dict) and isinstance(item.get("name"), str):
                        add_req(item["name"])
            elif isinstance(val, dict):
                for k, spec in val.items():
                    if isinstance(spec, dict) and spec.get("required") is False:
                        add_opt(str(k))
                    else:
                        add_req(str(k))

        if isinstance(contract.get("optional_fields"), list):
            for item in contract["optional_fields"]:
                if isinstance(item, str):
                    add_opt(item)

        # 3. Artifacts / files
        for art_key in ("artifacts", "files", "expected_files", "expected_artifacts", "deliverables"):
            val = contract.get(art_key)
            if isinstance(val, list):
                for item in val:
                    add_art(item)
            elif isinstance(val, dict):
                for k, v in val.items():
                    if isinstance(v, str):
                        add_art(v)
                    else:
                        add_art(k)

        # 4. Flat mapping fallback: {field_name: type_or_description}
        if not req and not opt:
            for k, v in contract.items():
                if k in CONTRACT_META_KEYS:
                    continue
                if isinstance(v, dict) and v.get("required") is False:
                    add_opt(k)
                else:
                    add_req(k)

    # Also inspect top-level required_fields / expected_files
    if isinstance(case_obj.get("required_fields"), list):
        for k in case_obj["required_fields"]:
            if isinstance(k, str):
                add_req(k)
    for art_key in ("expected_files", "expected_artifacts", "artifacts"):
        val = case_obj.get(art_key)
        if isinstance(val, list):
            for item in val:
                add_art(item)

    add_req("case_id")
    plan["required_fields"] = req
    plan["optional_fields"] = opt
    plan["expected_artifacts"] = artifacts
    return plan


def infer_file_role(rel_path: str, text_sample: str = "") -> str:
    low = rel_path.lower().replace("\\", "/")
    name = Path(low).name
    ext = Path(low).suffix

    if name in ("case.json", "task.md", "prompt.md", "instruction.md"):
        return "task_spec"
    if ext == ".pdf":
        return "pdf_paper"
    if ext in (".yaml", ".yml", ".toml", ".ini", ".cfg", ".env") or "config" in name or "hparams" in name:
        return "config"
    if ext in (".log", ".out", ".err") or "log" in name or "stdout" in name or "stderr" in name:
        return "log"
    if ext in (".py", ".sh", ".bash", ".r", ".m", ".cpp", ".c", ".jl", ".js", ".ts"):
        return "code"
    if ext in (".csv", ".tsv"):
        return "table"
    if "data" in name or "split" in name or "dataset" in name or "readme" in name:
        return "dataset_doc"
    if ext in (".tex", ".md", ".txt", ".rst"):
        if any(tok in name for tok in ("draft", "method", "paper", "manuscript", "section", "exp", "note", "protocol")):
            return "manuscript_draft"
        if ext == ".txt":
            sample_low = text_sample[:2000].lower()
            if any(tok in sample_low for tok in ("info ", "info -", "warning:", "error:", "nvidia", "cuda")):
                if "method" not in sample_low and "abstract" not in sample_low and "step 1" not in sample_low:
                    return "log"
        return "manuscript_draft"
    if ext == ".json":
        if any(tok in name for tok in ("metric", "result", "eval", "score", "summary")):
            return "log"
        return "config"
    return "other"


def extract_numeric_tokens(text: str) -> list[dict[str, Any]]:
    """Extract numeric tokens with line numbers for provenance inventory."""
    tokens: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for m in _GENERAL_NUM_RE.finditer(line):
            raw = m.group(1)
            val, _ = parse_numeric_with_unit(raw)
            if val is not None:
                tokens.append({"raw": raw, "value": val, "line": line_no})
    return tokens


def format_num_key(val: float) -> str:
    """Stable canonical key for numeric set membership (1e-4 == 0.0001)."""
    if val == 0.0:
        return "0"
    return f"{val:.10g}"
