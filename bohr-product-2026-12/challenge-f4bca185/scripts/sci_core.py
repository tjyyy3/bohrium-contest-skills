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
    "", "na", "n/a", "nan", "null", "none", "nil", "missing", "unknown", "?", ".", "n.d.", "n/d",
    "-", "--", "---", "\u2014", "\u2013", "\u2212", "/", "\\", "-999", "-999.0", "-9999", "-9999.0",
    "-8888", "99999", "999999", "#n/a", "#na", "nd", "bdl", "bld", "<lod", "<dl", "<loq", "<llod",
    "<limit", "below lod", "below detection", "\u672a\u68c0\u6d4b", "\u672a\u68c0\u51fa",
    "\u672a\u6d4b", "\u672a\u6d4b\u91cf", "\u7f3a\u5931", "\u65e0\u6570\u636e", "\u7a7a", "\u4e0d\u8be6",
}
DETECTION_TOKENS = {"\u672a\u68c0\u51fa", "bdl", "<lod", "<dl", "<loq", "<llod", "<limit", "below lod", "below detection"}
NOT_TESTED_TOKENS = {"\u672a\u68c0\u6d4b", "\u672a\u6d4b", "\u672a\u6d4b\u91cf"}

DATE_PATTERNS = (
    re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?$"),
    re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$"),
)
QTY_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"([A-Za-z0-9_\u00b5\u03bc\u00b0\u2103\u2126\u00c5%.\u00b7/^()\-\u2013]*[A-Za-z\u00b5\u03bc\u00b0\u2103\u2126\u00c5%][A-Za-z0-9_\u00b5\u03bc\u00b0\u2103\u2126\u00c5%.\u00b7/^()\-\u2013]*)\s*$"
)

