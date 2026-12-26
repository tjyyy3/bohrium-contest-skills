"""Conservative shape checks. Unknown schema features are explicitly reported."""
import re


TYPES = {"string":lambda v:isinstance(v,str), "integer":lambda v:type(v) is int,
         "number":lambda v:type(v) in (int,float), "boolean":lambda v:type(v) is bool,
         "array":lambda v:isinstance(v,list), "object":lambda v:isinstance(v,dict),
         "null":lambda v:v is None}
SCHEMA = {"type","properties","required","items","minItems","maxItems","minLength","maxLength",
          "enum","const","additionalProperties","title","description","$schema","examples","default"}
META = {"notes","instructions","format","required_files","files","artifacts","optional","optional_fields",
        "output_path","description","filename","rubric","constraints","additional_instructions"}
KEYS = ("required_fields","fields","required_keys","required","result_fields","top_level_fields")


def validate(result, case_id, contract):
    errors, manual = [], []

    def nonblank(value, path):
        if isinstance(value,str) and not value.strip():
            errors.append(path+": blank text")

    def shape(obj, spec, path):
        if not isinstance(spec, dict):
            manual.append(path+": schema not interpreted")
            return
        extra = set(spec)-SCHEMA
        if extra:
            manual.append(path+": review " + ", ".join(sorted(extra)))
        types = spec.get("type",[])
        if isinstance(types,str):
            types=[types]
        if types:
            if not isinstance(types,list) or not all(k in TYPES for k in types):
                manual.append(path+": unknown type")
            elif not any(TYPES[k](obj) for k in types):
                errors.append(path+": expected " + "/".join(types))
                return
        if "enum" in spec and obj not in spec["enum"]:
            errors.append(path+": outside enum")
        if "const" in spec and obj != spec["const"]:
            errors.append(path+": differs from const")
        if isinstance(obj,dict):
            props = spec.get("properties",{})
            required = spec.get("required",[])
            if isinstance(required,list):
                for k in required:
                    if isinstance(k,str) and k not in obj:
                        errors.append(path+"."+k+": missing")
                    elif isinstance(k,str):
                        nonblank(obj[k],path+"."+k)
                    else:
                        manual.append(path+": nonstandard required")
            elif not isinstance(required,bool):
                manual.append(path+": nonstandard required")
            if isinstance(props,dict):
                for k,v in props.items():
                    if k in obj:
                        if isinstance(v,dict):
                            shape(obj[k],v,path+"."+k)
                        else:
                            manual.append(path+"."+k+": check description")
                    elif not isinstance(required,list) or k not in required:
                        manual.append(path+"."+k+": optional absent, check case wording")
                if spec.get("additionalProperties") is False:
                    for k in sorted(set(obj)-set(props)):
                        errors.append(path+"."+k+": extra property")
                elif isinstance(spec.get("additionalProperties"),dict):
                    manual.append(path+": additionalProperties schema")
        if isinstance(obj,list) and "items" in spec:
            for n, item in enumerate(obj):
                shape(item,spec["items"],path+f"[{n}]")
        if isinstance(obj,(str,list)):
            unit = "Items" if isinstance(obj,list) else "Length"
            if len(obj)<spec.get("min"+unit,0) or len(obj)>spec.get("max"+unit,float("inf")):
                errors.append(path+": size outside limits")

    def fields(obj, spec, path):
        if isinstance(spec,dict):
            template(obj,spec,path)
            return
        if not isinstance(spec,list):
            manual.append(path+": interpret field description")
            return
        for x in spec:
            k = x if isinstance(x,str) else next((x[q] for q in ("name","field","key","path")
                                                if isinstance(x,dict) and q in x),None)
            if not isinstance(k,str) or not re.fullmatch(r"[\w.$/-]+", k):
                manual.append(path+": check prose/field entry")
                continue
            if isinstance(x,dict) and x.get("required") is False and k not in obj:
                continue
            keys = [k] if k in obj else k.removeprefix("$.").split(".")
            current, loc = obj, path
            for part in keys:
                loc += "."+part
                if not isinstance(current,dict) or part not in current:
                    errors.append(loc+": missing")
                    break
                current = current[part]
            else:
                nonblank(current,loc)
                if isinstance(x,dict) and "type" in x:
                    shape(current,{a:b for a,b in x.items() if a in SCHEMA and a!="required"},loc)

    def template(obj, spec, path):
        if not isinstance(obj,dict):
            errors.append(path+": expected object for template")
            return
        for k,v in spec.items():
            loc = path+"."+k
            if k not in obj:
                if not isinstance(v,dict) or v.get("required") is not False:
                    errors.append(loc+": missing")
            elif isinstance(obj[k],str) and not obj[k].strip():
                nonblank(obj[k],loc)
            elif isinstance(v,dict):
                if {"type","properties","items"} & v.keys():
                    shape(obj[k], v, loc)
                elif not set(v).issubset({"description","required","example"}):
                    template(obj[k],v,loc)
            elif isinstance(v,list):
                if not isinstance(obj[k],list):
                    errors.append(loc+": expected array")
                elif v and isinstance(v[0],dict):
                    for n,item in enumerate(obj[k]):
                        template(item,v[0],loc+f"[{n}]")
            elif isinstance(v,str) and v in TYPES:
                shape(obj[k],{"type":v},loc)

    def dispatch(spec):
        if isinstance(spec,list):
            fields(result,spec,"$")
        elif not isinstance(spec,dict) or not spec:
            manual.append("read original task for prose requirements")
        elif "properties" in spec or spec.get("type")=="object":
            shape(result,spec,"$")
        else:
            nested = [k for k in ("result.json","result_json","schema","json_schema","template","result_schema")
                      if isinstance(spec.get(k),(list,dict))]
            keys = [k for k in KEYS if k in spec]
            if nested or keys:
                for k in nested:
                    dispatch(spec[k])
                for k in keys:
                    fields(result,spec[k],"$")
                for k in sorted(set(spec)-set(nested)-set(keys)):
                    manual.append("review contract section "+k)
            else:
                actual = {k:v for k,v in spec.items() if k not in META}
                template(result,actual,"$")
                if set(spec)-set(actual):
                    manual.append("check ancillary files or prose constraints")

    if not isinstance(result,dict):
        return ["result must be an object"], []
    if (not isinstance(case_id,(int,str)) or type(case_id) is bool or not str(case_id).strip()
            or type(result.get("case_id"))!=type(case_id) or result.get("case_id")!=case_id):
        errors.append("case_id missing or differs from input")
    dispatch(contract)
    for name in ("status","sources","uncertainty","changes"):
        if name not in result:
            manual.append("locate "+name+" in case-specific fields")
    if len(result)<2:
        errors.append("case_id alone is not a result")
    return sorted(set(errors)),sorted(set(manual))


def resolve(data, pointer):
    if not isinstance(pointer,str) or not pointer.startswith("/") or re.search(r"~(?![01])",pointer):
        raise ValueError("use JSON Pointer starting with / and escape ~ and / in keys")
    for raw in pointer[1:].split("/"):
        k = raw.replace("~1","/").replace("~0","~")
        if isinstance(data,list) and re.fullmatch(r"0|[1-9]\d*",k) and int(k) < len(data):
            data = data[int(k)]
        elif isinstance(data,dict) and k in data:
            data = data[k]
        else:
            raise ValueError(f"missing pointer {pointer}")
    return data


def verify_bindings(result,analysis,bindings):
    """Optional equality constraints from case-specific output paths to recomputed fields."""
    if not isinstance(bindings,dict) or not bindings:
        raise ValueError("supply a non-empty map of result pointers to analysis pointers")

    def equal(a,b):
        if type(a) in (int,float) and type(b) in (int,float):
            return a == b
        if type(a) is not type(b):
            return False
        if isinstance(a,list):
            return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
        if isinstance(a,dict):
            return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
        return a==b

    return [f"{dst} differs from analysis {src}" for dst,src in bindings.items()
            if not equal(resolve(result,dst),resolve(analysis,src))]
