#!/usr/bin/env python3
"""Run a transparent feasibility review and write /app/output/result.json.

Usage: python -B scripts/run_feasibility.py --input /input --output /app/output
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sci_core
from feasibility_core import CATEGORIES, PLANNING_SCENARIO_NOTICE, review_plan

EXPECTED_CATEGORIES = [c[0] for c in CATEGORIES]


def _check_case_json_integrity(input_dir: Path) -> str | None:
    """Return an error string if case.json/task.json exists but is malformed JSON."""
    for name in ("case.json", "task.json"):
        p = input_dir / name
        if p.exists():
            try:
                obj = json.loads(sci_core.read_text(p))
                if not isinstance(obj, dict):
                    return f"{name} root must be a JSON object, got {type(obj).__name__}"
            except Exception as exc:
                return f"Malformed JSON in {name}: {exc}"
            break
    return None


def validate_written_result(result_path: Path, case: dict, input_dir: Path, output_dir: Path) -> dict:
    """Unified post-write validation using sci_core.validate_result_basic + domain checks."""
    case_path = None
    for name in ("case.json", "task.json"):
        if (input_dir / name).exists():
            case_path = input_dir / name
            break
    # Skip case_path contract check inside validate_result_basic when case.json itself is broken.
    basic_case_path = case_path if (case_path and not case.get("input_error")) else None
    basic = sci_core.validate_result_basic(result_path, case_path=basic_case_path)
    checks = list(basic["checks"])
    issues = list(basic["issues"])

    if not basic["passed"] and not result_path.exists():
        return basic

    result = json.loads(result_path.read_text(encoding="utf-8"))
    status = result.get("status")
    findings = result.get("findings", [])

    if status != "input_error":
        cats = [f.get("category") for f in findings if isinstance(f, dict)]
        cats_ok = cats == EXPECTED_CATEGORIES
        checks.append({"check": "seven_categories_present", "passed": cats_ok, "detail": cats})
        if not cats_ok:
            issues.append(f"expected 7 categories {EXPECTED_CATEGORIES}, got {cats}")
        for f in findings:
            st_ok = isinstance(f, dict) and f.get("status") in ("covered", "partial", "missing")
            checks.append({"check": f"finding:{f.get('category')}:has_status", "passed": st_ok, "detail": f.get("status")})
            if not st_ok:
                issues.append(f"invalid status for finding {f.get('category')}")
            ev_ok = all(isinstance(e, dict) and e.get("source_id") and e.get("locator") for e in f.get("evidence", []))
            if not ev_ok:
                checks.append({"check": f"finding:{f.get('category')}:evidence_locators", "passed": False, "detail": "missing source_id/locator"})
                issues.append(f"evidence missing source_id/locator in {f.get('category')}")

    for fname in ("review_matrix.json", "review_matrix.csv", "review.md"):
        fp = output_dir / fname
        f_ok = fp.exists() and fp.stat().st_size > 0
        checks.append({"check": f"artifact:{fname}", "passed": f_ok, "detail": str(fp)})
        if not f_ok:
            issues.append(f"missing or empty artifact {fname}")

    n_pass = sum(1 for c in checks if c["passed"])
    n_fail = len(checks) - n_pass
    return {
        "passed": n_fail == 0,
        "n_pass": n_pass,
        "n_fail": n_fail,
        "n_warn": 0,
        "issues": issues,
        "checks": checks,
    }


def _render_markdown(status: str, review: dict, rows: list[dict]) -> str:
    md = ["# Feasibility review", "", f"- Status: **{status}**", f"- Decision: **{review.get('decision', '')}**"]
    if review.get("recommended_version"):
        md.append(f"- Top-ranked version (by rubric readiness): **{review['recommended_version']}**")
    md.extend(["", "## Seven-category checklist", "", "| 检查类 | 状态 | 缺口 | 证据（截断） |", "|---|---|---|---|"])
    for r in rows:
        md.append("| {label} | {status} | {gap} | {evidence} |".format(**{k: str(v).replace("|", "/").replace("\n", " ")[:220] for k, v in r.items()}))

    vc = review.get("version_comparison") or []
    if len(vc) > 1:
        md.extend([
            "", "## Candidate version comparison", "",
            "| Version | Decision | Covered | Missing | Blockers | Out-of-domain | Total (h) | Cost | Ethics approved |",
            "|---|---|---:|---:|---:|---:|---:|---:|---|",
        ])
        for v in vc:
            md.append(
                f"| {v['version_id']} | {v['decision']} | {v['covered_categories']} | {v['missing_categories']} | "
                f"{v['blockers_count']} | {v['out_of_domain_params']} | {v['effective_total_hours']} | "
                f"{v['known_resource_cost']} | {v['ethics_approved']} |"
            )

    rc = review.get("resource_check") or {}
    sb = rc.get("status_breakdown") or {}
    if sb:
        md.extend(["", "## Resource status (4-state + unmatched)", ""])
        for k in ("已具备", "可外协", "需采购", "不具备", "未在供给文本中查到"):
            items = sb.get(k) or []
            if items:
                names = [x["plan_term"] if isinstance(x, dict) else str(x) for x in items]
                md.append(f"- **{k}**: {', '.join(names[:20])}")

    ta = review.get("time_assessment") or {}
    if ta.get("effective_total_hours") is not None:
        md.extend([
            "", "## Time arithmetic", "",
            f"- Step sum: {ta.get('step_sum_hours')} h ({ta.get('step_sum_days')} d); "
            f"Stated total: {ta.get('stated_total_hours')} h; "
            f"Effective total (incl. wait): {ta.get('effective_total_hours')} h ({ta.get('effective_total_days')} d); "
            f"Within limit: {ta.get('within_limit')}",
        ])

    md.extend(["", "## Boundary notice", "", PLANNING_SCENARIO_NOTICE])
    return "\n".join(md) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Review an experimental plan against supplied constraints.")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args(argv)
    input_dir = Path(args.input)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    json_err = _check_case_json_integrity(input_dir)
    case, task_md = sci_core.load_case(input_dir) if not json_err else ({}, "")
    errors = []

    if json_err:
        case = {"case_id": "unknown", "input_error": json_err}
        status = "input_error"
        errors.append(json_err)
        review = {
            "status": status, "decision": "input_error", "findings": [], "review_matrix": [],
            "missing_information": ["valid_case_json"], "confirmation_items": [],
            "risks": [json_err], "evidence": [], "sources": [],
            "limitations": [json_err],
        }
    elif not case and not task_md:
        case = {"case_id": "unknown", "input_error": "no case.json or task.md"}
        status = "input_error"
        errors.append("no case.json or task.md")
        review = {
            "status": status, "decision": "input_error", "findings": [], "review_matrix": [],
            "missing_information": ["input"], "confirmation_items": [],
            "risks": ["no readable input"], "evidence": [], "sources": [],
            "limitations": ["未找到 case.json/task.md"],
        }
    else:
        try:
            review = review_plan(case, task_md, input_dir)
            status = review["status"]
        except Exception as exc:
            status = "input_error"
            errors.append(str(exc))
            review = {
                "status": status, "decision": "input_error", "findings": [], "review_matrix": [],
                "missing_information": ["processing_error"], "confirmation_items": [],
                "risks": [str(exc)], "evidence": [], "sources": [],
                "limitations": ["输入无法解析，未生成评审结论。"],
            }

    payload = {
        "summary": review.get("decision", ""),
        "decision": review.get("decision", ""),
        "recommended_version": review.get("recommended_version"),
        "feasibility_review": review,
        "review_matrix": review.get("findings", []),
        "plan_assessment": {
            "decision": review.get("decision"),
            "recommended_version": review.get("recommended_version"),
            "missing_information": review.get("missing_information", []),
            "blockers": review.get("blockers", []),
            "conditions_to_proceed": review.get("conditions_to_proceed", []),
            "status": status,
        },
        "findings": review.get("findings", []),
        "evidence": review.get("evidence", []),
        "risks": review.get("risks", []),
        "blockers": review.get("blockers", []),
        "conditions_to_proceed": review.get("conditions_to_proceed", []),
        "confirmation_items": review.get("confirmation_items", []),
        "missing_information": review.get("missing_information", []),
        "uncertainties": review.get("limitations", []),
        "assumptions": review.get("assumptions", []),
        "resource_check": review.get("resource_check", {}),
        "time_assessment": review.get("time_assessment", {}),
        "cost_assessment": review.get("cost_assessment", {}),
        "parameter_check": review.get("parameter_check", {}),
        "ethics_safety": review.get("ethics_safety", {}),
        "version_reviews": review.get("version_reviews", []),
        "version_comparison": review.get("version_comparison", []),
        "unreadable_materials": review.get("unreadable_materials", []),
    }

    files = {}
    files["review_matrix.json"] = sci_core.write_json(output_dir / "review_matrix.json", review.get("findings", []))
    rows = [
        {
            "category": f["category"], "label": f["label"], "status": f["status"],
            "gap": f["gap"], "evidence": "; ".join(e.get("quote", "") for e in f.get("evidence", [])[:3]),
        }
        for f in review.get("findings", [])
    ]
    csv_path = output_dir / "review_matrix.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["category", "label", "status", "gap", "evidence"])
        w.writeheader()
        w.writerows(rows)
    files["review_matrix.csv"] = str(csv_path)
    md_text = _render_markdown(status, review, rows)
    files["review.md"] = sci_core.write_text(output_dir / "review.md", md_text)

    result = sci_core.build_result(
        case, payload, files=files, sources=review.get("sources", []),
        status=status, errors=errors or None, limitations=review.get("limitations", []),
    )
    result["run_status"] = status
    result_path = output_dir / "result.json"
    sci_core.write_json(result_path, result)

    # Post-write validation on the serialized JSON and artifact files.
    validation = validate_written_result(result_path, case, input_dir, output_dir)
    sci_core.add_validation(result, validation, files=files)
    if not validation["passed"]:
        result.setdefault("warnings", []).append("internal validation found issues; see validation.checks")
    sci_core.write_json(result_path, result)

    ok_final, msg_final = sci_core.validate_json_file(result_path)
    if not ok_final:
        raise RuntimeError(f"Post-write JSON verification failed for {result_path}: {msg_final}")

    print(f"wrote {result_path} status={status} findings={len(review.get('findings', []))} validation_passed={validation['passed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
