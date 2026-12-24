#!/usr/bin/env python3
"""Dynamic Harbor output_contract validator and Skill package hygiene checker.

Mode 1 (Result validation):
  Reads `/input/case.json` (or `--case`) and `/app/output/result.json` (or
  `--result`), dynamically verifies every required `output_contract` key plus
  `case_id`, checks honest status/sources/uncertainty/change_records, rejects
  NaN/Infinity/placeholders, and verifies referenced output artifact paths.

Mode 2 (Package hygiene `--check-package`):
  Audits a Skill submission directory against Harbor constraints: UTF-8 text
  only, no binary files, no __pycache__, no symlinks, <= 45 files, < 500 KB per
  file, < 1.8 MB total, valid SKILL.md YAML frontmatter, required SUBMISSION.md
  sections (好任务 / 好作品 / 好效果), and zero leaked secrets.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any


PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME|PLACEHOLDER|XXX_REPLACE|LOREM IPSUM|<FILL_ME>)\b",
    re.IGNORECASE,
)

FORBIDDEN_BINARY_EXTS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".docx", ".pptx", ".xlsx", ".doc", ".ppt", ".xls",
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".bin", ".dylib", ".wasm",
    ".ttf", ".otf", ".woff", ".woff2", ".mp3", ".mp4", ".wav", ".avi",
}

SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9]{24,}"), "Possible OpenAI/DeepSeek-style API key"),
    (re.compile(r"ghp_[A-Za-z0-9]{30,}"), "Possible GitHub PAT"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "Possible AWS Access Key ID"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "Private key block"),
]

VALID_STATUSES = {
    "completed",
    "success",
    "partial",
    "partial_success",
    "blocked",
    "failed",
    "needs_human_review",
}


def _scan_values(obj: Any, path: str, errors: list[str], warnings: list[str]) -> None:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            errors.append(f"Non-finite float at `{path}`: {obj}")
    elif isinstance(obj, str):
        if PLACEHOLDER_RE.search(obj):
            warnings.append(f"Possible placeholder string at `{path}`: {obj[:80]!r}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_values(item, f"{path}[{idx}]", errors, warnings)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _scan_values(v, f"{path}.{k}", errors, warnings)


def _extract_contract_requirements(contract: Any) -> tuple[list[str], dict[str, Any]]:
    """Support common Harbor output_contract shapes dynamically."""
    required_keys: list[str] = []
    field_specs: dict[str, Any] = {}

    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                required_keys.append(item)
            elif isinstance(item, dict) and "name" in item:
                if item.get("required", True):
                    required_keys.append(str(item["name"]))
                field_specs[str(item["name"])] = item
    elif isinstance(contract, dict):
        # JSON Schema style: {"required": [...], "properties": {...}}
        if "required" in contract and isinstance(contract["required"], list):
            for k in contract["required"]:
                if isinstance(k, str) and k not in required_keys:
                    required_keys.append(k)
        if "properties" in contract and isinstance(contract["properties"], dict):
            for k, v in contract["properties"].items():
                field_specs[str(k)] = v
        # Nested fields list: {"required_fields": [...]} or {"fields": {...}}
        if "required_fields" in contract and isinstance(contract["required_fields"], list):
            for k in contract["required_fields"]:
                if isinstance(k, str) and k not in required_keys:
                    required_keys.append(k)
        if "fields" in contract:
            sub_req, sub_spec = _extract_contract_requirements(contract["fields"])
            for k in sub_req:
                if k not in required_keys:
                    required_keys.append(k)
            field_specs.update(sub_spec)
        # Direct map style: {"field_a": "description or type", ...}
        meta_keys = {
            "required", "properties", "required_fields", "fields",
            "type", "title", "description", "$schema", "additionalProperties",
        }
        direct_keys = [k for k in contract.keys() if k not in meta_keys]
        if direct_keys and not required_keys:
            for k in direct_keys:
                spec = contract[k]
                if isinstance(spec, dict) and spec.get("required") is False:
                    field_specs[k] = spec
                    continue
                required_keys.append(k)
                field_specs[k] = spec

    return required_keys, field_specs


def _check_type(val: Any, spec: Any) -> str | None:
    if not isinstance(spec, dict):
        return None
    expected = spec.get("type")
    if not expected:
        return None
    type_map = {
        "string": str,
        "number": (int, float),
        "integer": int,
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    py_t = type_map.get(str(expected).lower())
    if py_t is None:
        return None
    if expected == "integer" and isinstance(val, bool):
        return f"expected integer, got bool"
    if expected == "number" and isinstance(val, bool):
        return f"expected number, got bool"
    if not isinstance(val, py_t):
        return f"expected {expected}, got {type(val).__name__}"
    return None


def validate_result(
    result_path: Path,
    case_path: Path | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not result_path.exists():
        return {
            "passed": False,
            "errors": [f"Result file does not exist: {result_path}"],
            "warnings": [],
            "checked_contract_keys": [],
        }

    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "passed": False,
            "errors": [f"Invalid UTF-8 JSON in {result_path}: {exc}"],
            "warnings": [],
            "checked_contract_keys": [],
        }

    if not isinstance(result, dict):
        return {
            "passed": False,
            "errors": ["Top-level result.json value must be a JSON object."],
            "warnings": [],
            "checked_contract_keys": [],
        }

    _scan_values(result, "$", errors, warnings)

    # Check case_id & dynamic output_contract from case.json
    checked_keys: list[str] = []
    if case_path is not None:
        if not case_path.exists():
            errors.append(f"Case file not found: {case_path}")
        else:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            expected_case_id = case_data.get("case_id") or case_data.get("id")
            if expected_case_id is not None:
                if "case_id" not in result:
                    errors.append("Missing required `case_id` in result.json.")
                elif str(result["case_id"]) != str(expected_case_id):
                    errors.append(
                        f"`case_id` mismatch: result has {result['case_id']!r}, expected {expected_case_id!r}."
                    )

            contract = case_data.get("output_contract")
            if contract is not None:
                req_keys, specs = _extract_contract_requirements(contract)
                checked_keys = list(req_keys)
                for key in req_keys:
                    if key not in result:
                        errors.append(f"Missing output_contract field: `{key}`.")
                    elif result[key] is None:
                        errors.append(f"output_contract field `{key}` is null.")
                    else:
                        terr = _check_type(result[key], specs.get(key))
                        if terr:
                            errors.append(f"Type mismatch for `{key}`: {terr}.")

    # Core Harbor honesty & provenance expectations
    if "case_id" not in result:
        warnings.append("`case_id` is absent from result.json.")

    status_val = result.get("status")
    if status_val is None:
        errors.append("Missing `status` field in result.json.")
    elif str(status_val).lower() not in VALID_STATUSES:
        warnings.append(f"Unusual `status` value {status_val!r}; expected one of {sorted(VALID_STATUSES)}.")

    for recommended_key in ("sources", "uncertainty", "change_records"):
        if recommended_key not in result:
            # Allow common aliases
            aliases = {
                "sources": ("source_mapping", "provenance", "evidence"),
                "uncertainty": ("uncertainties", "gaps", "limits", "needs_human_review", "open_questions"),
                "change_records": ("changes", "modifications", "diff_summary"),
            }[recommended_key]
            if not any(a in result for a in aliases):
                warnings.append(
                    f"Missing `{recommended_key}` (or alias {aliases}) required by Harbor provenance contract."
                )

    # Verify referenced output file paths exist if output_dir provided
    base_dir = output_dir.resolve() if output_dir else result_path.parent.resolve()
    artifact_candidates: list[str] = []
    for k in ("artifacts", "output_files", "deliverables", "files"):
        v = result.get(k)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    artifact_candidates.append(item)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    artifact_candidates.append(item["path"])
        elif isinstance(v, dict):
            for sub in v.values():
                if isinstance(sub, str):
                    artifact_candidates.append(sub)
    for k in ("main_tex", "output_tex", "compiled_pdf", "build_manifest"):
        if isinstance(result.get(k), str) and result[k]:
            artifact_candidates.append(result[k])

    verified_files: list[str] = []
    for ref_path in artifact_candidates:
        p = Path(ref_path)
        candidate = p if p.is_absolute() else (base_dir / p)
        if not candidate.exists():
            errors.append(f"Referenced output artifact does not exist: {ref_path} (checked {candidate})")
        else:
            verified_files.append(ref_path)

    return {
        "passed": len(errors) == 0,
        "result_path": str(result_path),
        "case_path": str(case_path) if case_path else None,
        "checked_contract_keys": checked_keys,
        "verified_artifacts": verified_files,
        "errors": errors,
        "warnings": warnings,
    }


def check_package_hygiene(
    package_dir: Path,
    max_files: int = 45,
    max_file_bytes: int = 500 * 1024,
    max_total_bytes: int = int(1.8 * 1024 * 1024),
) -> dict[str, Any]:
    package_dir = package_dir.resolve()
    errors: list[str] = []
    warnings: list[str] = []
    files: list[Path] = []
    total_bytes = 0

    if not package_dir.exists() or not package_dir.is_dir():
        return {"passed": False, "errors": [f"Directory not found: {package_dir}"], "warnings": []}

    for p in sorted(package_dir.rglob("*")):
        rel = str(p.relative_to(package_dir)).replace("\\", "/")
        if p.is_symlink():
            errors.append(f"Symlink forbidden in submission package: {rel}")
            continue
        if p.is_dir():
            if p.name == "__pycache__":
                errors.append(f"Forbidden __pycache__ directory: {rel}")
            continue

        files.append(p)
        size = p.stat().st_size
        total_bytes += size

        if p.suffix.lower() in FORBIDDEN_BINARY_EXTS:
            errors.append(f"Forbidden binary file extension: {rel}")
        if size >= max_file_bytes:
            errors.append(f"File exceeds {max_file_bytes} bytes ({size} B): {rel}")

        # Strict UTF-8 text check & null-byte check
        raw = p.read_bytes()
        if b"\x00" in raw:
            errors.append(f"Null byte detected (binary file?): {rel}")
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"Non-UTF-8 file `{rel}`: {exc}")
            continue

        for pat, desc in SECRET_PATTERNS:
            if pat.search(text):
                errors.append(f"Potential secret detected in `{rel}`: {desc}")

    if len(files) > max_files:
        errors.append(f"Too many files: {len(files)} > {max_files}")
    if total_bytes >= max_total_bytes:
        errors.append(f"Total size {total_bytes} B exceeds limit {max_total_bytes} B")

    # SKILL.md frontmatter check
    skill_md = package_dir / "SKILL.md"
    if not skill_md.exists():
        errors.append("Missing required SKILL.md at package root.")
    else:
        stext = skill_md.read_text(encoding="utf-8", errors="replace")
        m_fm = re.match(r"^---\r?\n(.*?)\r?\n---", stext, re.DOTALL)
        if not m_fm:
            errors.append("SKILL.md missing valid YAML frontmatter delimited by ---.")
        else:
            fm = m_fm.group(1)
            if not re.search(r"^name:\s*\S+", fm, re.MULTILINE):
                errors.append("SKILL.md YAML frontmatter missing `name`.")
            if not re.search(r"^description:\s*\S+", fm, re.MULTILINE):
                errors.append("SKILL.md YAML frontmatter missing `description`.")

    # SUBMISSION.md required sections check
    sub_md = package_dir / "SUBMISSION.md"
    if not sub_md.exists():
        errors.append("Missing required SUBMISSION.md at package root.")
    else:
        sub_text = sub_md.read_text(encoding="utf-8", errors="replace")
        for heading in ("好任务", "好作品", "好效果"):
            if heading not in sub_text:
                errors.append(f"SUBMISSION.md missing required section `{heading}`.")

    return {
        "passed": len(errors) == 0,
        "package_dir": str(package_dir),
        "file_count": len(files),
        "max_files": max_files,
        "total_bytes": total_bytes,
        "max_total_bytes": max_total_bytes,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Harbor result.json or Skill package hygiene.")
    parser.add_argument("--case", type=Path, default=None, help="Path to /input/case.json.")
    parser.add_argument("--result", type=Path, default=None, help="Path to /app/output/result.json.")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output dir for resolving relative artifact paths.")
    parser.add_argument("--check-package", type=Path, default=None, help="Run Skill submission package hygiene audit.")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path.")
    args = parser.parse_args(argv)

    if args.check_package:
        report = check_package_hygiene(args.check_package)
    elif args.result:
        report = validate_result(args.result, case_path=args.case, output_dir=args.output_dir)
    else:
        parser.error("Provide either --result <result.json> or --check-package <dir>.")
        return 2

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
