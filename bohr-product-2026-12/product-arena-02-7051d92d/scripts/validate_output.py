#!/usr/bin/env python3
"""Deterministic Output & Contract Validator (Command 2 of 2).

Validates /app/output/result.json and deliverables against /input/case.json
dynamic output_contract, finite JSON rules, mask-leak prevention,
edit provenance completeness, and honest status/uncertainty reporting.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.ingest_and_contract import parse_output_contract

MASK_LEAK_RE = re.compile(r"⟦[A-Z]+_\d{3}⟧")


def check_finite(obj: Any, path: str = "$") -> List[str]:
    errs: List[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            errs.append(f"Non-finite float at {path}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errs.extend(check_finite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            errs.extend(check_finite(v, f"{path}[{i}]"))
    return errs


def validate(input_dir: Path, output_dir: Path) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks_passed: List[str] = []

    result_path = output_dir / "result.json"
    if not result_path.exists():
        return {
            "passed": False,
            "errors": [f"Missing required result file: {result_path}"],
            "warnings": [],
            "checks_passed": [],
        }

    try:
        raw_text = result_path.read_text(encoding="utf-8")
        result = json.loads(raw_text)
    except Exception as exc:
        return {
            "passed": False,
            "errors": [f"result.json is not valid UTF-8 JSON: {exc}"],
            "warnings": [],
            "checks_passed": [],
        }

    if not isinstance(result, dict):
        return {
            "passed": False,
            "errors": ["result.json root must be a JSON object"],
            "warnings": [],
            "checks_passed": [],
        }

    # 1. Finite JSON
    nf_errs = check_finite(result)
    if nf_errs:
        errors.extend(nf_errs)
    else:
        checks_passed.append("finite_json")

    # 2. case_id verification
    case_path = input_dir / "case.json"
    case_data: Dict[str, Any] = {}
    if case_path.exists():
        try:
            loaded = json.loads(case_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                case_data = loaded
        except Exception as exc:
            warnings.append(f"Could not parse input case.json during validation: {exc}")

    expected_cid = str(case_data.get("case_id") or case_data.get("id") or case_data.get("task_id") or "")
    actual_cid = str(result.get("case_id") or "")
    if not actual_cid:
        errors.append("Missing or empty 'case_id' in result.json")
    elif expected_cid and actual_cid != expected_cid:
        errors.append(f"case_id mismatch: expected '{expected_cid}', got '{actual_cid}'")
    else:
        checks_passed.append("case_id_match")

    # 3. Base contract fields
    required_types = (
        ("status", str),
        ("sources", list),
        ("uncertainty", list),
        ("change_records", list),
        ("polished_text", str),
        ("sentence_edits", list),
        ("glossary", list),
        ("human_review_items", list),
        ("audit_summary", dict),
        ("deliverables", dict),
    )
    type_errs = False
    for field, cls in required_types:
        if field not in result:
            errors.append(f"Missing required base field '{field}'")
            type_errs = True
        elif not isinstance(result[field], cls):
            errors.append(f"Field '{field}' must be {cls.__name__}, got {type(result[field]).__name__}")
            type_errs = True
    if result.get("status") not in ("completed", "partial", "blocked"):
        errors.append(f"Invalid status '{result.get('status')}'; must be one of completed|partial|blocked")
        type_errs = True
    if not type_errs:
        checks_passed.append("base_contract_fields")

    # 4. Dynamic output_contract enforcement
    contract = parse_output_contract(case_data)
    missing_contract: List[str] = []
    unfilled_custom: List[str] = []
    for req_field in contract.get("required_fields", []):
        if req_field not in result or result[req_field] is None:
            missing_contract.append(req_field)
        elif isinstance(result[req_field], str) and result[req_field].startswith("[UNFILLED_CUSTOM_CONTRACT_FIELD:"):
            unfilled_custom.append(req_field)
    if missing_contract:
        errors.append(f"Missing dynamic output_contract field(s): {missing_contract}")
    if unfilled_custom:
        errors.append(
            f"Unfilled custom output_contract field(s) (populate via edits.json -> extra_output_fields): {unfilled_custom}"
        )
    if not missing_contract and not unfilled_custom:
        checks_passed.append("dynamic_output_contract_fields")

    missing_req_files: List[str] = []
    for req_file in contract.get("required_files", []):
        rel = Path(req_file)
        p = output_dir / rel.name if rel.parent == Path(".") else (output_dir / rel)
        if not p.exists() or p.stat().st_size == 0:
            missing_req_files.append(req_file)
    if missing_req_files:
        errors.append(f"Missing or empty dynamic output_contract file(s): {missing_req_files}")
    else:
        checks_passed.append("dynamic_output_contract_files")

    # 5. Deliverables exist & non-empty (allow empty polished_manuscript/edit_diff when status == 'blocked')
    deliverables = result.get("deliverables") or {}
    is_blocked = result.get("status") == "blocked"
    if isinstance(deliverables, dict):
        missing_deliv = []
        for label, fpath in deliverables.items():
            p = Path(str(fpath))
            if not p.exists():
                missing_deliv.append(f"{label} -> {fpath} (missing)")
            elif p.stat().st_size == 0 and not (is_blocked and label in ("polished_manuscript", "edit_diff")):
                missing_deliv.append(f"{label} -> {fpath} (empty)")
        if missing_deliv:
            errors.append(f"Missing or empty deliverable artifact(s): {missing_deliv}")
        else:
            checks_passed.append("deliverables_exist")

    # 6. Mask-leak check
    polished_txt = result.get("polished_text") or ""
    leaked = MASK_LEAK_RE.findall(polished_txt)
    if leaked:
        errors.append(f"Unrestored mask token(s) leaked into polished_text: {leaked}")
    else:
        checks_passed.append("no_mask_leaks")

    # 7. Edit provenance completeness
    change_records = result.get("change_records") or []
    missing_rat = [
        str(c.get("sent_id", "?"))
        for c in change_records
        if isinstance(c, dict) and not str(c.get("rationale") or "").strip()
    ]
    if missing_rat:
        errors.append(f"Changed sentence(s) missing edit rationale: {missing_rat}")
    else:
        checks_passed.append("edit_provenance_complete")

    # 8. Honest status guard
    audit_summary = result.get("audit_summary") or {}
    total_sents = int(audit_summary.get("total_sentences", 0)) if isinstance(audit_summary, dict) else 0
    crit_cnt = int(audit_summary.get("critical_issues", 0)) if isinstance(audit_summary, dict) else 0
    uncertainty = result.get("uncertainty") or []
    unc_codes = {str(u.get("code", "")) for u in uncertainty if isinstance(u, dict)}

    status_err = False
    if total_sents == 0 and result.get("status") == "completed":
        errors.append("Status cannot be 'completed' when 0 sentences were processed (must be 'blocked').")
        status_err = True
    if crit_cnt > 0 and result.get("status") == "completed":
        errors.append(f"Status cannot be 'completed' while {crit_cnt} CRITICAL audit issue(s) remain (must be 'partial').")
        status_err = True
    if ({"GLOSSARY_CONFLICT", "SOURCE_TRUNCATED"} & unc_codes) and result.get("status") == "completed":
        errors.append("Status cannot be 'completed' while unresolved GLOSSARY_CONFLICT or SOURCE_TRUNCATED remains.")
        status_err = True
    if not status_err:
        checks_passed.append("honest_status_guard")

    report = {
        "passed": len(errors) == 0,
        "case_id": actual_cid,
        "status": result.get("status"),
        "checks_passed": checks_passed,
        "errors": errors,
        "warnings": warnings,
    }
    val_path = output_dir / "validation_report.json"
    val_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate academic language editing deliverables and contract.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Input directory")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"), help="Output directory")
    args = parser.parse_args()

    report = validate(args.input_dir, args.output_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
