"""Stage 5: Output contract, provenance, finiteness, and anti-fabrication validator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from common import (
    MASK_TOKEN_RE,
    PLACEHOLDER_PATTERNS,
    VALID_STATUSES,
    assert_no_non_finite,
    read_json_utf8,
)


def _scan_placeholders(obj: Any, path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                hits.append(f"Placeholder matched {pat.pattern!r} at {path}: {obj[:80]!r}")
        if MASK_TOKEN_RE.search(obj):
            hits.append(f"Unrestored mask token at {path}: {obj[:80]!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(_scan_placeholders(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_scan_placeholders(v, f"{path}[{i}]"))
    return hits


def _extract_required_keys(output_contract: Any) -> list[str]:
    """Handle common output_contract shapes (list of keys, JSON-schema dict, or flat field-spec dict)."""
    if not output_contract:
        return []
    if isinstance(output_contract, list):
        return [str(k) for k in output_contract if isinstance(k, str)]
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required"), list):
            return [str(k) for k in output_contract["required"]]
        if isinstance(output_contract.get("required_fields"), list):
            return [str(k) for k in output_contract["required_fields"]]
        if isinstance(output_contract.get("fields"), dict):
            return [str(k) for k in output_contract["fields"].keys()]
        if isinstance(output_contract.get("properties"), dict):
            return [str(k) for k in output_contract["properties"].keys()]
        # Flat dict where keys are field names (excluding meta keys)
        meta_keys = {"schema_version", "description", "notes", "format", "required_files"}
        return [str(k) for k in output_contract.keys() if k not in meta_keys]
    return []


def validate_result(
    result_path: str | Path,
    case_json_path: str | Path | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Validate result.json against Harbor runtime contract and dynamic case.json output_contract."""
    errors: list[str] = []
    warnings: list[str] = []
    rpath = Path(result_path)

    if not rpath.exists():
        return {"valid": False, "errors": [f"result.json not found: {rpath}"], "warnings": []}

    try:
        data = read_json_utf8(rpath)
    except Exception as exc:
        return {"valid": False, "errors": [f"Invalid UTF-8 JSON in {rpath}: {exc}"], "warnings": []}

    if not isinstance(data, dict):
        return {"valid": False, "errors": ["result.json top-level value must be a JSON object."], "warnings": []}

    # 1. Finiteness check
    try:
        assert_no_non_finite(data)
    except ValueError as exc:
        errors.append(str(exc))

    # 2. Mandatory Harbor baseline fields
    for field in ("case_id", "status", "sources", "uncertainty", "change_records"):
        if field not in data:
            errors.append(f"Missing required Harbor baseline field: {field!r}")

    if "status" in data and data["status"] not in VALID_STATUSES:
        errors.append(f"Invalid status {data['status']!r}; expected one of {sorted(VALID_STATUSES)}")

    if "case_id" in data and (not isinstance(data["case_id"], str) or not data["case_id"].strip()):
        errors.append("case_id must be a non-empty string.")

    # 3. Placeholder / mask leak scan
    placeholder_hits = _scan_placeholders(data)
    errors.extend(placeholder_hits)

    # 4. Dynamic case.json output_contract verification
    if case_json_path and Path(case_json_path).exists():
        try:
            case_data = read_json_utf8(case_json_path)
            expected_cid = case_data.get("case_id") or case_data.get("id")
            if expected_cid and data.get("case_id") != expected_cid:
                errors.append(f"case_id mismatch: result has {data.get('case_id')!r}, case.json expects {expected_cid!r}")
            oc = case_data.get("output_contract")
            for req_key in _extract_required_keys(oc):
                if req_key not in data or data[req_key] is None:
                    errors.append(f"Missing required output_contract field: {req_key!r}")
            # Check required output files if specified in output_contract
            if isinstance(oc, dict) and isinstance(oc.get("required_files"), list) and output_dir:
                out_base = Path(output_dir)
                for rel_file in oc["required_files"]:
                    if not (out_base / rel_file).exists():
                        errors.append(f"Missing required output file: {out_base / rel_file}")
        except Exception as exc:
            warnings.append(f"Could not parse case.json for contract cross-check: {exc}")

    # 5. Provenance & honest-status consistency checks
    aligned = data.get("aligned_segments", [])
    if isinstance(aligned, list) and aligned:
        missing_prov = [
            s.get("seg_id", f"idx:{i}")
            for i, s in enumerate(aligned)
            if s.get("in_scope", True) and (not s.get("pages") or "source_text" not in s)
        ]
        if missing_prov:
            errors.append(f"In-scope segments missing provenance (pages/source_text): {missing_prov[:10]}")

    summary = data.get("summary", {})
    if isinstance(summary, dict):
        crit = summary.get("qa_issue_counts", {}).get("CRITICAL", 0)
        if data.get("status") == "success" and crit > 0:
            errors.append(f"Dishonest status='success' while qa_issue_counts.CRITICAL={crit}; downgrade to 'needs_review' or 'partial'.")

    # Verify declared artifact paths exist if output_dir provided
    artifacts = data.get("artifacts", {})
    if isinstance(artifacts, dict) and output_dir:
        for name, apath in artifacts.items():
            if isinstance(apath, str) and apath.strip():
                p = Path(apath)
                if not p.is_absolute():
                    p = Path(output_dir) / p
                if not p.exists():
                    warnings.append(f"Declared artifact {name!r} does not exist at {p}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "checked_result": str(rpath),
        "status_reported": data.get("status"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate result.json against Harbor and case.json output contracts.")
    parser.add_argument("--result", required=True)
    parser.add_argument("--case-json", help="Optional /input/case.json path.")
    parser.add_argument("--output-dir", help="Optional /app/output directory for file checks.")
    args = parser.parse_args()

    report = validate_result(args.result, case_json_path=args.case_json, output_dir=args.output_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
