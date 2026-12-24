"""Synthetic smoke tests for the paper-formula skill."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "scripts" / "run_formula.py"
MATH = """<math xmlns="http://www.w3.org/1998/Math/MathML" id="E1"><mrow><mi>E</mi><mo>=</mo><mfrac><mrow><mi>m</mi><msup><mi>c</mi><mn>2</mn></msup></mrow><mn>2</mn></mfrac></mrow></math>"""
DEFS = "where E is energy. where m is mass. where c is a constant."


def run(inp, out):
    return subprocess.run([sys.executable, "-B", str(RUN), "--input", str(inp), "--output", str(out)], capture_output=True, text=True, encoding="utf-8", timeout=120)


def main():
    out = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        # complete synthetic case
        d = t / "full"; d.mkdir(); o = t / "full-out"
        (d / "case.json").write_text(json.dumps({"case_id": "full", "output_contract": {"result_json_fields": ["formulas", "variable_table", "symbol_checks", "missing_information", "evidence"]}}), encoding="utf-8")
        (d / "paper.md").write_text(MATH + "\n\n" + DEFS + "\n", encoding="utf-8")
        cp = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        out.append(("full_exit", cp.returncode == 0))
        out.append(("formula_extracted", len(r.get("formulas", [])) == 1))
        out.append(("latex_has_frac", any("\\frac" in f.get("latex", "") for f in r.get("formulas", []))))
        out.append(("variables_extracted", len(r.get("variable_table", [])) >= 3))
        out.append(("all_contract_fields", all(k in r for k in ("formulas", "variable_table", "symbol_checks", "missing_information", "evidence"))))
        out.append(("full_success", r.get("status") == "success"))
        # no definitions -> partial and undefined symbols listed
        d2 = t / "nodefs"; d2.mkdir(); o2 = t / "nodefs-out"
        (d2 / "case.json").write_text(json.dumps({"case_id": "nodefs"}), encoding="utf-8")
        (d2 / "paper.xml").write_text(MATH, encoding="utf-8")
        cp = run(d2, o2); r2 = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        out.append(("nodefs_partial", r2.get("status") == "partial"))
        out.append(("nodefs_undefined", len(r2.get("symbol_checks", [])) >= 1 and bool(r2["symbol_checks"][0].get("variables_without_prose_definition"))))
        # no formula must not invent one
        d3 = t / "noformula"; d3.mkdir(); o3 = t / "noformula-out"
        (d3 / "case.json").write_text(json.dumps({"case_id": "noformula"}), encoding="utf-8")
        (d3 / "paper.txt").write_text("A paper with no equation and no numeric data.", encoding="utf-8")
        cp = run(d3, o3); r3 = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        out.append(("noformula_honest", r3.get("status") == "unable_to_determine" and r3.get("formulas") == []))
        # bad and empty inputs
        d4 = t / "bad"; d4.mkdir(); o4 = t / "bad-out"
        (d4 / "case.json").write_text("{bad", encoding="utf-8")
        cp = run(d4, o4); r4 = json.loads((o4 / "result.json").read_text(encoding="utf-8"))
        out.append(("bad_no_fabrication", cp.returncode == 0 and r4.get("status") == "input_error"))
        d5 = t / "empty"; d5.mkdir(); o5 = t / "empty-out"
        cp = run(d5, o5); r5 = json.loads((o5 / "result.json").read_text(encoding="utf-8"))
        out.append(("empty_no_fabrication", cp.returncode == 0 and r5.get("status") == "input_error"))
        raw = (o / "result.json").read_bytes()
        out.append(("utf8_no_bom", not raw.startswith(b"\xef\xbb\xbf")))
    for n, ok in out:
        print(("PASS  " if ok else "FAIL  ") + n)
    k = sum(1 for _, ok in out if ok)
    print(f"SUMMARY: {k}/{len(out)} checks passed")
    return 0 if k == len(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
