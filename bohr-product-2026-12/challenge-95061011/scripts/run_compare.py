#!/usr/bin/env python3
"""Run the multi-document comparison skill.

Usage: python -B scripts/run_compare.py --input <dir> --output <dir>
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from doc_core import (  # noqa: E402
    build_report,
    dimension_specs,
    discover_documents,
    field_specs,
    load_workorder,
)
from sci_core import (  # noqa: E402
    build_result,
    check_contract_fields,
    contract_allow_empty,
    load_case,
    output_contract,
    validate_result_basic,
    write_json,
    write_text,
)


def _attach_validation(result, case, result_path, input_dir):
    """Contract pre-check + post-write validation, written into result.json.

    Mirrors run_cleaning.py: an output_contract_fields check over the resolved
    contract (empty containers only pass when the contract explicitly allows
    them), then validate_result_basic re-reads the written file.
    """
    checks = []
    _, fields = output_contract(case)
    if fields:
        issues = check_contract_fields(result, fields, allow_empty=contract_allow_empty(case))
        checks.append({"check": "output_contract_fields", "passed": not issues, "detail": issues})
    validation = {"checks": checks,
                  "passed": all(c["passed"] for c in checks),
                  "n_pass": sum(1 for c in checks if c["passed"]),
                  "n_fail": sum(1 for c in checks if not c["passed"])}
    result["validation"] = validation
    write_json(result_path, result)
    case_path = input_dir / "case.json"
    post = validate_result_basic(result_path, case_path if case_path.exists() else None)
    result["validation"]["post_write"] = post
    write_json(result_path, result)
    return result


def _case_id(case, input_dir):
    cid = case.get("case_id") or case.get("id")
    if not cid and (input_dir / "case.json").exists():
        cid = input_dir.name
    return str(cid or input_dir.name)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Align multiple documents into a field matrix and test comparability")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    input_dir = Path(args.input)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    case, _task_md = load_case(input_dir)
    input_broken = (input_dir / "case.json").exists() and not case
    if not case:
        case = {"case_id": _case_id({}, input_dir)}
    warnings = []
    if not input_dir.is_dir() or input_broken:
        result = build_result(case, {"workorder": {}, "documents": [], "comparison_matrix": [], "comparability_pairs": [], "evidence": []},
                              status="input_error", warnings=warnings,
                              errors=["Input directory is missing or case.json is not a valid JSON object."])
        _attach_validation(result, case, out_dir / "result.json", input_dir)
        print(f"wrote {out_dir / 'result.json'} status=input_error")
        return 0
    workorder, wo_path = load_workorder(input_dir)
    if not workorder and isinstance(case.get("workorder"), dict):
        workorder = case["workorder"]
    elif not workorder and any(k in case for k in ("documents", "corpus", "papers", "fields", "comparability_dimensions")):
        workorder = case
    if not workorder:
        if (input_dir / "comparison-workorder.json").exists():
            warnings.append("comparison-workorder.json exists but could not be parsed as a valid JSON object; using defaults")
        else:
            warnings.append("comparison-workorder.json not found; using the case and default field schema")
    docs = discover_documents(input_dir, workorder)
    for d in docs:
        for w in d.get("warnings", []):
            warnings.append(f"{d.get('document_id')}: {w}")
    specs = field_specs(workorder)
    dims = dimension_specs(workorder)
    report = build_report(workorder, docs, specs, dims)
    readable_docs = [d for d in docs if not d.get("unreadable") and (d.get("paragraphs") or d.get("fields"))]
    status = "success"
    errors = []
    if not docs or not readable_docs:
        status = "unable_to_determine"
        errors.append("No readable documents found under the input directory.")
    elif len(readable_docs) == 1:
        status = "partial"
        warnings.append("Only one readable document found; a single-paper summary is not a multi-document comparison.")
    elif len(readable_docs) < len(docs):
        status = "partial"
        warnings.append("One or more documents could not be read; comparison covers only readable documents.")
    elif not report["comparison_matrix"]:
        status = "partial"
    report["titles"] = report.get("documents", [])
    # Append-only files table.
    files = {}
    result_path = out_dir / "result.json"
    files["result.json"] = str(result_path)
    md_lines = ["# Multi-document comparison", "", "## Documents", ""]
    for d in report["documents"]:
        flag = " [UNREADABLE]" if d.get("unreadable") else ""
        md_lines.append(f"- `{d['document_id']}` — {d.get('title') or ''} ({d['n_paragraphs']} paragraphs){flag}")
    md_lines += ["", "## Comparison matrix", ""]
    fields = [s["name"] for s in specs]
    md_lines.append("| document_id | " + " | ".join(fields) + " |")
    md_lines.append("|---|" + "|".join(["---"] * len(fields)) + "|")
    for row in report["comparison_matrix"]:
        vals = []
        for f in fields:
            c = row["cells"].get(f, {})
            v = c.get("value")
            if v is None or c.get("status") != "reported":
                vals.append("UNREPORTED")
            else:
                loc = c.get("paragraph_id") or c.get("locator")
                txt = str(v).replace("|", "/").replace("\n", " ")
                vals.append(f"{txt} [{loc}]" if loc else txt)
        md_lines.append(f"| {row['document_id']} | " + " | ".join(vals) + " |")
    md_lines += ["", "## Comparability", ""]
    for p in report["comparability_pairs"]:
        cc = p.get("conclusion_consistency", {})
        md_lines.append(
            f"- {p['documents']}: **{p['relation']}**; "
            f"conflicts={[d['dimension'] for d in p['conflicting_dimensions']]}; "
            f"missing={[d['dimension'] for d in p['unreported_dimensions']]}; "
            f"conclusion={cc.get('status')} ({cc.get('attribution_status')})"
        )
    if report["conflicts"]:
        md_lines += ["", "## Conflicts", ""]
        for c in report["conflicts"]:
            md_lines.append(
                f"- {c['documents']} `{c['dimension']}`: {c['values'][0]} [{c['paragraph_ids'][0]}] vs "
                f"{c['values'][1]} [{c['paragraph_ids'][1]}]"
            )
    if report["unreported_conditions"]:
        md_lines += ["", "## Unreported conditions", ""]
        for u in report["unreported_conditions"]:
            md_lines.append(f"- `{u['document_id']}` `{u['field']}` ({u['kind']}): unreported")
    md_lines += ["", "## Synthesis", "", report["synthesis"]["reason"], ""]
    md_path = out_dir / "comparison.md"
    write_text(md_path, "\n".join(md_lines))
    files["comparison.md"] = str(md_path)
    csv_path = out_dir / "comparison_matrix.csv"
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["document_id"] + fields)
        for row in report["comparison_matrix"]:
            w.writerow([row["document_id"]] + [("" if row["cells"].get(f, {}).get("value") is None else row["cells"][f]["value"]) for f in fields])
    files["comparison_matrix.csv"] = str(csv_path)
    ev_path = out_dir / "evidence.json"
    write_json(ev_path, report["evidence"])
    files["evidence.json"] = str(ev_path)
    payload = dict(report)
    payload["files"] = files
    payload["errors"] = errors
    payload["changes"] = [
        {"action": "read", "detail": f"{len(docs)} documents read; no values inferred without source locators"},
        {"action": "compare", "detail": f"{len(report['comparability_pairs'])} document pairs assessed"},
    ]
    sources = [{"source_document_id": d["document_id"], "title": d.get("title"), "path": d.get("path")} for d in docs]
    res = build_result(case, payload, files=files, sources=sources, status=status, warnings=warnings, errors=errors,
                       limitations=["Comparability is judged only from fields reported in supplied materials; unreported dimensions stay unresolved.",
                                    "No quantitative pooling is performed across noncomparable datasets, units, materials, pollutants or budgets."])
    _attach_validation(res, case, result_path, input_dir)
    print(f"wrote {result_path} status={res.get('status')} documents={len(docs)} pairs={len(report['comparability_pairs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