# Built-in unit conversions. factor/offset map value_in_unit -> value_in_base.
_UNIT_BASE = {
    "mass": {"g": 1.0, "kg": 1000.0, "mg": 1e-3, "ug": 1e-6, "ng": 1e-9, "pg": 1e-12, "t": 1e6, "lb": 453.59237},
    "volume": {"l": 1.0, "ml": 1e-3, "ul": 1e-6, "nl": 1e-9, "dl": 0.1, "m3": 1000.0, "m^3": 1000.0, "cm3": 1e-3, "cm^3": 1e-3, "cc": 1e-3},
    "length": {"m": 1.0, "km": 1000.0, "cm": 0.01, "mm": 1e-3, "um": 1e-6, "nm": 1e-9, "dm": 0.1},
    "area": {"m2": 1.0, "m^2": 1.0, "cm2": 1e-4, "cm^2": 1e-4, "mm2": 1e-6, "mm^2": 1e-6, "km2": 1e6, "km^2": 1e6, "ha": 1e4},
    "time": {"s": 1.0, "sec": 1.0, "min": 60.0, "h": 3600.0, "hr": 3600.0, "d": 86400.0, "day": 86400.0},
    "pressure": {"pa": 1.0, "kpa": 1000.0, "mpa": 1e6, "gpa": 1e9, "bar": 1e5, "atm": 101325.0, "mmhg": 133.322387415},
    "energy": {"j": 1.0, "kj": 1000.0, "mj": 1e6, "ev": 1.602176634e-19, "cal": 4.184, "kcal": 4184.0},
    "amount": {"mol": 1.0, "mmol": 1e-3, "umol": 1e-6, "nmol": 1e-9},
    "freq": {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9},
    "fraction": {"%": 1.0, "ppm": 1e-4, "ppb": 1e-7},
}
_TEMP = {"c": (1.0, 0.0), "\u2103": (1.0, 0.0), "f": (5.0 / 9.0, -32.0 * 5.0 / 9.0), "k": (1.0, -273.15)}  # -> Celsius
_UNIT_ALIAS = {
    "\u00b5": "u", "\u03bc": "u", "\u00b0c": "c", "\u2103": "c", "\u00b0f": "f", "\u2126": "ohm",
    "\u00c5": "angstrom", "sec": "s", "hr": "h", "hrs": "h", "mins": "min", "litre": "l", "liter": "l",
    "kelvin": "k", "degc": "c", "degf": "f", "celsius": "c", "fahrenheit": "f",
    "ml": "ml", "l": "l", "mg": "mg", "kg": "kg", "g": "g", "ug": "ug", "ng": "ng",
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
    s = unicodedata.normalize("NFKC", s)
    # repair common mojibake: text was utf-8 bytes decoded as cp1252/latin-1
    if any(tok in s for tok in ("\u00c3", "\u00c2", "\u00e2\u20ac")):
        try:
            fixed = s.encode("latin-1").decode("utf-8")
            if fixed:
                s = fixed
        except (UnicodeDecodeError, UnicodeEncodeError):
            pass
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
    "output_fields", "json_fields", "top_level_fields", "fields",
)
_NON_FIELD_NAMES = {
    "json", "utf-8", "utf8", "result", "result.json", "output", "fields",
    "required", "type", "string", "object", "array", "description", "example",
    "default", "true", "false", "null", "none", "status", "ok", "error",
    "errors", "warning", "warnings", "contract", "output_contract",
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
        if out:
            return out
        # A mapping of field-name -> description is also common.
        if obj and all(isinstance(k, str) for k in obj):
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
    text = read_text(path)
    delim = _sniff_delimiter(text, path.name)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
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


def discover_tables(input_dir):
    """Return list of {source, table, df, kind}. Text tables and sqlite tables."""
    input_dir = Path(input_dir)
    tables = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir).as_posix()
        if p.name.startswith(".") or "__pycache__" in p.parts:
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
            rule_table_name = bool(re.search(r"^(?:data_?dictionary|codebook|qc_?rules|field_?rules|cleaning_?rules|schema)\.(?:csv|tsv)$", low))
            if suffix in (".csv", ".tsv") and rule_table_name:
                continue
            try:
                df = read_csv_table(p)
                if len(df.columns) > 0:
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
                            df = pd.read_sql_query(f'SELECT * FROM "{safe}"', con)
                            df = _stringify_frame(df)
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
    for k in ("aliases", "synonyms", "column_aliases", "alt_names", "同义词", "别名"):
        if k in lower and isinstance(lower[k], (list, tuple, str)):
            vals = [lower[k]] if isinstance(lower[k], str) else list(lower[k])
            spec["aliases"] = [norm_cell_text(x) for x in vals if norm_cell_text(x)]
            break
    for k in ("rule_id", "rule", "id", "规则编号"):
        if k in lower and isinstance(lower[k], str) and lower[k].strip():
            spec["rule_id"] = lower[k].strip()
            break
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
                    for rk, rv in _entries_to_rules(entries).items():
                        rules.setdefault(rk, {}).update(rv)
                else:
                    warnings.append(f"{p.name}: no field/name column, ignored")
        except Exception as exc:
            warnings.append(f"{p.name}: {exc}")
    # Text workorder hints (only unambiguous)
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
    if not any(v.get("primary_key") for v in rules.values()):
        m = re.search(r"(?:primary\s*key|主键)[^A-Za-z0-9_\n]{0,12}([A-Za-z_][A-Za-z0-9_]*)", joined, re.IGNORECASE)
        if m:
            col = m.group(1)
            if col in rules:
                rules[col]["primary_key"] = True
            else:
                globals_["primary_key"] = col
    return rules, globals_, warnings


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

def _unit_norm(u: str) -> str:
    u = unicodedata.normalize("NFKC", str(u)).strip()
    s = u.replace(" ", "")
    # Convert negative-exponent dot/star products (e.g. mg·L-1, g·m^-2) to slash division
    s = re.sub(r"[\u00b7*]([A-Za-z\u00b5\u03bc]+)\^?-1\b", r"/\1", s)
    s = re.sub(r"[\u00b7*]([A-Za-z\u00b5\u03bc]+)\^?-([23])\b", r"/\1\2", s)
    s = s.replace("\u00b5", "u").replace("\u03bc", "u").lower()
    s = s.replace("\u2103", "c").replace("\u00b0c", "c").replace("\u00b0f", "f").replace("\u2126", "ohm")
    s = _UNIT_ALIAS.get(s, s)
    return s


