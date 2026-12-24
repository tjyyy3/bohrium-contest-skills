#!/usr/bin/env python3
"""Strict output-contract and epistemic-hygiene validator for topic assessment bundles."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    check_finite,
    contains_placeholder,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
)

VALID_STATUSES = {"complete", "partial", "insufficient_evidence", "failed"}
VALID_GATES = {"GO", "CONDITIONAL_GO", "REFRAME_NEEDED", "NO_GO", "INSUFFICIENT_EVIDENCE"}
VALID_COVERAGE = {"novel_gap", "partially_covered", "already_covered", "unverifiable_due_to_corpus_gap"}


def validate_output_bundle(out_dir: Path, case_path: Path | None = None) -> Dict[str, Any]:
    """Validate result.json, contract deliverables, finite values, anchors, and uncertainty rules."""
    errors: List[str] = []
    warnings: List[str] = []

    result_path = out_dir / "result.json"
    result, err = read_json_file(result_path)
    if err or not isinstance(result, dict):
        return {
            "ok": False,
            "errors": [err or "result.json must be a JSON object."],
            "warnings": [],
        }

    finite_err = check_finite(result)
    if finite_err:
        errors.append(finite_err)

    expected_case_id = None
    expected_contract: Dict[str, str] = {}
    if case_path is not None and case_path.exists():
        raw_case, case_err = read_json_file(case_path)
        if case_err or not isinstance(raw_case, dict):
            errors.append(f"Cannot validate against case file: {case_err or 'root is not dict'}")
        else:
            expected_case_id, expected_contract = resolve_case_contract(raw_case)

    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("result.json missing non-empty string 'case_id'.")
    elif expected_case_id and case_id != expected_case_id:
        errors.append(f"case_id mismatch: got {case_id!r}, expected {expected_case_id!r}.")

    status = result.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}.")

    # Verify output_contract keys & generated files
    delivered = result.get("delivered_files") if isinstance(result.get("delivered_files"), dict) else {}
    for key, rel_file in expected_contract.items():
        if key not in result and key not in delivered:
            errors.append(f"Missing output_contract field {key!r} in result.json.")
        target = out_dir / rel_file
        if not target.exists():
            errors.append(f"Missing deliverable file {target} required by output_contract[{key!r}].")
        elif target.stat().st_size == 0:
            errors.append(f"Deliverable file {target} is empty.")

    # Required top-level sections
    for req_key in ("sources", "uncertainty", "change_records"):
        if req_key not in result:
            errors.append(f"Missing required field {req_key!r} in result.json.")

    uncertainty = result.get("uncertainty")
    if not isinstance(uncertainty, dict):
        errors.append("'uncertainty' must be a JSON object.")
    else:
        if "cannot_determine_items" not in uncertainty or not isinstance(uncertainty["cannot_determine_items"], list):
            errors.append("'uncertainty.cannot_determine_items' must be a list.")

    # If failed, ensure gate_reasons / uncertainty explains why without crashing further
    if status == "failed":
        if not result.get("gate_reasons"):
            errors.append("Failed result must document failure reasons in 'gate_reasons'.")
        return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}

    gate = result.get("decision_gate")
    if gate not in VALID_GATES:
        errors.append(f"Invalid decision_gate {gate!r}; expected one of {sorted(VALID_GATES)}.")

    scores = result.get("scores")
    if not isinstance(scores, dict):
        errors.append("Missing 'scores' object.")
    else:
        for dim in ("novelty", "significance", "technical_feasibility", "risk_and_falsifiability", "resource_fit"):
            val = scores.get(dim)
            if not isinstance(val, (int, float)) or not (0.0 <= float(val) <= 5.0):
                errors.append(f"Score {dim!r} must be in [0, 5], got {val!r}.")
        w100 = scores.get("weighted_score_100")
        if not isinstance(w100, (int, float)) or not (0.0 <= float(w100) <= 100.0):
            errors.append(f"weighted_score_100 must be in [0, 100], got {w100!r}.")

    # Anti-overclaiming rule when corpus is incomplete or empty
    boundary = result.get("corpus_boundary")
    if isinstance(boundary, dict):
        completeness = boundary.get("corpus_completeness")
        if completeness != "comprehensive_verified":
            if isinstance(uncertainty, dict) and uncertainty.get("global_novelty_claimed") is True:
                errors.append("Epistemic violation: global_novelty_claimed=true under incomplete/unverified corpus.")
            if boundary.get("included_records", 0) == 0 and gate == "GO":
                errors.append("Decision gate violation: cannot emit 'GO' with 0 included prior-art records.")

    # Validate claim assessments & anchors
    claims = result.get("claim_assessments")
    if isinstance(claims, list):
        for idx, claim in enumerate(claims):
            if not isinstance(claim, dict):
                errors.append(f"claim_assessments[{idx}] must be an object.")
                continue
            cov = claim.get("coverage_status")
            if cov not in VALID_COVERAGE:
                errors.append(f"claim_assessments[{idx}] invalid coverage_status {cov!r}.")
            stmt = claim.get("statement", "")
            if isinstance(stmt, str) and contains_placeholder(stmt):
                errors.append(f"Placeholder token found in claim_assessments[{idx}].statement.")
            if cov in {"already_covered", "partially_covered"} and not claim.get("evidence_anchors"):
                errors.append(f"claim_assessments[{idx}] has coverage_status={cov!r} without evidence_anchors.")

    # Check Markdown report if present for placeholder contamination
    md_path = out_dir / "topic_assessment.md"
    if md_path.exists():
        md_txt, md_err = read_utf8_text(md_path)
        if md_err:
            errors.append(md_err)
        elif md_txt and contains_placeholder(md_txt):
            errors.append("Placeholder token detected in topic_assessment.md.")

    return {
        "ok": len(errors) == 0,
        "case_id": case_id,
        "status": status,
        "decision_gate": gate,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate output deliverables against contract and epistemic rules.")
    parser.add_argument("--out-dir", required=True, help="Output directory containing result.json")
    parser.add_argument("--case", default=None, help="Optional input case.json to cross-check case_id and output_contract")
    args = parser.parse_args(argv)

    report = validate_output_bundle(
        Path(args.out_dir),
        case_path=Path(args.case) if args.case else None,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
