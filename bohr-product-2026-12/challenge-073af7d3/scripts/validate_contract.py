#!/usr/bin/env python3
"""Strict output-contract and scientific provenance validator.

Supports arbitrary `output_contract` definitions:
  1. JSON Schema objects (`type`, `required`, `properties`, `items`, `enum`, `minItems`,
     `maxItems`, `minimum`, `maximum`, `minLength`, `additionalProperties`)
  2. Template-dict contracts (nested dicts/lists defining expected keys and value types)
  3. List-of-fields contracts (`["case_id", ...]` or `[{"name": "...", "type": "..."}]`)
  4. Default Harbor scientific Skill contract when `output_contract` is omitted

Also enforces:
  - Zero NaN / Inf / null values in deliverable outputs
  - Exact `case_id` match
  - Honest status calibration (rejects `completed` on empty corpus)
  - Citation grounding (every referenced `record_id` exists in `sources` / `evidence_matrix` / corpus)
  - Research gap provenance (every gap claim cites evidence AND explicit search scope)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import find_non_finite, read_json, write_json  # noqa: E402


DEFAULT_REQUIRED_FIELDS = [
    "case_id",
    "status",
    "sources",
    "uncertainty",
    "change_records",
    "research_product",
    "evidence_matrix",
]


def find_null_paths(obj: Any, path: str = "$") -> List[str]:
    """Locate any JSON null (Python None) values in a deliverable."""
    hits: List[str] = []
    if obj is None:
        hits.append(path)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(find_null_paths(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(find_null_paths(item, f"{path}[{idx}]"))
    return hits


def check_type_name(val: Any, expected: Any) -> bool:
    """Check Python value against JSON Schema type name(s)."""
    if isinstance(expected, list):
        return any(check_type_name(val, t) for t in expected)
    if expected == "object":
        return isinstance(val, dict)
    if expected == "array":
        return isinstance(val, list)
    if expected == "string":
        return isinstance(val, str)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "null":
        return val is None
    return True


def is_json_schema_contract(contract: Any) -> bool:
    """Heuristic distinguishing JSON Schema objects from template dicts."""
    if not isinstance(contract, dict):
        return False
    schema_keywords = {"properties", "required", "$schema", "additionalProperties"}
    if schema_keywords & set(contract.keys()):
        return True
    if contract.get("type") in ("object", "array", "string", "number", "integer", "boolean"):
        return True
    return False


def validate_against_json_schema(val: Any, schema: Dict[str, Any], path: str = "$") -> List[str]:
    """Validate value recursively against a JSON Schema subset."""
    errors: List[str] = []
    if "type" in schema and not check_type_name(val, schema["type"]):
        errors.append(f"{path}: expected type {schema['type']!r}, got {type(val).__name__}")
        return errors

    if "enum" in schema and val not in schema["enum"]:
        errors.append(f"{path}: value {val!r} not in enum {schema['enum']!r}")

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if "minimum" in schema and val < schema["minimum"]:
            errors.append(f"{path}: value {val} < minimum {schema['minimum']}")
        if "maximum" in schema and val > schema["maximum"]:
            errors.append(f"{path}: value {val} > maximum {schema['maximum']}")

    if isinstance(val, dict):
        for req_key in schema.get("required", []):
            if req_key not in val:
                errors.append(f"{path}.{req_key}: missing required field")
        props = schema.get("properties", {})
        for k, sub_schema in props.items():
            if k in val and isinstance(sub_schema, dict):
                errors.extend(validate_against_json_schema(val[k], sub_schema, f"{path}.{k}"))
        if schema.get("additionalProperties") is False and props:
            extra = set(val.keys()) - set(props.keys())
            for ek in sorted(extra):
                errors.append(f"{path}.{ek}: unexpected additional property")

    if isinstance(val, list):
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and len(val) < min_items:
            errors.append(f"{path}: expected at least {min_items} items, got {len(val)}")
        max_items = schema.get("maxItems")
        if isinstance(max_items, int) and len(val) > max_items:
            errors.append(f"{path}: expected at most {max_items} items, got {len(val)}")
        items_schema = schema.get("items")
        if isinstance(items_schema, dict):
            for idx, item in enumerate(val):
                errors.extend(validate_against_json_schema(item, items_schema, f"{path}[{idx}]"))

    if isinstance(val, str):
        min_len = schema.get("minLength")
        if isinstance(min_len, int) and len(val) < min_len:
            errors.append(f"{path}: string length {len(val)} < minLength {min_len}")

    return errors


def validate_against_template(val: Any, template: Any, path: str = "$") -> List[str]:
    """Validate value recursively against an example/template dict or list."""
    errors: List[str] = []
    if isinstance(template, dict):
        if not isinstance(val, dict):
            errors.append(f"{path}: expected dict per template, got {type(val).__name__}")
            return errors
        for k, sub_tpl in template.items():
            if k not in val:
                errors.append(f"{path}.{k}: missing template field")
            else:
                errors.extend(validate_against_template(val[k], sub_tpl, f"{path}.{k}"))
    elif isinstance(template, list):
        if not isinstance(val, list):
            errors.append(f"{path}: expected list per template, got {type(val).__name__}")
            return errors
        if template and val and isinstance(template[0], dict):
            for idx, item in enumerate(val):
                errors.extend(validate_against_template(item, template[0], f"{path}[{idx}]"))
    elif isinstance(template, bool):
        if not isinstance(val, bool):
            errors.append(f"{path}: expected bool per template, got {type(val).__name__}")
    elif isinstance(template, int):
        if not (isinstance(val, int) and not isinstance(val, bool)):
            errors.append(f"{path}: expected int per template, got {type(val).__name__}")
    elif isinstance(template, float):
        if not (isinstance(val, (int, float)) and not isinstance(val, bool)):
            errors.append(f"{path}: expected number per template, got {type(val).__name__}")
    elif isinstance(template, str):
        if not isinstance(val, str):
            errors.append(f"{path}: expected str per template, got {type(val).__name__}")
    return errors


def validate_against_field_list(val: Any, fields: List[Any]) -> List[str]:
    """Validate top-level dict against a list of field names or descriptors."""
    if not isinstance(val, dict):
        return [f"$: expected top-level object, got {type(val).__name__}"]
    errors: List[str] = []
    for item in fields:
        if isinstance(item, str):
            if item not in val:
                errors.append(f"$.{item}: missing required field")
        elif isinstance(item, dict):
            fname = item.get("name") or item.get("field")
            if not fname:
                continue
            is_req = item.get("required", True)
            if is_req and fname not in val:
                errors.append(f"$.{fname}: missing required field")
            elif fname in val and "type" in item and not check_type_name(val[fname], item["type"]):
                errors.append(f"$.{fname}: expected type {item['type']!r}, got {type(val[fname]).__name__}")
    return errors


def collect_referenced_record_ids(obj: Any, found: Optional[Set[str]] = None) -> Set[str]:
    """Collect all record_id citations inside analytical outputs."""
    if found is None:
        found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in (
                "evidence_record_ids",
                "supporting_record_ids",
                "contradicting_or_limiting_record_ids",
                "sample_record_ids",
                "cluster_a_record_ids",
                "cluster_b_record_ids",
                "record_ids",
            ) and isinstance(v, list):
                for rid in v:
                    if isinstance(rid, str) and rid.strip():
                        found.add(rid.strip())
            elif k == "record_id" and isinstance(v, str) and v.strip():
                found.add(v.strip())
            else:
                collect_referenced_record_ids(v, found)
    elif isinstance(obj, list):
        for item in obj:
            collect_referenced_record_ids(item, found)
    return found


def validate_result(
    result: Dict[str, Any],
    contract: Any = None,
    expected_case_id: Optional[str] = None,
    known_record_ids: Optional[Set[str]] = None,
    forbid_nulls: bool = True,
) -> Dict[str, Any]:
    """Validate result payload against contract, finiteness, nulls, honesty, and citation grounding."""
    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(result, dict):
        return {"valid": False, "errors": ["$: result payload must be a JSON object"], "warnings": []}

    # 1. Numeric finiteness
    non_finite = find_non_finite(result)
    for nf in non_finite:
        errors.append(f"non_finite_value:{nf}")

    # 2. Null check
    if forbid_nulls:
        nulls = find_null_paths(result)
        for np in nulls:
            errors.append(f"null_value_forbidden:{np}")

    # 3. Case ID match
    if expected_case_id and result.get("case_id") != expected_case_id:
        errors.append(f"$.case_id: expected {expected_case_id!r}, got {result.get('case_id')!r}")

    # 4. Honest status guard
    t_trends = result.get("temporal_trends")
    if not isinstance(t_trends, dict) and isinstance(result.get("research_product"), dict):
        t_trends = result["research_product"].get("temporal_trends")
    if isinstance(t_trends, dict):
        adequacy = t_trends.get("temporal_adequacy")
        if adequacy == "empty" and result.get("status") == "completed":
            errors.append("dishonest_status_on_empty_corpus:status_cannot_be_completed_when_temporal_adequacy_is_empty")

    # 5. Contract validation
    if contract is None:
        errors.extend(validate_against_field_list(result, DEFAULT_REQUIRED_FIELDS))
    elif is_json_schema_contract(contract):
        errors.extend(validate_against_json_schema(result, contract))
    elif isinstance(contract, dict):
        errors.extend(validate_against_template(result, contract))
    elif isinstance(contract, list):
        errors.extend(validate_against_field_list(result, contract))
    else:
        warnings.append(f"unrecognized_contract_shape:{type(contract).__name__};applied_default_checks")
        errors.extend(validate_against_field_list(result, DEFAULT_REQUIRED_FIELDS))

    # 6. Citation grounding check
    valid_ids: Set[str] = set(known_record_ids or set())
    for key in ("sources", "evidence_matrix"):
        src_val = result.get(key)
        if isinstance(src_val, list):
            for item in src_val:
                if isinstance(item, dict) and item.get("record_id"):
                    valid_ids.add(str(item["record_id"]).strip())

    analytical_view = {
        k: v for k, v in result.items() if k not in ("sources", "evidence_matrix", "change_records")
    }
    cited_ids = collect_referenced_record_ids(analytical_view)
    if valid_ids:
        orphans = sorted(cid for cid in cited_ids if cid not in valid_ids)
        if orphans:
            errors.append(f"orphan_record_id_citations:{orphans[:10]}")
    elif cited_ids:
        warnings.append("no_known_record_ids_available_to_verify_citations")

    # 7. Research gap provenance check
    gaps = None
    if isinstance(result.get("research_gaps"), list):
        gaps = result["research_gaps"]
    elif isinstance(result.get("research_product"), dict) and isinstance(result["research_product"].get("research_gaps"), list):
        gaps = result["research_product"]["research_gaps"]
    if gaps is not None:
        for idx, g in enumerate(gaps):
            if isinstance(g, dict):
                has_scope = bool(g.get("search_scope_checked"))
                has_ev = bool(g.get("evidence_record_ids") or g.get("evidence_refs"))
                if not (has_scope and has_ev):
                    errors.append(f"research_gaps[{idx}]: gap claim lacks search_scope_checked or evidence refs")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "cited_record_ids_count": len(cited_ids),
        "known_record_ids_count": len(valid_ids),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate result.json against arbitrary output_contract and provenance rules.")
    parser.add_argument("--result", type=Path, required=True, help="Path to result.json")
    parser.add_argument("--case", type=Path, help="Optional case.json containing output_contract and case_id")
    parser.add_argument("--contract", type=Path, help="Optional standalone contract JSON file")
    parser.add_argument("--corpus", type=Path, help="Optional normalized corpus JSON for citation verification")
    parser.add_argument("--allow-nulls", action="store_true", help="Do not fail on JSON null fields")
    parser.add_argument("--out", type=Path, help="Optional path to write validation report JSON")
    args = parser.parse_args()

    result = read_json(args.result)
    contract: Any = None
    expected_case_id: Optional[str] = None
    if args.case and args.case.exists():
        case_data = read_json(args.case)
        if isinstance(case_data, dict):
            contract = case_data.get("output_contract")
            expected_case_id = case_data.get("case_id") or case_data.get("id")
    if args.contract and args.contract.exists():
        contract = read_json(args.contract)

    known_ids: Set[str] = set()
    if args.corpus and args.corpus.exists():
        corpus = read_json(args.corpus)
        for rec in (corpus.get("records") or []) + (corpus.get("excluded_records") or []):
            if rec.get("record_id"):
                known_ids.add(str(rec["record_id"]))

    report = validate_result(
        result=result,
        contract=contract,
        expected_case_id=expected_case_id,
        known_record_ids=known_ids if known_ids else None,
        forbid_nulls=not args.allow_nulls,
    )
    if args.out:
        write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