def _parse_unit(u):
    """Return (dimension, factor, offset) to base, or None."""
    if u is None:
        return None
    s = _unit_norm(u)
    if not s:
        return None
    # simple temperature first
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
                    factor = v.get("factor", 1.0)
                    offset = v.get("offset", 0.0)
                    if _unit_norm(target) != tu:
                        raise ValueError(f"conversion target {target} != {to_u}")
                    return value * float(factor) + float(offset), float(factor), float(offset)
                return value * float(v), float(v), 0.0
    pf, pt = _parse_unit(fu), _parse_unit(tu)
    if pf and pt and pf[0] == pt[0]:
        base = value * pf[1] + pf[2]
        return (base - pt[2]) / pt[1], pf[1] / pt[1], (pf[2] - pt[2]) / pt[1]
    raise ValueError(f"incompatible units {from_u} -> {to_u}")


_INTERVAL_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"(?:to|~|\u2013|\u2014|-)\s*"
    r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"([A-Za-z0-9_\u00b5\u03bc\u00b0\u2103\u2126\u00c5%.\u00b7/^()\-\u2013]*)\s*$"
)


def split_quantity(s):
    if not isinstance(s, str):
        return None
    t = norm_cell_text(s).replace("\u2212", "-").replace("\u2013", "-")
    t = re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", t)
    m = QTY_RE.match(t)
    if not m:
        return None
    try:
        num = float(m.group(1))
    except ValueError:
        return None
    return num, m.group(2)


