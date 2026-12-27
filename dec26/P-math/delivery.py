"""Small contract adapter and evidence expansion. No automatic scientific verdicts."""
import json
import math
import re
from quantities import run

LIST_FIELDS = ("required", "fields", "required_fields", "result_fields", "output_fields", "keys", "required_keys",
             "required_result_fields", "must_include", "required_outputs", "必填字段", "字段")
SCHEMAS = ("schema", "result_schema", "json_schema", "result_json", "result.json")
META = {"type", "title", "description", "format", "example", "examples", "instructions",
      "version", "$schema", "$id", "additionalProperties", "items", "enum", "optional", "constraints",
      "file", "files", "path", "filename", "artifacts", "output_format", "status_values", "allowed_statuses"}
MARKER = "__REVIEW__"


def names(obj):
    if isinstance(obj, str):
        s = obj.strip()
        if s.startswith(("[", "{")):
            try:
                nested = json.loads(s)
            except ValueError:
                return []
            return names(nested)
        result = []
        for line in s.splitlines():
            line = re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", line).strip()
            desc = re.fullmatch(r"[\x60\"']?([\w.-]+)[\x60\"']?\s*(?:[:：].+|[（(][^()（）]+[）)])", line)
            if desc:
                result.append(desc[1])
                continue
            for token in re.split(r"[,，;；]+", line):
                key = token.strip().strip(chr(96))
                if re.fullmatch(r"[\w.-]+", key):
                    result.append(key)
        return result
    if isinstance(obj, list):
        result = []
        for e in obj:
            if isinstance(e, dict):
                key = next((e[k] for k in ("name", "field", "key", "id") if isinstance(e.get(k), str)), None)
                if key:
                    result.append(key)
                elif len(e) == 1:
                    result.extend(e.keys())
            else:
                result.extend(names(e))
        return result
    if isinstance(obj, dict):
        fields = []
        if isinstance(obj.get("properties"), dict):
            fields.extend(obj["properties"])
        for key in LIST_FIELDS:
            if key in obj:
                value = obj[key]
                fields.extend(list(value) if isinstance(value, dict) else names(value))
        for key in SCHEMAS:
            if key in obj:
                fields.extend(names(obj[key]))
        if fields:
            return fields
        return [k for k in obj if k not in META and k not in LIST_FIELDS + SCHEMAS and k != "properties"]
    return []


def contract(case):
    raw = case.get("output_contract", {})
    fields = names(raw)
    if not fields:
        for k in LIST_FIELDS:
            fields.extend(names(case.get(k)))
    return list(dict.fromkeys(fields))


def schema_of(case):
    raw = case.get("output_contract")
    if not isinstance(raw, dict):
        return {}
    for k in SCHEMAS:
        if isinstance(raw.get(k), dict) and "properties" in raw[k]:
            return raw[k]
    return raw if "properties" in raw else {}


def metadata(case):
    fields = contract(case)
    strict = schema_of(case).get("additionalProperties") is False
    choices = {"status": ("run_status", "execution_status"), "sources": ("source_locations", "source_refs"),
             "uncertainty": ("uncertainties", "limitations"), "changes": ("change_log", "change_records", "revision_history")}
    return {k: next((x for x in (k,) + alts if x in fields), None if strict else k)
            for k, alts in choices.items()}


def draft(case):
    result = {"case_id": case.get("case_id", MARKER)}
    meta = metadata(case)
    if meta["status"]:
        result[meta["status"]] = "partial"
    for name in contract(case) + list(meta.values()):
        if name and name != meta["sources"]:
            result.setdefault(name, MARKER)
    return result

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (float, int), "boolean": bool,
       "null": type(None)}


