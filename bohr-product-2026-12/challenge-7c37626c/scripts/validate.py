#!/usr/bin/env python3
"""Standalone validator for formula parsing and mathematical reasoning outputs.

Usage: python -B scripts/validate.py --result /app/output/result.json [--case /input/case.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sci_core

VALID_DEF_STATUSES = {"defined_in_text", "context_inferred", "not_defined_in_material"}


def _balanced_braces(latex: str) -> bool:
    depth = 0
    i = 0
    while i < len(latex):
        if latex[i] == "\\":
            i += 2
            continue
        if latex[i] == "{":
            depth += 1
        elif latex[i] == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def validate_formula_result(result_path, case_path=None):
    basic = sci_core.validate_result_basic(result_path, case_path=case_path)
    checks = list(basic.get("checks", []))
    issues = list(basic.get("issues", []))
    p = Path(result_path)
    if not p.exists():
        return basic
    raw_bytes = p.read_bytes()
    no_bom = not raw_bytes.startswith(b"\xef\xbb\xbf")
    checks.append({"check": "utf8_no_bom", "passed": no_bom, "detail": "ok" if no_bom else "BOM present"})
    if not no_bom:
        issues.append("UTF-8 BOM present")
    try:
        res = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        return basic

    formulas = res.get("formulas") or []
    f_loc_ok = all(
        isinstance(f, dict) and f.get("latex") and isinstance(f.get("source"), dict)
        and f["source"].get("source_id") and f["source"].get("locator")
        for f in formulas
    )
    checks.append({"check": "formula_sources_present", "passed": f_loc_ok, "detail": len(formulas)})
    if not f_loc_ok:
        issues.append("some formulas lack latex or source locator")

    brace_ok = all(_balanced_braces(f.get("latex", "")) for f in formulas if isinstance(f, dict))
    checks.append({"check": "latex_braces_balanced", "passed": brace_ok, "detail": len(formulas)})
    if not brace_ok:
        issues.append("unbalanced LaTeX braces in extracted formulas")

    vtable = res.get("variable_table") or []
    vt_ok = all(
        isinstance(v, dict)
        and v.get("definition_status") in VALID_DEF_STATUSES
        and (v.get("definition_status") != "defined_in_text" or bool(v.get("first_defined_at") or (v.get("source") and v.get("source") != "none")))
        for v in vtable
    )
    checks.append({"check": "variable_provenance_valid", "passed": vt_ok, "detail": len(vtable)})
    if not vt_ok:
        issues.append("invalid definition_status or missing locator for defined_in_text variable")

    status = res.get("status")
    missing = res.get("missing_information") or []
    if not formulas and status != "input_error":
        honest_empty = status in ("partial", "unable_to_determine", "insufficient_evidence") and bool(missing)
    else:
        honest_empty = True
    checks.append({"check": "honest_missing_formula_handling", "passed": honest_empty, "detail": status})
    if not honest_empty:
        issues.append("empty formulas must not report success without missing_information")

    secret_hit = bool(re.search(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})", raw_bytes.decode("utf-8", errors="replace")))
    checks.append({"check": "no_secret_tokens", "passed": not secret_hit, "detail": "clean" if not secret_hit else "secret_pattern_detected"})
    if secret_hit:
        issues.append("potential secret token in result.json")

    n_pass = sum(1 for c in checks if c["passed"])
    return {
        "passed": n_pass == len(checks),
        "n_pass": n_pass,
        "n_fail": len(checks) - n_pass,
        "n_warn": 0,
        "checks": checks,
        "issues": issues,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--case", default=None)
    args = ap.parse_args(argv)
    report = validate_formula_result(args.result, case_path=args.case)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
