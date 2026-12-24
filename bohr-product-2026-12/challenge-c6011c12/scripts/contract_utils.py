#!/usr/bin/env python3
"""Dynamic output_contract parser, semantic binder, and schema/type validator.

Pure Python standard library. Shared between scripts/series_style.py and validate_output.py.
"""
import sys

sys.dont_write_bytecode = True


def _normalize_type_name(t):
    if isinstance(t, list):
        non_null = [str(x).lower() for x in t if str(x).lower() != "null"]
        return non_null[0] if non_null else "null"
    if isinstance(t, str) and t.strip():
        low = t.strip().lower()
        aliases = {
            "str": "string",
            "text": "string",
            "int": "integer",
            "float": "number",
            "bool": "boolean",
            "list": "array",
            "dict": "object",
            "map": "object",
        }
        return aliases.get(low, low)
    return None


def parse_output_contract(contract):
    """Parse any Harbor output_contract representation into normalized field descriptors.

    Supported shapes:
      - JSON Schema: {"type": "object", "required": [...], "properties": {"k": {"type": ...}}}
      - Wrapped: {"fields": [...]} / {"fields": {...}} / {"result_json": {...}}
      - Split lists: {"required_fields": [...], "optional_fields": [...]}
      - Flat dict: {"field_a": "array", "field_b": {"type": "object", "required": true}}
      - List of field names or descriptors: ["a", {"name": "b", "type": "string", "required": true}]
      - Single string field name.
    """
    if not contract:
        return []

    if isinstance(contract, str):
        return [{"name": contract, "required": True, "type": None, "enum": None, "description": None}]

    if isinstance(contract, list):
        out = []
        seen = set()
        for item in contract:
            if isinstance(item, str) and item.strip():
                name = item.strip()
                if name not in seen:
                    seen.add(name)
                    out.append({"name": name, "required": True, "type": None, "enum": None, "description": None})
            elif isinstance(item, dict):
                name = None
                for key in ("name", "field", "key", "id"):
                    if isinstance(item.get(key), str) and item[key].strip():
                        name = item[key].strip()
                        break
                if name and name not in seen:
                    seen.add(name)
                    out.append({
                        "name": name,
                        "required": bool(item.get("required", True)),
                        "type": _normalize_type_name(item.get("type")),
                        "enum": item.get("enum") if isinstance(item.get("enum"), list) else None,
                        "description": item.get("description"),
                    })
        return out

    if isinstance(contract, dict):
        # Unwrap {"result_json": ...} or {"fields": ...}
        if "result_json" in contract and isinstance(contract["result_json"], (dict, list)):
            return parse_output_contract(contract["result_json"])
        if set(contract.keys()) <= {"fields", "description", "version"} and "fields" in contract:
            return parse_output_contract(contract["fields"])

        # JSON Schema format
        if isinstance(contract.get("properties"), dict):
            req_set = set(contract.get("required") or [])
            out = []
            for name, prop in contract["properties"].items():
                prop_d = prop if isinstance(prop, dict) else {}
                is_req = (name in req_set) if "required" in contract else bool(prop_d.get("required", True))
                out.append({
                    "name": str(name),
                    "required": is_req,
                    "type": _normalize_type_name(prop_d.get("type")),
                    "enum": prop_d.get("enum") if isinstance(prop_d.get("enum"), list) else None,
                    "description": prop_d.get("description"),
                })
            # Also include any required keys not explicitly listed in properties
            known = {f["name"] for f in out}
            for r in contract.get("required") or []:
                if isinstance(r, str) and r not in known:
                    out.append({"name": r, "required": True, "type": None, "enum": None, "description": None})
            return out

        # required_fields / optional_fields format
        if "required_fields" in contract or "optional_fields" in contract:
            out = []
            seen = set()
            for is_req, key in ((True, "required_fields"), (False, "optional_fields")):
                items = contract.get(key) or []
                for f in parse_output_contract(items):
                    if f["name"] not in seen:
                        seen.add(f["name"])
                        f["required"] = is_req
                        out.append(f)
            return out

        # Flat dict mapping field_name -> type_str | schema_dict | description
        out = []
        for name, val in contract.items():
            if isinstance(val, dict):
                out.append({
                    "name": str(name),
                    "required": bool(val.get("required", True)),
                    "type": _normalize_type_name(val.get("type")),
                    "enum": val.get("enum") if isinstance(val.get("enum"), list) else None,
                    "description": val.get("description"),
                })
            else:
                t = _normalize_type_name(val) if isinstance(val, str) and val.lower() in {
                    "string", "str", "integer", "int", "number", "float", "boolean", "bool",
                    "array", "list", "object", "dict", "null",
                } else None
                out.append({
                    "name": str(name),
                    "required": True,
                    "type": t,
                    "enum": None,
                    "description": str(val) if isinstance(val, str) and t is None else None,
                })
        return out

    return []


