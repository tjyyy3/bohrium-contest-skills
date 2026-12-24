#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble a contract-shaped review result.json from findings/payload JSON.

Usage:
  python -B scripts/assemble_result.py --case case.json --payload findings.json --out result.json
"""
import sys

sys.dont_write_bytecode = True

import argparse
import copy
import json
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from review_common import (  # noqa: E402
    OVERALL_STATUS_ALLOWED,
    default_from_contract_value,
    extract_contract_fields,
    extract_nested_result_fields,
    load_json_safe,
)


def assemble(case, payload):
    """Assemble contract-preserving result dict from case and payload.

    Returns (out_dict, warnings, err_msg).
    """
    warnings = []
    if not isinstance(payload, dict):
        return None, warnings, "payload must be a JSON object"
    if not isinstance(case, dict):
        return None, warnings, "case.json must be a JSON object"

    raw_res = payload.get("result")
    result = copy.deepcopy(raw_res) if isinstance(raw_res, dict) else {}

    findings = payload.get("findings")
    if findings is None:
        findings = result.get("findings")
    if not isinstance(findings, list):
        findings = []
    result["findings"] = findings

    coverage = payload.get("coverage")
    if coverage is None:
        coverage = result.get("coverage")
    if not isinstance(coverage, list):
        coverage = []
    result["coverage"] = coverage

    evidence = payload.get("evidence")
    if evidence is None:
        evidence = result.get("evidence")
    if not isinstance(evidence, list):
        evidence = []
    if not evidence:
        warnings.append("no evidence provided in payload; result.evidence is left empty (not auto-generated).")
    for i, item in enumerate(evidence):
        if not isinstance(item, dict):
            return None, warnings, "evidence[%d] must be an object" % i
        for key in ("material_id", "supports"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                return None, warnings, "evidence[%d].%s must be a non-empty string" % (i, key)

    changes = payload.get("changes")
    if changes is None:
        changes = result.get("changes", [])
    if not isinstance(changes, list):
        changes = []

    uncertainties = payload.get("uncertainties")
    if uncertainties is None:
        uncertainties = result.get("uncertainties", [])
    if not isinstance(uncertainties, list):
        uncertainties = [str(uncertainties)]
    else:
        uncertainties = list(uncertainties)

    status = payload.get("status")
    if not isinstance(status, dict):
        status = result.get("status") if isinstance(result.get("status"), dict) else {}
    code = status.get("code") or "success"
    reason = status.get("reason")
    if reason is None:
        reason = ""
    else:
        reason = str(reason)
    if code not in OVERALL_STATUS_ALLOWED:
        code, reason = "partial", (reason or "invalid status code supplied")
    if code != "success" and not reason.strip():
        reason = "status is %s but no reason supplied" % code
    status = {"code": code, "reason": reason}

    summary_result = payload.get("summary_result")
    if summary_result is None:
        summary_result = result.get("summary_result")
    if summary_result is None:
        if code in {"unable_to_determine", "refused", "failed"}:
            summary_result = "inconclusive"
        elif findings:
            summary_result = "issues"
        elif coverage and any(isinstance(c, dict) and c.get("checked") is True for c in coverage):
            summary_result = "pass" if code == "success" else "needs_review"
    if summary_result is not None:
        result["summary_result"] = summary_result

    case_id = case.get("case_id") or case.get("id") or payload.get("case_id") or ""
    out = {
        "case_id": case_id,
        "result": result,
        "evidence": evidence,
        "changes": changes,
        "status": status,
        "uncertainties": uncertainties,
    }

    if not result["findings"] and summary_result != "pass" and code == "success":
        warnings.append("result.findings is empty; confirm the paper truly has no reportable issue and record coverage.")

    oc = case.get("output_contract")
    oc_dict = oc if isinstance(oc, dict) else {}
    oc_res = oc_dict.get("result") if isinstance(oc_dict.get("result"), dict) else {}

    # Preserve nested output_contract.result fields cleanly without dropping or clobbering types
    for nf in extract_nested_result_fields(case):
        if nf not in result or result[nf] is None:
            if nf in payload and payload[nf] is not None:
                result[nf] = copy.deepcopy(payload[nf])
            elif nf in oc_res:
                result[nf] = default_from_contract_value(oc_res[nf])
                if nf not in ("summary_result",):
                    out["uncertainties"].append(
                        f"output_contract.result field '{nf}' had no payload content; preserved contract default"
                    )

    # Preserve top-level output_contract fields cleanly
    for field in extract_contract_fields(case):
        if field not in out:
            if field in payload:
                out[field] = copy.deepcopy(payload[field])
            elif field in result:
                out[field] = copy.deepcopy(result[field])
            elif field in oc_dict:
                out[field] = default_from_contract_value(oc_dict[field])
                out["uncertainties"].append(
                    f"output_contract field '{field}' had no content supplied by the payload; preserved contract default"
                )
            else:
                out[field] = None
                out["uncertainties"].append(
                    f"output_contract field '{field}' has no content supplied by the payload"
                )

    return out, warnings, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--payload", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    case, err = load_json_safe(args.case)
    if err:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2
    payload, err = load_json_safe(args.payload)
    if err:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2

    out, warnings, err = assemble(case, payload)
    for w in warnings:
        print("WARNING:", w, file=sys.stderr)
    if err:
        print("ERROR:", err, file=sys.stderr)
        return 2

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    print(
        "assembled:",
        args.out,
        "| findings:",
        len(out["result"].get("findings", [])),
        "| status:",
        out["status"]["code"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