def check_schema(value, schema, at, errors):
    if not isinstance(schema, dict):
        return
    t = schema.get("type")
    if isinstance(t, str) and t in TYPES:
        if not isinstance(value, TYPES[t]) or (t in ("integer", "number") and isinstance(value, bool)):
            errors.append(at + ": expected " + t)
            return
    if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
        errors.append(at + ": outside enum")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        if not isinstance(props, dict):
            return
        if isinstance(schema.get("required"), list):
            for k in schema["required"]:
                if isinstance(k, str) and k not in value:
                    errors.append(at + "." + k + " missing")
        for k, v in value.items():
            if k not in props and schema.get("additionalProperties") is False:
                errors.append(at + "." + k + " additional property")
            check_schema(v, props.get(k), at + "." + k, errors)
    if isinstance(value, list):
        if isinstance(schema.get("minItems"), int) and len(value) < schema["minItems"]:
            errors.append(at + ": too few entries")
        for i, v in enumerate(value):
            check_schema(v, schema.get("items"), at + "[" + str(i) + "]", errors)


def check(case, result):
    if not isinstance(result, dict):
        return ["result must be an object"], []
    errors = []
    warnings = []
    if "case_id" not in case or result.get("case_id") != case["case_id"] or type(result.get("case_id")) is not type(case["case_id"]) or not str(result.get("case_id", "")).strip():
        errors.append("case_id absent or changed")
    fields = contract(case)
    if not fields:
        warnings.append("no unambiguous output fields detected: inspect output_contract manually")
    meta = metadata(case)
    for purpose, field in meta.items():
        if not field:
            warnings.append("strict schema: manually locate " + purpose + " in permitted fields")
    for k in dict.fromkeys(fields + [v for v in meta.values() if v]):
        if k not in result:
            errors.append("missing " + k)
    def walk(v, path, inside_tree=False):
        if v is None or v == MARKER or (not inside_tree and isinstance(v, str) and not v.strip()):
            errors.append(path + ": unresolved or empty value")
        elif isinstance(v, float) and not math.isfinite(v):
            errors.append(path + ": non-finite")
        elif isinstance(v, dict):
            for k, w in v.items():
                if k in ("$cite", "$eq", "$calc"):
                    errors.append(path + ": unexpanded directive")
                walk(w, path + "." + k, inside_tree or (k == "structure" and "ref" in v and "source" in v))
        elif isinstance(v, list):
            for i, w in enumerate(v):
                walk(w, path + "[" + str(i) + "]", inside_tree)
    walk(result, "$")
    check_schema(result, schema_of(case), "$", errors)
    status = result.get(meta["status"])
    if meta["uncertainty"] and status in ("partial", "insufficient_evidence", "failed", "unable_to_determine", "refused"):
        if not result.get(meta["uncertainty"]):
            errors.append("describe limits in uncertainty")
    if meta["sources"] and status in ("success", "complete") and not result.get(meta["sources"]):
        errors.append("completed result has no sources")
    if meta["changes"] and not result.get(meta["changes"]):
        warnings.append("review change record")
    return errors, warnings


def clean_location(src):
    return {k: v for k, v in src.items() if v not in ("", [])}


def embedded(case, pointer):
    """Explicitly selected case material only. A JSON Pointer does not establish relevance."""
    if not pointer.startswith("#/") or re.search(r"~(?![01])", pointer):
        raise ValueError("expected #/field/... JSON Pointer")
    parts = [s.replace("~1", "/").replace("~0", "~") for s in pointer[2:].split("/")]
    if parts[0] in ("case_id", "output_contract", "task", "instructions"):
        raise ValueError("not a material field: " + parts[0])
    obj = case
    for k in parts:
        if isinstance(obj, dict) and k in obj:
            obj = obj[k]
        elif isinstance(obj, list) and re.fullmatch(r"0|[1-9][0-9]*", k) and int(k) < len(obj):
            obj = obj[int(k)]
        else:
            raise ValueError("no such case material " + pointer)
    if isinstance(obj, (dict, list)) or obj is None:
        raise ValueError("choose a reported scalar at " + pointer)
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, allow_nan=False)
    return {"file": "case.json", "at": pointer, "text": s}


