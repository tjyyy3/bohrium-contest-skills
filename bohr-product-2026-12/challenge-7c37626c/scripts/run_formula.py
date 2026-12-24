#!/usr/bin/env python3
"""Extract paper formulas and build an auditable result.

Usage: python -B scripts/run_formula.py --input /input --output /app/output
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sci_core
from formula_core import build_formula_result


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args(argv)
    inp, out = Path(args.input), Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    case, task_md = sci_core.load_case(inp)
    if not case and not task_md:
        case = {"case_id": "unknown", "input_error": "no case.json or task.md"}
        payload = {
            "formulas": [], "variable_table": [], "symbol_checks": [],
            "dimensional_checks": [], "numeric_checks": [],
            "symbol_consistency": {"status": "unable_to_determine", "undefined": [], "inferred": []},
            "derivation_steps": [], "boundary_conditions": [],
            "explicit_metrics_and_conditions": [],
            "missing_information": ["input"], "evidence": [], "sources": [],
            "assumptions": [], "uncertainties": ["no readable input"],
        }
        status = "input_error"
    else:
        try:
            res = build_formula_result(case, task_md, inp)
            status = res["status"]
            consistency_status = (
                "partial" if (res["undefined_symbols"] or res["inferred_symbols"])
                else ("covered" if res["formulas"] else "unable_to_determine")
            )
            evidence = [
                {
                    "source_id": f["source"]["source_id"],
                    "locator": f["source"]["locator"],
                    "formula_id": f["formula_id"],
                }
                for f in res["formulas"]
            ]
            for m in res["explicit_metrics_and_conditions"]:
                evidence.append({
                    "source_id": m["source_id"],
                    "locator": m["locator"],
                    "kind": m["kind"],
                    "name": m["name"],
                })
            payload = {
                "formulas": res["formulas"],
                "variable_table": res["variable_table"],
                "symbol_checks": res["symbol_checks"],
                "symbol_consistency": {
                    "status": consistency_status,
                    "undefined": res["undefined_symbols"],
                    "inferred": res["inferred_symbols"],
                },
                "dimensional_checks": res["dimensional_checks"],
                "numeric_checks": res["numeric_checks"],
                "explicit_numeric_assignments": res["explicit_numeric_assignments"],
                "derivation_steps": res["derivation_steps"],
                "boundary_conditions": res["boundary_conditions"],
                "explicit_metrics_and_conditions": res["explicit_metrics_and_conditions"],
                "evidence": evidence,
                "missing_information": res["missing_information"],
                "sources": res["sources"],
                "assumptions": res["assumptions"],
                "uncertainties": res["limitations"],
            }
        except Exception as exc:
            status = "input_error"
            payload = {
                "formulas": [], "variable_table": [], "symbol_checks": [],
                "dimensional_checks": [], "numeric_checks": [],
                "symbol_consistency": {"status": "unable_to_determine", "undefined": [], "inferred": []},
                "derivation_steps": [], "boundary_conditions": [],
                "explicit_metrics_and_conditions": [],
                "missing_information": ["processing_error"], "evidence": [], "sources": [],
                "assumptions": [], "uncertainties": [str(exc)],
            }
    files = {}
    files["formulas.json"] = sci_core.write_json(out / "formulas.json", payload.get("formulas", []))
    vp = out / "variable_table.csv"
    rows = payload.get("variable_table", [])
    with vp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "symbol", "definition", "definition_status",
                "unit", "unit_status", "value_range", "range_status", "source",
            ],
        )
        w.writeheader()
        for row in rows:
            w.writerow({k: row.get(k, "") for k in w.fieldnames})
    files["variable_table.csv"] = str(vp)
    files["symbol_report.json"] = sci_core.write_json(
        out / "symbol_report.json",
        {
            "checks": payload.get("symbol_checks", []),
            "symbol_consistency": payload.get("symbol_consistency", {}),
            "dimensional_checks": payload.get("dimensional_checks", []),
            "numeric": payload.get("numeric_checks", []),
            "derivation_steps": payload.get("derivation_steps", []),
            "boundary_conditions": payload.get("boundary_conditions", []),
        },
    )
    result = sci_core.build_result(
        case, payload, files=files, sources=payload.get("sources", []),
        status=status, limitations=payload.get("uncertainties", []),
    )
    result["run_status"] = status
    checks = [
        {"check": "input_readable", "passed": status != "input_error", "detail": status},
        {
            "check": "honest_status_consistent",
            "passed": bool(payload.get("formulas")) or (
                status in ("partial", "unable_to_determine", "insufficient_evidence", "input_error")
                and bool(payload.get("missing_information"))
            ),
            "detail": f"formulas={len(payload.get('formulas', []))}, status={status}",
        },
        {
            "check": "evidence_locators",
            "passed": all(e.get("source_id") and e.get("locator") for e in payload.get("evidence", [])),
            "detail": len(payload.get("evidence", [])),
        },
        {
            "check": "defined_symbols_have_locators",
            "passed": all(
                bool(v.get("first_defined_at"))
                for v in payload.get("variable_table", [])
                if v.get("definition_status") == "defined_in_text"
            ),
            "detail": len(payload.get("variable_table", [])),
        },
    ]
    n_pass = sum(1 for c in checks if c["passed"])
    result["validation"] = {
        "passed": n_pass == len(checks),
        "n_pass": n_pass,
        "n_fail": len(checks) - n_pass,
        "n_warn": 0,
        "checks": checks,
        "issues": [c["check"] for c in checks if not c["passed"]],
    }
    if not payload.get("formulas"):
        result.setdefault("warnings", []).append("no formula extracted from supplied materials")
    sci_core.write_json(out / "result.json", result)
    print(f"wrote {out / 'result.json'} status={status} formulas={len(payload.get('formulas', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
