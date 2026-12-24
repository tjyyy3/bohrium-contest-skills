#!/usr/bin/env python3
"""check_contract.py -- validate ``result.json`` against the case contract.

Standalone, dependency-free validator. It can be used by the platform verifier
side or by the solving agent before delivery.

It checks that:

1. the file parses as UTF-8 JSON;
2. ``case_id`` is present and equals the case's ``case_id``;
3. every field named in the case's ``output_contract`` is present;
4. declared types are respected when the contract states them;
5. no value is an empty string where the contract requires content.

Exit code 0 = valid, 1 = invalid, 2 = usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_result import contract_fields, force_utf8_stdout  # noqa: E402

VERSION = "1.0.0"

TYPE_MAP = {
    "string": str, "str": str, "text": str,
    "number": (int, float), "int": int, "integer": int, "float": float,
    "bool": bool, "boolean": bool,
    "array": list, "list": list,
    "object": dict, "dict": dict, "map": dict,
    "null": type(None),
}


def declared_types(oc):
    """Extract {field: python type} when the contract declares types."""
    out = {}
    if not isinstance(oc, dict):
        return out
    for key in ("types", "field_types", "result_json_types", "schema"):
        block = oc.get(key)
        if isinstance(block, dict):
            for fname, tname in block.items():
                t = tname
                if isinstance(t, dict):
                    t = t.get("type")
                if isinstance(t, str):
                    py = TYPE_MAP.get(t.strip().lower())
                    if py:
                        out[str(fname)] = py
    # A JSON-Schema-like "properties" block.
    props = oc.get("properties")
    if isinstance(props, dict):
        for fname, spec in props.items():
            if isinstance(spec, dict) and isinstance(spec.get("type"), str):
                py = TYPE_MAP.get(spec["type"].strip().lower())
                if py:
                    out[str(fname)] = py
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate result.json against a case.")
    ap.add_argument("--case", required=True, help="path to case.json")
    ap.add_argument("--result", required=True, help="path to result.json")
    ap.add_argument("--json", action="store_true", help="emit JSON report")
    ap.add_argument("--version", action="version", version="check_contract " + VERSION)
    args = ap.parse_args(argv)

    force_utf8_stdout()

    problems = []
    try:
        with open(args.case, "r", encoding="utf-8") as fh:
            case = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print("error: cannot read case: %s" % exc, file=sys.stderr)
        return 2

    try:
        with open(args.result, "r", encoding="utf-8") as fh:
            result = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print("error: result.json does not parse as UTF-8 JSON: %s" % exc,
              file=sys.stderr)
        return 1

    if not isinstance(result, dict):
        problems.append("result.json root is %s, expected an object"
                        % type(result).__name__)

    fields = contract_fields(case)
    types = declared_types(case.get("output_contract"))

    want_id = case.get("case_id")
    got_id = result.get("case_id")
    if got_id is None:
        problems.append("result.json has no 'case_id'")
    elif want_id is not None and str(got_id) != str(want_id):
        problems.append("case_id mismatch: result=%r case=%r" % (got_id, want_id))

    for fname in fields:
        if fname not in result:
            problems.append("required contract field missing: '%s'" % fname)
            continue
        val = result[fname]
        if val == "" and fname != "status":
            problems.append("contract field '%s' is an empty string" % fname)
        py = types.get(fname)
        if py is not None and val is not None:
            if py is float and isinstance(val, int) and not isinstance(val, bool):
                continue
            if not isinstance(val, py):
                problems.append(
                    "contract field '%s' has type %s, declared %s"
                    % (fname, type(val).__name__, py.__name__))

    report = {
        "schema": "g04-contract-check/v1",
        "checker": "check_contract " + VERSION,
        "case_id": want_id,
        "contract_fields": fields,
        "present_fields": sorted(result.keys()),
        "declared_types": {k: v.__name__ for k, v in types.items()},
        "problems": problems,
        "valid": not problems,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("check_contract %s  case=%s" % (VERSION, want_id))
        print("contract fields (%d): %s" % (len(fields), ", ".join(map(str, fields))))
        for p in problems:
            print("  x " + p)
        print("\nRESULT: %s" % ("VALID" if not problems else "INVALID"))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
