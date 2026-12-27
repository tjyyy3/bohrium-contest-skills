"""Small structural checker, not a complete schema interpreter."""
import math
import re

TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "number": lambda v: type(v) in (int, float),
    "integer": lambda v: type(v) is int,
    "null": lambda v: v is None,
}
ALIASES = {"list":"array","dict":"object","int":"integer","float":"number",
           "str":"string","bool":"boolean","text":"string"}
MODIFIERS = {"type","description","enum","const","minItems","maxItems","minimum","maximum",
             "minLength","title","example","examples","default","format","$schema","$id",
             "nullable","additionalProperties","uniqueItems","$defs"}
STRUCTURE = {"schema","json_schema","result_schema","properties","fields","required",
             "required_fields","optional_fields","items"}
FIELD = re.compile(r"^[\w-]+(?:\[\])?(?:\.[\w-]+(?:\[\])?)*$")


def inspect_result(case_id, contract, result):
    errors, manual = [], []

    def warn(s):
        if s not in manual:
            manual.append(s)

    def scan(v, path):
        if isinstance(v, float) and not math.isfinite(v):
            errors.append(path+" non-finite number")
        if isinstance(v, dict):
            for key, value in v.items():
                scan(value, f"{path}.{key}")
        if isinstance(v, list):
            for i, value in enumerate(v):
                scan(value, f"{path}[{i}]")

    def field(value, key, spec, path, required=True):
        if not isinstance(key, str):
            warn(path + " inspect non-string field descriptor")
            return
        if isinstance(value, dict) and key in value and "." not in key and "[]" not in key:
            visit(value[key], spec, f"{path}.{key}")
            return
        head, _, tail = key.partition(".")
        arr = head.endswith("[]")
        head = head[:-2] if arr else head
        if not isinstance(value, dict) or head not in value:
            if required:
                errors.append(f"{path}.{head} missing")
            return
        obj, loc = value[head], f"{path}.{head}"
        if arr:
            if not isinstance(obj, list):
                errors.append(loc+" expected array")
                return
            for i, item in enumerate(obj):
                if tail:
                    field(item, tail, spec, f"{loc}[{i}]", required)
                else:
                    visit(item, spec, f"{loc}[{i}]")
        elif tail:
            field(obj, tail, spec, loc, required)
        else:
            visit(obj, spec, loc)

    def fields(value, entries, path, req=True):
        if isinstance(entries, dict):
            for key, spec in entries.items():
                needed = spec.get("required", req) if isinstance(spec, dict) else req
                field(value, key, spec, path, needed is not False)
        elif isinstance(entries, list):
            for item in entries:
                if isinstance(item, str) and FIELD.fullmatch(item):
                    field(value, item, None, path, req)
                elif isinstance(item, dict):
                    k = next((x for x in ("name","field","key","path","field_name")
                              if isinstance(item.get(x), str)), None)
                    if k:
                        spec = {a:b for a,b in item.items() if a != k}
                        field(value, item[k], spec, path,
                              req and item.get("required") is not False)
                    else:
                        fields(value, item, path, req)
                else:
                    warn(path + " inspect free-form field list")
        elif not isinstance(entries, bool):
            warn(path + " inspect field description")

    def visit(value, spec, path, root=False):
        if spec is None:
            return
        if isinstance(spec, list):
            if not root and isinstance(value, list) and len(spec) == 1 and isinstance(spec[0], dict):
                for i, item in enumerate(value):
                    visit(item, spec[0], f"{path}[{i}]")
            else:
                fields(value, spec, path)
            return
        if isinstance(spec, str):
            kind = ALIASES.get(spec.lower(), spec.lower())
            if kind in TYPES:
                spec = {"type":kind}
            else:
                warn("Inspect prose, format and semantic requirements in original contract")
                return
        if not isinstance(spec, dict):
            warn(path + " inspect schema manually")
            return
        kinds = spec.get("type", [])
        if isinstance(kinds, str):
            kinds = [kinds]
        if not isinstance(kinds, list):
            warn(path+" inspect nonstandard type")
            kinds = []
        kinds = [ALIASES.get(str(k).lower(), str(k).lower()) for k in kinds]
        if value is None and spec.get("nullable"):
            return
        if any(k not in TYPES for k in kinds):
            warn(path+" inspect uncommon type")
        elif kinds and not any(TYPES[k](value) for k in kinds):
            errors.append(path+" expected "+" or ".join(kinds))
            return
        if "enum" in spec and value not in spec["enum"]:
            errors.append(path+" outside enum")
        if "const" in spec and value != spec["const"]:
            errors.append(path+" wrong const")
        if value is None and "null" in kinds:
            return
        if isinstance(value, list):
            if len(value) < spec.get("minItems",0) or len(value) > spec.get("maxItems",len(value)):
                errors.append(path+" item count")
            if spec.get("uniqueItems") and any(x in value[:i] for i,x in enumerate(value)):
                errors.append(path+" duplicate items")
            if "items" in spec:
                for i, item in enumerate(value):
                    visit(item, spec["items"], f"{path}[{i}]")
        if isinstance(value, str) and len(value) < spec.get("minLength",0):
            errors.append(path+" too short")
        if isinstance(value, str) and "maxLength" in spec and len(value) > spec["maxLength"]:
            errors.append(path+" too long")
        if type(value) in (float,int):
            if value < spec.get("minimum",value) or value > spec.get("maximum",value):
                errors.append(path+" out of range")
        for k in ("schema","json_schema","result_schema"):
            if k in spec:
                visit(value, spec[k], path, root)
        for k in ("required","required_fields","fields","optional_fields"):
            if k in spec:
                fields(value, spec[k], path, k != "optional_fields")
        if "properties" in spec:
            props = spec["properties"]
            fields(value, props, path, False)
            if spec.get("additionalProperties") is False and isinstance(value, dict):
                for k in value:
                    if k not in props:
                        errors.append(f"{path}.{k} unexpected")
        extra = set(spec) - STRUCTURE - MODIFIERS
        if not (set(spec) & STRUCTURE) and not kinds and not ("enum" in spec or "const" in spec):
            for k,s in spec.items():
                typed=(isinstance(s,str) and ALIASES.get(s.lower(),s.lower()) in TYPES) or (
                       isinstance(s,dict) and bool(set(s)&{"type","items","required","properties","fields"}))
                if typed:
                    field(value,k,s,path,not isinstance(s,dict) or s.get("required") is not False)
                elif k in {"description","format","notes","instructions","constraints","example",
                         "examples","$schema","$defs","$id","additionalProperties"} or k.startswith("$"):
                    warn(path+" inspect contract metadata")
                else:
                    field(value, k, s, path, not isinstance(s, dict) or s.get("required") is not False)
        elif extra:
            warn(path+" inspect additional constraints: "+", ".join(sorted(extra)))

    scan(result, "$")
    if not isinstance(result, dict):
        errors.append("$ expected object")
        return errors, manual
    if case_id is None:
        warn("Original case_id missing. Verify the input identity.")
    if "case_id" not in result or type(case_id) is not type(result["case_id"]) or result["case_id"] != case_id:
        errors.append("$.case_id missing or mismatched")
    if not contract:
        warn("No machine-readable contract found. Check task text.")
    for spec in contract.values():
        visit(result, spec, "$", True)
    return list(dict.fromkeys(errors)), manual