def parse_interval(s):
    """Parse numeric range 'lo-hi [unit]' (avoiding ISO dates). Return (lo, hi, unit_or_None)."""
    if not isinstance(s, str):
        return None
    t = norm_cell_text(s)
    if _is_date_like(t):
        return None
    t_num = re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", t)
    m = _INTERVAL_RE.match(t_num)
    if not m:
        return None
    try:
        lo, hi = float(m.group(1)), float(m.group(2))
    except ValueError:
        return None
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return None
    unit = m.group(3).strip() if m.group(3) and m.group(3).strip() else None
    return lo, hi, unit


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

    # normalise column-name based rules (case/space tolerant, with alias fallback)
    rule_by_norm = {re.sub(r"\s+", "", str(k)).casefold(): (k, v) for k, v in field_rules.items()}
    alias_by_norm = {}
    for k, v in field_rules.items():
        if isinstance(v, dict):
            for al in v.get("aliases") or []:
                ak = re.sub(r"\s+", "", str(al)).casefold()
                if ak and ak not in rule_by_norm and ak not in alias_by_norm:
                    alias_by_norm[ak] = (k, v)
    col_specs = {}
    for c in df.columns:
        key = re.sub(r"\s+", "", str(c)).casefold()
        if key in rule_by_norm:
            rk, rv = rule_by_norm[key]
            spec = dict(rv)
            spec["rule_key"] = rk
            spec["matched_via"] = "exact"
        elif key in alias_by_norm:
            rk, rv = alias_by_norm[key]
            spec = dict(rv)
            spec["rule_key"] = rk
            spec["matched_via"] = "alias"
        else:
            spec = {}
        col_specs[c] = spec

    def cell_missing(s, spec):
        low = s.strip().casefold()
        extra = spec.get("missing_codes") or []
        if isinstance(extra, str):
            extra = [extra]
        extra = {str(x).strip().casefold() for x in extra}
        if s.strip() == "":
            return "empty"
        if low in MISSING_TOKENS or low in extra:
            if low in DETECTION_TOKENS or low in {str(x).casefold() for x in NOT_TESTED_TOKENS}:
                return "below_detection_limit" if low not in {str(x).casefold() for x in NOT_TESTED_TOKENS} else "not_tested"
            return "missing_token"
        if low.startswith("<") or low.startswith("≤"):
            if re.match(r"^[<≤]\s*\d", low):
                return "below_detection_limit"
        return None

    out = {}
    for col in df.columns:
        spec = col_specs[col]
        raw_vals = df[col].tolist()
        norm_vals = []
        for v in raw_vals:
            s = norm_cell_text(v)
            norm_vals.append(s)
        # infer type
        typ = spec.get("type")
        declared_type = typ
        non_missing = [(i, s) for i, s in enumerate(norm_vals) if s != "" and cell_missing(s, spec) is None]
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
            if units:
                target_unit = Counter(units).most_common(1)[0][0]
                spec["target_unit"] = target_unit
        custom_conv = spec.get("conversions") if isinstance(spec.get("conversions"), dict) else None
        allowed = spec.get("allowed")
        allowed_norm = None
        allowed_map = None
        if isinstance(allowed, (list, tuple)):
            allowed_norm = {str(x).strip().casefold() for x in allowed}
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

        def _rid(default_id):
            return spec.get("rule_id") or default_id

        cleaned = []
        for i, s in enumerate(norm_vals):
            src_row = i + row_offset
            miss = cell_missing(s, spec)
            if miss is not None:
                miss_rid = {"empty": "R-MISS-EMPTY", "not_tested": "R-MISS-NT",
                            "below_detection_limit": "R-MISS-LOD"}.get(miss, "R-MISS-TOKEN")
                cleaned.append(None)
                audit.append({"source": source, "source_row": src_row, "column": col, "action": "missing_set_null",
                              "rule_id": _rid(miss_rid), "original": s, "cleaned": None, "reason": miss})
                continue
            if typ == "numeric":
                q = split_quantity(s)
                val, from_unit = (q if q else (parse_number(s), None))
                if val is None:
                    iv = parse_interval(s)
                    if iv is not None:
                        lo, hi, iv_unit = iv
                        iv_from = iv_unit or (str(spec.get("unit")).strip() if spec.get("unit") else None)
                        if iv_from is not None and target_unit is not None:
                            try:
                                lo2, fac, off = _convert_units(lo, iv_from, target_unit, custom_conv)
                                hi2, _, _ = _convert_units(hi, iv_from, target_unit, custom_conv)
                                if lo2 > hi2:
                                    lo2, hi2 = hi2, lo2
                                if _unit_norm(iv_from) != _unit_norm(target_unit) or fac != 1.0 or off != 0.0:
                                    audit.append({
                                        "source": source, "source_row": src_row, "column": col,
                                        "action": "interval_unit_converted", "rule_id": _rid("R-UNIT-INTERVAL"),
                                        "original": s, "cleaned": f"[{lo2:.10g}, {hi2:.10g}]",
                                        "factor": fac, "offset": off,
                                        "reason": f"interval {iv_from}->{target_unit} factor={fac:.10g} offset={off:.10g}; kept null in scalar numeric column",
                                    })
                                else:
                                    audit.append({
                                        "source": source, "source_row": src_row, "column": col,
                                        "action": "interval_preserved", "rule_id": _rid("R-FMT-INTERVAL"),
                                        "original": s, "cleaned": f"[{lo2:.10g}, {hi2:.10g}]",
                                        "reason": "interval range preserved in audit; kept null in scalar numeric column",
                                    })
                            except ValueError as exc:
                                audit.append({
                                    "source": source, "source_row": src_row, "column": col,
                                    "action": "invalid_to_null", "rule_id": _rid("R-UNIT-UNKNOWN"),
                                    "original": s, "cleaned": None, "reason": str(exc),
                                })
                        elif iv_from is not None and target_unit is None and _parse_unit(iv_from) is None:
                            audit.append({
                                "source": source, "source_row": src_row, "column": col,
                                "action": "invalid_to_null", "rule_id": _rid("R-UNIT-UNKNOWN"),
                                "original": s, "cleaned": None, "reason": f"unknown unit {iv_from}",
                            })
                        else:
                            lo2, hi2 = (lo, hi) if lo <= hi else (hi, lo)
                            audit.append({
                                "source": source, "source_row": src_row, "column": col,
                                "action": "interval_preserved", "rule_id": _rid("R-FMT-INTERVAL"),
                                "original": s, "cleaned": f"[{lo2:.10g}, {hi2:.10g}]",
                                "reason": "interval range preserved in audit; kept null in scalar numeric column",
                            })
                        cleaned.append(None)
                        continue
                if from_unit is None and spec.get("unit"):
                    # Bare numbers inherit the source unit declared in the field spec.
                    from_unit = str(spec.get("unit")).strip()
                if val is None:
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "rule_id": _rid("R-PARSE-NUM"), "original": s, "cleaned": None, "reason": "not_a_number"})
                    continue
                if from_unit is not None and target_unit is not None:
                    try:
                        val2, fac, off = _convert_units(val, from_unit, target_unit, custom_conv)
                        if _unit_norm(from_unit) != _unit_norm(target_unit) or fac != 1.0 or off != 0.0:
                            audit.append({"source": source, "source_row": src_row, "column": col, "action": "unit_converted",
                                          "rule_id": _rid("R-UNIT-CONV"), "original": s, "cleaned": val2,
                                          "factor": fac, "offset": off,
                                          "reason": f"{from_unit}->{target_unit} factor={fac:.10g} offset={off:.10g}"})
                        elif s.strip() != str(val):
                            audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                          "rule_id": _rid("R-FMT-NUM"), "original": s, "cleaned": val2,
                                          "reason": "unit suffix stripped / numeric parsed"})
                        val = val2
                    except ValueError as exc:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "rule_id": _rid("R-UNIT-UNKNOWN"), "original": s, "cleaned": None, "reason": str(exc)})
                        continue
                elif from_unit is not None and target_unit is None:
                    # single cell unit without column target: keep number but flag unit
                    if _parse_unit(from_unit) is None:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "rule_id": _rid("R-UNIT-UNKNOWN"), "original": s, "cleaned": None,
                                      "reason": f"unknown unit {from_unit}"})
                        continue
                elif s.strip() != str(val):
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                  "rule_id": _rid("R-FMT-NUM"), "original": s, "cleaned": val, "reason": "numeric parsed"})
                if qmin is not None and val < qmin:
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "rule_id": _rid("R-QC-MIN"), "original": s, "cleaned": None,
                                  "reason": f"below hard lower bound {qmin}"})
                    continue
                if qmax is not None and val > qmax:
                    cleaned.append(None)
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                  "rule_id": _rid("R-QC-MAX"), "original": s, "cleaned": None,
                                  "reason": f"above hard upper bound {qmax}"})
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
                                  "rule_id": _rid("R-PARSE-DATE"), "original": s, "cleaned": None, "reason": "unparseable date"})
                    continue
                has_time = any(ch in s for ch in (":",)) or (hasattr(ts, "hour") and (ts.hour or ts.minute or ts.second))
                val = ts.strftime("%Y-%m-%dT%H:%M:%S") if has_time else ts.strftime("%Y-%m-%d")
                if s != val:
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                  "rule_id": _rid("R-FMT-DATE"), "original": s, "cleaned": val,
                                  "reason": "date normalised to ISO 8601"})
                cleaned.append(val)
            else:
                val = s
                raw_text = "" if raw_vals[i] is None else str(raw_vals[i])
                if allowed_map is not None:
                    if val.casefold() not in allowed_map:
                        cleaned.append(None)
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "invalid_to_null",
                                      "rule_id": _rid("R-QC-ENUM"), "original": raw_text, "cleaned": None,
                                      "reason": "value not in allowed set"})
                        continue
                    canonical = allowed_map[val.casefold()]
                    if canonical != val:
                        audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                      "rule_id": _rid("R-FMT-CAT"), "original": raw_text, "cleaned": canonical,
                                      "reason": "category canonicalized to allowed value (case/whitespace)"})
                    val = canonical
                elif raw_text != val:
                    audit.append({"source": source, "source_row": src_row, "column": col, "action": "format_normalized",
                                  "rule_id": _rid("R-FMT-TEXT"), "original": raw_text, "cleaned": val,
                                  "reason": "whitespace/unicode normalised"})
                cleaned.append(val)
        out[col] = cleaned
    cleaned_df = pd.DataFrame(out, columns=list(df.columns), dtype=object)
    source_norm = pd.DataFrame({c: [norm_cell_text(v) or None for v in df[c].tolist()] for c in df.columns},
                               columns=list(df.columns), dtype=object)
    # numeric dtype for numeric cols, keep object for others
    for c in cleaned_df.columns:
        if col_specs[c].get("type") == "numeric":
            cleaned_df[c] = pd.to_numeric(cleaned_df[c], errors="coerce")

    # key selection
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
    if not key_cols:
        id_like = [c for c in cleaned_df.columns if re.search(r"(^|_)(id|no|code|sample|subject|patient|record|index|sn)(_|$)", c.lower()) or any(t in c for t in ("编号", "样本", "样品", "受试", "记录", "主键"))]
        if id_like:
            ctx_like = [c for c in cleaned_df.columns if c not in id_like and (
                re.search(r"(^|_)(doi|paper|study|source|experiment|condition|treatment|material|species|site|batch|replicate|group|method)(_|$)", c.lower())
                or any(t in c for t in ("文献", "论文", "来源", "条件", "实验", "材料", "处理", "批次"))
            )]
            key_cols = id_like + ctx_like
            auto_key = True
    dedupe_enabled = options.get("dedupe", True)
    duplicates = {"enabled": bool(dedupe_enabled), "key_columns": key_cols or [], "key_source": "rules" if (key_cols and not auto_key) else ("auto" if auto_key else "all_columns"),
                  "keep_rule": "first occurrence in original row order is kept (auto-key conflicts rejected for review)",
                  "normalization": "NFKC + casefold + whitespace/underscore/hyphen normalized; leading zeros preserved",
                  "groups": [], "rejected_merges": [], "n_duplicate_rows_removed": 0, "n_rejected_merges": 0,
                  "conflicts": [], "incomplete_key_rows": 0}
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
        rejected_groups = []
        for k, idxs in groups.items():
            if len(idxs) <= 1:
                continue
            first = idxs[0]
            other_cols = [c for c in cleaned_df.columns if c not in use_key]
            conflicts = []
            removed_rows = []
            kept_candidate_rows = []
            for j in idxs[1:]:
                diffs = []
                for c in other_cols:
                    a, b = cleaned_df.iloc[first][c], cleaned_df.iloc[j][c]
                    if (a is None or (isinstance(a, float) and math.isnan(a))) and (b is None or (isinstance(b, float) and math.isnan(b))):
                        continue
                    if a != b:
                        diffs.append(c)
                if diffs:
                    conflicts.append({"kept_source_row": int(first + row_offset), "removed_source_row": int(j + row_offset), "columns": diffs})
                if auto_key and diffs:
                    # Without an explicit declared primary key, do not silently drop rows with conflicting measurements/conditions.
                    kept_candidate_rows.append(int(j + row_offset))
                    audit.append({"source": source, "source_row": int(j + row_offset), "column": "__row__",
                                  "action": "merge_rejected_conflict", "rule_id": "R-DUP-CONFLICT",
                                  "original": "row", "cleaned": "kept",
                                  "reason": f"auto-key {','.join(use_key)} normalized={k} has differing columns {diffs}; kept for human review"})
                else:
                    keep_mask[j] = False
                    removed_rows.append(int(j + row_offset))
                    audit.append({"source": source, "source_row": int(j + row_offset), "column": "__row__",
                                  "action": "duplicate_removed", "rule_id": "R-DUP-KEY",
                                  "original": "row", "cleaned": None,
                                  "reason": "duplicate key " + ",".join(use_key) + " normalized=" + k})
            if removed_rows:
                entry = {"key": k, "kept_source_row": int(first + row_offset),
                         "removed_source_rows": removed_rows,
                         "n_rows": len(removed_rows) + 1, "conflict": bool(conflicts)}
                dup_groups.append(entry)
                duplicates["n_duplicate_rows_removed"] += len(removed_rows)
                if len(dup_groups) <= 50:
                    duplicates["groups"].append(entry)
            if kept_candidate_rows:
                rentry = {"key": k, "first_source_row": int(first + row_offset),
                          "candidate_source_rows": kept_candidate_rows, "conflict": True}
                rejected_groups.append(rentry)
                duplicates["n_rejected_merges"] += len(kept_candidate_rows)
                if len(duplicates["rejected_merges"]) < 50:
                    duplicates["rejected_merges"].append(rentry)
            duplicates["conflicts"].extend(conflicts)
        duplicates["n_duplicate_groups"] = len(dup_groups)
        duplicates["n_conflict_groups"] = len({g["kept_source_row"] for g in dup_groups if g["conflict"]}) + len(rejected_groups)
        cleaned_df = cleaned_df.loc[keep_mask].reset_index(drop=True)
        # source_normalized keeps all original rows for reversibility
    kept_source_rows = [int(i + row_offset) for i, keep in enumerate(keep_mask) if keep]
    kept_source_set = set(kept_source_rows)
    audit_retained = [a for a in audit if a.get("column") == "__row__" or int(a.get("source_row", -1)) in kept_source_set]
    # outliers (flag only)
    outliers = {"method": "IQR (Q1-1.5*IQR, Q3+1.5*IQR) and MAD (|x-median|/0.6745 > 3.5)", "action": "flag_only",
                "columns": {}}
    for c in cleaned_df.columns:
        if col_specs[c].get("type") != "numeric":
            continue
        s = pd.to_numeric(cleaned_df[c], errors="coerce").dropna()
        if len(s) < 4:
            outliers["columns"][c] = {"n": int(len(s)), "n_outliers_iqr": 0, "n_outliers_mad": 0,
                                      "thresholds": None, "rows": [], "iqr_rows": [], "mad_rows": []}
            continue
        q1, q3 = np.percentile(s, [25, 75])
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        mad = np.median(np.abs(s - np.median(s)))
        mask_iqr = (s < lo) | (s > hi)
        mask_mad = (np.abs(s - np.median(s)) / (0.6745 * mad) > 3.5) if mad > 0 else pd.Series(False, index=s.index)
        idx_iqr = mask_iqr.reindex(cleaned_df.index, fill_value=False)
        idx_mad = mask_mad.reindex(cleaned_df.index, fill_value=False)
        idx_any = idx_iqr | idx_mad
        iqr_rows = [int(kept_source_rows[int(i)]) for i in cleaned_df.index[idx_iqr].tolist()][:50]
        mad_rows = [int(kept_source_rows[int(i)]) for i in cleaned_df.index[idx_mad].tolist()][:50]
        any_rows = [int(kept_source_rows[int(i)]) for i in cleaned_df.index[idx_any].tolist()][:50]
        outliers["columns"][c] = {
            "n": int(len(s)), "n_outliers_iqr": int(mask_iqr.sum()), "n_outliers_mad": int(mask_mad.sum()),
            "thresholds": {"q1": float(q1), "q3": float(q3), "iqr": float(iqr), "lower": float(lo), "upper": float(hi),
                           "median": float(np.median(s)), "mad": float(mad)},
            "rows": any_rows, "iqr_rows": iqr_rows, "mad_rows": mad_rows,
        }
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
        missing[c] = {
            "n_total": int(n_out), "n_missing": n_miss, "missing_rate": (n_miss / n_out) if n_out else None,
            "n_missing_token": int(sum(reasons.get(r, 0) for r in ("missing_token", "empty"))),
            "n_not_tested": int(reasons.get("not_tested", 0)),
            "n_below_detection_limit": int(reasons.get("below_detection_limit", 0)),
            "n_invalid_to_null": int(sum(invalid.values())),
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
    "cleaning_log": "cleaning_log", "cleaning_audit": "cleaning_log", "audit": "cleaning_log", "log": "cleaning_log",
    "dq_report": "data_quality_report", "data_quality_report": "data_quality_report", "quality_report": "data_quality_report",
    "quality": "data_quality_report", "missing_values": "missing_values", "missing": "missing_values",
    "outliers": "outliers", "duplicates": "duplicates", "duplicate_records": "duplicates",
    "unit_conversion": "unit_conversion", "conversions": "unit_conversion", "conversion_mapping": "unit_conversion",
    "format_conversion": "format_conversion", "format_conversions": "format_conversion",
    "pipeline": "pipeline", "steps": "pipeline", "pipeline_steps": "pipeline", "execution": "pipeline",
    "rules": "rules", "field_rules": "rules", "cleaning_rules": "rules",
    "evidence": "evidence", "sources": "sources", "source": "sources",
    "validation": "validation", "verify": "validation", "quality_checks": "validation",
    "uncertainty": "uncertainty", "limitations": "uncertainty",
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


_ALLOW_EMPTY_CONTRACT_KEYS = ("allow_empty_fields", "optional_empty_fields", "nullable_fields")


def contract_allow_empty(case):
    """Field names the output contract explicitly permits to be empty containers.

    Recognized declarations (only these; absence means empty containers fail):
      * case.output_contract.allow_empty_fields / optional_empty_fields /
        nullable_fields: list of field names
      * per-field dict specs inside the contract carrying allow_empty /
        nullable / may_be_empty / optional set to true
    Missing/null/blank-string fields always remain failures.
    """
    allowed = set()
    oc = case.get("output_contract") if isinstance(case, dict) else None
    if isinstance(oc, str):
        s = oc.strip()
        if s[:1] in "[{":
            try:
                oc = json.loads(s)
            except Exception:
                oc = None
    if not isinstance(oc, dict):
        return allowed
    for key in _ALLOW_EMPTY_CONTRACT_KEYS:
        v = oc.get(key)
        if isinstance(v, str):
            v = [p.strip() for p in re.split(r"[,;\n，；]+", v) if p.strip()]
        if isinstance(v, (list, tuple)):
            allowed.update(str(x).strip() for x in v if str(x).strip())
    for v in oc.values():
        items = v if isinstance(v, list) else ([v] if isinstance(v, dict) else [])
        for item in items:
            if not isinstance(item, dict):
                continue
            name = next((item[k] for k in ("name", "field", "key", "id")
                         if isinstance(item.get(k), str)), None)
            if name and any(item.get(flag) is True for flag in
                            ("allow_empty", "nullable", "may_be_empty", "optional")):
                allowed.add(name.strip())
    return allowed


def check_contract_fields(result, fields, allow_empty=None):
    allow_empty = set(allow_empty or ())
    issues = []
    for f in fields:
        if f not in result:
            issues.append(f"missing field: {f}")
        elif result[f] is None:
            issues.append(f"null field: {f}")
        elif isinstance(result[f], str) and not result[f].strip():
            issues.append(f"empty field: {f}")
        elif isinstance(result[f], (list, dict)) and len(result[f]) == 0 and f not in allow_empty:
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
        problems = check_contract_fields(result, fields, allow_empty=contract_allow_empty(case))
        checks.append({"check": "contract_fields", "passed": not problems, "detail": problems})
        issues.extend(problems)
    if result.get("case_id") in (None, ""):
        checks.append({"check": "case_id_present", "passed": False, "detail": "missing"})
        issues.append("case_id missing")
    else:
        checks.append({"check": "case_id_present", "passed": True, "detail": result["case_id"]})
    if result.get("status") not in ("ok", "partial", "failed", "completed",
                                    "success", "input_error", "unable_to_determine", "refused"):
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
