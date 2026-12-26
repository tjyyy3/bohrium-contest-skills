"""Small local contract lint, never a result generator."""
import json
import math


def reject(value):
    raise ValueError("non-finite number " + value)


def dist(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate JSON key " + key)
        data[key] = value
    return data


def finite(s):
    value = float(s)
    return value if math.isfinite(value) else reject(s)


def parse(body):
    return json.loads(body, object_pairs_hook=dist, parse_constant=reject, parse_float=finite)


def load(path):
    return parse(path.read_text(encoding="utf-8-sig"))


def workorder(root):
    path = root / "case.json"
    if not path.is_file() or path.is_symlink():
        return {}
    info = load(path)
    if not isinstance(info, dict):
        raise ValueError("case.json must be an object")
    result = {}
    for obj in [info] + [info.get(k) for k in ("case", "workorder", "task", "metadata")]:
        if isinstance(obj, dict):
            for name in ("case_id", "output_contract"):
                if name in obj:
                    result.setdefault(name, obj[name])
    return result


TYPES = {"object": dict, "array": list, "string": str, "integer": int,
         "number": (int, float), "boolean": bool, "null": type(None)}
HINTS = {"type", "enum", "const", "minItems", "minLength", "description", "title",
         "additionalProperties", "items", "properties", "required", "required_fields",
         "fields", "name", "field", "path", "format", "schema", "result.json"}


def check(order, result):
    errors, manual = [], []

    def field(value, name, spec, prefix):
        part = prefix
        if not isinstance(name, str) or not name:
            manual.append(prefix + " unrecognized name")
            return
        if isinstance(value, dict) and name in value:
            visit(value[name], spec, prefix+"."+name)
            return
        for k in name.split("."):
            part += "." + k
            if not isinstance(value, dict) or k not in value:
                errors.append("missing " + part)
                return
            value = value[k]
        visit(value, spec, part)

    def fields(value, specs, prefix):
        if isinstance(specs, dict):
            for name, spec in specs.items():
                field(value, name, spec, prefix)
        elif isinstance(specs, list):
            for entry in specs:
                if isinstance(entry, str):
                    field(value, entry, {}, prefix)
                elif isinstance(entry, dict):
                    name = entry.get("field") or entry.get("name") or entry.get("path")
                    if name:
                        if entry.get("required") is not False or (isinstance(value, dict) and name in value):
                            field(value, name, entry, prefix)
                    else:
                        fields(value, entry, prefix)
                else:
                    manual.append(prefix + " unknown field definition")
        elif specs is not None and not isinstance(specs, bool):
            manual.append(prefix + " read field specification")

    def visit(value, spec, path):
        if isinstance(spec, str):
            if spec not in TYPES:
                if path == "$":
                    manual.append("read output_contract text")
                return
            spec = {"type": spec}
        if isinstance(spec, list):
            fields(value, spec, path)
            return
        if not isinstance(spec, dict) or not spec:
            return
        schema_keys = (set(spec) & HINTS) - {"name", "field", "path", "title", "description", "format"}
        # A flat workorder can itself require a field named "type".
        if not schema_keys or (schema_keys == {"type"} and path == "$" and
                               spec["type"] != "object" and isinstance(value, dict)):
            fields(value, spec, path)
            return
        for k in spec.keys() - HINTS:
            manual.append(path + " check " + k)
        if "format" in spec:
            manual.append(path + " check format")
        if "schema" in spec:
            visit(value, spec["schema"], path)
        if "result.json" in spec:
            visit(value, spec["result.json"], path)
        t = spec.get("type")
        if t:
            options = t if isinstance(t, list) else [t]
            if not all(isinstance(k, str) and k in TYPES for k in options):
                manual.append(path + " unknown type")
            elif not any(isinstance(value, TYPES[k]) and not (
                    k in ("integer", "number") and isinstance(value, bool)) for k in options):
                errors.append(path + " expected " + str(t))
                return
        if "enum" in spec and value not in spec["enum"]:
            errors.append(path + " enum")
        if "const" in spec and value != spec["const"]:
            errors.append(path + " const")
        if isinstance(value, str) and len(value) < spec.get("minLength", 0):
            errors.append(path + " too short")
        if isinstance(value, list):
            if len(value) < spec.get("minItems", 0):
                errors.append(path + " too few items")
            if "items" in spec:
                for n, v in enumerate(value):
                    visit(v, spec["items"], f"{path}[{n}]")
        for k in ("fields", "required_fields", "required"):
            if k in spec:
                fields(value, spec[k], path)
        props = spec.get("properties", {})
        if isinstance(value, dict) and isinstance(props, dict):
            for k in value.keys() & props.keys():
                visit(value[k], props[k], path+"."+k)
            if spec.get("additionalProperties") is False:
                for k in value.keys() - props.keys():
                    errors.append(path+"."+k+" undeclared")
            if props and not any(k in spec for k in ("required", "fields", "required_fields")):
                manual.extend(path+"."+k+" unspecified optionality" for k in props.keys() - value.keys())

    if not isinstance(result, dict):
        errors.append("result must be an object")
    elif "case_id" not in order:
        manual.append("no case_id found in case.json")
    elif type(result.get("case_id")) != type(order["case_id"]) or result.get("case_id") != order["case_id"]:
        errors.append("case_id mismatch")
    if order.get("output_contract"):
        visit(result, order["output_contract"], "$")
    else:
        manual.append("inspect workorder for output fields")
    return {"errors": sorted(set(errors)), "manual": sorted(set(manual))}
