"""Partial structural checks and literal quote round trips against fresh original files."""
import argparse
import json
import math
import re
import sys
from anchors import build, excerpt, pointer, unique
from signals import changed, compare_cues, wording

PAIR_NAMES = (("quote", "location"), ("source_quote", "source_location"),
              ("original_quote", "original_location"), ("excerpt", "locator"),
              ("原文", "位置"), ("证据摘录", "证据位置"))
LOC = re.compile(r"(F\d+)#(.*) L(\d+)@(\d+):(\d+)")
TYPES = {"object": (dict,), "array": (list,), "string": (str,), "integer": (int,),
         "number": (int, float), "boolean": (bool,), "null": (type(None),)}


def check_spec(value, spec, path, errors, manual):
    if not isinstance(spec, dict):
        manual.append(path + " contract format")
        return
    expected = spec.get("type")
    if isinstance(expected, str) and expected in TYPES and type(value) not in TYPES[expected]:
        errors.append(f"{path}: expected {expected}")
        return
    if isinstance(spec.get("enum"), list) and not any(type(value) == type(x) and value == x for x in spec["enum"]):
        errors.append(f"{path}: outside enum")
    if isinstance(value, dict):
        req = spec.get("required", spec.get("required_fields", []))
        if isinstance(req, list) and all(isinstance(k, str) for k in req):
            for k in req:
                if k not in value:
                    errors.append(f"{path}: missing {k}")
        else:
            manual.append(path + " required")
        props = spec.get("properties", {})
        if isinstance(props, dict):
            for k in props.keys() & value.keys():
                check_spec(value[k], props[k], path + "/" + pointer(k), errors, manual)
    if isinstance(value, list) and "items" in spec:
        for i, item in enumerate(value):
            check_spec(item, spec["items"], path + f"/{i}", errors, manual)
    extra = sorted(set(spec) - {"type", "enum", "required", "required_fields", "properties", "items"})
    if extra:
        manual.append(path + " other rules/keys " + ", ".join(extra)[:220])


def verify(data, value):
    errors, manual, checked = [], [], []
    case = data["files"][0]
    if not isinstance(value, dict):
        return ["expected result object"], manual, checked
    if "case_id" not in case:
        errors.append("first input lacks case_id")
    elif "case_id" not in value or type(case["case_id"]) != type(value["case_id"]) or value["case_id"] != case["case_id"]:
        errors.append("case_id mismatch")
    spec = case.get("output_contract")
    if isinstance(spec, list) and all(isinstance(k, str) and re.fullmatch(r"[\w-]+", k) for k in spec):
        spec = {"required": spec}
    if isinstance(spec, dict) and "case_id" in spec and all(
            isinstance(v, str) and v in TYPES for v in spec.values()):
        spec = {"required": list(spec), "properties": {k: {"type": v} for k, v in spec.items()}}
    check_spec(value, spec, "$", errors, manual)
    groups = {}
    for r in data["rows"]:
        groups.setdefault((r["file"], r["at"]), []).append(r)
    for d in data["files"]:
        if d.get("error") or d["notes"]:
            manual.append(d["file"] + " input issues " + str([d.get("error"), *d["notes"]][:4]))
    def walk(x, path):
        if isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, path + "/" + str(i))
        elif isinstance(x, dict):
            for q, l in PAIR_NAMES:
                if not isinstance(x.get(q), str):
                    continue
                loc = x.get(l)
                m = LOC.fullmatch(loc) if isinstance(loc, str) else None
                tag = path + "/" + q
                if not m:
                    manual.append(tag + " has no recognized locator")
                    continue
                a, b = int(m[4]), int(m[5])
                for r in groups.get((m[1], m[2]), []):
                    if r["start"] <= a < b <= r["end"]:
                        if excerpt(data, r["id"], a - r["start"], b - r["start"]) == (loc, x[q]):
                            checked.append(tag)
                            break
                else:
                    errors.append(tag + " location or literal mismatch")
            if all(isinstance(x.get(k), str) for k in ("quote", "replacement")):
                delta = changed(x["quote"], x["replacement"])
                terms = wording(x["quote"], x["replacement"])
                prompts = {"source": "read separately"}
                if isinstance(x.get("source_quote"), str):
                    prompts = compare_cues(x["replacement"], x["source_quote"])
                if delta or terms or prompts:
                    manual.append(path + " replacement: " + json.dumps(
                        {"original vs edit": terms, "changes": delta, "vs source": prompts},
                        ensure_ascii=False)[:600])
            for k, v in x.items():
                walk(v, path + "/" + pointer(k))
        elif isinstance(x, float) and not math.isfinite(x):
            errors.append(path + " nonfinite number")
    walk(value, "$")
    return errors, manual, checked


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("result", type=argparse.FileType("r", encoding="utf-8-sig"))
    p.add_argument("inputs", nargs="+", help="case JSON first, then originals in index order")
    args = p.parse_args()
    try:
        value = json.load(args.result, object_pairs_hook=unique)
        errors, manual, checked = verify(build(args.inputs), value)
    except (OSError, ValueError, RecursionError) as exc:
        print("Cannot verify:", exc, file=sys.stderr)
        return 2
    print("errors", len(errors), "manual", len(manual), "exact quote/location pairs", len(checked))
    for kind, items in (("ERROR", errors), ("REVIEW", manual)):
        for item in items[:12]:
            print(kind, item)
    print("Partial check only. Read the full contract and check support, edits and unrecognized fields manually.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
