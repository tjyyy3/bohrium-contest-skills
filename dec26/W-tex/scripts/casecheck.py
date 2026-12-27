"""List case-specific output fields and check a real result. No manuscript execution."""
import argparse
import json
from pathlib import Path
import sys

TYPES = {"object": dict, "array": list, "string": str, "number": (int, float),
         "integer": int, "boolean": bool, "null": type(None)}


def pairs(items):
    data = {}
    for name, value in items:
        if name in data:
            raise ValueError(f"Duplicate JSON key: {name}")
        data[name] = value
    return data


def invalid(value):
    raise ValueError(f"Non-finite JSON value: {value}")


def load(path):
    with path.open(encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=pairs, parse_constant=invalid)


def fields(contract):
    """Common top-level forms only. Never parse arbitrary prose into requirements."""
    if isinstance(contract, list):
        output = {}
        for item in contract:
            if isinstance(item, str):
                name, definition = item, {}
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                definition = item
            else:
                raise ValueError("Inspect the field list manually")
            if not isinstance(name, str) or not name or name in output:
                raise ValueError("Missing or duplicate field name")
            output[name] = definition
        return output
    if not isinstance(contract, dict):
        raise ValueError("Read free-text output requirements manually")
    for wrapper in ["properties", "fields", "required_fields", "output_fields"]:
        if isinstance(contract.get(wrapper), (dict, list)):
            contents = contract[wrapper]
            output = dict(contents) if isinstance(contents, dict) else fields(contents)
            if isinstance(contract.get("required"), list):
                for key in fields(contract["required"]):
                    output.setdefault(key, {})
            return output
    if isinstance(contract.get("required"), list):
        return fields(contract["required"])
    if isinstance(contract.get("schema"), dict):
        return fields(contract["schema"])
    if any(k in contract for k in ("$ref", "$schema", "oneOf", "allOf", "anyOf", "items")):
        raise ValueError("Complex schema, verify manually")
    return contract


def check_type(value, spec, path, errors):
    if not isinstance(spec, dict):
        return
    expected = spec.get("type")
    if isinstance(expected, str) and expected in TYPES:
        if not isinstance(value, TYPES[expected]) or (isinstance(value, bool) and expected in {"number", "integer"}):
            errors.append(f"{path}: expected {expected}")
            return
    if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
        errors.append(f"{path}: value outside enum")
    if isinstance(value, dict):
        children = spec.get("properties", {})
        for key in spec.get("required", []) if isinstance(spec.get("required"), list) else []:
            if key not in value:
                errors.append(f"{path}.{key}: missing")
        if isinstance(children, dict):
            for key in children.keys() & value.keys():
                check_type(value[key], children[key], f"{path}.{key}", errors)
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        for index, child in enumerate(value):
            check_type(child, spec["items"], f"{path}[{index}]", errors)


def checklist(case, result=None):
    if not isinstance(case, dict) or "case_id" not in case or case["case_id"] in ("", None):
        raise ValueError("Read the original case_id before creating a result")
    required = fields(case.get("output_contract"))
    if not required:
        raise ValueError("No output fields recognized, review the original contract")
    issues = []
    if result is not None:
        if not isinstance(result, dict):
            raise ValueError("Expected a result object")
        if type(result.get("case_id")) is not type(case["case_id"]) or result.get("case_id") != case["case_id"]:
            issues.append("case_id: mismatched or missing")
        for key, definition in required.items():
            if key not in result:
                issues.append(f"{key}: missing")
            else:
                check_type(result[key], definition, key, issues)
    return {"case_id": case["case_id"], "fields": list(required), "checked_result": result is not None,
            "issues": issues, "scope": "Field coverage and simple types only. Review original constraints and evidence."}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case", type=Path)
    ap.add_argument("result", type=Path, nargs="?")
    args = ap.parse_args()
    try:
        result = load(args.result) if args.result else None
        if args.result and result is None:
            raise ValueError("Empty result object")
        data = checklist(load(args.case), result)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 1 if data["issues"] else 0
    except (ValueError, OSError, TypeError, KeyError) as error:
        print(f"Manual contract review required: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
