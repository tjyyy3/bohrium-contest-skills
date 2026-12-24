#!/usr/bin/env python3
"""Standalone deterministic validator for challenge-308a6fdc output bundles."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from material_parser import extract_case_id, extract_output_contract, safe_read_json

ALLOWED_STATUSES = {"completed", "answered", "partial", "insufficient_evidence", "input_error"}
SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


def find_nonfinite(obj: Any, path: str = "$") -> List[str]:
    bad: List[str] = []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            bad.append(f"{path}: non-finite float ({obj!r})")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            bad.extend(find_nonfinite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad.extend(find_nonfinite(v, f"{path}[{i}]"))
    return bad


def _is_empty_deliverable(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return len(val.strip()) == 0
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def _pick_deliverable_field(result_obj: Dict[str, Any], contract_fields: Dict[str, str]) -> Optional[str]:
    for key in ("deliverable", "manuscript", "draft", "output", "text", "result"):
        if key in result_obj:
            return key
    for key in contract_fields:
        if key != "case_id" and key in result_obj:
            return key
    return None


def validate_result(
    result_path: Path,
    case_path: Optional[Path] = None,
    work_dir: Optional[Path] = None,
    out_dir: Optional[Path] = None,
) -> Tuple[bool, List[str], List[str], int]:
    """Validate result.json against case contract, finiteness, honesty, and editable artifacts."""
    errors: List[str] = []
    warnings: List[str] = []

    if not result_path.exists():
        return False, [f"result.json not found: {result_path}"], warnings, 2

    try:
        raw_text = result_path.read_text(encoding="utf-8")
    except Exception as exc:
        return False, [f"failed to read result.json as UTF-8: {exc}"], warnings, 2

    if SECRET_RE.search(raw_text):
        errors.append("secret_or_credential_pattern_detected in result.json")

    try:
        result_obj = json.loads(raw_text)
    except Exception as exc:
        return False, [f"result.json invalid JSON: {exc}"], warnings, 1

    if not isinstance(result_obj, dict):
        return False, ["result.json top-level value must be a JSON object"], warnings, 1

    nonfinite = find_nonfinite(result_obj)
    if nonfinite:
        errors.extend(nonfinite)

    # Load case.json if provided
    case_obj: Any = None
    case_err: Optional[str] = None
    if case_path is not None:
        case_obj, case_err = safe_read_json(case_path)

    # 1. case_id check
    if "case_id" not in result_obj or not str(result_obj.get("case_id") or "").strip():
        errors.append("missing or empty top-level case_id in result.json")
    elif isinstance(case_obj, dict):
        expected_id = extract_case_id(case_obj)
        if expected_id != "UNKNOWN" and str(result_obj.get("case_id")) != expected_id:
            errors.append(f"case_id mismatch: expected {expected_id!r}, got {result_obj.get('case_id')!r}")

    # 2. status check
    status = result_obj.get("status")
    if status not in ALLOWED_STATUSES:
        errors.append(f"invalid status {status!r}; allowed: {sorted(ALLOWED_STATUSES)}")

    if case_path is not None and (case_err is not None or (case_obj is not None and not isinstance(case_obj, dict))):
        if status != "input_error":
            errors.append(f"case.json had input error ({case_err or 'non-dict root'}), so status must be 'input_error', got {status!r}")

    # 3. Dynamic output_contract check
    contract_fields: Dict[str, str] = {}
    if isinstance(case_obj, dict):
        contract_fields, _, _ = extract_output_contract(case_obj)
        missing_contract = [k for k in contract_fields if k not in result_obj]
        if missing_contract:
            errors.append(f"missing output_contract keys in result.json: {missing_contract}")

        if status in ("completed", "answered"):
            null_contract = [k for k in contract_fields if result_obj.get(k) is None]
            if null_contract:
                errors.append(
                    f"status={status!r} is invalid when output_contract keys are null: {null_contract} (use 'partial')"
                )

    # 4. Provenance lists
    sources = result_obj.get("sources")
    if not isinstance(sources, list):
        errors.append("sources must be a list")
    else:
        unreadable = [
            s.get("path") or s.get("material_id")
            for s in sources
            if isinstance(s, dict)
            and s.get("parse_status") not in ("ok", "inline", None)
            and not str(s.get("parse_status", "")).startswith("ok")
        ]
        if unreadable and status in ("completed", "answered"):
            errors.append(
                f"status={status!r} cannot be claimed when sources have non-ok parse_status: {unreadable} (use 'partial' or 'insufficient_evidence')"
            )

    uncertainties = result_obj.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("uncertainties must be a list")

    change_records = result_obj.get("change_records")
    if not isinstance(change_records, list) or len(change_records) == 0:
        errors.append("change_records must be a non-empty list")

    # 5. Deliverable & artifact check
    deliv_key = _pick_deliverable_field(result_obj, contract_fields)
    if status in ("completed", "answered"):
        if deliv_key is None or _is_empty_deliverable(result_obj.get(deliv_key)):
            errors.append(f"status={status!r} requires non-empty deliverable content")
        target_out = out_dir or result_path.parent
        editable_candidates = [
            target_out / "deliverable.md",
            target_out / "deliverable.tex",
            target_out / "deliverable.json",
        ]
        if not any(p.exists() and p.stat().st_size > 0 for p in editable_candidates):
            errors.append(f"expected non-empty editable artifact in {target_out} (e.g., deliverable.md)")

    # 6. Check work_dir audit summary warnings if present
    if work_dir is not None:
        brief_path = work_dir / "material_brief.json"
        if brief_path.exists():
            brief_obj, _ = safe_read_json(brief_path)
            if isinstance(brief_obj, dict):
                conflicts = brief_obj.get("index", {}).get("potential_conflicts", [])
                if conflicts and not uncertainties and status in ("completed", "answered"):
                    warnings.append("potential cross-material conflicts detected in material_brief.json with empty uncertainties")

    ok = len(errors) == 0
    exit_code = 0 if ok else 1
    return ok, errors, warnings, exit_code


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate challenge-308a6fdc result.json and artifacts.")
    ap.add_argument("--case", type=Path, default=None, help="Path to /input/case.json")
    ap.add_argument("--result", type=Path, required=True, help="Path to /app/output/result.json")
    ap.add_argument("--work-dir", type=Path, default=None, help="Path to /app/work")
    ap.add_argument("--out-dir", type=Path, default=None, help="Path to /app/output")
    args = ap.parse_args()

    ok, errors, warnings, exit_code = validate_result(
        result_path=args.result,
        case_path=args.case,
        work_dir=args.work_dir,
        out_dir=args.out_dir,
    )
    report = {
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "result_path": str(args.result),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
