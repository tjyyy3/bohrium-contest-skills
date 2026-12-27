"""Small contract adapter. No remote references, expression evaluation or guessed answers."""
from materials import follow

TYPES = {"string":str, "array":list, "object":dict, "integer":int,
         "number":(int,float), "boolean":bool, "null":type(None)}
ALIASES = {"str":"string", "list":"array", "dict":"object", "float":"number",
           "int":"integer", "bool":"boolean", "text":"string"}
META = {"format","version","description","example","examples","notes","instructions",
        "optional_fields","required_fields","required","fields","properties","additionalProperties",
        "title","$schema","type","output_file","files","artifacts","schema","result.json"}


def fieldset(contract):
    """Return specs and requested names. Keep optional properties distinct."""
    if isinstance(contract, list):
        contract = {"fields":contract}
    if not isinstance(contract, dict):
        return {}, [], {}
    for wrapper in ("result.json", "schema"):
        if isinstance(contract.get(wrapper), (dict,list)):
            return fieldset(contract[wrapper])
    props, required = {}, []
    def collect(data, needed):
        if isinstance(data, dict):
            items = data.items()
        elif isinstance(data, list):
            items = ((e, {}) if isinstance(e,str) else (e.get("name",e.get("field")),e)
                     for e in data if isinstance(e,(str,dict)))
        else:
            return
        for name, spec in items:
            if not isinstance(name,str) or not name:
                continue
            if name not in props or spec:
                props[name] = spec
            if needed and not (isinstance(spec,dict) and spec.get("required") is False):
                required.append(name)
    if isinstance(contract.get("properties"),dict):
        collect(contract["properties"], False)
    elif "fields" in contract:
        collect(contract.get("fields"), True)
    else:
        collect({k:v for k,v in contract.items() if k not in META}, True)
    collect(contract.get("required"), True)
    collect(contract.get("required_fields"), True)
    collect(contract.get("optional_fields"), False)
    return props, list(dict.fromkeys(required)), contract


def validate(value, spec, path="$"):
    if isinstance(spec,str):
        spec = {"type":spec}
    if not isinstance(spec,dict):
        return []
    issues = []
    kinds = spec.get("type",[])
    kinds = [kinds] if isinstance(kinds,str) else kinds if isinstance(kinds,list) else []
    types = [ALIASES.get(k,k) for k in kinds if isinstance(k,str)]
    if types and all(t in TYPES for t in types) and not any(
            isinstance(value,TYPES[t]) and not (type(value) is bool and t in ("integer","number"))
            for t in types):
        return [f"{path}: expected {types}"]
    if isinstance(spec.get("enum"),list) and value not in spec["enum"]:
        issues.append(f"{path}: outside enum")
    if "const" in spec and spec["const"] != value:
        issues.append(f"{path}: differs from const")
    if isinstance(value,(list,str)):
        suffix = "Items" if isinstance(value,list) else "Length"
        for sign in ("min","max"):
            bound = spec.get(sign + suffix)
            if type(bound) is int and (len(value)<bound if sign == "min" else len(value)>bound):
                issues.append(f"{path}: {sign}{suffix} {bound}")
    if isinstance(value,list) and "items" in spec:
        for i,item in enumerate(value):
            issues.extend(validate(item, spec["items"], f"{path}/{i}"))
    if isinstance(value,dict):
        props, needed, obj = fieldset(spec) if any(k in spec for k in (
            "properties","fields","required_fields","optional_fields","required")) else ({},[],spec)
        for k in needed:
            if k not in value:
                issues.append(f"{path}/{k}: missing required field")
        if obj.get("additionalProperties") is False:
            for k in value.keys()-props.keys():
                issues.append(f"{path}/{k}: unexpected field")
        for k,v in value.items():
            if k in props:
                issues.extend(validate(v, props[k], f"{path}/{k}"))
    return issues


def expand(value, data):
    if isinstance(value, dict):
        if list(value) == ["$use"]:
            return follow(data, value["$use"])
        return {k:expand(v,data) for k,v in value.items()}
    if isinstance(value,list):
        return [expand(v,data) for v in value]
    return value


def projected_units(obj, known, path):
    errors = []
    if isinstance(obj,dict):
        val = obj.get("value")
        if isinstance(val,str) and val in known and isinstance(obj.get("unit"),str):
            if obj["unit"] not in known[val] and not obj.get("derivation"):
                errors.append(path+": value/unit differ from bound quantities")
        for k,v in obj.items():
            errors += projected_units(v, known, path+"/"+k)
    elif isinstance(obj,list):
        for i,v in enumerate(obj):
            errors += projected_units(v, known, path+"/"+str(i))
    return errors


def project(data, draft, contract):
    props, required, spec = fieldset(contract)
    strict = spec.get("additionalProperties") is False
    result = {k:v for k,v in data.items() if not strict or k in props or k=="case_id"}
    errors = []
    corpus = dict(data, by_id={n["id"]:n for n in data["nanopublications"]})
    for record in data["change_records"]:
        for item in record.get("duplicates",[]):
            corpus["by_id"][item["alias"]] = corpus["by_id"][item["kept"]]
    for k in ("claims","assertions"):
        if k in props:
            result[k] = data["nanopublications"] if k == "claims" else [
                dict(n["assertion"], claim_id=n["id"], nanopub_id=n["nanopub_id"]) for n in data["nanopublications"]]
    mapping = draft.get("status_map",{})
    if "status" in result and data["status"] in mapping:
        result["status"] = mapping[data["status"]]
    known = {}
    for n in data["nanopublications"]:
        for q in n["assertion"].get("quantities",[]):
            if "unit" in q:
                known.setdefault(q["value"],set()).add(q["unit"])
    for k,v in draft.get("fields",{}).items():
        if k in ("case_id","status"):
            errors.append(f"/{k}: automatic field, use status_map for names")
            continue
        if k in data and k not in props:
            errors.append(f"/{k}: cannot overwrite a core field absent from contract")
            continue
        try:
            projected = expand(v,corpus)
            if k in required and (projected is None or isinstance(projected,str) and not projected.strip() or
                    isinstance(projected,dict) and all(isinstance(s,str) and not s.strip() for s in projected.values())):
                errors.append(f"/{k}: empty required projection")
                continue
            if k in data and data[k] and not projected:
                errors.append(f"/{k}: empty projection would discard checked content")
                continue
            mismatches = projected_units(projected,known,"$/"+k)
            if mismatches:
                errors.extend(mismatches)
                continue
            result[k] = projected
        except (KeyError, IndexError, AttributeError, ValueError, TypeError) as exc:
            errors.append(f"/{k}: unresolved $use ({type(exc).__name__})")
    normalized = dict(spec, properties=props, required=required)
    for key in ("fields","required_fields","optional_fields","schema","result.json"):
        normalized.pop(key,None)
    errors.extend(validate(result,normalized))
    if result.get("case_id") != data["case_id"] or data["case_id"] == "":
        errors.append("/case_id: unavailable")
    return result, sorted(set(errors))
