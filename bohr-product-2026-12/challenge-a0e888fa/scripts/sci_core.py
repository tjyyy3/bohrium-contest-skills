"""Shared, dependency-light core for the weekly-skill research data packages.

Only numpy / pandas / scipy are required.  Everything is deterministic: no
random state affects reported statistics unless a bootstrap seed is stated.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import platform
import re
import shutil
import sqlite3
import sys
import unicodedata
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import pandas as pd

VERSION = "1.0.0"
MAX_RESULT_ITEMS = 400

# Okabe-Ito: colour-blind safe palette (black added for grayscale).
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
LINESTYLES = ["-", "--", "-.", ":", "-", "--", "-.", ":"]
HATCHES = ["", "//", "\\\\", "xx", "..", "++", "**", "oo"]

MISSING_TOKENS = {
    "", "na", "n/a", "n.a.", "nan", "null", "none", "nil", "missing", "unknown", "unk", "?", ".", "n.d.", "n/d",
    "-", "--", "---", "\u2014", "\u2013", "\u2212", "/", "\\", "-999", "-999.0", "-9999", "-9999.0",
    "-8888", "99999", "999999", "#n/a", "#na", "nd", "bdl", "bld", "<lod", "<dl", "<loq", "<llod", "<lloq", "<mdl",
    "<limit", "below lod", "below_lod", "below loq", "below detection", "below_detection",
    "not tested", "not_tested", "not measured", "untested", "n.t.",
    "\u672a\u68c0\u6d4b", "\u672a\u68c0\u51fa", "\u672a\u6d4b\u5b9a", "\u4f4e\u4e8e\u68c0\u51fa\u9650", "\u4f4e\u4e8e\u5b9a\u91cf\u9650",
    "\u672a\u6d4b", "\u672a\u6d4b\u91cf", "\u7f3a\u5931", "\u65e0\u6570\u636e", "\u7a7a", "\u4e0d\u8be6",
}
DETECTION_TOKENS = {
    "\u672a\u68c0\u51fa", "\u4f4e\u4e8e\u68c0\u51fa\u9650", "\u4f4e\u4e8e\u5b9a\u91cf\u9650",
    "bdl", "bld", "<lod", "<dl", "<loq", "<llod", "<lloq", "<mdl", "<limit",
    "below lod", "below_lod", "below loq", "below detection", "below_detection",
}
NOT_TESTED_TOKENS = {
    "\u672a\u68c0\u6d4b", "\u672a\u6d4b", "\u672a\u6d4b\u91cf", "\u672a\u6d4b\u5b9a",
    "not tested", "not_tested", "not measured", "untested", "n.t.",
}

DATE_PATTERNS = (
    re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$"),
    re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$"),
)
_NUM_TOKEN = r"[+-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d*)?|\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
QTY_RE = re.compile(
    rf"^\s*({_NUM_TOKEN})\s*"
    r"([A-Za-z\u00b5\u03bc\u00b0\u2103\u2109\u2126\u00c5%\u2030]"
    r"[A-Za-z0-9\u00b5\u03bc\u00b0\u2103\u2109\u2126\u00c5%\u2030.\u00b7·/^()\-\u2013\u207b\u00b9\u00b2\u00b3\s]*)\s*$"
)

# Built-in unit conversions. factor/offset map value_in_unit -> value_in_base.
_UNIT_BASE = {
    "mass": {"g": 1.0, "kg": 1000.0, "mg": 1e-3, "ug": 1e-6, "ng": 1e-9, "pg": 1e-12, "t": 1e6, "lb": 453.59237},
    "volume": {"l": 1.0, "ml": 1e-3, "cm3": 1e-3, "cc": 1e-3, "ul": 1e-6, "mm3": 1e-6, "nl": 1e-9, "dl": 0.1, "m3": 1000.0},
    "length": {"m": 1.0, "km": 1000.0, "cm": 0.01, "mm": 1e-3, "um": 1e-6, "nm": 1e-9, "dm": 0.1},
    "area": {"m2": 1.0, "cm2": 1e-4, "mm2": 1e-6, "km2": 1e6, "ha": 1e4},
    "time": {"s": 1.0, "sec": 1.0, "ms": 1e-3, "msec": 1e-3, "us": 1e-6, "min": 60.0, "h": 3600.0, "hr": 3600.0, "d": 86400.0, "day": 86400.0},
    "pressure": {"pa": 1.0, "kpa": 1000.0, "mpa": 1e6, "gpa": 1e9, "bar": 1e5, "mbar": 100.0, "atm": 101325.0, "mmhg": 133.322387415, "torr": 133.322387415},
    "energy": {"j": 1.0, "kj": 1000.0, "mj": 1e6, "ev": 1.602176634e-19, "cal": 4.184, "kcal": 4184.0},
    "amount": {"mol": 1.0, "mmol": 1e-3, "umol": 1e-6, "nmol": 1e-9, "pmol": 1e-12},
    "freq": {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9},
    "fraction": {"%": 1.0, "percent": 1.0, "pct": 1.0, "\u2030": 0.1, "permille": 0.1, "ppm": 1e-4, "ppb": 1e-7},
}
_TEMP = {"c": (1.0, 0.0), "\u2103": (1.0, 0.0), "f": (5.0 / 9.0, -32.0 * 5.0 / 9.0), "\u2109": (5.0 / 9.0, -32.0 * 5.0 / 9.0), "k": (1.0, -273.15)}  # -> Celsius
_UNIT_ALIAS = {
    "\u00b5": "u", "\u03bc": "u", "\u00b0c": "c", "\u2103": "c", "degc": "c", "celsius": "c",
    "\u00b0f": "f", "\u2109": "f", "degf": "f", "fahrenheit": "f",
    "\u00b0k": "k", "kelvin": "k", "\u2126": "ohm",
    "\u00c5": "angstrom", "sec": "s", "secs": "s", "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
    "mins": "min", "minute": "min", "minutes": "min", "days": "d",
    "litre": "l", "liter": "l", "litres": "l", "liters": "l",
    "ml": "ml", "l": "l", "mg": "mg", "kg": "kg", "g": "g", "ug": "ug", "ng": "ng", "pg": "pg",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _json_safe(obj):
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (datetime, pd.Timestamp)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _json_safe(obj.tolist())
    if isinstance(obj, (pd.Series, pd.Index)):
        return _json_safe(obj.tolist())
    return str(obj)


def write_json(path, obj) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json_safe(obj), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return str(path)


def write_text(path, text) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return str(path)


def write_csv(path, df: pd.DataFrame) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
    return str(path)


def read_text(path) -> str:
    data = Path(path).read_bytes()
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    # mojibake stored as cp1252/latin-1 text of utf-8 bytes
    for enc in ("cp1252", "latin-1"):
        try:
            candidate = data.decode(enc)
            repaired = candidate.encode("latin-1").decode("utf-8")
            if repaired != candidate:
                return repaired
        except (UnicodeDecodeError, UnicodeEncodeError):
            pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def norm_cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and math.isnan(v):
        return ""
    s = str(v)
    # repair common mojibake: text was utf-8 bytes decoded as cp1252/latin-1
    if any(ord(ch) > 127 for ch in s):
        for enc in ("latin-1", "cp1252"):
            try:
                fixed = s.encode(enc).decode("utf-8")
                if fixed and fixed != s and len(fixed) < len(s):
                    s = fixed
                    break
            except (UnicodeDecodeError, UnicodeEncodeError):
                pass
    s = unicodedata.normalize("NFKC", s)
    return s.replace("\u00a0", " ").strip()


def load_case(input_dir):
    input_dir = Path(input_dir)
    case = {}
    for name in ("case.json", "task.json"):
        p = input_dir / name
        if p.exists():
            try:
                obj = json.loads(read_text(p))
                if isinstance(obj, dict):
                    case = obj
                    break
            except Exception:
                pass
    task_md = ""
    for name in ("task.md", "task.txt", "TASK.md"):
        p = input_dir / name
        if p.exists():
            task_md = read_text(p)
            break
    # Read any dedicated output-contract document supplied with the case.
    # Some challenges describe required result.json keys only in a public
    # output-contract.md / output-requirements.md file or a JSON sidecar
    # rather than inside case.json.
    inferred = []
    sources = []
    try:
        candidates = sorted(input_dir.rglob("*"))
    except Exception:
        candidates = []
    for p in candidates:
        if not p.is_file() or "__pycache__" in p.parts or p.name.startswith("."):
            continue
        low = p.name.lower()
        if p.suffix.lower() not in (".md", ".json", ".txt", ".yaml", ".yml"):
            continue
        if re.search(r"(output[-_ ]?contract|output[-_ ]?requirements|result[-_ ]?contract|required[-_ ]?fields)", low):
            pass
        elif low in ("contract.md", "contract.json"):
            pass
        else:
            continue
        try:
            text = read_text(p)
        except Exception:
            continue
        fields = _parse_contract_document(text, p.suffix.lower())
        if fields:
            inferred.extend(fields)
            sources.append(p.name)
    if not inferred and task_md:
        # Last-resort fallback: explicit field lists inside task.md.
        fields = _parse_contract_document(task_md, ".md")
        if fields:
            inferred.extend(fields)
            sources.append("task.md")
    if inferred:
        case["_inferred_result_fields"] = list(dict.fromkeys(inferred))
        case["_inferred_result_field_sources"] = sources
    return case, task_md


_CONTRACT_FIELD_KEYS = (
    "result_json_fields", "result_fields", "required_result_fields",
    "output_contract_fields", "required_fields", "required_output_fields",
    "output_fields", "json_fields", "top_level_fields", "fields", "required",
)
_NON_FIELD_NAMES = {
    "json", "utf-8", "utf8", "result", "result.json", "output", "fields",
    "required", "type", "string", "object", "array", "description", "example",
    "default", "true", "false", "null", "none", "status", "ok", "error",
    "errors", "warning", "warnings", "contract", "output_contract",
    "output_dir", "result_json", "output_file", "format", "encoding",
    "schema", "artifacts", "notes", "version", "properties",
}


def _valid_field_token(value):
    if not isinstance(value, str):
        return []
    s = value.strip().strip("`*").strip()
    if not s:
        return []
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_.-]*)", s)
    if not m:
        return []
    name = m.group(1).rstrip(".:：")
    low = name.lower()
    if low in _NON_FIELD_NAMES or len(name) > 64:
        return []
    if re.search(r"\.(md|json|jsonl|csv|tsv|txt|py|ya?ml|html?|png|pdf|zip|db|sqlite)$", low):
        return []
    return [name]


def _contract_field_names(obj, depth=0):
    """Extract top-level result field names from many plausible contract shapes."""
    if depth > 8:
        return []
    if isinstance(obj, str):
        s = obj.strip()
        if not s:
            return []
        if s[:1] in "[{":
            try:
                return _contract_field_names(json.loads(s), depth + 1)
            except Exception:
                pass
        if "\n" in s or "," in s or ";" in s or "，" in s or "；" in s:
            out = []
            for part in re.split(r"[\n,;，；]+", s):
                out.extend(_valid_field_token(part))
            return out
        return _valid_field_token(s)
    if isinstance(obj, list):
        out = []
        for item in obj:
            if isinstance(item, str):
                out.extend(_valid_field_token(item))
            elif isinstance(item, dict):
                for key in ("name", "field", "key", "id"):
                    if isinstance(item.get(key), str):
                        out.extend(_valid_field_token(item[key]))
                        break
        return out
    if isinstance(obj, dict):
        out = []
        for key in _CONTRACT_FIELD_KEYS:
            if key in obj:
                out.extend(_contract_field_names(obj[key], depth + 1))
        if isinstance(obj.get("properties"), dict):
            for key in obj["properties"]:
                out.extend(_valid_field_token(key))
        if isinstance(obj.get("schema"), dict):
            out.extend(_contract_field_names(obj["schema"], depth + 1))
        if out:
            return list(dict.fromkeys(out))
        # A mapping of field-name -> description is also common, unless it only looks like a wrapper config.
        meta_keys = {"output_dir", "result_json", "output_file", "format", "encoding", "artifacts", "notes", "version"}
        if obj and all(isinstance(k, str) for k in obj) and not all(k.lower() in meta_keys for k in obj):
            for key in obj:
                out.extend(_valid_field_token(key))
        return out
    return []


def _parse_contract_document(text, suffix=".md"):
    """Best-effort extraction of required top-level fields from a contract file/text."""
    out = []
    if not isinstance(text, str) or not text.strip():
        return out
    s = text.lstrip("\ufeff").strip()
    if suffix == ".json" or s[:1] in "[{":
        try:
            out.extend(_contract_field_names(json.loads(s)))
            if out:
                return list(dict.fromkeys(out))
        except Exception:
            pass
    # Fenced JSON / schema snippets.
    for block in re.findall(r"```[A-Za-z0-9_-]*\s*\n?(.*?)```", s, flags=re.S):
        b = block.strip()
        if b[:1] in "[{":
            try:
                out.extend(_contract_field_names(json.loads(b)))
                continue
            except Exception:
                pass
        for key in re.findall(r"[\"']([A-Za-z_][A-Za-z0-9_.-]*)[\"']\s*:", b):
            out.extend(_valid_field_token(key))
    relevant = True
    heading_seen = False
    for raw in s.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            heading_seen = True
            relevant = bool(re.search(r"(输出|结果|字段|output|result|json|field|schema)", line, flags=re.I))
            continue
        if heading_seen and not relevant:
            continue
        matches = []
        # bullets / numbered lists with an optionally backticked field name
        m = re.match(r"^(?:[-*+]|\d+[.)])\s+[`\"']?([A-Za-z_][A-Za-z0-9_.-]*)[`\"']?\s*(?:[:：—\-]|\s|$)", line)
        if m:
            matches.append(m.group(1))
        # markdown table first cell
        if line.startswith("|") and line.count("|") >= 2 and not re.match(r"^\|?[\s:|-]+\|", line):
            cell = line.strip("|").split("|")[0].strip().strip("`*")
            matches.extend(_valid_field_token(cell))
        # inline explicit contract sentence: `a`, `b`, `c`
        if re.search(r"(字段|fields?|keys?|必须|required|包含)", line, flags=re.I):
            for token in re.findall(r"`([A-Za-z_][A-Za-z0-9_.-]*)`", line):
                matches.extend(_valid_field_token(token))
        for name in matches:
            out.extend(_valid_field_token(name))
    return list(dict.fromkeys(out))


def output_contract(case):
    oc = case.get("output_contract") if isinstance(case, dict) else None
    fields = []
    if isinstance(oc, dict):
        fields = _contract_field_names(oc)
    elif isinstance(oc, (list, str)):
        fields = _contract_field_names(oc)
    if not fields and isinstance(case, dict):
        for key in _CONTRACT_FIELD_KEYS:
            if key in case:
                fields = _contract_field_names(case[key])
                if fields:
                    break
    if not fields and isinstance(case, dict):
        fields = _contract_field_names(case.get("_inferred_result_fields", []))
    if not isinstance(oc, dict):
        oc = {}
    fields = [str(f) for f in dict.fromkeys(fields) if str(f).strip()]
    return oc, fields


def inventory(input_dir, exclude=("case.json", "task.md", "task.json", "task.txt")):
    input_dir = Path(input_dir)
    items = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir).as_posix()
        if rel in exclude or p.name.startswith(".") or "__pycache__" in p.parts:
            continue
        items.append({
            "path": rel, "size": p.stat().st_size, "sha256": sha256_file(p),
            "suffix": p.suffix.lower(), "kind": _kind(p),
        })
    return items


def write_repro_bundle(input_dir, output_dir, script_path, params=None, case_id=None):
    """Copy raw inputs + executing code and write a versioned reproduce manifest.

    This makes the output self-contained for independent recomputation without
    changing or silently rewriting any observed data. Files larger than 25 MB
    are recorded but not copied to avoid runaway output sizes.
    """
    import datetime as _dt
    input_dir, output_dir = Path(input_dir), Path(output_dir)
    out_files = {}
    copied, skipped = [], []
    in_root = output_dir / "inputs"
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.name.startswith("."):
            continue
        rel = p.relative_to(input_dir).as_posix()
        if p.stat().st_size > 25 * 1024 * 1024:
            skipped.append({"path": rel, "reason": "larger than 25 MB"})
            continue
        dest = in_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        kind = "input table" if p.suffix.lower() in (".csv", ".tsv", ".sqlite", ".sqlite3", ".db", ".xlsx", ".json", ".txt") else "input"
        copied.append({"path": f"inputs/{rel}", "bytes": dest.stat().st_size, "sha256": sha256_file(dest)})
        out_files[f"inputs/{rel}"] = {"description": f"原始输入快照（{kind}）", "bytes": dest.stat().st_size}
    code_root = output_dir / "code"
    code_files = []
    if script_path:
        script_path = Path(script_path)
        for p in sorted(script_path.parent.glob("*.py")):
            dest = code_root / p.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
            code_files.append({"path": f"code/{p.name}", "bytes": dest.stat().st_size, "sha256": sha256_file(dest)})
            out_files[f"code/{p.name}"] = {"description": "执行代码快照（复现用）", "bytes": dest.stat().st_size}
    vers = {"python": sys.version.split()[0], "platform": platform.platform()}
    try:
        vers["numpy"] = np.__version__
        vers["pandas"] = pd.__version__
    except Exception:
        pass
    try:
        import scipy
        vers["scipy"] = scipy.__version__
    except Exception:
        pass
    manifest = {
        "generated_at_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "case_id": case_id,
        "command": " ".join([Path(sys.executable).name, "-B", f"scripts/{script_path.name}" if script_path else "scripts/<entry>",
                             "--input", "<input_dir>", "--output", "<output_dir>"]),
        "parameters": params or {},
        "versions": vers,
        "input_snapshot": copied,
        "skipped_large_or_hidden_inputs": skipped,
        "code_snapshot": code_files,
        "input_directory": str(input_dir),
        "output_directory": str(output_dir),
    }
    mpath = output_dir / "reproduce_manifest.json"
    mpath.parent.mkdir(parents=True, exist_ok=True)
    mpath.write_text(json.dumps(_json_safe(manifest), ensure_ascii=False, indent=2), encoding="utf-8")
    out_files["reproduce_manifest.json"] = {"description": "版本、输入哈希、代码哈希与复现命令", "bytes": mpath.stat().st_size}
    return out_files


def _kind(p: Path) -> str:
    s = p.suffix.lower()
    if s in (".csv", ".tsv", ".txt", ".dat"):
        return "table_text"
    if s in (".sqlite", ".sqlite3", ".db"):
        return "sqlite"
    if s in (".json",):
        return "json"
    if s in (".xlsx",):
        return "xlsx"
    if s in (".md", ".yaml", ".yml"):
        return "document"
    return "file"


def _unique_columns(cols):
    seen = {}
    out = []
    for i, c in enumerate(cols):
        name = norm_cell_text(c) or f"column_{i+1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _sniff_delimiter(text: str, filename: str) -> str:
    if filename.lower().endswith(".tsv"):
        return "\t"
    sample = "\n".join(text.splitlines()[:30])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except Exception:
        pass
    counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
    return max(counts, key=counts.get) if any(counts.values()) else ","


def read_csv_table(path) -> pd.DataFrame:
    path = Path(path)
    raw_bytes = path.read_bytes()
    if b"\x00" in raw_bytes and not (raw_bytes.startswith(b"\xff\xfe") or raw_bytes.startswith(b"\xfe\xff")):
        raise ValueError("corrupt or binary file (NUL bytes) cannot be parsed as text table")
    for sig in (b"%PDF-", b"PK\x03\x04", b"\x89PNG\r\n\x1a\n", b"\x1f\x8b\x08"):
        if raw_bytes.startswith(sig):
            raise ValueError("binary archive/document cannot be parsed as CSV/TSV")
    text = read_text(path)
    if text and text.count("\ufffd") / max(1, len(text)) > 0.15 and len(raw_bytes) > 8:
        raise ValueError("corrupt encoding: excessive replacement characters in text table")
    delim = _sniff_delimiter(text, path.name)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    while rows and (not rows[0] or all(norm_cell_text(c) == "" for c in rows[0])):
        rows.pop(0)
    if not rows:
        return pd.DataFrame()
    header = _unique_columns(rows[0])
    width = len(header)
    data = []
    for row in rows[1:]:
        if not row or all(c == "" for c in row):
            continue
        if len(row) < width:
            row = row + [""] * (width - len(row))
        elif len(row) > width:
            row = row[:width]
        data.append(row)
    return pd.DataFrame(data, columns=header, dtype=object)


def _read_xlsx(path) -> dict:
    """Minimal xlsx reader (first row = header) using only stdlib."""
    path = Path(path)
    out = {}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
              "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rroot = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in rroot:
                rels[rel.attrib.get("Id")] = rel.attrib.get("Target", "")
        for sh in wb.findall(".//m:sheets/m:sheet", ns):
            title = sh.attrib.get("name", "sheet")
            rid = sh.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            target = rels.get(rid, "")
            if not target:
                continue
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            root = ET.fromstring(z.read(target))
            ns2 = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            table = []
            for row in root.findall(".//m:sheetData/m:row", ns2):
                cells = {}
                for c in row.findall("m:c", ns2):
                    ref = c.attrib.get("r", "")
                    letters = re.match(r"([A-Z]+)", ref)
                    if not letters:
                        continue
                    idx = 0
                    for ch in letters.group(1):
                        idx = idx * 26 + (ord(ch) - 64)
                    idx -= 1
                    t = c.attrib.get("t")
                    v = c.find("m:v", ns2)
                    if t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                    elif v is None:
                        val = ""
                    elif t == "s":
                        try:
                            val = shared[int(v.text)]
                        except Exception:
                            val = v.text or ""
                    elif t == "b":
                        val = "TRUE" if v.text == "1" else "FALSE"
                    else:
                        val = v.text or ""
                    cells[idx] = val
                if cells:
                    width = max(cells) + 1
                    table.append([cells.get(i, "") for i in range(width)])
            if table:
                width = max(len(r) for r in table)
                table = [r + [""] * (width - len(r)) for r in table]
                header = _unique_columns(table[0])
                out[title] = pd.DataFrame(table[1:], columns=header, dtype=object)
    return out


def _stringify_frame(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        df[c] = df[c].map(lambda x: "" if (x is None or (isinstance(x, float) and math.isnan(x))) else str(x))
    return df


def discover_tables(input_dir, exclude_files=None):
    """Return list of {source, table, df, kind}. Text tables and sqlite tables."""
    input_dir = Path(input_dir)
    excl_resolved = set()
    excl_rel = set()
    for x in (exclude_files or ()):
        try:
            px = Path(x)
            excl_resolved.add(px.resolve())
        except Exception:
            pass
        excl_rel.add(str(x).replace("\\", "/"))
    tables = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir).as_posix()
        if p.name.startswith(".") or "__pycache__" in p.parts:
            continue
        if p.resolve() in excl_resolved or rel in excl_rel:
            continue
        low = p.name.lower()
        if low.startswith("case.") or low.startswith("task.") or low in ("task.md",):
            continue
        docish = re.search(r"(dictionary|schema|codebook|variable|field|rule|qc|workorder|readme|protocol|provenance|contract)", low)
        suffix = p.suffix.lower()
        if suffix == ".json" and not docish:
            try:
                obj = json.loads(read_text(p))
                df = None
                if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
                    df = pd.DataFrame(obj, dtype=object)
                elif isinstance(obj, dict):
                    lists = {k: v for k, v in obj.items() if isinstance(v, list)}
                    # records under "data"/"records"/"rows" (+ optional "columns" header)
                    rows = None
                    for key in ("data", "records", "rows", "items"):
                        if isinstance(obj.get(key), list) and obj[key]:
                            rows = obj[key]
                            cols = obj.get("columns") or obj.get("fields")
                            break
                    if rows is not None:
                        if all(isinstance(x, dict) for x in rows):
                            df = pd.DataFrame(rows, dtype=object)
                        elif all(isinstance(x, (list, tuple)) for x in rows):
                            if isinstance(cols, list) and obj.get("columns") is not None and len(cols) == len(rows[0]):
                                df = pd.DataFrame(rows, columns=[str(c) for c in cols], dtype=object)
                            else:
                                df = pd.DataFrame(rows, dtype=object)
                    elif lists and len({len(v) for v in lists.values()}) == 1 and len({type(v).__name__ for v in lists.values()}) == 1:
                        try:
                            df = pd.DataFrame({k: v for k, v in lists.items()}, dtype=object)
                        except Exception:
                            df = None
                if df is not None and len(df.columns) > 0:
                    df = _stringify_frame(df)
                    tables.append({"source": rel, "table": None, "df": df, "kind": "json"})
            except Exception as exc:
                tables.append({"source": rel, "table": None, "df": None, "kind": "json", "error": str(exc)})
        elif suffix in (".csv", ".tsv", ".dat") or (suffix == ".txt" and not docish):
            try:
                df = read_csv_table(p)
                tables.append({"source": rel, "table": None, "df": df, "kind": "text"})
            except Exception as exc:
                tables.append({"source": rel, "table": None, "df": None, "kind": "text", "error": str(exc)})
        elif suffix in (".sqlite", ".sqlite3", ".db"):
            try:
                con = sqlite3.connect(str(p))
                try:
                    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                    for t in names:
                        safe = t.replace('"', '""')
                        try:
                            cur = con.execute(f'SELECT * FROM "{safe}"')
                            cols = _unique_columns([d[0] for d in (cur.description or [])])
                            raw_rows = cur.fetchall()
                            df = pd.DataFrame([[("" if v is None else str(v)) for v in r] for r in raw_rows],
                                              columns=cols, dtype=object)
                            tables.append({"source": rel, "table": t, "df": df, "kind": "sqlite"})
                        except Exception as exc:
                            tables.append({"source": rel, "table": t, "df": None, "kind": "sqlite", "error": str(exc)})
                finally:
                    con.close()
            except Exception as exc:
                tables.append({"source": rel, "table": None, "df": None, "kind": "sqlite", "error": str(exc)})
        elif suffix == ".xlsx":
            try:
                for sheet, df in _read_xlsx(p).items():
                    tables.append({"source": rel, "table": sheet, "df": df, "kind": "xlsx"})
            except Exception as exc:
                tables.append({"source": rel, "table": None, "df": None, "kind": "xlsx", "error": str(exc)})
    return tables


def label_of(t):
    return f"{t['source']}" + (f"::{t['table']}" if t.get("table") else "")


# ---------------------------------------------------------------------------
# Dictionary / rule extraction
# ---------------------------------------------------------------------------

_FIELD_KEYS = ("field", "name", "column", "column_name", "variable", "字段", "变量", "列名", "key")


def _norm_spec(entry):
    """Normalise a dictionary entry to a canonical rule dict."""
    if not isinstance(entry, dict):
        return {}
    lower = {str(k).strip().lower(): v for k, v in entry.items()}
    spec = dict(entry)
    typ = None
    for k in ("type", "dtype", "data_type", "kind", "类型"):
        if k in lower and lower[k] is not None:
            typ = str(lower[k]).strip().lower()
            break
    if typ:
        if typ in ("float", "double", "int", "integer", "numeric", "number", "continuous", "数值", "实数", "整数"):
            spec["type"] = "numeric"
        elif typ in ("date", "datetime", "日期", "时间"):
            spec["type"] = "date"
        elif typ in ("str", "string", "text", "categorical", "category", "factor", "字符", "分类"):
            spec["type"] = "categorical"
        else:
            spec["type"] = typ
    for outk, keys in {
        "unit": ("unit", "units", "单位"),
        "target_unit": ("target_unit", "canonical_unit", "unit_canonical", "标准单位"),
        "min": ("min", "minimum", "lower", "lower_bound", "qc_min", "下限"),
        "max": ("max", "maximum", "upper", "upper_bound", "qc_max", "上限"),
        "primary_key": ("primary_key", "is_key", "key_field", "主键"),
        "missing_codes": ("missing_codes", "missing_tokens", "na_values", "缺失标记"),
    }.items():
        for k in keys:
            if k in lower and lower[k] not in (None, ""):
                spec[outk] = lower[k]
                break
    for k in ("allowed", "allowed_values", "categories", "enum", "valid_values", "合法值"):
        if k in lower and isinstance(lower[k], (list, tuple)):
            spec["allowed"] = list(lower[k])
            break
    for k in ("range", "bounds", "valid_range"):
        if k in lower and isinstance(lower[k], (list, tuple)) and len(lower[k]) == 2:
            spec.setdefault("min", lower[k][0])
            spec.setdefault("max", lower[k][1])
    for k in ("conversions", "unit_conversions", "unit_map", "单位换算"):
        if k in lower and isinstance(lower[k], dict):
            spec["conversions"] = lower[k]
            break
    if "conversion" in lower and isinstance(lower["conversion"], dict):
        spec["conversions"] = lower["conversion"]
    # nested qc object
    if isinstance(lower.get("qc"), dict):
        qc = lower["qc"]
        for k in ("min", "max", "allowed", "unit"):
            if k in qc and k not in spec:
                spec[k] = qc[k]
    return spec


def _entries_to_rules(entries):
    rules = {}
    for entry in entries:
        if isinstance(entry, str):
            rules.setdefault(entry, {})
            continue
        if not isinstance(entry, dict):
            continue
        name = None
        lower = {str(k).strip().lower(): v for k, v in entry.items()}
        for k in _FIELD_KEYS:
            if k in lower and isinstance(lower[k], (str, int)) and str(lower[k]).strip():
                name = norm_cell_text(lower[k])
                break
        if name is None:
            continue
        rules[name] = _norm_spec(entry)
    return rules


def _walk_rule_containers(obj, rules, globals_):
    if isinstance(obj, dict):
        lower = {str(k).strip().lower(): v for k, v in obj.items()}
        for pk_key in ("primary_key", "composite_key", "unique_key", "key_columns", "dedupe_keys", "dedup_keys", "主键"):
            if pk_key in lower and lower[pk_key] not in (None, "", []):
                globals_["primary_key"] = lower[pk_key]
                break
        for k in ("fields", "columns", "variables", "dictionary", "schema", "data_dictionary"):
            if k in lower:
                val = lower[k]
                if isinstance(val, list):
                    rules.update(_entries_to_rules(val))
                elif isinstance(val, dict):
                    # either mapping name -> spec or nested
                    direct = {}
                    for name, spec in val.items():
                        if isinstance(spec, dict):
                            direct[name] = _norm_spec(spec)
                        elif isinstance(spec, str):
                            direct[name] = {"description": spec}
                    if direct:
                        rules.update(direct)
                continue
        for k in ("cleaning_rules", "rules", "qc_rules", "conventions", "options", "settings"):
            if k in lower and isinstance(lower[k], dict):
                val = lower[k]
                if k in ("cleaning_rules", "conventions", "settings", "options"):
                    globals_.update(val)
                else:
                    for name, spec in val.items():
                        if isinstance(spec, dict):
                            rules.setdefault(norm_cell_text(name), {}).update(_norm_spec(spec))
                        else:
                            globals_[name] = spec
        if isinstance(lower.get("workorder"), dict):
            _walk_rule_containers(lower["workorder"], rules, globals_)
    elif isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            e = _entries_to_rules(obj)
            if e:
                rules.update(e)


def load_rules(case, input_dir):
    """Collect field rules from case.json and material dictionary/rules files."""
    warnings = []
    rules, globals_ = {}, {}
    consumed_rule_files = []
    _walk_rule_containers(case, rules, globals_)
    input_dir = Path(input_dir)
    candidates = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        low = p.name.lower()
        if low.startswith("case.") or low.startswith("task.") or low == "task.md":
            continue
        if not re.search(r"(dict|schema|codebook|variable|field|rule|qc|workorder|clean)", low):
            continue
        if p.suffix.lower() in (".json", ".csv", ".tsv", ".xlsx"):
            candidates.append(p)
    for p in candidates:
        try:
            if p.suffix.lower() == ".json":
                obj = json.loads(read_text(p))
                before = json.dumps(rules, sort_keys=True, ensure_ascii=False, default=str)
                _walk_rule_containers(obj, rules, globals_)
                if isinstance(obj, dict):
                    # plain mapping column -> spec
                    for k, v in obj.items():
                        if isinstance(v, dict) and not str(k).startswith("_"):
                            kk = norm_cell_text(k)
                            if kk.lower() not in ("fields", "columns", "variables", "dictionary", "schema", "rules",
                                                  "qc_rules", "cleaning_rules", "conventions", "options",
                                                  "settings", "workorder", "data_dictionary"):
                                rules.setdefault(kk, {}).update(_norm_spec(v))
                if json.dumps(rules, sort_keys=True, ensure_ascii=False, default=str) == before:
                    warnings.append(f"{p.name}: no field rules recognised")
                else:
                    consumed_rule_files.append(p.relative_to(input_dir).as_posix())
            else:
                if p.suffix.lower() == ".xlsx":
                    sheets = _read_xlsx(p)
                    df = next(iter(sheets.values())) if sheets else pd.DataFrame()
                else:
                    df = read_csv_table(p)
                if df.empty:
                    continue
                lower_cols = [str(c).strip().lower() for c in df.columns]
                name_col = None
                for i, c in enumerate(lower_cols):
                    if c in ("field", "name", "column", "column_name", "variable", "字段", "变量", "列名"):
                        name_col = i
                        break
                if name_col is not None:
                    entries = df.to_dict(orient="records")
                    rules.update(_entries_to_rules(entries))
                    consumed_rule_files.append(p.relative_to(input_dir).as_posix())
                else:
                    warnings.append(f"{p.name}: no field/name column, ignored")
        except Exception as exc:
            warnings.append(f"{p.name}: {exc}")
    # Text workorder hints (supports single or composite primary key)
    texts = []
    if isinstance(case.get("workorder"), str):
        texts.append(case["workorder"])
    if isinstance(case.get("task"), str):
        texts.append(case["task"])
    for name in ("workorder.md", "workorder.txt", "cleaning_workorder.md"):
        p = input_dir / name
        if p.exists():
            texts.append(read_text(p))
    joined = "\n".join(texts)
    if not any(v.get("primary_key") for v in rules.values()) and not globals_.get("primary_key"):
        m = re.search(
            r"(?:composite\s+primary\s*key|primary\s*key|组合主键|复合主键|主键)\s*(?:为|是|:|：|=|by|on)?\s*([^\n。；;]+)",
            joined,
            re.IGNORECASE,
        )
        if m:
            clause = m.group(1)
            # Extract backticked or identifier tokens up to common stop phrases
            clause = re.split(r"(?:去重|删除|保留|识别|dedup|remove|keep|for\s+dedup)", clause, maxsplit=1, flags=re.I)[0]
            cols_found = re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", clause)
            if not cols_found:
                raw_tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", clause)
                stop = {"key", "primary", "composite", "by", "on", "of", "the", "and", "or", "with", "as", "is", "are", "for",
                        "not", "null", "none", "true", "false", "unique", "single"}
                cols_found = [t for t in raw_tokens if t.lower() not in stop]
            cols_found = list(dict.fromkeys(cols_found))
            if cols_found:
                for col in cols_found:
                    if col in rules:
                        rules[col]["primary_key"] = True
                globals_["primary_key"] = cols_found[0] if len(cols_found) == 1 else cols_found
    globals_["_consumed_rule_files"] = consumed_rule_files
    return rules, globals_, warnings


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

def _unit_norm(u: str) -> str:
    u = unicodedata.normalize("NFKC", str(u)).strip()
    s = u.replace(" ", "")
    s = s.replace("\u00b5", "u").replace("\u03bc", "u").lower()
    # Handle inverse power denominators like mg·L-1, mg·L^-1, g/m^-2
    s = re.sub(r"[\u00b7*]([a-z0-9]+)\^-?1\b", r"/\1", s)
    s = re.sub(r"[\u00b7*]([a-z]+)-1\b", r"/\1", s)
    s = re.sub(r"/([a-z0-9]+)\^-?(\d+)\b", lambda m: "/" + m.group(1) + ("" if m.group(2) == "1" else m.group(2)), s)
    s = s.replace("\u00b7", "/").replace("*", "/").replace("^", "")
    s = s.replace("\u2103", "c").replace("\u00b0c", "c").replace("\u2109", "f").replace("\u00b0f", "f")
    s = s.replace("\u00b0k", "k").replace("\u2126", "ohm")
    s = _UNIT_ALIAS.get(s, s)
    if "/" in s:
        num, den = s.split("/", 1)
        num = _UNIT_ALIAS.get(num, num)
        den = _UNIT_ALIAS.get(den, den)
        s = f"{num}/{den}"
    return s


def _parse_unit(u):
    """Return (dimension, factor, offset) to base, or None."""
    if u is None:
        return None
    s = _unit_norm(u)
    if not s:
        return None
    st = _UNIT_ALIAS.get(s, s)
    if st in _TEMP:
        return ("temperature",) + _TEMP[st]
    if "/" in s:
        parts = s.split("/")
        if len(parts) != 2:
            return None
        n = _parse_unit(parts[0])
        d = _parse_unit(parts[1])
        if not n or not d or n[0] == "temperature" or d[0] == "temperature":
            return None
        return (n[0] + "/" + d[0], n[1] / d[1], 0.0)
    for base, table in _UNIT_BASE.items():
        if s in table:
            return (base, table[s], 0.0)
    return None


def _convert_units(value, from_u, to_u, custom=None):
    """Convert value from from_u to to_u. Return (value, factor, offset) or raise ValueError."""
    if from_u is None or to_u is None:
        return value, 1.0, 0.0
    fu, tu = _unit_norm(from_u), _unit_norm(to_u)
    if fu == tu:
        return value, 1.0, 0.0
    if custom:
        for k, v in custom.items():
            if _unit_norm(k) == fu:
                if isinstance(v, dict):
                    target = v.get("to_unit") or v.get("to") or to_u
                    factor = float(v.get("factor", 1.0))
                    offset = float(v.get("offset", 0.0))
                    if _unit_norm(target) != tu:
                        raise ValueError(f"conversion target {target} != {to_u}")
                    return value * factor + offset, factor, offset
                fac = float(v)
                return value * fac, fac, 0.0
    pf, pt = _parse_unit(fu), _parse_unit(tu)
    if pf and pt and pf[0] == pt[0]:
        base = value * pf[1] + pf[2]
        factor = pf[1] / pt[1]
        offset = (pf[2] - pt[2]) / pt[1]
        return (base - pt[2]) / pt[1], factor, offset
    raise ValueError(f"incompatible units {from_u} -> {to_u}")


def split_quantity(s):
    if not isinstance(s, str):
        return None
    m = QTY_RE.match(s)
    if not m:
        return None
    num = parse_number(m.group(1))
    if num is None:
        return None
    unit = re.sub(r"\s+", "", m.group(2).strip())
    if not unit:
        return None
    return num, unit


_INTERVAL_BRACKET_RE = re.compile(
    rf"^\s*([\[(])\s*({_NUM_TOKEN})\s*[,;]\s*({_NUM_TOKEN})\s*([\])])\s*"
    r"([A-Za-z\u00b5\u03bc\u00b0\u2103\u2109\u2126\u00c5%\u2030]"
    r"[A-Za-z0-9\u00b5\u03bc\u00b0\u2103\u2109\u2126\u00c5%\u2030.\u00b7·/^()\-\u2013\u207b\u00b9\u00b2\u00b3\s]*)?\s*$"
)
_UNIT_OPT = (
    r"(?:\s*([A-Za-z\u00b5\u03bc\u00b0\u2103\u2109\u2126\u00c5%\u2030]"
    r"[A-Za-z0-9\u00b5\u03bc\u00b0\u2103\u2109\u2126\u00c5%\u2030.\u00b7·/^()\-\u2013\u207b\u00b9\u00b2\u00b3]*))?"
)
_INTERVAL_RANGE_RE = re.compile(
    rf"^\s*({_NUM_TOKEN}){_UNIT_OPT}\s*(?:(to|TO|\.\.|~|\uFF5E|\u2013|\u2014|(?<![eE])-))\s*({_NUM_TOKEN}){_UNIT_OPT}\s*$"
)


def parse_interval(s):
    """Parse an interval expression like '10-20', '[10, 20]', '68-77 °F' without fabricating midpoints."""
    if not isinstance(s, str):
        return None
    txt = norm_cell_text(s)
    if not txt or _is_date_like(txt):
        return None
    m = _INTERVAL_BRACKET_RE.match(txt)
    if m:
        lo, hi = parse_number(m.group(2)), parse_number(m.group(3))
        if lo is None or hi is None:
            return None
        u = re.sub(r"\s+", "", m.group(5).strip()) if m.group(5) else None
        return {"low": lo, "high": hi, "low_unit": u, "high_unit": u,
                "left": m.group(1), "right": m.group(4), "sep": ","}
    m = _INTERVAL_RANGE_RE.match(txt)
    if m:
        sep = m.group(3)
        # Guard against partial date-like strings such as YYYY-MM
        if sep == "-" and re.match(r"^\d{4}-\d{1,2}$", txt.strip()):
            return None
        lo, hi = parse_number(m.group(1)), parse_number(m.group(4))
        if lo is None or hi is None:
            return None
        u1 = re.sub(r"\s+", "", m.group(2).strip()) if m.group(2) else None
        u2 = re.sub(r"\s+", "", m.group(5).strip()) if m.group(5) else None
        if u1 and u2 and _unit_norm(u1) != _unit_norm(u2):
            return {"low": lo, "high": hi, "low_unit": u1, "high_unit": u2,
                    "left": "", "right": "", "sep": sep}
        u = u2 or u1
        return {"low": lo, "high": hi, "low_unit": u, "high_unit": u,
                "left": "", "right": "", "sep": sep}
    return None


def _fmt_interval_bound(v: float) -> str:
    if abs(v) < 1e-15:
        v = 0.0
    if v == int(v) and abs(v) < 1e12:
        return str(int(v))
    return f"{v:.12g}"


def format_interval(lo: float, hi: float, left: str = "", right: str = "", sep: str = "-") -> str:
    lo_s, hi_s = _fmt_interval_bound(lo), _fmt_interval_bound(hi)
    if left and right:
        return f"{left}{lo_s}, {hi_s}{right}"
    if lo < 0 or hi < 0 or sep.lower() == "to":
        return f"[{lo_s}, {hi_s}]" if not (sep.lower() == "to") else f"{lo_s} to {hi_s}"
    return f"{lo_s}-{hi_s}"


def parse_number(s):
    if s is None:
        return None
    if isinstance(s, (int, float, np.number)) and not isinstance(s, bool):
        v = float(s)
        return v if math.isfinite(v) else None
    t = norm_cell_text(s)
    if not t:
        return None
    t = t.replace("\u2212", "-").replace("\u2013", "-")
    t = re.sub(r"(?<=\d)[,\s](?=\d{3}(\D|$))", "", t)
    try:
        v = float(t)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _is_date_like(s: str) -> bool:
    return any(p.match(s.strip()) for p in DATE_PATTERNS)


def _key_norm(s: str, loose=False) -> str:
    s = unicodedata.normalize("NFKC", str(s)).strip().casefold()
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    s = re.sub(r"\s+", "-", s)
    s = s.replace("_", "-").replace("/", "-")
    s = re.sub(r"-+", "-", s).strip("-")
    if loose:
        s = s.replace("-", "")
        s = re.sub(r"^0+(?=\d)", "", s)
    return s


# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------

def _norm_column_name(name, used):
    n = norm_cell_text(name) or "column"
    base = n
    i = 2
    while n in used:
        n = f"{base}_{i}"
        i += 1
    used.add(n)
    return n


def clean_table(raw: pd.DataFrame, field_rules=None, primary_key_cols=None, options=None, source="table"):
    """Rule-based cleaning. Never imputes; canonical nulls are audited."""
    field_rules = field_rules or {}
    options = options or {}
    audit = []
    norm_rows = []
    df = raw.copy()
    _used_names = set()
    df.columns = [_norm_column_name(c, _used_names) for c in df.columns]
    row_offset = int(options.get("row_offset", 2))
    n_in = len(df)

    # normalise column-name based rules (case/space tolerant)
    rule_by_norm = {re.sub(r"\s+", "", str(k)).casefold(): (k, v) for k, v in field_rules.items()}
    col_specs = {}
    for c in df.columns:
        key = re.sub(r"\s+", "", str(c)).casefold()
        spec = dict(rule_by_norm.get(key, (None, {}))[1])
        col_specs[c] = spec

    def cell_missing(s, spec, allowed_norm=None, qmin=None):
        low = s.strip().casefold()
        if s.strip() == "":
            return "empty"
        if allowed_norm and low in allowed_norm:
            return None
        extra = spec.get("missing_codes") or []
        if isinstance(extra, str):
            extra = [extra]
        extra = {str(x).strip().casefold() for x in extra}
        if low in MISSING_TOKENS or low in extra:
            if low in DETECTION_TOKENS or low in {str(x).casefold() for x in NOT_TESTED_TOKENS}:
                return "below_detection_limit" if low not in {str(x).casefold() for x in NOT_TESTED_TOKENS} else "not_tested"
            return "missing_token"
        if qmin is None or qmin > -900:
            num_sentinel = parse_number(s)
            if num_sentinel in (-999.0, -9999.0, -8888.0):
                return "missing_token"
        if low.startswith("<") or low.startswith("≤"):
            if re.match(r"^[<≤]\s*\d", low):
                return "below_detection_limit"
        return None

    out = {}
    interval_summary = {}
    interval_row_sets = {}
    norm_vals_by_col = {}
    for col in df.columns:
        spec = col_specs[col]
        raw_vals = df[col].tolist()
        norm_vals = []
        for v in raw_vals:
            s = norm_cell_text(v)
            norm_vals.append(s)
        norm_vals_by_col[col] = norm_vals
        allowed = spec.get("allowed")
        allowed_norm = None
        allowed_map = None
        if isinstance(allowed, (list, tuple)):
            allowed_norm = {str(x).strip().casefold() for x in allowed if str(x).strip() != ""}
            allowed_map = {str(x).strip().casefold(): str(x).strip() for x in allowed}
        qmin, qmax = spec.get("min"), spec.get("max")
        try:
            qmin = float(qmin) if qmin not in (None, "") else None
        except (TypeError, ValueError):
            qmin = None
        try:
            qmax = float(qmax) if qmax not in (None, "") else None
        except (TypeError, ValueError):
            qmax = None
        # infer type
        typ = spec.get("type")
        declared_type = typ
        non_missing = [(i, s) for i, s in enumerate(norm_vals) if s != "" and cell_missing(s, spec, allowed_norm, qmin) is None]
        id_name = bool(re.search(r"(^|_)(id|no|code|sample|subject|patient|record|index|sn)(_|$)", col.lower()) or any(t in col for t in ("编号", "样本", "样品", "受试", "记录", "主键")))
        if typ is None:
            num_ok = 0
            for _, s in non_missing:
                if parse_number(s) is not None or split_quantity(s) is not None or parse_interval(s) is not None:
                    num_ok += 1
            date_ok = sum(1 for _, s in non_missing if _is_date_like(s))
            frac = num_ok / len(non_missing) if non_missing else 0.0
            if id_name or spec.get("primary_key"):
                typ = "categorical"
            elif non_missing and frac >= 0.8:
                typ = "numeric"
            elif non_missing and date_ok / len(non_missing) >= 0.8:
                typ = "date"
            else:
                typ = "categorical"
        spec["type"] = typ
        spec["declared_type"] = declared_type
        spec["inferred_type"] = declared_type is None
        col_specs[col] = spec

        # determine target unit
        target_unit = spec.get("target_unit") or spec.get("unit")
        target_unit = str(target_unit).strip() if target_unit else None
        if typ == "numeric" and not target_unit:
            units = []
            for _, s in non_missing:
                q = split_quantity(s)
                if q:
                    units.append(q[1])
                else:
                    iv = parse_interval(s)
                    if iv and (iv.get("high_unit") or iv.get("low_unit")):
                        units.append(iv.get("high_unit") or iv.get("low_unit"))
            if units:
                target_unit = Counter(units).most_common(1)[0][0]
                spec["target_unit"] = target_unit
        custom_conv = spec.get("conversions") if isinstance(spec.get("conversions"), dict) else None

        cleaned = []
        col_intervals = []
        col_interval_indices = set()
        for i, s in enumerate(norm_vals):
            src_row = i + row_offset
            miss = cell_missing(s, spec, allowed_norm, qmin)
            if miss is not None:
                cleaned.append(None)
                audit.append({"source": source, "source_row": src_row, "column": col, "action": "missing_set_null",
                              "original": s, "cleaned": None, "reason": miss})
                continue
            if typ == "numeric":
                q = split_quantity(s)
                iv = None if q else parse_interval(s)
                if iv is not None and parse_number(s) is None:
                    lo, hi = iv["low"], iv["high"]
                    if lo > hi:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": s, "cleaned": None, "reason": "invalid_interval_bounds: lower > upper"})
                        continue
                    u_lo = iv.get("low_unit") or (str(spec.get("unit")).strip() if spec.get("unit") else None)
                    u_hi = iv.get("high_unit") or u_lo
                    lo2, hi2 = lo, hi
                    fac_lo, off_lo, fac_hi, off_hi = 1.0, 0.0, 1.0, 0.0
                    converted_iv = False
                    try:
                        if target_unit and (u_lo or u_hi):
                            if u_lo:
                                lo2, fac_lo, off_lo = _convert_units(lo, u_lo, target_unit, custom_conv)
                            if u_hi:
                                hi2, fac_hi, off_hi = _convert_units(hi, u_hi, target_unit, custom_conv)
                            converted_iv = ((u_lo and _unit_norm(u_lo) != _unit_norm(target_unit))
                                            or (u_hi and _unit_norm(u_hi) != _unit_norm(target_unit))
                                            or fac_lo != 1.0 or off_lo != 0.0 or fac_hi != 1.0 or off_hi != 0.0)
                        elif target_unit is None and (u_lo or u_hi):
                            for uu in (u_lo, u_hi):
                                if uu and _parse_unit(uu) is None:
                                    raise ValueError(f"unknown unit {uu}")
                    except ValueError as exc:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": s, "cleaned": None, "reason": str(exc)})
                        continue
                    if lo2 > hi2:
                        lo2, hi2 = hi2, lo2
                    if qmin is not None and lo2 < qmin:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": s, "cleaned": None, "reason": f"interval below hard lower bound {qmin}"})
                        continue
                    if qmax is not None and hi2 > qmax:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": s, "cleaned": None, "reason": f"interval above hard upper bound {qmax}"})
                        continue
                    iv_str = format_interval(lo2, hi2, iv.get("left", ""), iv.get("right", ""), iv.get("sep", "-"))
                    cleaned.append(iv_str)
                    col_interval_indices.add(i)
                    col_intervals.append({
                        "source_row": src_row, "original": s, "cleaned": iv_str,
                        "orig_low": lo, "orig_high": hi, "low": lo2, "high": hi2,
                        "from_unit_low": u_lo, "from_unit_high": u_hi, "to_unit": target_unit,
                        "midpoint_fabricated": False,
                    })
                    if converted_iv:
                        audit.append({
                            "source": source, "source_row": src_row, "column": col, "action": "unit_converted",
                            "original": s, "cleaned": iv_str, "factor": fac_lo, "offset": off_lo,
                            "factor_high": fac_hi, "offset_high": off_hi,
                            "orig_low": lo, "orig_high": hi, "interval_low": lo2, "interval_high": hi2,
                            "midpoint_fabricated": False,
                            "reason": f"{u_lo or u_hi}->{target_unit} interval preserved without midpoint factor={fac_lo:.10g} offset={off_lo:.10g}",
                        })
                    elif s != iv_str:
                        audit.append({
                            "source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                            "original": s, "cleaned": iv_str, "interval_low": lo2, "interval_high": hi2,
                            "midpoint_fabricated": False,
                            "reason": "interval preserved without fabricating midpoint",
                        })
                    continue
                val, from_unit = (q if q else (parse_number(s), None))
                if from_unit is None and spec.get("unit"):
                    # Bare numbers inherit the source unit declared in the field spec.
                    from_unit = str(spec.get("unit")).strip()
                if val is None:
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "original": s, "cleaned": None, "reason": "not_a_number"})
                    continue
                if from_unit is not None and target_unit is not None:
                    try:
                        val2, fac, off = _convert_units(val, from_unit, target_unit, custom_conv)
                        if _unit_norm(from_unit) != _unit_norm(target_unit) or fac != 1.0 or off != 0.0:
                            audit.append({"source": source, "source_row": src_row, "column": col, "action": "unit_converted",
                                          "original": s, "cleaned": val2, "factor": fac, "offset": off,
                                          "reason": f"{from_unit}->{target_unit} factor={fac:.10g} offset={off:.10g}"})
                        elif s.strip() != str(val):
                            audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                          "original": s, "cleaned": val2, "reason": "unit suffix stripped / numeric parsed"})
                        val = val2
                    except ValueError as exc:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": s, "cleaned": None, "reason": str(exc)})
                        continue
                elif from_unit is not None and target_unit is None:
                    # single cell unit without column target: keep number but flag unit
                    if _parse_unit(from_unit) is None:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": s, "cleaned": None, "reason": f"unknown unit {from_unit}"})
                        continue
                elif s.strip() != str(val):
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                  "original": s, "cleaned": val, "reason": "numeric parsed"})
                if qmin is not None and val < qmin:
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "original": s, "cleaned": None, "reason": f"below hard lower bound {qmin}"})
                    continue
                if qmax is not None and val > qmax:
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "original": s, "cleaned": None, "reason": f"above hard upper bound {qmax}"})
                    continue
                cleaned.append(val)
            elif typ == "date":
                try:
                    ts = pd.to_datetime(s, errors="coerce")
                except Exception:
                    ts = pd.NaT
                if pd.isna(ts):
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "original": s, "cleaned": None, "reason": "unparseable date"})
                    continue
                has_time = any(ch in s for ch in (":",)) or (hasattr(ts, "hour") and (ts.hour or ts.minute or ts.second))
                val = ts.strftime("%Y-%m-%dT%H:%M:%S") if has_time else ts.strftime("%Y-%m-%d")
                if s != val:
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                  "original": s, "cleaned": val, "reason": "date normalised to ISO 8601"})
                cleaned.append(val)
            else:
                val = s
                raw_text = "" if raw_vals[i] is None else str(raw_vals[i])
                if allowed_map is not None:
                    if val.casefold() not in allowed_map:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "original": raw_text, "cleaned": None, "reason": "value not in allowed set"})
                        continue
                    canonical = allowed_map[val.casefold()]
                    if canonical != val:
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                      "original": raw_text, "cleaned": canonical,
                                      "reason": "category canonicalized to allowed value (case/whitespace)"})
                    val = canonical
                elif raw_text != val:
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                  "original": raw_text, "cleaned": val, "reason": "whitespace/unicode normalised"})
                cleaned.append(val)
        out[col] = cleaned
        if col_intervals:
            interval_summary[col] = {
                "n_intervals": len(col_intervals),
                "midpoint_fabricated": False,
                "records": col_intervals[:100],
            }
            interval_row_sets[col] = col_interval_indices
    cleaned_df = pd.DataFrame(out, columns=list(df.columns), dtype=object)
    source_norm = pd.DataFrame({c: [norm_cell_text(v) or None for v in df[c].tolist()] for c in df.columns},
                               columns=list(df.columns), dtype=object)
    # numeric dtype for pure-numeric cols; keep object when intervals are preserved
    for c in cleaned_df.columns:
        if col_specs[c].get("type") == "numeric" and c not in interval_row_sets:
            cleaned_df[c] = pd.to_numeric(cleaned_df[c], errors="coerce")

    # key selection (context-safe)
    key_cols = None
    if primary_key_cols:
        key_cols = [c for c in primary_key_cols if c in cleaned_df.columns]
    if not key_cols:
        key_cols = [c for c in cleaned_df.columns if col_specs[c].get("primary_key")]
    if not key_cols:
        gk = options.get("primary_key")
        if gk:
            if isinstance(gk, str):
                gk = [gk]
            key_cols = [c for c in gk if c in cleaned_df.columns]
    auto_key = False
    context_cols_added = []
    if not key_cols:
        id_like = [c for c in cleaned_df.columns if re.search(r"(^|_)(id|no|code|sample|subject|patient|record|index|sn)(_|$)", c.lower()) or any(t in c for t in ("编号", "样本", "样品", "受试", "记录", "主键"))]
        if id_like:
            context_re = re.compile(
                r"(^|_)(batch|lot|visit|time|date|timestamp|timepoint|site|center|centre|arm|group|"
                r"treatment|cohort|metric|variable|analyte|measure|replicate|rep|subsample|layer|"
                r"depth|phase|condition|species|unit|stratum|period|wave|year|month)(_|$)",
                re.I,
            )
            context_zh = ("批次", "批号", "时间", "日期", "站点", "中心", "分组", "处理", "指标", "重复", "阶段", "随访", "亚组", "物种")
            for c in cleaned_df.columns:
                if c in id_like:
                    continue
                if context_re.search(c.lower()) or any(t in c for t in context_zh) or col_specs[c].get("type") == "date":
                    context_cols_added.append(c)
            key_cols = id_like + context_cols_added
            auto_key = True
    key_source = "rules" if (key_cols and not auto_key) else (
        "auto_with_context" if (auto_key and context_cols_added) else ("auto" if auto_key else "all_columns")
    )
    dedupe_enabled = options.get("dedupe", True)
    duplicates = {"enabled": bool(dedupe_enabled), "key_columns": key_cols or [], "key_source": key_source,
                  "context_columns_included": context_cols_added,
                  "keep_rule": "first occurrence in original row order is kept" + ("; conflicting auto-key rows retained for review" if auto_key else ""),
                  "normalization": "NFKC + casefold + whitespace/underscore/hyphen normalized; leading zeros preserved",
                  "groups": [], "n_duplicate_rows_removed": 0, "conflicts": [], "ambiguous_key_conflicts": [], "incomplete_key_rows": 0}
    keep_mask = [True] * len(cleaned_df)
    if dedupe_enabled and len(cleaned_df) > 0:
        use_key = key_cols if key_cols else list(cleaned_df.columns)
        duplicates["key_columns"] = use_key
        key_strings = []
        complete = []
        for idx, row in cleaned_df.iterrows():
            parts = []
            ok = True
            for c in use_key:
                v = row[c]
                if v is None or (isinstance(v, float) and math.isnan(v)) or v == "":
                    ok = False
                    parts.append("")
                else:
                    parts.append(_key_norm(v))
            complete.append(ok)
            key_strings.append("||".join(parts))
        if not key_cols:
            # exact rows only when key is all columns
            complete = [True] * len(cleaned_df)
        groups = {}
        for idx, (k, ok) in enumerate(zip(key_strings, complete)):
            if not ok:
                duplicates["incomplete_key_rows"] += 1
                continue
            groups.setdefault(k, []).append(idx)
        dup_groups = []
        for k, idxs in groups.items():
            if len(idxs) <= 1:
                continue
            first = idxs[0]
            other_cols = [c for c in cleaned_df.columns if c not in use_key]
            conflicts = []
            removed_rows = []
            retained_conflict_rows = []
            for j in idxs[1:]:
                diffs = []
                for c in other_cols:
                    a, b = cleaned_df.iloc[first][c], cleaned_df.iloc[j][c]
                    if (a is None or (isinstance(a, float) and math.isnan(a))) and (b is None or (isinstance(b, float) and math.isnan(b))):
                        continue
                    if a != b:
                        diffs.append(c)
                if diffs:
                    c_entry = {"kept_source_row": int(first + row_offset), "other_source_row": int(j + row_offset),
                               "removed_source_row": None if auto_key else int(j + row_offset),
                               "columns": diffs,
                               "resolution": "retained_for_review_no_explicit_pk" if auto_key else "removed_by_declared_pk"}
                    conflicts.append(c_entry)
                    if auto_key:
                        retained_conflict_rows.append(int(j + row_offset))
                        duplicates["ambiguous_key_conflicts"].append(c_entry)
                        continue
                keep_mask[j] = False
                removed_rows.append(int(j + row_offset))
                audit.append({"source": source, "source_row": int(j + row_offset), "column": "__row__", "action": "duplicate_removed",
                              "original": "row", "cleaned": None,
                              "reason": "duplicate key " + ",".join(use_key) + " normalized=" + k})
            if removed_rows or conflicts:
                entry = {"key": k, "kept_source_row": int(first + row_offset),
                         "removed_source_rows": removed_rows,
                         "retained_conflict_rows": retained_conflict_rows,
                         "n_rows": len(idxs), "conflict": bool(conflicts)}
                dup_groups.append(entry)
                duplicates["n_duplicate_rows_removed"] += len(removed_rows)
                duplicates["conflicts"].extend(conflicts)
                if len(dup_groups) <= 50:
                    duplicates["groups"].append(entry)
        duplicates["n_duplicate_groups"] = len(dup_groups)
        duplicates["n_conflict_groups"] = len({g["kept_source_row"] for g in dup_groups if g["conflict"]})
        cleaned_df = cleaned_df.loc[keep_mask].reset_index(drop=True)
        # source_normalized keeps all original rows for reversibility
    kept_source_rows = [int(i + row_offset) for i, keep in enumerate(keep_mask) if keep]
    kept_source_set = set(kept_source_rows)
    # outliers (flag only; IQR + modified Z-score via MAD on scalar numeric observations)
    outliers = {"method": "IQR (Q1-1.5*IQR, Q3+1.5*IQR) and MAD modified Z-score (0.6745*|x-median|/MAD > 3.5)",
                "action": "flag_only", "columns": {}}
    for c in cleaned_df.columns:
        if col_specs[c].get("type") != "numeric":
            continue
        iv_kept_count = sum(1 for pos, sr in enumerate(kept_source_rows) if (sr - row_offset) in interval_row_sets.get(c, set()))
        s = pd.to_numeric(cleaned_df[c], errors="coerce").dropna()
        if len(s) < 4:
            outliers["columns"][c] = {"n": int(len(s)), "n_intervals_excluded": iv_kept_count,
                                      "n_outliers_iqr": 0, "n_outliers_mad": 0,
                                      "thresholds": None, "iqr_rows": [], "mad_rows": [], "rows": [],
                                      "flagged_records": []}
            continue
        q1, q3 = np.percentile(s, [25, 75])
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        med = float(np.median(s))
        mad = float(np.median(np.abs(s - med)))
        mad_sigma = (mad / 0.6745) if mad > 0 else 0.0
        mad_lo = (med - 3.5 * mad_sigma) if mad > 0 else None
        mad_hi = (med + 3.5 * mad_sigma) if mad > 0 else None
        mask_iqr = (s < lo) | (s > hi)
        if mad > 0:
            z_mad = 0.6745 * np.abs(s - med) / mad
            mask_mad = z_mad > 3.5
        else:
            z_mad = pd.Series(0.0, index=s.index)
            mask_mad = pd.Series(False, index=s.index)
        iqr_idx = set(cleaned_df.index[mask_iqr.reindex(cleaned_df.index, fill_value=False)].tolist())
        mad_idx = set(cleaned_df.index[mask_mad.reindex(cleaned_df.index, fill_value=False)].tolist())
        union_idx = sorted(iqr_idx | mad_idx)
        iqr_rows = [int(kept_source_rows[int(i)]) for i in sorted(iqr_idx)]
        mad_rows = [int(kept_source_rows[int(i)]) for i in sorted(mad_idx)]
        union_rows = [int(kept_source_rows[int(i)]) for i in union_idx]
        flagged_records = []
        for idx_pos in union_idx:
            sr = int(kept_source_rows[int(idx_pos)])
            val_num = float(cleaned_df.at[idx_pos, c])
            zm = float(z_mad.loc[idx_pos]) if idx_pos in z_mad.index else None
            is_iqr = idx_pos in iqr_idx
            is_mad = idx_pos in mad_idx
            rules_hit = [r for r, ok in (("IQR", is_iqr), ("MAD", is_mad)) if ok]
            flagged_records.append({
                "source_row": sr, "value": val_num, "iqr_outlier": is_iqr, "mad_outlier": is_mad,
                "modified_z_mad": zm, "rules": rules_hit,
            })
            audit.append({
                "source": source, "source_row": sr, "column": c, "action": "outlier_flagged",
                "original": str(norm_vals_by_col[c][sr - row_offset]), "cleaned": val_num,
                "reason": f"flag_only ({'+'.join(rules_hit)}); modified_z_mad={zm:.4g}" if zm is not None else f"flag_only ({'+'.join(rules_hit)})",
            })
        outliers["columns"][c] = {
            "n": int(len(s)), "n_intervals_excluded": iv_kept_count,
            "n_outliers_iqr": int(mask_iqr.sum()), "n_outliers_mad": int(mask_mad.sum()),
            "thresholds": {
                "q1": float(q1), "q3": float(q3), "iqr": float(iqr),
                "lower": float(lo), "upper": float(hi),
                "iqr_lower": float(lo), "iqr_upper": float(hi),
                "median": med, "mad": mad, "mad_sigma": float(mad_sigma),
                "mad_lower": float(mad_lo) if mad_lo is not None else None,
                "mad_upper": float(mad_hi) if mad_hi is not None else None,
                "mad_cutoff": 3.5,
            },
            "iqr_rows": iqr_rows[:50],
            "mad_rows": mad_rows[:50],
            "rows": union_rows[:50],
            "flagged_records": flagged_records[:50],
        }
    audit_retained = [a for a in audit if a.get("column") == "__row__" or int(a.get("source_row", -1)) in kept_source_set]
    # missing / invalid summary consistent with cleaned_df
    n_out = len(cleaned_df)
    missing = {}
    for c in cleaned_df.columns:
        s = cleaned_df[c]
        if s.dtype.kind in "fi":
            n_miss = int(s.isna().sum())
        else:
            n_miss = int(sum(1 for v in s if v is None or (isinstance(v, float) and math.isnan(v)) or v == ""))
        reasons = Counter(a["reason"] for a in audit_retained if a["column"] == c and a["action"] == "missing_set_null")
        invalid = Counter(a["reason"] for a in audit_retained if a["column"] == c and a["action"] == "invalid_to_null")
        iv_kept = sum(1 for sr in kept_source_rows if (sr - row_offset) in interval_row_sets.get(c, set()))
        missing[c] = {
            "n_total": int(n_out), "n_missing": n_miss, "missing_rate": (n_miss / n_out) if n_out else None,
            "n_missing_token": int(sum(reasons.get(r, 0) for r in ("missing_token", "empty"))),
            "n_not_tested": int(reasons.get("not_tested", 0)),
            "n_below_detection_limit": int(reasons.get("below_detection_limit", 0)),
            "n_invalid_to_null": int(sum(invalid.values())),
            "n_intervals_preserved": int(iv_kept),
            "invalid_reasons": dict(invalid),
        }
    conversions = {}
    for c in cleaned_df.columns:
        recs = [a for a in audit_retained if a["column"] == c and a["action"] == "unit_converted"]
        if recs:
            conversions[c] = {
                "to_unit": col_specs[c].get("target_unit"),
                "n_converted": len(recs),
                "from_units": sorted({a["reason"].split("->")[0] for a in recs}),
                "examples": [{"source_row": a["source_row"], "original": a["original"], "cleaned": a["cleaned"], "rule": a["reason"]} for a in recs[:5]],
            }
    normalizations = Counter(a["action"] for a in audit_retained if a.get("column") != "__row__")
    normalizations["duplicate_removed"] = int(duplicates.get("n_duplicate_rows_removed", 0))
    per_column_actions = {}
    for c in cleaned_df.columns:
        acts = Counter(a["action"] for a in audit_retained if a["column"] == c)
        per_column_actions[c] = dict(acts)
    summary = {
        "source": source, "n_rows_in": int(n_in), "n_rows_out": int(n_out),
        "n_rows_removed_duplicates": int(duplicates.get("n_duplicate_rows_removed", 0)),
        "columns": list(cleaned_df.columns), "column_types": {c: col_specs[c].get("type") for c in cleaned_df.columns},
        "missing": missing, "duplicates": duplicates, "outliers": outliers, "conversions": conversions,
        "intervals": interval_summary,
        "per_column_actions": per_column_actions,
        "format_normalizations": dict(normalizations),
        "imputation": "none", "not_imputed": True,
        "field_rules": _json_safe(col_specs),
    }
    return {"cleaned": cleaned_df, "source_normalized": source_norm, "audit": audit, "summary": summary,
            "field_rules": _json_safe(col_specs), "col_specs": col_specs,
            "kept_source_rows": kept_source_rows}


# ---------------------------------------------------------------------------
# Result / validation helpers
# ---------------------------------------------------------------------------

_FIELD_ALIASES = {
    "figures": "figures", "visualizations": "figures", "charts": "figures", "plots": "figures", "figure_manifest": "figures",
    "statistics": "statistics", "stats": "statistics", "descriptive_statistics": "statistics", "descriptives": "statistics",
    "descriptions": "statistics", "summary_statistics": "statistics",
    "tests": "inference", "inferential_statistics": "inference", "inference": "inference", "hypothesis_tests": "inference",
    "effect_sizes": "effect_sizes", "effect_size": "effect_sizes",
    "confidence_intervals": "confidence_intervals", "intervals": "confidence_intervals",
    "interpretation": "interpretation", "interpretations": "interpretation", "report": "report", "conclusion": "interpretation",
    "assumptions": "assumptions", "assumption_checks": "assumptions",
    "cleaned_data": "cleaned_data", "cleaned_table": "cleaned_data", "clean_data": "cleaned_data", "data": "cleaned_data",
    "cleaned_tables": "cleaned_data", "cleaning_summary": "summary", "key_results": "summary", "results": "cleaned_data",
    "cleaning_log": "cleaning_log", "cleaning_audit": "cleaning_log", "audit": "cleaning_log", "audit_trail": "cleaning_log", "log": "cleaning_log",
    "dq_report": "data_quality_report", "data_quality_report": "data_quality_report", "quality_report": "data_quality_report",
    "quality": "data_quality_report", "missing_values": "missing_values", "missing": "missing_values", "missing_summary": "missing_values",
    "outliers": "outliers", "outlier_summary": "outliers", "duplicates": "duplicates", "duplicate_records": "duplicates",
    "unit_conversion": "unit_conversion", "unit_conversions": "unit_conversion", "conversions": "unit_conversion", "conversion_mapping": "unit_conversion",
    "format_conversion": "format_conversion", "format_conversions": "format_conversion",
    "intervals": "intervals", "interval_preservation": "intervals",
    "pipeline": "pipeline", "steps": "pipeline", "pipeline_steps": "pipeline", "execution": "pipeline", "method": "pipeline",
    "rules": "rules", "field_rules": "rules", "cleaning_rules": "rules", "data_dictionary": "rules",
    "reproduce": "reproduce", "reproducibility": "reproduce", "environment": "environment",
    "evidence": "sources", "sources": "sources", "source": "sources",
    "validation": "validation", "verify": "validation", "quality_checks": "validation",
    "uncertainty": "uncertainty", "limitations": "limitations",
    "files": "files", "output_files": "files", "deliverables": "files",
    "questions": "questions", "answers": "answers", "conclusions": "interpretation",
    "correlations": "correlations", "regression": "regression", "models": "regression",
    "field_mapping": "field_mapping", "mapping": "field_mapping", "schema": "field_mapping",
    "error_handling": "error_handling", "failures": "error_handling", "issues": "error_handling",
    "shape": "data_profile", "data_profile": "data_profile", "profile": "data_profile",
    "manifest": "files", "outputs": "files",
}


def _summary_fallback(field, payload):
    files = payload.get("files") if isinstance(payload.get("files"), dict) else {}
    return {
        "status": "computed", "note": f"No dedicated section named '{field}'; see related sections and output files.",
        "related_files": list(files.keys())[:20],
        "available_sections": [k for k in payload.keys() if k not in ("files", "output_contract", "sources")][:30],
    }


def _best_section(field, payload):
    if field in payload:
        return field
    lf = field.lower()
    if lf in _FIELD_ALIASES and _FIELD_ALIASES[lf] in payload:
        return _FIELD_ALIASES[lf]
    tokens = {t for t in re.split(r"[^a-z0-9]+", lf) if t}
    best, score = None, 0.0
    for k in payload:
        if k in ("files", "output_contract", "sources", "case_id", "status"):
            continue
        kt = {t for t in re.split(r"[^a-z0-9]+", k.lower()) if t}
        if not tokens or not kt:
            continue
        j = len(tokens & kt) / len(tokens | kt)
        if j > score:
            best, score = k, j
    if best and score >= 0.5:
        return best
    return None


def build_result(case, payload, files=None, sources=None, status="ok", warnings=None, errors=None, limitations=None, output_contract_override=None):
    oc, fields = output_contract(case)
    if output_contract_override:
        oc = {**oc, **output_contract_override}
        if "result_json_fields" in oc:
            fields = [str(x) for x in oc["result_json_fields"]]
    files = files or {}
    payload = dict(payload)
    payload.setdefault("files", files)
    if sources is not None:
        payload.setdefault("sources", sources)
    if warnings:
        payload.setdefault("warnings", warnings)
    if errors:
        payload.setdefault("errors", errors)
    if limitations:
        payload.setdefault("uncertainty", limitations)
    case_id = case.get("case_id") or case.get("id") or "unknown"
    res = {"case_id": case_id, "status": status}
    for k, v in payload.items():
        res[k] = v
    binding = {}
    missing_fields = []
    for f in fields:
        section = _best_section(f, payload)
        if section is not None:
            binding[f] = section
            if res.get(f) is None:
                res[f] = payload.get(section)
            elif isinstance(res.get(f), dict) and isinstance(payload.get(section), dict):
                merged = dict(payload.get(section))
                merged.update(res.get(f))
                res[f] = merged
        elif res.get(f) is not None:
            binding[f] = "direct"
        else:
            res[f] = _summary_fallback(f, payload)
            binding[f] = "fallback_summary"
            missing_fields.append(f)
    res["output_contract"] = oc
    res["output_contract_binding"] = binding
    res.setdefault("uncertainty", [])
    res.setdefault("sources", sources or [])
    res.setdefault("warnings", [])
    res.setdefault("errors", [])
    if missing_fields:
        res.setdefault("uncertainty", []).append(
            "Requested result fields not mapped to a dedicated section: " + ", ".join(missing_fields))
    res["files"] = files
    return _json_safe(res)


def check_contract_fields(result, fields):
    issues = []
    for f in fields:
        if f not in result:
            issues.append(f"missing field: {f}")
        elif result[f] is None:
            issues.append(f"null field: {f}")
        elif isinstance(result[f], str) and not result[f].strip():
            issues.append(f"empty field: {f}")
        elif isinstance(result[f], (list, dict)) and len(result[f]) == 0:
            issues.append(f"empty container field: {f}")
    return issues


def validate_json_file(path):
    p = Path(path)
    if not p.exists():
        return False, "missing"
    try:
        json.loads(p.read_text(encoding="utf-8"))
        return True, "ok"
    except Exception as exc:
        return False, str(exc)


def validate_result_basic(result_path, case_path=None):
    issues, checks = [], []
    ok, msg = validate_json_file(result_path)
    checks.append({"check": "result_json_parses", "passed": ok, "detail": msg})
    if not ok:
        return {"passed": False, "n_pass": 0, "n_fail": 1, "n_warn": 0, "issues": [msg], "checks": checks}
    result = json.loads(Path(result_path).read_text(encoding="utf-8"))
    if case_path and Path(case_path).exists():
        case, _ = load_case(Path(case_path).parent)
        fields = output_contract(case)[1]
        problems = check_contract_fields(result, fields)
        checks.append({"check": "contract_fields", "passed": not problems, "detail": problems})
        issues.extend(problems)
    if result.get("case_id") in (None, ""):
        checks.append({"check": "case_id_present", "passed": False, "detail": "missing"})
        issues.append("case_id missing")
    else:
        checks.append({"check": "case_id_present", "passed": True, "detail": result["case_id"]})
    if result.get("status") not in ("ok", "partial", "failed", "completed"):
        checks.append({"check": "status_valid", "passed": False, "detail": str(result.get("status"))})
        issues.append("invalid status")
    else:
        checks.append({"check": "status_valid", "passed": True, "detail": result["status"]})
    n_pass = sum(1 for c in checks if c["passed"])
    n_fail = len(checks) - n_pass
    return {"passed": n_fail == 0, "n_pass": n_pass, "n_fail": n_fail, "n_warn": 0, "issues": issues, "checks": checks}


def add_validation(result, validation, files=None):
    result["validation"] = validation
    if files is not None:
        result["files"] = files
    return result
