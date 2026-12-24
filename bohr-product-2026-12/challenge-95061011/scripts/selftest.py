"""Synthetic smoke tests for the multi-document comparison skill."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "scripts" / "run_compare.py"


def run(inp, out):
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(RUN), "--input", str(inp), "--output", str(out)], capture_output=True, text=True, encoding="utf-8", timeout=120)


def main():
    out = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        # 1) official-like example
        ex_out = t / "ex-out"
        cp = run(ROOT / "examples", ex_out)
        r = json.loads((ex_out / "result.json").read_text(encoding="utf-8"))
        out.append(("example_exit", cp.returncode == 0))
        out.append(("two_documents", len(r.get("documents", [])) == 2))
        out.append(("matrix_two_rows", len(r.get("comparison_matrix", [])) == 2))
        out.append(("field_values_located", all(c["cells"]["metric"]["status"] == "reported" for c in r["comparison_matrix"])))
        out.append(("source_locator_present", all(c["cells"]["metric"]["quote"] for c in r["comparison_matrix"])))
        out.append(("pollutant_conflict_flagged", any(d["dimension"] == "pollutant" for p in r["comparability_pairs"] for d in p["conflicting_dimensions"])))
        out.append(("noncomparable_pair", r["comparability_pairs"][0]["relation"] == "noncomparable"))
        out.append(("no_pooling", r["synthesis"]["performed"] is False))
        out.append(("contract_fields", all(k in r for k in ("comparison_matrix", "field_definitions", "comparability_pairs", "evidence", "synthesis", "unreported_conditions"))))
        out.append(("validation_passed", r["validation"]["passed"] is True and r["validation"]["post_write"]["passed"] is True))
        out.append(("conclusion_attributed", r["conclusion_comparisons"][0]["attribution_status"] == "attributed_to_condition_or_method_differences"))
        out.append(("no_bom", not (ex_out / "result.json").read_bytes().startswith(b"\xef\xbb\xbf")))

        # 2) missing field stays unreported, not guessed; unreported comparability dims listed
        d = t / "missing"; d.mkdir(); o = t / "missing-out"
        (d / "case.json").write_text(json.dumps({"case_id": "missing"}), encoding="utf-8")
        (d / "task.md").write_text("# Task instructions\nCompare papers honestly.\n", encoding="utf-8")
        (d / "comparison-workorder.json").write_text(json.dumps({"fields": ["metric", "conditions"]}), encoding="utf-8")
        (d / "materials").mkdir()
        (d / "materials" / "a.md").write_text("Metric: conversion\nUnits: %\n", encoding="utf-8")
        (d / "materials" / "b.md").write_text("Metric: conversion\nUnits: %\n", encoding="utf-8")
        cp = run(d, o); rm = json.loads((o / "result.json").read_text(encoding="utf-8"))
        cond_cells = [row["cells"]["conditions"] for row in rm["comparison_matrix"]]
        out.append(("missing_field_unreported", all(c["status"] == "unreported" and c["value"] is None for c in cond_cells)))
        out.append(("missing_field_listed", len(rm["unreported_conditions"]) >= 2))
        out.append(("unreported_dim_listed", any(u["kind"] == "comparability_dimension" and u["field"] == "pollutant" for u in rm["unreported_conditions"])))
        out.append(("single_unresolved_dimension_insufficient", all(p["relation"] == "insufficient_information" for p in rm["comparability_pairs"])))
        out.append(("task_md_clean_warnings", not any(len(str(w)) == 1 for w in rm.get("warnings", []))))

        # 3) task-only match without metric/units/3 dims stays insufficient_information
        dt = t / "taskonly"; dt.mkdir(); ot = t / "taskonly-out"
        (dt / "case.json").write_text(json.dumps({"case_id": "taskonly"}), encoding="utf-8")
        (dt / "materials").mkdir()
        (dt / "materials" / "a.md").write_text("Task: dye removal\n", encoding="utf-8")
        (dt / "materials" / "b.md").write_text("Task: dye removal\n", encoding="utf-8")
        cp = run(dt, ot); rt = json.loads((ot / "result.json").read_text(encoding="utf-8"))
        out.append(("task_only_insufficient", rt["comparability_pairs"][0]["relation"] == "insufficient_information"))

        # 4) JSON corpus paragraphs preserve exact source_document_id & paragraph_id, plus markdown bold & missing tokens
        dj = t / "jsonpara"; dj.mkdir(); oj = t / "jsonpara-out"
        (dj / "case.json").write_text(json.dumps({"case_id": "jsonpara"}), encoding="utf-8")
        (dj / "comparison-workorder.json").write_text(json.dumps({"fields": ["metric", "units", "conditions", "conclusion"]}), encoding="utf-8")
        (dj / "corpus.json").write_text(json.dumps({
            "documents": [
                {
                    "document_id": "doc-alpha",
                    "title": "Catalyst Alpha Study",
                    "paragraphs": [
                        {"paragraph_id": "sec2_p1", "text": "- **Metric**: conversion\n- **Units**: percent\n- **Conditions**: N/A"},
                        {"paragraph_id": "sec3_p4", "text": "Conclusion: 85% conversion achieved."},
                    ],
                },
                {
                    "document_id": "doc-beta",
                    "title": "Catalyst Beta Study",
                    "paragraphs": [
                        {"paragraph_id": "sec2_p2", "text": "Metric: conversion\nUnits: %\nConditions: 未报告"},
                        {"paragraph_id": "sec4_p1", "text": "Conclusion: 40% conversion achieved."},
                    ],
                },
            ]
        }, ensure_ascii=False), encoding="utf-8")
        cp = run(dj, oj); rj = json.loads((oj / "result.json").read_text(encoding="utf-8"))
        row_a = next(row for row in rj["comparison_matrix"] if row["document_id"] == "doc-alpha")
        out.append(("json_paragraph_id_preserved", row_a["cells"]["metric"]["paragraph_id"] == "sec2_p1" and row_a["cells"]["conclusion"]["paragraph_id"] == "sec3_p4"))
        out.append(("missing_tokens_unreported", row_a["cells"]["conditions"]["status"] == "unreported"))
        out.append(("unit_synonym_matched", any(m["dimension"] == "units" for m in rj["comparability_pairs"][0]["matching_dimensions"])))
        out.append(("unattributed_contradiction_flagged", rj["conclusion_comparisons"][0]["attribution_status"] == "unattributed_contradiction"))

        # 5) duplicate/multi-version detection & single-document partial
        dd = t / "dup"; dd.mkdir(); od = t / "dup-out"
        (dd / "case.json").write_text(json.dumps({"case_id": "dup"}), encoding="utf-8")
        (dd / "materials").mkdir()
        same_body = "# Identical Long Paper Title For Version Check\nMetric: conversion\nUnits: %\nConditions: 25 C\n"
        (dd / "materials" / "v1.md").write_text(same_body, encoding="utf-8")
        (dd / "materials" / "v2.md").write_text(same_body, encoding="utf-8")
        cp = run(dd, od); rd = json.loads((od / "result.json").read_text(encoding="utf-8"))
        out.append(("duplicate_version_warned", any("possible duplicate" in w or "multiple versions" in w for w in rd.get("warnings", []))))

        ds = t / "single"; ds.mkdir(); os_dir = t / "single-out"
        (ds / "case.json").write_text(json.dumps({"case_id": "single"}), encoding="utf-8")
        (ds / "paper1.md").write_text("Metric: conversion\nUnits: %\n", encoding="utf-8")
        cp = run(ds, os_dir); rs = json.loads((os_dir / "result.json").read_text(encoding="utf-8"))
        out.append(("single_doc_partial", rs["status"] == "partial"))

        # 6) empty and bad input never fabricate
        d2 = t / "empty"; d2.mkdir(); o2 = t / "empty-out"
        cp = run(d2, o2); re_res = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        out.append(("empty_honest", cp.returncode == 0 and re_res["status"] == "unable_to_determine" and not re_res["comparison_matrix"]))
        d3 = t / "bad"; d3.mkdir(); o3 = t / "bad-out"
        (d3 / "case.json").write_text("{bad", encoding="utf-8")
        cp = run(d3, o3); rb = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        out.append(("bad_input_honest", cp.returncode == 0 and rb["status"] == "input_error"))
    for n, ok in out:
        print(("PASS  " if ok else "FAIL  ") + n)
    k = sum(1 for _, ok in out if ok)
    print(f"SUMMARY: {k}/{len(out)} checks passed")
    return 0 if k == len(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
