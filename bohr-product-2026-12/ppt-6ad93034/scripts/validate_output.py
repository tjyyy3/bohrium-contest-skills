#!/usr/bin/env python3
"""Standalone deterministic output validator for ppt-6ad93034."""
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
from ooxml_pptx import inspect_pptx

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


def validate_output(
    result_path: Path,
    case_path: Optional[Path] = None,
    out_dir: Optional[Path] = None,
) -> Tuple[bool, List[str], List[str], int]:
    """Validate result.json, dynamic output_contract, editable presentation.pptx, and export honesty."""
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
        return False, [f"invalid JSON in result.json: {exc}"], warnings, 1

    if not isinstance(result_obj, dict):
        return False, ["result.json top-level must be a JSON object"], warnings, 1

    errors.extend(find_nonfinite(result_obj))

    case_obj: Any = None
    case_err: Optional[str] = None
    if case_path is not None:
        case_obj, case_err = safe_read_json(case_path)

    # 1. case_id
    if not str(result_obj.get("case_id") or "").strip():
        errors.append("missing or empty case_id in result.json")
    elif isinstance(case_obj, dict):
        exp_id = extract_case_id(case_obj)
        if exp_id != "UNKNOWN" and str(result_obj.get("case_id")) != exp_id:
            errors.append(f"case_id mismatch: expected {exp_id!r}, got {result_obj.get('case_id')!r}")

    # 2. status
    status = result_obj.get("status")
    if status not in ALLOWED_STATUSES:
        errors.append(f"invalid status {status!r}; allowed: {sorted(ALLOWED_STATUSES)}")

    if case_path is not None and (case_err is not None or (case_obj is not None and not isinstance(case_obj, dict))):
        if status != "input_error":
            errors.append(f"case.json invalid/missing ({case_err}), so status must be 'input_error', got {status!r}")

    # 3. dynamic output_contract
    if isinstance(case_obj, dict):
        contract_fields, _, _ = extract_output_contract(case_obj)
        missing = [k for k in contract_fields if k not in result_obj]
        if missing:
            errors.append(f"missing output_contract keys in result.json: {missing}")
        if status in ("completed", "answered"):
            null_keys = [k for k in contract_fields if result_obj.get(k) is None]
            if null_keys:
                errors.append(f"status={status!r} cannot have null output_contract keys: {null_keys}")

    # 4. Provenance & exceptions/uncertainties
    sources = result_obj.get("sources")
    if not isinstance(sources, list):
        errors.append("sources must be a list")

    exceptions = result_obj.get("exceptions")
    uncertainties = result_obj.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("uncertainties must be a list")
    if "exceptions" in result_obj and not isinstance(exceptions, list):
        errors.append("exceptions must be a list")

    change_records = result_obj.get("change_records")
    if not isinstance(change_records, list):
        errors.append("change_records must be a list")

    # 5. Editable PPTX validation
    resolved_out = out_dir or result_path.parent
    pptx_path = resolved_out / "presentation.pptx"
    editable_src = result_obj.get("editable_source")
    if isinstance(editable_src, dict) and editable_src.get("path"):
        cand = Path(str(editable_src["path"]))
        if cand.exists():
            pptx_path = cand

    if status in ("completed", "answered"):
        if not pptx_path.exists():
            errors.append(f"editable presentation.pptx missing for status={status!r}: {pptx_path}")
        else:
            try:
                pinfo = inspect_pptx(pptx_path)
                if pinfo["slide_count"] < 1:
                    errors.append("presentation.pptx contains 0 slides")
            except Exception as exc:
                errors.append(f"presentation.pptx invalid OOXML: {exc}")

        # Honest export artifact check: cannot claim pdf_path that doesn't exist
        exp_art = result_obj.get("export_artifact")
        if isinstance(exp_art, dict):
            pdf_p = exp_art.get("pdf_path")
            if pdf_p:
                if not Path(str(pdf_p)).exists():
                    errors.append(f"export_artifact.pdf_path does not exist on disk: {pdf_p}")
            elif exp_art.get("render_status") not in ("ok", "completed"):
                errors.append(
                    f"status={status!r} cannot be claimed when PDF export did not complete (render_status={exp_art.get('render_status')!r}; use 'partial')"
                )

    elif status == "partial" and pptx_path.exists():
        try:
            inspect_pptx(pptx_path)
        except Exception as exc:
            errors.append(f"presentation.pptx present but unreadable: {exc}")

    # Check claimed export files exist if specified
    exp_art = result_obj.get("export_artifact")
    if isinstance(exp_art, dict):
        if exp_art.get("pdf_path") and not Path(str(exp_art["pdf_path"])).exists():
            errors.append(f"claimed pdf_path missing: {exp_art['pdf_path']}")
        for img in exp_art.get("preview_images") or []:
            if not Path(str(img)).exists():
                errors.append(f"claimed preview image missing: {img}")

    ok = len(errors) == 0
    exit_code = 0 if ok else 1
    return ok, errors, warnings, exit_code


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate ppt-6ad93034 output artifacts and result.json.")
    parser.add_argument("--result", required=True, help="Path to /app/output/result.json")
    parser.add_argument("--case", default=None, help="Optional path to /input/case.json")
    parser.add_argument("--out-dir", default=None, help="Optional output directory")
    args = parser.parse_args()

    ok, errors, warnings, code = validate_output(
        Path(args.result),
        case_path=Path(args.case) if args.case else None,
        out_dir=Path(args.out_dir) if args.out_dir else None,
    )
    print(json.dumps({"ok": ok, "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    sys.exit(code)


if __name__ == "__main__":
    main()
