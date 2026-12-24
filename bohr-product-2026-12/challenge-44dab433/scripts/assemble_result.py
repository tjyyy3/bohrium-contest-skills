#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble a contract-compliant result.json from a draft JSON and case.json.

Usage:
  python -B scripts/assemble_result.py --case case.json --draft draft.json --out result.json

Supports:
- Default DW02 contract (case_id, result.text, evidence, changes, status, uncertainties).
- Arbitrary output_contract schemas in case.json:
    * Example dict: {"case_id": "", "result": {"text": ""}, "extra": ""}
    * JSON Schema dict: {"type": "object", "required": [...], "properties": {...}}
    * List of strings or list of {name/field/key} dicts.
- Both object status ({code, reason}) and string status ("success") in draft or contract.

Rules:
- case_id always comes from the input case (or draft if case has none).
- Never invents findings or evidence. Missing extra contract fields become null and
  are recorded honestly in uncertainties.
- Empty revised text forces status=failed.
- Strictly rejects NaN/Infinity in JSON output.
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True

ALLOWED_STATUS = {"success", "partial", "unable_to_determine", "refused", "failed"}
CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields")


def extract_contract_spec(case):
    """Return (field_names, status_prefers_string) from arbitrary output_contract shapes."""
    names = []
    status_prefers_string = False
    if not isinstance(case, dict):
        return names, status_prefers_string
    for key in CONTRACT_KEYS:
        oc = case.get(key)
        if isinstance(oc, dict):
            # Detect JSON Schema style: {"properties": {...}, "required": [...]}
            if isinstance(oc.get("properties"), dict):
                props = oc["properties"]
                req = oc.get("required") if isinstance(oc.get("required"), list) else []
                for f in req:
                    if isinstance(f, str):
                        names.append(f)
                for k, v in props.items():
                    names.append(str(k))
                    if str(k) == "status" and isinstance(v, dict) and v.get("type") == "string":
                        status_prefers_string = True
            else:
                for k, v in oc.items():
                    names.append(str(k))
                    if str(k) == "status" and isinstance(v, str):
                        status_prefers_string = True
        elif isinstance(oc, list):
            for item in oc:
                if isinstance(item, str):
                    names.append(item)
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("field") or item.get("key")
                    if name:
                        names.append(str(name))
                        if str(name) == "status" and item.get("type") == "string":
                            status_prefers_string = True
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out, status_prefers_string


def extract_contract_fields(case):
    fields, _ = extract_contract_spec(case)
    return fields


def normalize_status(raw_status, has_text, prefer_string=False):
    code = None
    reason = ""
    if isinstance(raw_status, str):
        code = raw_status.strip()
    elif isinstance(raw_status, dict):
        c = raw_status.get("code")
        code = c.strip() if isinstance(c, str) else None
        r = raw_status.get("reason")
        reason = r if isinstance(r, str) else ""

    if not has_text:
        if code in ("unable_to_determine", "refused"):
            if not reason.strip():
                reason = "status is %s (input incomplete or out of scope)" % code
        else:
            code = "failed"
            if not reason.strip():
                reason = "revised text is empty"
    elif code not in ALLOWED_STATUS:
        code = "partial"
        if not reason.strip():
            reason = "status code missing or invalid; set conservatively"

    if code != "success" and not reason.strip():
        reason = "status is %s but no reason supplied" % code

    if prefer_string:
        return code, code, reason
    return {"code": code, "reason": reason}, code, reason


def assemble(case, draft):
    if not isinstance(case, dict):
        raise ValueError("case.json must contain a JSON object")
    if not isinstance(draft, dict):
        raise ValueError("draft JSON must contain a JSON object")

    result = draft.get("result")
    if isinstance(result, str):
        result = {"text": result}
    elif isinstance(result, dict):
        result = dict(result)
    else:
        result = {}
    if not isinstance(result.get("text"), str) or not result.get("text", "").strip():
        fallback = draft.get("revised_text") or draft.get("text") or ""
        if isinstance(fallback, str) and fallback.strip():
            result["text"] = fallback

    has_text = isinstance(result.get("text"), str) and bool(result["text"].strip())
    case_id = case.get("case_id") or draft.get("case_id") or ""

    evidence = draft.get("evidence", [])
    changes = draft.get("changes", [])
    uncertainties = draft.get("uncertainties", [])
    if not isinstance(evidence, list):
        evidence = []
    if not isinstance(changes, list):
        changes = []
    if not isinstance(uncertainties, list):
        uncertainties = [str(uncertainties)] if uncertainties is not None else []
    else:
        uncertainties = list(uncertainties)

    contract_fields, status_prefers_string = extract_contract_spec(case)
    status_val, code, _ = normalize_status(draft.get("status"), has_text, prefer_string=status_prefers_string)

    out = {
        "case_id": case_id,
        "result": result,
        "evidence": evidence,
        "changes": changes,
        "status": status_val,
        "uncertainties": uncertainties,
    }
    for field in contract_fields:
        if field not in out:
            if field in draft:
                out[field] = draft[field]
            else:
                out[field] = None
                out["uncertainties"].append(
                    "output_contract field '%s' has no content supplied by the draft" % field
                )
    return out, code


def main(argv=None):
    ap = argparse.ArgumentParser(description="Assemble a contract-compliant result.json from a draft JSON.")
    ap.add_argument("--case", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    try:
        with open(args.case, "r", encoding="utf-8-sig") as f:
            case = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print("ERROR: cannot read case.json: %s" % exc, file=sys.stderr)
        return 2
    try:
        with open(args.draft, "r", encoding="utf-8-sig") as f:
            draft = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print("ERROR: cannot read draft JSON: %s" % exc, file=sys.stderr)
        return 2

    try:
        out, code = assemble(case, draft)
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    try:
        payload = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except ValueError as exc:
        print("ERROR: output contains non-standard JSON values (NaN/Infinity): %s" % exc, file=sys.stderr)
        return 2
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(payload)
    print("assembled:", args.out, "| text chars:", len(str(out["result"].get("text", ""))), "| status:", code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
