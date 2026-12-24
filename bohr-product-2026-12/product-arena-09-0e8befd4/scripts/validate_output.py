#!/usr/bin/env python3
"""Deterministic Harbor result.json contract, finiteness, and provenance validator."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    VALID_STATUSES,
    assert_finite_json,
    extract_contract_fields,
    find_placeholders,
    load_json,
)


def validate_result(case_path: Path, result_path: Path) -> Dict[str, Any]:
    """Validate result.json against case.json output_contract and scientific hygiene rules."""
    errors: List[str] = []
    warnings: List[str] = []

    if not result_path.exists():
        return {"valid": False, "errors": [f"Missing result file: {result_path}"], "warnings": []}

    try:
        result = load_json(result_path)
    except Exception as exc:
        return {"valid": False, "errors": [f"Invalid JSON in result file: {exc}"], "warnings": []}

    if not isinstance(result, dict):
        return {"valid": False, "errors": ["result.json top-level must be a JSON object."], "warnings": []}

    # 1. Finiteness and placeholder bans
    try:
        assert_finite_json(result)
    except ValueError as exc:
        errors.append(str(exc))

    for ph in find_placeholders(result):
        errors.append(f"Banned placeholder string detected: {ph}")

    # 2. case.json alignment & dynamic output_contract
    if case_path.exists():
        try:
            case_data = load_json(case_path)
            if isinstance(case_data, dict):
                expected_id = str(case_data.get("case_id") or case_data.get("id") or "")
                if expected_id and str(result.get("case_id", "")) != expected_id:
                    errors.append(f"case_id mismatch: expected {expected_id!r}, got {result.get('case_id')!r}")
                contract_fields = extract_contract_fields(case_data)
                for key, meta in contract_fields.items():
                    if meta.get("required", True):
                        if key not in result or result[key] is None:
                            errors.append(f"Missing required output_contract key: {key}")
        except Exception as exc:
            warnings.append(f"Could not parse case.json for contract check: {exc}")

    # 3. Core envelope & status checks
    for env_key in ("case_id", "status", "sources", "uncertainty", "change_records"):
        if env_key not in result or result[env_key] is None:
            errors.append(f"Missing required envelope field: {env_key}")

    status = result.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}")

    # 4. Nanopublication structural & provenance checks
    nanopubs = result.get("nanopublications")
    if nanopubs is not None:
        if not isinstance(nanopubs, list):
            errors.append("nanopublications must be a list.")
        else:
            for idx, np_obj in enumerate(nanopubs):
                if not isinstance(np_obj, dict):
                    errors.append(f"nanopublications[{idx}] must be an object.")
                    continue
                for sec in ("assertion", "provenance", "pubinfo"):
                    if not isinstance(np_obj.get(sec), dict):
                        errors.append(f"nanopublications[{idx}] missing {sec} object.")
                prov = np_obj.get("provenance", {})
                if isinstance(prov, dict):
                    if not isinstance(prov.get("locator"), dict):
                        errors.append(f"nanopublications[{idx}].provenance missing locator.")
                    if prov.get("quote_verification") == "not_found" and status == "completed":
                        errors.append(
                            f"nanopublications[{idx}] has unverified quote_verification='not_found' while status='completed'."
                        )

    if status == "partial" and not result.get("uncertainty"):
        warnings.append("status is 'partial' but uncertainty list is empty.")

    return {
        "valid": len(errors) == 0,
        "case_id": result.get("case_id"),
        "status": status,
        "nanopub_count": len(nanopubs) if isinstance(nanopubs, list) else 0,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate /app/output/result.json against Harbor case contract.")
    parser.add_argument("--case", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--result", default="/app/output/result.json", help="Path to /app/output/result.json")
    args = parser.parse_args()

    report = validate_result(Path(args.case), Path(args.result))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
