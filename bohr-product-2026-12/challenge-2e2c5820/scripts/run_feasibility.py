#!/usr/bin/env python3
"""Run a transparent feasibility review and write /app/output/result.json.

Usage: python -B scripts/run_feasibility.py --input /input --output /app/output
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sci_core
from feasibility_core import review_plan


def validate(result, case, input_dir):
    checks = []
    ok = isinstance(result, dict)
    checks.append({"check": "result_is_object", "passed": ok, "detail": "dict" if ok else type(result).__name__})
    fields = sci_core.output_contract(case)[1]
    missing = [f for f in fields if f not in result]
    checks.append({"check": "contract_fields_present", "passed": not missing, "detail": missing})
    checks.append({"check": "case_id_present", "passed": bool(result.get("case_id")), "detail": result.get("case_id")})
    checks.append({"check": "status_present", "passed": bool(result.get("status")), "detail": result.get("status")})
    for f in result.get("findings", []):
        checks.append({"check": f"finding:{f['category']}:has_status", "passed": f.get("status") in ("covered", "partial", "missing"), "detail": f.get("status")})
    n_pass = sum(1 for c in checks if c["passed"])
    return {"passed": n_pass == len(checks), "n_pass": n_pass, "n_fail": len(checks) - n_pass, "n_warn": 0, "issues": [c["detail"] for c in checks if not c["passed"]], "checks": checks}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Review an experimental plan against supplied constraints.")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args(argv)
    input_dir = Path(args.input)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    case, task_md = sci_core.load_case(input_dir)
    if not case and not task_md:
        case = {"case_id": "unknown", "input_error": "no case.json or task.md"}
        status = "input_error"
        review = {"status": status, "findings": [], "review_matrix": [], "missing_information": ["input"], "confirmation_items": [], "risks": ["no readable input"], "evidence": [], "sources": [], "limitations": ["未找到 case.json/task.md"]}
    else:
        try:
            review = review_plan(case, task_md, input_dir)
            status = review["status"]
        except Exception as exc:
            status = "input_error"
            review = {"status": status, "findings": [], "review_matrix": [], "missing_information": ["processing_error"], "confirmation_items": [], "risks": [str(exc)], "evidence": [], "sources": [], "limitations": ["输入无法解析，未生成评审结论。"]}

    # Optional contract aliases supplied by the case.
    payload = {
        "summary": review.get("decision", ""),
        "feasibility_review": review,
        "review_matrix": review.get("findings", []),
        "plan_assessment": {"decision": review.get("decision"), "missing_information": review.get("missing_information", []), "status": status},
        "findings": review.get("findings", []),
        "evidence": review.get("evidence", []),
        "risks": review.get("risks", []),
        "confirmation_items": review.get("confirmation_items", []),
        "missing_information": review.get("missing_information", []),
        "uncertainties": review.get("limitations", []),
        "resource_check": review.get("resource_check", {}),
        "time_assessment": review.get("time_assessment", {}),
    }

    files = {}
    files["review_matrix.json"] = sci_core.write_json(output_dir / "review_matrix.json", review.get("findings", []))
    rows = []
    for f in review.get("findings", []):
        rows.append({"category": f["category"], "label": f["label"], "status": f["status"], "gap": f["gap"], "evidence": "; ".join(e.get("quote", "") for e in f.get("evidence", [])[:3])})
    csv_path = output_dir / "review_matrix.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["category", "label", "status", "gap", "evidence"])
        w.writeheader()
        w.writerows(rows)
    files["review_matrix.csv"] = str(csv_path)
    md = ["# Feasibility review", "", f"Status: **{status}**", "", "| 检查类 | 状态 | 缺口 | 证据（截断） |", "|---|---|---|---|"]
    for r in rows:
        md.append("| {label} | {status} | {gap} | {evidence} |".format(**{k: str(v).replace("|", "/").replace("\n", " ")[:220] for k, v in r.items()}))
    (output_dir / "review.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    files["review.md"] = str(output_dir / "review.md")

    result = sci_core.build_result(case, payload, files=files, sources=review.get("sources", []), status=status, limitations=review.get("limitations", []))
    # Official reading-task status vocabulary; preserve the rich internal status too.
    result["run_status"] = status
    result["validation"] = validate(result, case, input_dir)
    if not result["validation"]["passed"]:
        result.setdefault("warnings", []).append("internal validation found issues; see validation.checks")
    result_path = output_dir / "result.json"
    sci_core.write_json(result_path, result)
    print(f"wrote {result_path} status={status} findings={len(review.get('findings', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
