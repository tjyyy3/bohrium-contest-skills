"""Shared utilities for verifiable deep-research Skill pipelines."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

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
ZH_NEGATION_RE = re.compile(r"(?:没有|并非|不是|未见|未能|不能|无法|缺乏|不存在|无显著)")
NUMBER_TOKEN_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?")


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_ws(text: str) -> str:
    """Collapse consecutive whitespace to single spaces and strip ends."""
    return re.sub(r"\s+", " ", text or "").strip()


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
    """Write UTF-8 JSON deterministically without NaN/Inf."""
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


def extract_numbers(text: str) -> list[str]:
    """Extract numeric/percentage tokens for cross-checking."""
    return [m.lstrip("+") for m in NUMBER_TOKEN_RE.findall(text or "")]


def parse_output_contract(case_data: dict[str, Any], task_md_text: str = "") -> dict[str, Any]:
    """Extract case_id, questions, constraints, and output_contract from case.json/task.md."""
    case_id = str(case_data.get("case_id") or case_data.get("id") or "").strip()
    contract = case_data.get("output_contract")
    if not isinstance(contract, dict):
        contract = {}

    result_fields = list(contract.get("result_json_fields") or contract.get("required_fields") or [])
    required_files = list(contract.get("required_files") or contract.get("files") or [])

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
        "result_json_fields": result_fields,
        "required_files": required_files,
        "constraints": case_data.get("constraints") or {},
        "screening_protocol": case_data.get("screening_protocol") or case_data.get("protocol") or {},
    }
