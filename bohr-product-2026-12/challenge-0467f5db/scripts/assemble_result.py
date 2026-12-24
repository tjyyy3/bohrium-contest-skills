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

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--evidence", default="")
    args = ap.parse_args(argv)
    try:
        case = load(args.case)
        analysis = load(args.analysis)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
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
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
        if isinstance(ev, list):
            evidence = ev
    cov = analysis.get("coverage") if isinstance(analysis.get("coverage"), dict) else {}
    missed = analysis.get("missed_classification") if isinstance(analysis.get("missed_classification"), list) else []
    inconclusive = [m for m in missed if isinstance(m, dict) and m.get("classification") == "inconclusive"]
    unresolved_amb = [h for h in (analysis.get("hit_matrix") or []) if isinstance(h, dict) and h.get("status") == "ambiguous"]
    limits = [str(x) for x in (analysis.get("limits") or [])]
    partial_markers = ("missing", "no search records", "unattributed", "fallback", "只出现在记录中", "empty")
    if cov.get("coverage") is None:
        if any("retrieval records missing" in x.lower() for x in limits):
            reason = "retrieval records missing (reference-set statistics computed; coverage marked missing)"
        else:
            reason = "coverage denominator/numerator unavailable (missing reference set or eligible items)"
        status = {"code": "unable_to_determine", "reason": reason}
    elif inconclusive or unresolved_amb:
        status = {"code": "partial", "reason": "some omissions inconclusive or matches ambiguous; see uncertainties"}
    elif any(any(m in x.lower() for m in partial_markers) for x in limits):
        status = {"code": "partial", "reason": "; ".join(limits)}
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
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"out": args.out, "status": status["code"], "n_evidence": len(evidence)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
