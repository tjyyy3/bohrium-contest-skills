#!/usr/bin/env python3
"""Command 2 (Mandatory Harbor Post-Audit & Validator): Contract, anti-hallucination,
6-element completeness, dynamic output_contract, SHA-256 disk check, and idempotency.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse, datetime as dt, json, math
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from extractors import discover_input_dir, extract_case_contract_fields, extract_case_id, scan_directory, sha256_file


def check_no_nan_or_placeholders(obj: Any, forbidden: list[str], path: str = "$") -> list[str]:
    errs: list[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            errs.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, str):
        up = obj.strip().upper()
        for tok in forbidden:
            if up == tok or f"[{tok}]" in up or f"<{tok}>" in up:
                errs.append(f"Forbidden placeholder token '{tok}' at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errs.extend(check_no_nan_or_placeholders(v, forbidden, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            errs.extend(check_no_nan_or_placeholders(v, forbidden, f"{path}[{i}]"))
    return errs


def _matches_expected_type(val: Any, etype: str | None) -> bool:
    t = (etype or "").lower()
    if not t:
        return True
    checks = {"array": list, "list": list, "object": dict, "dict": dict, "string": str, "str": str, "boolean": bool, "bool": bool}
    if t in checks:
        return isinstance(val, checks[t])
    if t in {"integer", "int"}:
        return isinstance(val, int) and not isinstance(val, bool)
    if t in {"number", "float"}:
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    return True


def canonical_plan_view(res: dict[str, Any]) -> dict[str, Any]:
    return {k: res.get(k) for k in ("status", "summary", "materials_result", "failures_and_recovery", "uncertainty", "change_records")}


def validate(
    result_path: Path, schema_path: Path, input_dir: Path | None = None, organized_dir: Path | None = None,
    case_json_path: Path | None = None, compare_result_path: Path | None = None,
    extra_fields_path: Path | None = None, write_final_path: Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    result = json.loads(result_path.read_text(encoding="utf-8"))

    if extra_fields_path and extra_fields_path.exists():
        extra = json.loads(extra_fields_path.read_text(encoding="utf-8"))
        if isinstance(extra, dict):
            result.update(extra)
            if isinstance(unfilled := result.get("uncertainty", {}).get("unfilled_contract_fields"), list):
                result["uncertainty"]["unfilled_contract_fields"] = [f for f in unfilled if f not in extra]

    for key in schema["required_result_fields"]:
        if key not in result:
            errors.append(f"Missing required top-level field: '{key}'")
    if result.get("status") not in schema["allowed_status_values"]:
        errors.append(f"Invalid status: {result.get('status')!r}")
    errors.extend(check_no_nan_or_placeholders(result, schema["forbidden_placeholder_tokens"]))

    case_spec: dict[str, Any] | None = None
    if case_json_path and case_json_path.exists():
        case_spec = json.loads(case_json_path.read_text(encoding="utf-8"))
        ecid = extract_case_id(case_spec)
        if ecid != "local-run" and result.get("case_id") != ecid:
            errors.append(f"case_id mismatch: expected {ecid!r}, got {result.get('case_id')!r}")
        for cf in extract_case_contract_fields(case_spec):
            k = cf["name"]
            if k not in result:
                errors.append(f"Missing case.json output_contract field: '{k}'")
            elif not _matches_expected_type(result[k], cf.get("type")):
                errors.append(f"Type mismatch on output_contract field '{k}': expected {cf.get('type')}, got {type(result[k]).__name__}")

    for uf in result.get("uncertainty", {}).get("unfilled_contract_fields", []):
        warnings.append(f"Custom output_contract field '{uf}' still uses typed default; enrich via --extra-fields if required.")

    catalog = result.get("materials_result", {}).get("catalog", [])
    if not isinstance(catalog, list):
        errors.append("materials_result.catalog is not a list."); catalog = []

    eff_in, ex_ctrl = input_dir, bool(result.get("exclude_root_control_files", False))
    if eff_in is None:
        if result.get("input_dir") and Path(str(result["input_dir"])).exists():
            eff_in = Path(str(result["input_dir"]))
        elif case_json_path and case_json_path.exists():
            try:
                eff_in, ex_ctrl = discover_input_dir(None, case_spec, case_json_path)
            except FileNotFoundError:
                eff_in = None

    op_ev = result.get("operation_evidence", {})
    if eff_in and eff_in.exists():
        ex_dirs = [Path(p) for p in op_ev.get("excluded_output_dirs", []) if isinstance(p, str)]
        if result_path.resolve().parent != eff_in.resolve():
            ex_dirs.append(result_path.resolve().parent)
        if organized_dir and organized_dir.resolve() != eff_in.resolve():
            ex_dirs.append(organized_dir.resolve())
        in_rels = {r["source_relpath"] for r in scan_directory(eff_in, exclude_root_control_files=ex_ctrl, exclude_dirs=ex_dirs)["records"]}
        cat_rels = {it["source_relpath"] for it in catalog}
        if miss := sorted(in_rels - cat_rels):
            errors.append(f"Input files missing from catalog ({len(miss)}): {miss[:5]}")
        if extra_r := sorted(cat_rels - in_rels):
            errors.append(f"Extra files in catalog ({len(extra_r)}): {extra_r[:5]}")

    eff_org = organized_dir
    if eff_org is None and op_ev.get("mode") in {"copy", "move"} and op_ev.get("organized_library_dir"):
        if (cand := Path(str(op_ev["organized_library_dir"]))).exists():
            eff_org = cand

    seen_targets: set[str] = set()
    for idx, it in enumerate(catalog):
        fid = it.get("file_id", f"idx:{idx}")
        for sec in schema["required_catalog_record_sections"]:
            if sec not in it:
                errors.append(f"[{fid}] Missing catalog section '{sec}'")
        trel = it.get("directory_placement", {}).get("target_relpath")
        if not trel:
            errors.append(f"[{fid}] Empty target_relpath")
        elif trel.lower() in seen_targets:
            errors.append(f"[{fid}] Duplicate target_relpath: {trel}")
        else:
            seen_targets.add(trel.lower())

        meta, prov, miss = it.get("metadata", {}), it.get("metadata_provenance", {}), set(it.get("missing_fields", []))
        for cf in schema["core_metadata_fields"]:
            if meta.get(cf) is None:
                if cf not in miss:
                    errors.append(f"[{fid}] Null core field '{cf}' not in missing_fields")
            else:
                if cf in miss:
                    errors.append(f"[{fid}] Populated core field '{cf}' in missing_fields")
                p = prov.get(cf)
                if not isinstance(p, dict) or not p.get("source_file") or not p.get("quote"):
                    errors.append(f"[{fid}] Populated core field '{cf}' lacks valid provenance")
        for tg in it.get("tags", []):
            if not tg.get("tag") or not tg.get("source_file") or not tg.get("evidence_quote"):
                errors.append(f"[{fid}] Tag lacks provenance: {tg}")
        if eff_org and eff_org.exists() and it.get("status") != "failed_permission" and trel:
            dst = eff_org / trel
            if not dst.exists():
                errors.append(f"[{fid}] Materialized file missing: {dst}")
            else:
                esha = it.get("deduplication", {}).get("sha256")
                asha = sha256_file(dst)
                if esha and asha != esha:
                    errors.append(f"[{fid}] SHA-256 mismatch on {trel}: {esha[:12]} != {asha[:12]}")

    if compare_result_path and compare_result_path.exists():
        if canonical_plan_view(result) != canonical_plan_view(json.loads(compare_result_path.read_text(encoding="utf-8"))):
            errors.append("Idempotency check failed: canonical plan differs across runs.")

    report = {
        "valid": not errors, "error_count": len(errors), "warning_count": len(warnings), "catalog_count": len(catalog),
        "audited_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "errors": errors, "warnings": warnings,
    }
    if write_final_path is not None and report["valid"]:
        result.setdefault("operation_evidence", {})["validation_audit"] = {k: report[k] for k in ("valid", "error_count", "warning_count", "catalog_count", "audited_at_utc")}
        write_final_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = write_final_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(write_final_path)
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Post-audit, validate, and finalize research-library-classifier outputs.")
    p.add_argument("--result", required=True)
    p.add_argument("--schema", default=str(SKILL_ROOT / "config" / "output_schema.json"))
    p.add_argument("--input-dir", default=None)
    p.add_argument("--organized-dir", default=None)
    p.add_argument("--case-json", default=None)
    p.add_argument("--extra-fields", default=None)
    p.add_argument("--compare-result", default=None)
    p.add_argument("--write-final", default=None)
    a = p.parse_args(argv)
    rep = validate(
        Path(a.result), Path(a.schema), Path(a.input_dir) if a.input_dir else None,
        Path(a.organized_dir) if a.organized_dir else None, Path(a.case_json) if a.case_json else None,
        Path(a.compare_result) if a.compare_result else None, Path(a.extra_fields) if a.extra_fields else None,
        Path(a.write_final) if a.write_final else None,
    )
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
