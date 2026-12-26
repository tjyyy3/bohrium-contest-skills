"""Check a finished result against common literal case contracts, without modifying it."""
import argparse
import re
import sys
from pathlib import Path
from evidence import bind, encode, extract, load


def accepts(value, kind):
    if isinstance(kind, list):
        return any(accepts(value, k) for k in kind)
    types = {"object": (dict,), "array": (list,), "boolean": (bool,), "number": (int, float),
             "string": (str,), "integer": (int,), "null": (type(None),)}
    return kind not in types or type(value) in types[kind]


def check(root, dest):
    case = load((root / "case.json").read_text("utf-8-sig"))
    obj = load((dest / "result.json").read_text("utf-8-sig"))
    if not isinstance(obj, dict) or not isinstance(case, dict):
        raise ValueError("expected objects for case and result")
    errors, manual, tested = [], [], []
    if "case_id" not in case:
        manual.append("no top-level case_id in case; check original identity manually")
    if "case_id" not in obj or ("case_id" in case and
          (case["case_id"] != obj["case_id"] or type(case["case_id"]) is not type(obj["case_id"]))):
        errors.append("case_id absent or changed")
    for k in ("status", "sources", "uncertainty", "change_records"):
        if k not in obj:
            manual.append(f"locate {k} under the case's own field names")

    def filename(name):
        return isinstance(name, str) and bool(re.fullmatch(
            r"[^<>\r\n]+\.(json|jsonl|csv|tsv|md|txt|bib|svg|png|pdf|docx|xlsx|pptx|drawio)", name, re.I))

    def file_check(name, rule=None):
        if not isinstance(name, str):
            manual.append("inspect file descriptor")
            return
        path = dest / name.removeprefix("/app/output/")
        if dest.resolve() not in path.resolve().parents or not path.is_file() or not path.stat().st_size:
            errors.append("missing, outside output or empty: " + name)
            return
        tested.append(name)
        if path.resolve() == (dest / "result.json").resolve() and isinstance(rule, (dict, list)):
            schema(obj, rule, "$")
        elif rule:
            manual.append(f"inspect contents of {name}")

    def file_collection(data):
        if isinstance(data, dict):
            if any(k in data for k in ("path", "filename", "name")):
                data = [data]
            else:
                for name, rule in data.items():
                    if isinstance(rule, dict) and rule.get("required") is False:
                        continue
                    if filename(name):
                        file_check(name, rule)
                    elif filename(rule):
                        file_check(rule)
                    else:
                        manual.append("inspect file declaration " + str(name))
                return
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict):
                if item.get("required") is False:
                    continue
                name = item.get("path", item.get("filename", item.get("name")))
                if isinstance(name, str):
                    file_check(name, {k:v for k,v in item.items() if k not in ("path", "filename", "name")})
                else:
                    manual.append("inspect unnamed output")
            elif filename(item):
                file_check(item)
            else:
                manual.append(f"inspect file requirement {item!r}")


    def field(value, key, where):
        if not isinstance(key, str):
            manual.append(f"{where} inspect non-string key")
            return
        if isinstance(value, dict) and key in value:
            tested.append(where + "." + key)
            return
        here = value
        for part in key.split("."):
            if not isinstance(here, dict) or part not in here:
                errors.append(where + "." + key + " missing")
                return
            here = here[part]
        tested.append(where + "." + key)

    def descriptors(value, data, where):
        if isinstance(data, dict):
            data = [{"name": key, **(info if isinstance(info, dict) else {})} for key, info in data.items()]
        if not isinstance(data, list):
            manual.append(f"{where} read required fields in prose")
            return
        for item in data:
            if where == "$" and filename(item) and item not in value:
                file_check(item)
            elif isinstance(item, str):
                field(value, item, where)
            elif isinstance(item, dict):
                key = item.get("name", item.get("field", item.get("key")))
                if where == "$" and ("filename" in item or "path" in item or filename(key)):
                    file_collection(item)
                    continue
                if item.get("required", True) is not False:
                    field(value, key, where)
                if isinstance(value, dict) and isinstance(key, str) and key in value:
                    schema(value[key], item, where+"."+key)
            else:
                manual.append(f"{where} inspect field descriptor")

    def schema(value, spec, where):
        if isinstance(spec, list):
            descriptors(value, spec, where)
            return
        if not isinstance(spec, dict):
            manual.append(f"{where} inspect non-schema specification")
            return
        known = {"title", "description", "name", "field", "key", "default", "examples", "$schema",
                 "required", "properties", "additionalProperties", "enum", "const", "type", "items",
                 "minItems", "maxItems", "minLength", "maxLength", "required_fields", "fields",
                 "required_files", "files", "outputs", "result.json", "result_json", "result_schema", "json_schema"}
        if where == "$":
            aliases = {"text":"string", "int":"integer", "list":"array", "dict":"object", "bool":"boolean"}
            kinds = {"object","string","boolean","integer","array","number"}
            if spec and not spec.keys() & known and all(isinstance(k, str) and not filename(k)
                    and isinstance(v, str) and aliases.get(v, v) in kinds for k,v in spec.items()):
                for k, ty in spec.items():
                    field(value, k, where)
                    if k in value:
                        schema(value[k], {"type":aliases.get(ty, ty)}, where+"."+k)
                return
        other = set(spec) - known
        if where == "$":
            for key in sorted(other):
                if filename(key):
                    file_check(key, spec[key])
                    other.remove(key)
        if other:
            manual.append(f"{where} verify other keys or constraints: {sorted(other)}")
        kind = spec.get("type")
        if kind and not isinstance(kind, (str, list)):
            manual.append(f"{where} check type")
        elif kind and not accepts(value, kind):
            errors.append(f"{where} expected {kind}")
            return
        if "enum" in spec and value not in spec["enum"]:
            errors.append(f"{where} violates enum")
        if "const" in spec and value != spec["const"]:
            errors.append(f"{where} violates const")
        for key in ("minItems", "maxItems", "minLength", "maxLength"):
            if key in spec and isinstance(value, (list, str)):
                size, target = len(value), spec[key]
                if size < target and key.startswith("min") or size > target and key.startswith("max"):
                    errors.append(f"{where} violates {key} {target}")
        if isinstance(value, list) and "items" in spec:
            for n, item in enumerate(value):
                schema(item, spec["items"], f"{where}[{n}]")
        if not isinstance(value, dict):
            return
        for key in ("required", "required_fields", "fields"):
            if key in spec and type(spec[key]) is not bool:
                descriptors(value, spec[key], where)
        props = spec.get("properties", {})
        if isinstance(props, dict):
            for prop, rule in props.items():
                if prop in value:
                    schema(value[prop], rule, where+"."+prop)
            if spec.get("additionalProperties") is False:
                extra = value.keys() - props.keys()
                if extra:
                    errors.append(f"{where} unexpected fields: {sorted(extra)}")
        for key in ("result.json", "result_json", "result_schema", "json_schema"):
            if key in spec:
                schema(value, spec[key], where)
        for key in ("required_files", "files", "outputs"):
            if key in spec:
                file_collection(spec[key])

    contract = case.get("output_contract")
    if contract:
        schema(obj, contract, "$")
    else:
        manual.append("inspect task and any nested contract; no top-level output_contract")
    # Reopen cited files only for the native {file, locator, span, unit, quote} format.
    cache, count = {}, 0
    sources = obj.get("sources")
    if isinstance(sources, dict):
        for k, ref in sources.items():
            if not isinstance(ref, dict) or not {"file","locator","span","unit","quote"} <= ref.keys():
                continue
            name = ref["file"]
            try:
                path = (root / name).resolve()
                if root.resolve() not in path.parents:
                    raise ValueError("outside input")
                if name not in cache:
                    cache[name] = dict(extract(path, path.read_bytes(), manual.append))
                loc = ref["locator"]
                if isinstance(loc, str) and loc.startswith("L") and "#" not in loc:
                    loc = "text"
                unit = [name, loc, cache[name][loc]]
                back = bind({"1": unit}, [1, ref["quote"]])
                if any(back[f] != ref[f] for f in ("span", "locator", "quote")):
                    raise ValueError("span or text changed")
                count += 1
            except (ValueError, OSError, KeyError, TypeError) as e:
                errors.append(f"source {k}: {e}")
    if not count:
        manual.append("no native anchors checked; verify sources separately")
    manual.extend(obj.get("review_flags", []) if isinstance(obj.get("review_flags"), list) else [])
    return dict(errors=errors, required_checks=len(set(tested)), verified_excerpts=count,
                manual=manual[:30], manual_count=len(manual),
                scope="Structural subset only. Reconcile instructions, source identity, meaning, omissions and files.")


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = check(args.input, args.output)
    print(encode(result))
    return int(bool(result["errors"]))


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        sys.exit(str(e))
