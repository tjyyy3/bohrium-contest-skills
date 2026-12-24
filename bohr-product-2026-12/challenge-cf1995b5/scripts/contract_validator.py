"""Output contract validator, finiteness/hygiene verifier, and package auditor."""

from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

from .constraint_checker import check_full_plan

BANNED_PLACEHOLDERS = (
    "tbd",
    "todo",
    "fixme",
    "placeholder",
    "lorem ipsum",
    "insert_here",
    "replace_me",
)

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(api_key|secret_key|password|access_token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
)

BINARY_EXTENSIONS = {
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".bin",
    ".pdf", ".docx", ".pptx", ".xlsx", ".zip", ".tar", ".gz",
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
}


def scan_finiteness_and_placeholders(obj: Any, path: str = "$") -> List[str]:
    """Ensure zero NaN/Inf floats and zero banned placeholder strings."""
    issues: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(scan_finiteness_and_placeholders(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            issues.extend(scan_finiteness_and_placeholders(v, f"{path}[{i}]"))
    elif isinstance(obj, float):
        if not math.isfinite(obj):
            issues.append(f"Non-finite float {obj!r} at {path}")
    elif isinstance(obj, str):
        low = obj.strip().lower()
        for token in BANNED_PLACEHOLDERS:
            if re.search(rf"\b{re.escape(token)}\b", low):
                issues.append(f"Banned placeholder token {token!r} found at {path}: {obj!r}")
    return issues


def check_dynamic_output_contract(result: Dict[str, Any], case_data: Dict[str, Any]) -> List[str]:
    """Verify result satisfies any case.json output_contract field requirements."""
    issues: List[str] = []
    contract = case_data.get("output_contract")
    if contract is None:
        return issues

    if isinstance(contract, dict):
        # Handle JSON-schema style {required: [...], properties: {...}} or flat field dict
        req = contract.get("required")
        if isinstance(req, list):
            for field in req:
                if field not in result or result[field] is None:
                    issues.append(f"Missing output_contract required field: {field}")
        else:
            for field in contract.keys():
                if field in ("format", "schema_version", "description", "notes"):
                    continue
                if field not in result or result[field] is None:
                    issues.append(f"Missing output_contract field: {field}")
    elif isinstance(contract, list):
        for field in contract:
            if isinstance(field, str) and (field not in result or result[field] is None):
                issues.append(f"Missing output_contract field: {field}")
    return issues


def validate_result(
    result: Dict[str, Any],
    case_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Validate canonical Skill output contract, dynamic case contract, finiteness, and honesty."""
    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(result, dict) or not result:
        return {"valid": False, "errors": ["Result must be a non-empty JSON object."], "warnings": []}

    required_top = [
        "case_id",
        "status",
        "epistemic_notice",
        "experimental_plan",
        "candidate_plans",
        "basis_and_risks",
        "confirmations_required",
        "sources",
        "uncertainty",
        "change_records",
        "validation_summary",
    ]
    for key in required_top:
        if key not in result or result[key] is None:
            errors.append(f"Missing required top-level field: {key}")

    case_id = str(result.get("case_id", "")).strip()
    if not case_id:
        errors.append("case_id must be non-empty.")

    status = result.get("status")
    if status not in ("complete", "partial", "infeasible", "blocked"):
        errors.append(f"Invalid status {status!r}; must be one of complete, partial, infeasible, blocked.")

    if case_data is not None:
        expected_cid = str(case_data.get("case_id", case_data.get("id", ""))).strip()
        if expected_cid and case_id != expected_cid:
            errors.append(f"case_id mismatch: result has {case_id!r}, case has {expected_cid!r}")
        errors.extend(check_dynamic_output_contract(result, case_data))

    ep_notice = str(result.get("epistemic_notice", "")).strip()
    if len(ep_notice) < 20:
        errors.append("epistemic_notice must explicitly state planning vs executed/confirmed boundary.")

    exp_plan = result.get("experimental_plan") or {}
    for key in (
        "selected_version_id",
        "hypotheses",
        "variables",
        "controls",
        "steps",
        "parameters",
        "resources",
        "statistical_design",
        "interpretation_criteria",
    ):
        if key not in exp_plan or exp_plan[key] is None:
            errors.append(f"Missing experimental_plan.{key}")

    conf = result.get("confirmations_required") or {}
    for key in ("safety_ehs", "ethics_compliance", "equipment_and_stock", "expert_scientific_review"):
        if key not in conf or conf[key] is None:
            errors.append(f"Missing confirmations_required.{key}")

    unc = result.get("uncertainty") or {}
    for key in ("missing_parameters", "unverified_assumptions", "conclusion_scope_limits"):
        if key not in unc or unc[key] is None:
            errors.append(f"Missing uncertainty.{key}")

    # Check honesty: if no candidate is feasible, status cannot be 'complete'
    cands = result.get("candidate_plans") or []
    if cands and not any(c.get("feasible", False) for c in cands) and status == "complete":
        errors.append("Honesty violation: status='complete' while zero candidate_plans are feasible.")

    # Finiteness & placeholder scan
    errors.extend(scan_finiteness_and_placeholders(result))

    # Deep scientific & arithmetic checks
    constraints = (case_data or {}).get("constraints")
    plan_chk = check_full_plan(result, constraints=constraints)
    errors.extend(plan_chk["errors"])
    warnings.extend(plan_chk["warnings"])

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "candidate_reports": plan_chk.get("candidate_reports", {}),
    }


def audit_package(package_dir: str | Path) -> Dict[str, Any]:
    """Audit submission directory against Harbor & challenge hygiene rules."""
    root = Path(package_dir)
    errors: List[str] = []
    warnings: List[str] = []
    files_info: List[Dict[str, Any]] = []

    if not root.exists() or not root.is_dir():
        return {"valid": False, "errors": [f"Directory does not exist: {root}"], "warnings": [], "files": []}

    total_bytes = 0
    file_count = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dp = Path(dirpath)
        if "__pycache__" in dirnames or ".git" in dirnames:
            for forbidden_dir in ("__pycache__", ".git"):
                if forbidden_dir in dirnames:
                    errors.append(f"Forbidden directory found: {dp / forbidden_dir}")
        for d in dirnames:
            if (dp / d).is_symlink():
                errors.append(f"Symlink directory not allowed: {dp / d}")
        for fn in filenames:
            fp = dp / fn
            rel = fp.relative_to(root).as_posix()
            if fp.is_symlink():
                errors.append(f"Symlink file not allowed: {rel}")
                continue
            file_count += 1
            size = fp.stat().st_size
            total_bytes += size
            files_info.append({"path": rel, "bytes": size})

            if size > 500 * 1024:
                errors.append(f"File exceeds 500KB limit: {rel} ({size} bytes)")
            if fp.suffix.lower() in BINARY_EXTENSIONS:
                errors.append(f"Forbidden binary/archive extension: {rel}")
                continue

            raw = fp.read_bytes()
            if b"\x00" in raw:
                errors.append(f"Null bytes (binary content) detected in {rel}")
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                errors.append(f"Non-UTF-8 file {rel}: {exc}")
                continue

            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    errors.append(f"Potential secret/credential pattern found in {rel}")

    if file_count > 45:
        errors.append(f"File count {file_count} exceeds limit of 45")
    if total_bytes >= 1_800_000:
        errors.append(f"Total size {total_bytes} bytes exceeds 1.8 MB limit")

    # Check SKILL.md frontmatter
    skill_md = root / "SKILL.md"
    if not skill_md.exists():
        errors.append("Missing required SKILL.md at package root")
    else:
        stext = skill_md.read_text(encoding="utf-8")
        if not stext.startswith("---\n"):
            errors.append("SKILL.md must start with YAML frontmatter '---'")
        else:
            parts = stext.split("---\n", 2)
            if len(parts) < 3:
                errors.append("SKILL.md YAML frontmatter is not closed with '---'")
            else:
                fm = parts[1]
                if not re.search(r"(?m)^name:\s*\S+", fm):
                    errors.append("SKILL.md frontmatter missing 'name:'")
                if not re.search(r"(?m)^description:\s*\S+", fm):
                    errors.append("SKILL.md frontmatter missing 'description:'")

    # Check SUBMISSION.md required sections
    sub_md = root / "SUBMISSION.md"
    if not sub_md.exists():
        errors.append("Missing required SUBMISSION.md at package root")
    else:
        sub_text = sub_md.read_text(encoding="utf-8")
        for sec in ("好任务", "好作品", "好效果"):
            if sec not in sub_text:
                errors.append(f"SUBMISSION.md missing required section: {sec}")

    return {
        "valid": len(errors) == 0,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "errors": errors,
        "warnings": warnings,
        "files": files_info,
    }