class Builder:
    def __init__(self, index):
        self.index = index
        self.used = {}
        self.warnings = []

    def cite(self, key, quote=None):
        if isinstance(key, str) and key.startswith("#/"):
            row = embedded(self.index.get("case_material", {}), key)
        elif isinstance(key, str) and key in self.index["sources"]:
            row = self.index["sources"][key]
        else:
            raise ValueError("unknown passage: " + str(key))
        excerpt = row["text"] if quote is None else quote
        if not isinstance(excerpt, str) or not excerpt.strip() or excerpt not in row["text"]:
            raise ValueError(key + ": excerpt absent in normalized passage")
        ref = {"ref": key, "file": row["file"], "at": row["at"]}
        self.used[key] = ref
        return dict(ref, normalized_excerpt=excerpt)

    def formula(self, key):
        if not isinstance(key, str) or key not in self.index["formulas"]:
            raise ValueError("unknown equation: " + str(key))
        row = self.index["formulas"][key]
        loc = clean_location(row["source"])
        self.used[key] = dict(ref=key, **loc)
        if row["flags"]:
            self.warnings.append(key + ": " + ", ".join(row["flags"]))
        result = {"ref": key, "source": loc, "copies": [clean_location(c) for c in row["copies"]],
                "latex_preview": row["latex"], "structure": row["tree"], "symbol_candidates": row["symbols"],
                "review_flags": row["flags"]}
        if not row["latex"]:
            result.pop("latex_preview")
        return result

    def expand(self, value):
        if isinstance(value, list):
            return [self.expand(v) for v in value]
        if not isinstance(value, dict):
            return value
        if "$cite" in value:
            if set(value) - {"$cite", "quote"}:
                raise ValueError("unexpected citation fields")
            return self.cite(value["$cite"], value.get("quote"))
        if "$eq" in value:
            if set(value) - {"$eq", "only"}:
                raise ValueError("unexpected equation fields")
            record = self.formula(value["$eq"])
            if "only" in value:
                if value["only"] not in record:
                    raise ValueError("unknown equation field")
                return record[value["only"]]
            return record
        if "$calc" in value:
            if len(value) != 1:
                raise ValueError("use a separate object for calculation commentary")
            job = self.expand(value["$calc"])
            report = run(job, self.index["formulas"])
            if report["outcome"] == "invalid":
                raise ValueError(report["reason"])
            if isinstance(job, dict) and job.get("equation") in self.index["formulas"]:
                self.formula(job["equation"])
                if "source" in report:
                    report["source"] = clean_location(report["source"])
            if report["outcome"] not in ("exact_match", "computed", "within_atol"):
                self.warnings.append("calculation: " + report["outcome"])
            return report
        return {k: self.expand(v) for k, v in value.items()}

    def build(self, plan):
        result = self.expand(plan)
        if not isinstance(result, dict):
            raise ValueError("plan must be a JSON object")
        result.setdefault("case_id", self.index["case_id"])
        key = metadata(self.index)["sources"]
        if key:
            result.setdefault(key, list(self.used.values()))
        return result


def replay(index, result):
    """Validate our structured fragments against a fresh scan, not the original working cache."""
    b = Builder(index)
    counts = {"passages": 0, "equations": 0, "calculations": 0}
    def visit(item, path):
        if isinstance(item, list):
            for i, x in enumerate(item):
                visit(x, path + "[" + str(i) + "]")
        if not isinstance(item, dict):
            return
        ref = item.get("ref")
        if isinstance(ref, str) and (re.fullmatch(r"[SE][1-9][0-9]*", ref) or ref.startswith("#/")):
            if "file" in item and "at" in item:
                if ref.startswith(("S", "#/")):
                    b.cite(ref, item.get("normalized_excerpt"))
                else:
                    b.formula(ref)
                if any(item.get(k) != v for k, v in b.used[ref].items()):
                    raise ValueError(path + ": changed locator for " + ref)
                if "normalized_excerpt" in item:
                    counts["passages"] += 1
            if "structure" in item and "source" in item:
                expected = b.formula(ref)
                if any(item.get(k) != v for k, v in expected.items()):
                    raise ValueError(path + ": formula differs from source " + ref)
                counts["equations"] += 1
        if "request" in item and "steps_SI" in item and "outcome" in item:
            expected = b.expand({"$calc": item["request"]})
            if item != expected:
                raise ValueError(path + ": stored calculation differs from replay")
            counts["calculations"] += 1
        for k, x in item.items():
            visit(x, path + "." + k)
    visit(result, "$")
    return counts
