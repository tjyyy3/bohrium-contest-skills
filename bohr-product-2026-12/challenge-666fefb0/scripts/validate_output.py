#!/usr/bin/env python3
"""Independent Output-Contract, Anti-Hallucination, Integrity, and Idempotency Validator."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
from text_extractors import scan_directory, sha256_file


def check_no_nan_or_placeholders(obj: Any, forbidden: list[str], path: str = "$") -> list[str]:
    errors: list[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            errors.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, str):
        up = obj.strip().upper()
        for tok in forbidden:
            if up == tok or f"[{tok}]" in up or f"<{tok}>" in up:
                errors.append(f"Forbidden placeholder token '{tok}' at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errors.extend(check_no_nan_or_placeholders(v, forbidden, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            errors.extend(check_no_nan_or_placeholders(v, forbidden, f"{path}[{i}]"))
    return errors


def canonical_plan_view(res: dict[str, Any]) -> dict[str, Any]:
    """Strip run timestamps and absolute directories for strict idempotency comparison."""
    return {
        "status": res.get("status"),
        "summary": res.get("summary"),
        "materials_result": res.get("materials_result"),
        "failures_and_recovery": res.get("failures_and_recovery"),
        "uncertainty": res.get("uncertainty"),
        "change_records": res.get("change_records"),
    }


def validate(
    result_path: Path,
    schema_path: Path,
    input_dir: Path | None = None,
    organized_dir: Path | None = None,
    case_json_path: Path | None = None,
    compare_result_path: Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    result = json.loads(result_path.read_text(encoding="utf-8"))

    # 1. Top-level contract fields
    for key in schema["required_result_fields"]:
        if key not in result:
            errors.append(f"Missing required top-level field in result.json: '{key}'")
    if result.get("status") not in schema["allowed_status_values"]:
        errors.append(f"Invalid status value: {result.get('status')!r}")

    # 2. Check no NaN/Inf/placeholders
    errors.extend(check_no_nan_or_placeholders(result, schema["forbidden_placeholder_tokens"]))

    # 3. Check Harbor case.json output_contract fields if provided
    if case_json_path and case_json_path.exists():
        case_spec = json.loads(case_json_path.read_text(encoding="utf-8"))
        if case_spec.get("case_id") and result.get("case_id") != str(case_spec["case_id"]):
            errors.append(f"case_id mismatch: expected {case_spec['case_id']!r}, got {result.get('case_id')!r}")
        oc = case_spec.get("output_contract")
        if isinstance(oc, dict):
            req_fields = oc.get("required_fields") or oc.get("fields") or []
            for rf in req_fields:
                k = rf["name"] if isinstance(rf, dict) and "name" in rf else str(rf)
                if k not in result:
                    errors.append(f"Missing case.json output_contract field: '{k}'")

    catalog = result.get("materials_result", {}).get("catalog", [])
    if not isinstance(catalog, list):
        errors.append("materials_result.catalog is not a list.")
        catalog = []

    # 4. File conservation against input_dir
    if input_dir and input_dir.exists():
        inv = scan_directory(input_dir)
        in_rels = {r["source_relpath"] for r in inv["records"]}
        cat_rels = {it["source_relpath"] for it in catalog}
        missing = sorted(in_rels - cat_rels)
        extra = sorted(cat_rels - in_rels)
        if missing:
            errors.append(f"Input files missing from catalog ({len(missing)}): {missing[:5]}")
        if extra:
            errors.append(f"Extra files in catalog not in input_dir ({len(extra)}): {extra[:5]}")

    # 5. Per-record 6-element completeness, anti-hallucination provenance, & unique target paths
    seen_targets: set[str] = set()
    core_fields = schema["core_metadata_fields"]

    for idx, it in enumerate(catalog):
        fid = it.get("file_id", f"idx:{idx}")
        for sec in schema["required_catalog_record_sections"]:
            if sec not in it:
                errors.append(f"[{fid}] Missing required catalog section '{sec}'")

        # Target uniqueness (zero overwrite)
        trel = it.get("directory_placement", {}).get("target_relpath")
        if not trel:
            errors.append(f"[{fid}] Empty target_relpath")
        else:
            t_low = trel.lower()
            if t_low in seen_targets:
                errors.append(f"[{fid}] Duplicate target_relpath collision: {trel}")
            seen_targets.add(t_low)

        # Anti-hallucination provenance gate
        meta = it.get("metadata", {})
        prov = it.get("metadata_provenance", {})
        miss = set(it.get("missing_fields", []))
        for cf in core_fields:
            val = meta.get(cf)
            if val is None:
                if cf not in miss:
                    errors.append(f"[{fid}] Null core field '{cf}' is not listed in missing_fields")
            else:
                if cf in miss:
                    errors.append(f"[{fid}] Populated core field '{cf}' is incorrectly listed in missing_fields")
                p = prov.get(cf)
                if not isinstance(p, dict) or not p.get("source_file") or not p.get("quote"):
                    errors.append(f"[{fid}] Populated core field '{cf}' lacks valid provenance (source_file + quote)")

        # Every tag must carry provenance
        for tg in it.get("tags", []):
            if not tg.get("tag") or not tg.get("source_file") or not tg.get("evidence_quote"):
                errors.append(f"[{fid}] Tag lacks provenance: {tg}")

        # Verify materialized output file hash if organized_dir provided
        if organized_dir and organized_dir.exists() and it.get("status") != "failed_permission" and trel:
            dst = organized_dir / trel
            if not dst.exists():
                errors.append(f"[{fid}] Materialized file missing on disk: {dst}")
            else:
                actual_sha = sha256_file(dst)
                exp_sha = it.get("deduplication", {}).get("sha256")
                if exp_sha and actual_sha != exp_sha:
                    errors.append(f"[{fid}] Hash mismatch on materialized file {trel}: expected {exp_sha[:12]}, got {actual_sha[:12]}")

    # 6. Idempotency check if compare_result_path provided
    if compare_result_path and compare_result_path.exists():
        other = json.loads(compare_result_path.read_text(encoding="utf-8"))
        if canonical_plan_view(result) != canonical_plan_view(other):
            errors.append("Idempotency check failed: canonical plan differs between repeated runs.")

    return {
        "valid": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "catalog_count": len(catalog),
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate research-library-classifier outputs against the contract.")
    parser.add_argument("--result", required=True, help="Path to result.json.")
    parser.add_argument("--schema", default=str(SKILL_ROOT / "config" / "output_schema.json"), help="Path to output_schema.json.")
    parser.add_argument("--input-dir", default=None, help="Optional source input directory to verify 100% file conservation.")
    parser.add_argument("--organized-dir", default=None, help="Optional materialized library directory to verify on-disk SHA-256 hashes.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json to verify case_id & output_contract fields.")
    parser.add_argument("--compare-result", default=None, help="Optional second result.json to verify strict idempotency.")
    args = parser.parse_args(argv)

    report = validate(
        result_path=Path(args.result),
        schema_path=Path(args.schema),
        input_dir=Path(args.input_dir) if args.input_dir else None,
        organized_dir=Path(args.organized_dir) if args.organized_dir else None,
        case_json_path=Path(args.case_json) if args.case_json else None,
        compare_result_path=Path(args.compare_result) if args.compare_result else None,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
