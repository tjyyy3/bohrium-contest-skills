"""Index original case fields or check the supported part of its output contract."""
import argparse
from itertools import islice
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import case_at, digest, dump, env_info, load, local, require


def index(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            if not path and k == "output_contract":
                continue
            key = k.replace("~", "~0").replace("/", "~1")
            yield from index(v, path + "/" + key)
    elif isinstance(x, list) and x:
        yield from index(x[0], path + "/0")
    else:
        yield path


def check(case, out):
    result = load(local(out, "result.json"))
    require(isinstance(result, dict), "result.json must be an object")
    errors, pending, checked = [], [], []
    if type(result.get("case_id")) is not type(case["case_id"]) or result["case_id"] != case["case_id"]:
        errors.append("wrong or missing case_id")

    def artifact(entry):
        if isinstance(entry, dict):
            entry = entry.get("path", entry.get("filename"))
        if not isinstance(entry, str):
            pending.append("file declaration")
            return
        name = entry.removeprefix("/app/output/")
        try:
            require(local(out, name).stat().st_size > 0, "empty file")
            checked.append("file " + name)
        except (ValueError, OSError):
            errors.append("missing, empty or unsafe file: " + name)

    def fields(obj, names, path):
        if not isinstance(obj, dict) or not isinstance(names, (list, dict)):
            pending.append(path + " field declaration")
            return
        for field in names:
            if isinstance(field, dict):
                field = field.get("name")
            if not isinstance(field, str):
                pending.append(path + " unnamed field")
            elif field not in obj:
                errors.append(f"{path}/{field} missing")
            else:
                checked.append(f"{path}/{field}")
                if obj[field] is None or obj[field] == "":
                    pending.append(f"{path}/{field} empty value")

    types = {"object": (dict,), "array": (list,), "string": (str,), "boolean": (bool,),
             "integer": (int,), "number": (int, Decimal), "null": (type(None),)}

    def schema(obj, spec, path):
        if not isinstance(spec, dict):
            pending.append(path + " declaration")
            return
        kind = spec.get("type")
        if kind is not None:
            if not isinstance(kind, str) or kind not in types:
                pending.append(path + " type")
            elif type(obj) not in types[kind]:
                errors.append(path + " expected " + kind)
                return
        if "enum" in spec:
            choices = spec["enum"]
            if not isinstance(choices, list) or isinstance(obj, (dict, list)):
                pending.append(path + " complex enum")
            elif not any(obj == x and isinstance(obj, bool) == isinstance(x, bool) for x in choices):
                errors.append(path + " outside enum")
        if "required" in spec:
            fields(obj, spec["required"], path)
        if isinstance(obj, dict) and "properties" in spec:
            properties = spec["properties"]
            for name, sub in properties.items():
                if name in obj:
                    schema(obj[name], sub, path + "/" + name)
            if spec.get("additionalProperties") is False:
                for extra in obj.keys() - properties.keys():
                    errors.append(path + " unexpected " + extra)
        if isinstance(obj, list):
            if len(obj) < spec.get("minItems", 0):
                errors.append(path + " too few items")
            if "items" in spec:
                for i, item in enumerate(obj):
                    schema(item, spec["items"], f"{path}/{i}")
        known = {"type", "enum", "required", "properties", "minItems", "items", "description", "title"}
        if isinstance(obj, dict) and "properties" in spec and type(spec.get("additionalProperties")) is bool:
            known.add("additionalProperties")
        pending.extend(path + " rule " + k for k in spec.keys() - known)

    def contract(spec):
        if isinstance(spec, list):
            if "result.json" in spec or "/app/output/result.json" in spec:
                for entry in spec:
                    artifact(entry)
            else:
                fields(result, spec, "result")
        elif not isinstance(spec, dict) or not spec:
            pending.append("read original output requirements manually")
        else:
            remaining = dict(spec)
            for key in ("result.json", "result_json", "result_schema", "schema"):
                if key in remaining:
                    contract(remaining.pop(key))
            for key in ("required_fields", "required_result_fields", "required_keys", "fields"):
                if key in remaining:
                    fields(result, remaining.pop(key), "result")
            for key in ("files", "required_files", "deliverables"):
                if key in remaining:
                    entries = remaining.pop(key)
                    if isinstance(entries, (dict, list)):
                        for entry in entries:
                            artifact(entry)
                    else:
                        pending.append(key)
            if {"properties", "type", "required"} & remaining.keys():
                schema(result, remaining, "result")
            else:
                pending.extend("interpret contract key " + k for k in remaining)

    contract(case.get("output_contract"))
    if not checked:
        pending.append("no explicit field or file list verified")
    return {"case_id": case["case_id"], "checked": checked, "errors": errors,
            "manual": sorted(set(pending)), "scope": "Structure only. Review evidence and task.md separately."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--check", type=Path, metavar="OUTPUT")
    parser.add_argument("--sources", nargs="*", default=[], metavar="RELATIVE_FILE")
    a = parser.parse_args()
    try:
        case = case_at(a.input)
        local(a.input, "task.md")
        if a.check:
            result = check(case, a.check)
            print(dump(result))
            return 2 if result["errors"] else 1 if result["manual"] else 0
        result = {"case_id": case["case_id"], "keys": list(case),
                  "example_pointers_first_item_only": list(islice(index(case), 100)),
                  "output_contract": case.get("output_contract", "not supplied"),
                  "environment": env_info(), "sha256": {
                      k: digest(local(a.input, k)) for k in ("case.json", "task.md", *a.sources)}}
        print(dump(result))
    except (ValueError, TypeError, OSError, AttributeError, KeyError) as e:
        parser.exit(2, f"check stopped: {e}\n")


if __name__ == "__main__":
    sys.exit(main())