def matches_json_type(value, expected_type):
    if expected_type is None:
        return True
    if expected_type == "null":
        return value is None
    if value is None:
        return False
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return True


def _adapt_value(val, expected_type, field_name):
    """Safely adapt a known binding to the contract's expected JSON type without fabricating data."""
    if expected_type is None or matches_json_type(val, expected_type):
        return val, True
    if expected_type == "string":
        if isinstance(val, dict) and isinstance(val.get("path"), str):
            return val["path"], True
        if isinstance(val, (int, float, bool)):
            return str(val), True
    if expected_type == "array":
        if isinstance(val, dict):
            for k in ("entries", "assets", "figures", "items"):
                if isinstance(val.get(k), list):
                    return val[k], True
    if expected_type == "object":
        if isinstance(val, list):
            return {"items": val, "count": len(val)}, True
        if isinstance(val, str):
            return {"path": val}, True
    return val, False


def bind_output_contract(result, contract, bindings):
    """Populate output_contract fields into result using verified bindings; leave unknown fields null."""
    specs = parse_output_contract(contract)
    unbound_required = []
    unbound_optional = []
    type_mismatches = []

    for spec in specs:
        name = spec["name"]
        exp_type = spec["type"]
        if name in result and result[name] is not None:
            if not matches_json_type(result[name], exp_type):
                adapted, ok = _adapt_value(result[name], exp_type, name)
                if ok:
                    result[name] = adapted
                else:
                    type_mismatches.append({"field": name, "expected_type": exp_type, "actual": type(result[name]).__name__})
            continue
        if name in bindings and bindings[name] is not None:
            adapted, ok = _adapt_value(bindings[name], exp_type, name)
            if ok:
                result[name] = adapted
            else:
                result[name] = bindings[name]
                type_mismatches.append({"field": name, "expected_type": exp_type, "actual": type(bindings[name]).__name__})
        else:
            result[name] = None
            if spec["required"]:
                unbound_required.append(name)
            else:
                unbound_optional.append(name)

    return {
        "fields": specs,
        "unbound_required": unbound_required,
        "unbound_optional": unbound_optional,
        "type_mismatches": type_mismatches,
    }


def validate_contract_compliance(result, contract, allow_honest_partial_null=True):
    """Validate result.json against a parsed output_contract (presence, required, types, enums)."""
    specs = parse_output_contract(contract)
    errors = []
    warnings = []
    checked = []

    uncertainties = result.get("uncertainties") if isinstance(result.get("uncertainties"), list) else []
    declared_unbound = {
        u.get("field") for u in uncertainties
        if isinstance(u, dict) and u.get("kind") == "output_contract_field_unbound"
    }

    for spec in specs:
        name = spec["name"]
        checked.append(name)
        if name not in result:
            errors.append(f"output_contract field missing in result.json: {name}")
            continue
        val = result[name]
        if val is None:
            if spec["required"]:
                if allow_honest_partial_null and name in declared_unbound and result.get("status") in ("partial", "unable"):
                    warnings.append(f"output_contract required field honestly left null (unbound): {name}")
                else:
                    errors.append(f"output_contract required field is null without honest partial/unbound declaration: {name}")
            continue
        if spec["type"] and not matches_json_type(val, spec["type"]):
            errors.append(
                f"output_contract type mismatch for {name}: expected {spec['type']}, got {type(val).__name__}"
            )
        if spec["enum"] is not None and val not in spec["enum"]:
            errors.append(f"output_contract enum mismatch for {name}: {val!r} not in {spec['enum']!r}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "checked_fields": checked,
    }
