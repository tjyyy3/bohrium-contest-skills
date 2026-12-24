#!/usr/bin/env python3
"""Strict dynamic output-contract, citation-grounding, and epistemic-hygiene validator."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    check_finite,
    contains_live_web_claim,
    contains_placeholder,
    parse_output_contract,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
)

VALID_STATUSES = {"complete", "partial", "insufficient_evidence", "failed"}
VALID_GATES = {"GO", "CONDITIONAL_GO", "REFRAME_NEEDED", "NO_GO", "INSUFFICIENT_EVIDENCE"}
VALID_COVERAGE = {"novel_gap", "partially_covered", "already_covered", "unverifiable_due_to_corpus_gap"}


def _matches_schema_type(val: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(val, str)
    if expected == "array":
        return isinstance(val, list)
    if expected == "object":
        return isinstance(val, dict)
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    return True


def _get_nested(obj: Any, dot_path: str) -> tuple[bool, Any]:
    cur = obj
    for part in dot_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _scan_text_hygiene(obj: Any, loc: str, placeholder_hits: List[str], web_hits: List[str]) -> None:
    if isinstance(obj, str):
        if contains_live_web_claim(obj):
            web_hits.append(loc)
        if contains_placeholder(obj):
            placeholder_hits.append(loc)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            # Skip raw external source title/quote text for placeholder words if they happen to appear in source papers
            if k in {"quote_snippet", "abstract_or_text", "full_text"}:
                continue
            _scan_text_hygiene(v, f"{loc}.{k}", placeholder_hits, web_hits)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_text_hygiene(item, f"{loc}[{idx}]", placeholder_hits, web_hits)


def validate_output_bundle(out_dir: Path, case_path: Optional[Path] = None) -> Dict[str, Any]:
    """Validate result.json, dynamic output_contract, citations, finite numbers, and epistemic rules."""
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
    parsed_contract: Dict[str, Any] = {
        "mode": "none",
        "required_fields": [],
        "nested_required": {},
        "property_types": {},
        "file_deliverables": {},
    }
    if case_path is not None and case_path.exists():
        raw_case, case_err = read_json_file(case_path)
        if case_err or not isinstance(raw_case, dict):
            errors.append(f"Cannot validate against case file: {case_err or 'root is not dict'}")
        else:
            expected_case_id, _ = resolve_case_contract(raw_case)
            parsed_contract = parse_output_contract(raw_case)

    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("result.json missing non-empty string 'case_id'.")
    elif expected_case_id and case_id != expected_case_id:
        errors.append(f"case_id mismatch: got {case_id!r}, expected {expected_case_id!r}.")

    status = result.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}.")

    # Verify dynamic output_contract: required top-level fields, nested required fields, types, and deliverable files
    delivered = result.get("delivered_files") if isinstance(result.get("delivered_files"), dict) else {}
    prop_types = parsed_contract.get("property_types") or {}

    if status != "failed":
        for req_field in parsed_contract.get("required_fields", []):
            if req_field not in result:
                errors.append(f"Missing output_contract required field {req_field!r} in result.json.")
            elif req_field in prop_types and not _matches_schema_type(result[req_field], prop_types[req_field]):
                errors.append(
                    f"output_contract type mismatch for {req_field!r}: expected {prop_types[req_field]!r}, got {type(result[req_field]).__name__}."
                )

        for parent_path, child_keys in (parsed_contract.get("nested_required") or {}).items():
            ok_parent, parent_val = _get_nested(result, parent_path)
            if not ok_parent or not isinstance(parent_val, dict):
                errors.append(f"Missing nested output_contract object {parent_path!r} in result.json.")
                continue
            for ck in child_keys:
                dot = f"{parent_path}.{ck}"
                if ck not in parent_val:
                    errors.append(f"Missing nested output_contract required field {dot!r} in result.json.")
                elif dot in prop_types and not _matches_schema_type(parent_val[ck], prop_types[dot]):
                    errors.append(
                        f"output_contract type mismatch for {dot!r}: expected {prop_types[dot]!r}, got {type(parent_val[ck]).__name__}."
                    )

        for key, rel_file in (parsed_contract.get("file_deliverables") or {}).items():
            if key not in result and key not in delivered:
                errors.append(f"Missing output_contract deliverable entry {key!r} in result.json.")
            target = out_dir / rel_file
            if not target.exists():
                errors.append(f"Missing deliverable file {target} required by output_contract[{key!r}].")
            elif target.stat().st_size == 0:
                errors.append(f"Deliverable file {target} is empty.")
            elif target.suffix.lower() == ".json":
                _, j_err = read_json_file(target)
                if j_err:
                    errors.append(f"Invalid JSON deliverable {target}: {j_err}")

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

    # If failed, ensure gate_reasons explains why cleanly
    if status == "failed":
        if not result.get("gate_reasons"):
            errors.append("Failed result must document failure reasons in 'gate_reasons'.")
        return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}

    gate = result.get("decision_gate")
    if gate not in VALID_GATES:
        errors.append(f"Invalid decision_gate {gate!r}; expected one of {sorted(VALID_GATES)}.")

    scores = result.get("scores")
    w100_val: Optional[float] = None
    if not isinstance(scores, dict):
        errors.append("Missing 'scores' object.")
    else:
        for dim in ("novelty", "significance", "technical_feasibility", "risk_and_falsifiability", "resource_fit"):
            val = scores.get(dim)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not (0.0 <= float(val) <= 5.0):
                errors.append(f"Score {dim!r} must be in [0, 5], got {val!r}.")
        w100 = scores.get("weighted_score_100")
        if not isinstance(w100, (int, float)) or isinstance(w100, bool) or not (0.0 <= float(w100) <= 100.0):
            errors.append(f"weighted_score_100 must be in [0, 100], got {w100!r}.")
        else:
            w100_val = float(w100)

    # Anti-overclaiming & GO gate integrity checks
    boundary = result.get("corpus_boundary")
    if isinstance(boundary, dict):
        completeness = boundary.get("corpus_completeness")
        if completeness != "comprehensive_verified":
            if isinstance(uncertainty, dict) and uncertainty.get("global_novelty_claimed") is True:
                errors.append("Epistemic violation: global_novelty_claimed=true under incomplete/unverified corpus.")
            if boundary.get("included_records", 0) == 0 and gate == "GO":
                errors.append("Decision gate violation: cannot emit 'GO' with 0 included prior-art records.")
            elif gate == "GO":
                errors.append("Decision gate violation: cannot emit 'GO' when corpus_completeness != 'comprehensive_verified'.")

    feas = result.get("feasibility_audit")
    if gate == "GO":
        if w100_val is not None and w100_val < 75.0:
            errors.append(f"Decision gate violation: cannot emit 'GO' with weighted_score_100={w100_val} < 75.0.")
        if isinstance(feas, dict) and feas.get("blockers_count", 0) > 0:
            errors.append("Decision gate violation: cannot emit 'GO' when feasibility blockers exist.")

    # Build verified source_id registry to catch fabricated / dangling citations
    known_source_ids: Set[str] = set()
    sources_list = result.get("sources")
    if isinstance(sources_list, list):
        for s in sources_list:
            if isinstance(s, dict) and isinstance(s.get("source_id"), str) and s["source_id"].strip():
                known_source_ids.add(s["source_id"].strip())

    # Validate claim assessments, anchors, and citation grounding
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
            anchors = claim.get("evidence_anchors") or []
            if cov in {"already_covered", "partially_covered"} and not anchors:
                errors.append(f"claim_assessments[{idx}] has coverage_status={cov!r} without evidence_anchors.")
            if isinstance(anchors, list):
                for a_idx, anc in enumerate(anchors):
                    if not isinstance(anc, dict):
                        errors.append(f"claim_assessments[{idx}].evidence_anchors[{a_idx}] must be an object.")
                        continue
                    sid = anc.get("source_id")
                    loc = anc.get("locator")
                    if not isinstance(sid, str) or not sid.strip():
                        errors.append(f"claim_assessments[{idx}].evidence_anchors[{a_idx}] missing source_id.")
                    elif known_source_ids and sid.strip() not in known_source_ids:
                        errors.append(
                            f"Fabricated/dangling citation: claim_assessments[{idx}] cites source_id={sid!r} not present in sources[]."
                        )
                    if not isinstance(loc, str) or not loc.strip():
                        errors.append(f"claim_assessments[{idx}].evidence_anchors[{a_idx}] missing locator.")

    # Validate conflicting_evidence citations exist in sources[]
    conflicts = result.get("conflicting_evidence")
    if isinstance(conflicts, list):
        for idx, ce in enumerate(conflicts):
            if isinstance(ce, dict):
                sid = ce.get("source_id")
                if isinstance(sid, str) and sid.strip() and known_source_ids and sid.strip() not in known_source_ids:
                    errors.append(
                        f"Fabricated/dangling citation: conflicting_evidence[{idx}] cites source_id={sid!r} not present in sources[]."
                    )

    # Scan JSON and Markdown report for placeholders and fabricated live-web claims
    placeholder_hits: List[str] = []
    web_hits: List[str] = []
    _scan_text_hygiene(result, "result", placeholder_hits, web_hits)
    for loc in placeholder_hits[:5]:
        errors.append(f"Placeholder token detected at {loc}.")
    for loc in web_hits[:5]:
        errors.append(f"Fabricated live-web browsing claim detected at {loc}.")

    md_path = out_dir / "topic_assessment.md"
    if md_path.exists():
        md_txt, md_err = read_utf8_text(md_path)
        if md_err:
            errors.append(md_err)
        elif md_txt:
            if contains_placeholder(md_txt):
                errors.append("Placeholder token detected in topic_assessment.md.")
            if contains_live_web_claim(md_txt):
                errors.append("Fabricated live-web browsing claim detected in topic_assessment.md.")

    return {
        "ok": len(errors) == 0,
        "case_id": case_id,
        "status": status,
        "decision_gate": gate,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: Optional[List[str]] = None) -> int:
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
