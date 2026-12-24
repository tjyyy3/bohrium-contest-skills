#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble analysis.json into a result.json envelope with case_id/status.

Usage:
  python -B scripts/assemble_result.py --case case.json --analysis analysis.json --out result.json

It never invents evidence: evidence comes only from analysis["evidence"] or an
explicit --evidence file. Missing evidence leaves the list empty (validator
then warns) rather than fabricating.
"""
import argparse
import json
import sys

sys.dont_write_bytecode = True

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields")
SCHEMA_META_KEYS = {"$schema", "$id", "type", "title", "description", "properties", "required", "additionalProperties", "definitions", "$defs"}


def _reject_nonfinite(tok):
    raise ValueError("non-finite JSON constant not allowed: %s" % tok)


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f, parse_constant=_reject_nonfinite)


def _extract_contract_names(obj):
    out = []
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                n = item.get("name") or item.get("field") or item.get("key")
                if isinstance(n, str) and n.strip():
                    out.append(n.strip())
        return out
    if not isinstance(obj, dict):
        return out
    if isinstance(obj.get("properties"), dict) or isinstance(obj.get("required"), list):
        if isinstance(obj.get("required"), list):
            out.extend(str(x).strip() for x in obj["required"] if isinstance(x, str) and x.strip())
        if isinstance(obj.get("properties"), dict):
            out.extend(str(k).strip() for k in obj["properties"].keys() if str(k).strip())
        return out
    for wrap in ("schema", "fields", "required_fields", "output_fields", "top_level_fields"):
        if wrap in obj and isinstance(obj[wrap], (dict, list)):
            out.extend(_extract_contract_names(obj[wrap]))
    if out:
        return out
    for k in obj.keys():
        sk = str(k).strip()
        if sk and sk not in SCHEMA_META_KEYS:
            out.append(sk)
    return out


def contract_fields(case):
    out = []
    for key in CONTRACT_KEYS:
        if key in case:
            out.extend(_extract_contract_names(case.get(key)))
    return list(dict.fromkeys(out))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--evidence", default="")
    ap.add_argument("--extra", default="")
    args = ap.parse_args(argv)
    try:
        case = load(args.case)
        analysis = load(args.analysis)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    if not isinstance(case, dict) or not isinstance(analysis, dict):
        print("ERROR: case and analysis must be JSON objects", file=sys.stderr)
        return 2
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        print("ERROR: case.json has no non-empty case_id", file=sys.stderr)
        return 2
    evidence = analysis.get("evidence")
    if not isinstance(evidence, list):
        evidence = []
    if args.evidence:
        try:
            ev = load(args.evidence)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
        if isinstance(ev, list):
            evidence = ev
    extra = {}
    if args.extra:
        try:
            ex = load(args.extra)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
        if not isinstance(ex, dict):
            print("ERROR: --extra must be a JSON object", file=sys.stderr)
            return 2
        extra = ex
    cov = analysis.get("coverage") if isinstance(analysis.get("coverage"), dict) else {}
    missed = analysis.get("missed_classification") if isinstance(analysis.get("missed_classification"), list) else []
    inconclusive = [m for m in missed if isinstance(m, dict) and m.get("classification") == "inconclusive"]
    unresolved_amb = [h for h in (analysis.get("hit_matrix") or []) if isinstance(h, dict) and h.get("status") == "ambiguous"]
    limits = [str(x) for x in (analysis.get("limits") or [])]
    partial_markers = (
        "missing", "no search records", "unattributed", "只出现在记录中", "empty",
        "timeout", "error", "failed", "rate_limit", "permission", "truncated",
        "skipped non-object", "duplicate query_id",
    )
    def _is_partial_limit(text):
        low = text.lower()
        if low.startswith("assigned fallback "):
            return False
        return any(m in low for m in partial_markers)
    if cov.get("coverage") is None:
        if any("retrieval records missing" in x.lower() for x in limits):
            reason = "retrieval records missing (reference-set statistics computed; coverage marked missing)"
        else:
            reason = "coverage denominator/numerator unavailable (missing reference set or eligible items)"
        status = {"code": "unable_to_determine", "reason": reason}
    elif inconclusive or unresolved_amb:
        status = {"code": "partial", "reason": "some omissions inconclusive or matches ambiguous; see uncertainties"}
    elif any(_is_partial_limit(x) for x in limits):
        status = {"code": "partial", "reason": "; ".join(x for x in limits if _is_partial_limit(x))}
    else:
        status = {"code": "success", "reason": ""}
    uncertainties = []
    for m in inconclusive:
        uncertainties.append("inconclusive omission %s: %s" % (m.get("reference_id"), m.get("evidence")))
    for h in unresolved_amb:
        uncertainties.append("ambiguous match for %s: %s" % (h.get("reference_id"), h.get("evidence")))
    if analysis.get("limits"):
        for x in analysis["limits"]:
            uncertainties.append("limit: %s" % x)
    if not analysis.get("case_id"):
        analysis = dict(analysis, case_id=case_id)
    result = {"case_id": case_id, "result": analysis, "evidence": evidence,
              "status": status, "uncertainties": uncertainties}
    for k, v in extra.items():
        if k not in ("case_id", "result", "evidence", "status", "uncertainties"):
            result[k] = v
    missing_contract = []
    for field in contract_fields(case):
        if field.startswith("result."):
            sub = field[len("result."):]
            if sub not in analysis:
                missing_contract.append(field)
        elif field not in result:
            if field in analysis:
                result[field] = analysis[field]
            else:
                missing_contract.append(field)
    if missing_contract:
        print("WARNING: output_contract field(s) not populated automatically: %s" % ", ".join(missing_contract), file=sys.stderr)
    try:
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    except ValueError as exc:
        print("ERROR: non-finite value in result: %s" % exc, file=sys.stderr)
        return 1
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(payload + "\n")
    print(json.dumps({"out": args.out, "status": status["code"], "n_evidence": len(evidence)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
