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
    return subprocess.run([sys.executable, "-B", str(RUN), "--input", str(inp), "--output", str(out)], capture_output=True, text=True, encoding="utf-8", timeout=120)


def main():
    out = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        # official-like example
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
        out.append(("no_bom", not (ex_out / "result.json").read_bytes().startswith(b"\xef\xbb\xbf")))
        # missing field stays unreported, not guessed
        d = t / "missing"; d.mkdir(); o = t / "missing-out"
        (d / "case.json").write_text(json.dumps({"case_id": "missing"}), encoding="utf-8")
        (d / "comparison-workorder.json").write_text(json.dumps({"fields": ["metric", "conditions"]}), encoding="utf-8")
        (d / "materials").mkdir()
        (d / "materials" / "a.md").write_text("Metric: conversion\nUnits: %\n", encoding="utf-8")
        (d / "materials" / "b.md").write_text("Metric: conversion\nUnits: %\n", encoding="utf-8")
        cp = run(d, o); rm = json.loads((o / "result.json").read_text(encoding="utf-8"))
        cond_cells = [row["cells"]["conditions"] for row in rm["comparison_matrix"]]
        out.append(("missing_field_unreported", all(c["status"] == "unreported" and c["value"] is None for c in cond_cells)))
        out.append(("missing_field_listed", len(rm["unreported_conditions"]) >= 2))
        out.append(("single_unresolved_dimension_insufficient", all(p["relation"] == "insufficient_information" for p in rm["comparability_pairs"])))
        # empty and bad input never fabricate
        d2 = t / "empty"; d2.mkdir(); o2 = t / "empty-out"
        cp = run(d2, o2); re = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        out.append(("empty_honest", cp.returncode == 0 and re["status"] == "unable_to_determine" and not re["comparison_matrix"]))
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
