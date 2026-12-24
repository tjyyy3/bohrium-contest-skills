"""Shared utilities, schema-aware output_contract parsing, and verification helpers."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bXXX\b"),
    re.compile(r"<\s*placeholder\s*>", re.IGNORECASE),
    re.compile(r"\[\s*insert\b[^\]]*\]", re.IGNORECASE),
    re.compile(r"\blorem ipsum\b", re.IGNORECASE),
]

EN_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|neither|nor|without|lack(?:s|ed|ing)?|fail(?:s|ed|ing)?\s+to|cannot|can't|unable\s+to)\b",
    re.IGNORECASE,
)
ZH_NEGATION_RE = re.compile(r"(?:没有|并非|不是|未见|未能|不能|无法|缺乏|不存在|无显著|未改善)")

STRONG_NULL_RE = re.compile(
    r"(?:\bno\s+significant\b|\bno\s+improvement\b|\bdid\s+not\b|\bfail(?:s|ed)?\s+to\b|"
    r"\bnot\s+effective\b|\bnull\s+effect\b|无显著|没有改善|未能改善|无效|未见明显)",
    re.IGNORECASE,
)

# Standalone numeric measurements (excludes embedded digits in formulas/IDs like Li6PS5Cl, Li2S, cm2, SQ1)
NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?(?![A-Za-z0-9_])")

RQ_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?\*{0,2}(RQ\d+)\*{0,2}\s*[:：]\s*(.+)$", re.IGNORECASE)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_ws(text: str) -> str:
    """Collapse consecutive whitespace to single spaces and strip ends."""
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_metric_key(metric: str) -> str:
    """Normalize metric labels across underscores, hyphens, punctuation, and case."""
    cleaned = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (metric or "").lower()).strip()
    return cleaned or "general"


def sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    """Read UTF-8 JSON file."""
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def dump_json(path: Path, data: Any) -> None:
    """Write UTF-8 JSON deterministically with allow_nan=False."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def append_trace(
    trace_path: Path,
    step: str,
    action: str,
    params: dict[str, Any],
    status: str,
    summary: str,
    artifacts: list[str] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Append an auditable execution record to trace.jsonl."""
    entry = {
        "timestamp": utc_now_iso(),
        "step": step,
        "action": action,
        "params": params,
        "status": status,
        "summary": summary,
        "artifacts": artifacts or [],
        "error": error,
    }
    trace_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, allow_nan=False)
    with trace_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    return entry


def check_finiteness(obj: Any, path: str = "$") -> list[str]:
    """Recursively verify no NaN or Inf values exist."""
    issues: list[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            issues.append(f"non-finite float at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(check_finiteness(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            issues.extend(check_finiteness(item, f"{path}[{idx}]"))
    return issues


def check_placeholders(obj: Any, path: str = "$") -> list[str]:
    """Recursively detect banned placeholder tokens in strings."""
    issues: list[str] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                issues.append(f"placeholder match {pat.pattern!r} at {path}")
                break
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(check_placeholders(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            issues.extend(check_placeholders(item, f"{path}[{idx}]"))
    return issues


def has_negation_cue(text: str) -> bool:
    """Detect presence of negation cues in English or Chinese text."""
    return bool(EN_NEGATION_RE.search(text or "") or ZH_NEGATION_RE.search(text or ""))


def has_strong_null_cue(text: str) -> bool:
    """Detect explicit null/no-improvement cues in English or Chinese text."""
    return bool(STRONG_NULL_RE.search(text or ""))


def extract_numbers(text: str) -> list[str]:
    """Extract standalone numeric/percentage measurements (ignoring chemical formulas and IDs)."""
    return [m.lstrip("+") for m in NUMBER_TOKEN_RE.findall(text or "")]


def _parse_num_token(tok: str) -> tuple[float | None, bool]:
    is_pct = tok.endswith("%")
    raw = tok[:-1] if is_pct else tok
    try:
        return float(raw), is_pct
    except ValueError:
        return None, is_pct


def number_token_grounded(token: str, source_tokens: list[str]) -> bool:
    """Check whether a numeric token matches any token in source_tokens (allowing 1.8 == 1.80)."""
    if token in source_tokens:
        return True
    val, is_pct = _parse_num_token(token)
    if val is None:
        return False
    for st in source_tokens:
        sval, s_pct = _parse_num_token(st)
        if sval is None:
            continue
        if math.isclose(val, sval, rel_tol=1e-9, abs_tol=1e-9):
            if is_pct == s_pct or (is_pct and not s_pct):
                return True
        # Also allow matching absolute value when sign is rendered in prose ("increased by 65%" vs "+65%")
        if val < 0 and math.isclose(abs(val), sval, rel_tol=1e-9, abs_tol=1e-9) and is_pct == s_pct:
            return True
    return False


def get_nested_path(obj: Any, dot_path: str) -> tuple[bool, Any]:
    """Resolve a top-level or dot-separated nested path in a JSON dict."""
    if not isinstance(obj, dict):
        return False, None
    if dot_path in obj:
        return True, obj[dot_path]
    cur: Any = obj
    for part in dot_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def set_nested_path(obj: dict[str, Any], dot_path: str, value: Any) -> None:
    """Set a top-level or dot-separated nested key in a dict without clobbering siblings."""
    parts = dot_path.split(".")
    cur: dict[str, Any] = obj
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def check_json_type(value: Any, expected: str | list[str]) -> bool:
    """Validate a Python value against a JSON Schema type string or list of type strings."""
    if isinstance(expected, list):
        return any(check_json_type(value, t) for t in expected)
    t = str(expected or "").strip().lower()
    if not t or t == "any":
        return True
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "null":
        return value is None
    return True


def _collect_schema_requirements(
    schema: dict[str, Any],
    prefix: str,
    required_paths: list[str],
    field_types: dict[str, str | list[str]],
) -> None:
    """Recursively collect required dot-paths and JSON Schema types from properties/required."""
    req_set = schema.get("required")
    if isinstance(req_set, list):
        for key in req_set:
            if isinstance(key, str) and key.strip():
                full = f"{prefix}.{key}" if prefix else key
                if full not in required_paths:
                    required_paths.append(full)

    props = schema.get("properties")
    if isinstance(props, dict):
        for key, prop_schema in props.items():
            if not isinstance(key, str) or not key.strip():
                continue
            full = f"{prefix}.{key}" if prefix else key
            if isinstance(prop_schema, dict):
                ptype = prop_schema.get("type")
                if isinstance(ptype, (str, list)):
                    field_types[full] = ptype
                if isinstance(prop_schema.get("required"), list) or isinstance(prop_schema.get("properties"), dict):
                    _collect_schema_requirements(prop_schema, full, required_paths, field_types)
            elif isinstance(prop_schema, str):
                field_types[full] = prop_schema


def parse_output_contract(case_data: dict[str, Any], task_md_text: str = "") -> dict[str, Any]:
    """Extract case_id, questions, constraints, and schema-aware output_contract from case.json/task.md."""
    case_id = str(case_data.get("case_id") or case_data.get("id") or "").strip()
    contract = case_data.get("output_contract")
    if not isinstance(contract, dict):
        contract = {}

    required_paths: list[str] = []
    field_types: dict[str, str | list[str]] = {}

    def _add_req(path_str: str) -> None:
        cleaned = path_str.strip()
        if cleaned and cleaned not in required_paths:
            required_paths.append(cleaned)

    # 1. Explicit list or dict of result_json_fields / required_fields
    for key in ("result_json_fields", "required_fields"):
        raw = contract.get(key)
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    _add_req(item)
                elif isinstance(item, dict) and item.get("name"):
                    fname = str(item["name"])
                    _add_req(fname)
                    if item.get("type"):
                        field_types[fname] = item["type"]
        elif isinstance(raw, dict):
            for fname, spec in raw.items():
                _add_req(str(fname))
                if isinstance(spec, str):
                    field_types[str(fname)] = spec
                elif isinstance(spec, dict) and spec.get("type"):
                    field_types[str(fname)] = spec["type"]

    # 2. JSON Schema objects in output_contract, output_contract.schema, result_json_schema, or case.output_schema
    schema_candidates = [
        contract,
        contract.get("schema"),
        contract.get("result_json_schema"),
        case_data.get("output_schema"),
    ]
    for cand in schema_candidates:
        if isinstance(cand, dict) and (isinstance(cand.get("properties"), dict) or isinstance(cand.get("required"), list)):
            _collect_schema_requirements(cand, "", required_paths, field_types)

    # 3. Required output files
    required_files: list[str] = []
    for fkey in ("required_files", "files", "expected_files", "artifacts"):
        raw_files = contract.get(fkey)
        if isinstance(raw_files, list):
            for item in raw_files:
                if isinstance(item, str) and item.strip():
                    if item.strip() not in required_files:
                        required_files.append(item.strip())
                elif isinstance(item, dict):
                    if item.get("required", True) is False:
                        continue
                    fp = str(item.get("path") or item.get("file") or item.get("name") or "").strip()
                    if fp and fp not in required_files:
                        required_files.append(fp)

    # 4. Research questions from case.json or fallback from task.md
    questions: list[dict[str, str]] = []
    raw_qs = case_data.get("research_questions") or case_data.get("questions") or []
    if isinstance(raw_qs, list):
        for idx, q in enumerate(raw_qs, 1):
            if isinstance(q, str) and q.strip():
                questions.append({"rq_id": f"RQ{idx}", "question": q.strip()})
            elif isinstance(q, dict):
                qid = str(q.get("rq_id") or q.get("id") or f"RQ{idx}").strip()
                qtxt = str(q.get("question") or q.get("text") or q.get("prompt") or "").strip()
                if qtxt:
                    questions.append({"rq_id": qid, "question": qtxt})

    if not questions and task_md_text:
        for line in task_md_text.splitlines():
            m = RQ_LINE_RE.match(line)
            if m:
                questions.append({"rq_id": m.group(1).upper(), "question": normalize_ws(m.group(2))})

    topic = str(
        case_data.get("topic")
        or case_data.get("title")
        or case_data.get("research_topic")
        or ""
    ).strip()
    if not topic and task_md_text:
        for line in task_md_text.splitlines():
            clean = line.strip().lstrip("#").strip()
            if clean:
                topic = clean[:200]
                break

    return {
        "case_id": case_id,
        "topic": topic,
        "questions": questions,
        "output_contract": contract,
        "result_json_fields": required_paths,
        "field_types": field_types,
        "required_files": required_files,
        "constraints": case_data.get("constraints") or {},
        "screening_protocol": case_data.get("screening_protocol") or case_data.get("protocol") or {},
    }
