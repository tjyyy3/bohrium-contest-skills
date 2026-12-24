"""Synthetic end-to-end self-tests for the paper-formula skill."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "scripts" / "run_formula.py"
VAL = ROOT / "scripts" / "validate.py"

sys.path.insert(0, str(ROOT / "scripts"))
import run_formula as run_mod  # noqa: E402
import validate as val_mod  # noqa: E402

MATH = """<math xmlns="http://www.w3.org/1998/Math/MathML" id="E1"><mrow><mi>E</mi><mo>=</mo><mfrac><mrow><mi>m</mi><msup><mi>c</mi><mn>2</mn></msup></mrow><mn>2</mn></mfrac></mrow></math>"""
DEFS = "where E is energy in J. where m is mass in kg. where c is velocity in m/s."


def run(inp, out, via_cli=False):
    if via_cli:
        return subprocess.run(
            [sys.executable, "-B", str(RUN), "--input", str(inp), "--output", str(out)],
            capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
    rc = run_mod.main(["--input", str(inp), "--output", str(out)])
    return subprocess.CompletedProcess([str(RUN)], rc, "", "")


def main():
    out = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)

        # 1. Complete synthetic case + units + dimensional analysis + numeric verification
        d = t / "full"; d.mkdir(); o = t / "full-out"
        (d / "case.json").write_text(json.dumps({
            "case_id": "full",
            "output_contract": {
                "result_json_fields": ["formulas", "variable_table", "symbol_checks", "dimensional_checks", "numeric_checks", "missing_information", "evidence"],
                "allow_empty_fields": ["missing_information"],
            },
        }), encoding="utf-8")
        (d / "paper.md").write_text(
            MATH + "\n\n" + DEFS + "\nGiven m = 2.0 kg, c = 3.0 m/s, and E = 9.0 J.\n",
            encoding="utf-8",
        )
        cp = run(d, o, via_cli=True); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        vrep = val_mod.validate_formula_result(o / "result.json", d / "case.json")
        vt = {row["symbol"]: row for row in r.get("variable_table", [])}
        out.append(("full_exit", cp.returncode == 0))
        out.append(("formula_extracted", len(r.get("formulas", [])) == 1))
        out.append(("latex_has_frac", any("\\frac" in f.get("latex", "") for f in r.get("formulas", []))))
        out.append(("units_accurate", vt.get("E", {}).get("unit") == "J" and vt.get("m", {}).get("unit") == "kg" and vt.get("c", {}).get("unit") == "m/s"))
        out.append(("def_locator_present", bool(vt.get("E", {}).get("first_defined_at", {}).get("locator"))))
        out.append(("dim_consistent", any(c.get("status") == "consistent" for c in r.get("dimensional_checks", []))))
        out.append(("numeric_verified", any(c.get("status") == "verified" for c in r.get("numeric_checks", []))))
        out.append(("all_contract_fields", all(k in r for k in ("formulas", "variable_table", "symbol_checks", "dimensional_checks", "numeric_checks", "missing_information", "evidence"))))
        out.append(("full_success", r.get("status") == "success"))
        out.append(("validator_passes_full", vrep["passed"]))

        # 2. MathML <semantics> + <annotation> + <munderover> + Greek + subscript preservation
        d_xml = t / "xml"; (d_xml / "artifacts").mkdir(parents=True); o_xml = t / "xml-out"
        (d_xml / "case.json").write_text(json.dumps({"case_id": "xml-semantics"}), encoding="utf-8")
        pub_xml = """<article><sec id="s1"><title>Model</title>
        <p id="p1">Assuming steady state, combining Eq. (E2) gives the weighted sum.</p>
        <disp-formula id="E2"><label>(2)</label>
        <math xmlns="http://www.w3.org/1998/Math/MathML" id="m2">
          <semantics>
            <mrow><mi>α</mi><mo>=</mo><munderover><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>N</mi></munderover><msub><mi>w</mi><mi>i</mi></msub></mrow>
            <annotation encoding="application/x-tex">\\alpha = \\sum_{i=1}^{N} w_i</annotation>
          </semantics>
        </math></disp-formula>
        <def-list><def-item><term>α</term><def>total weight</def></def-item>
        <def-item><term>N</term><def>number of terms</def></def-item></def-list>
        </sec></article>"""
        sub_xml = """<formulas><formula id="E2">
        <math xmlns="http://www.w3.org/1998/Math/MathML" id="m2">
          <semantics>
            <mrow><mi>α</mi><mo>=</mo><munderover><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>N</mi></munderover><msub><mi>w</mi><mi>i</mi></msub></mrow>
            <annotation encoding="application/x-tex">\\alpha = \\sum_{i=1}^{N} w_i</annotation>
          </semantics>
        </math></formula></formulas>"""
        (d_xml / "artifacts" / "publisher-source.xml").write_text(pub_xml, encoding="utf-8")
        (d_xml / "artifacts" / "source-formulas.xml").write_text(sub_xml, encoding="utf-8")
        cp_x = run(d_xml, o_xml); rx = json.loads((o_xml / "result.json").read_text(encoding="utf-8"))
        f0 = rx["formulas"][0]
        vvars = set(f0.get("variables", []))
        out.append(("xml_deduped", len(rx["formulas"]) == 1 and bool(f0["source"].get("also_in"))))
        out.append(("semantics_no_concat", "application/x-tex" not in f0["latex"] and f0["latex"].count("\\sum") == 1))
        out.append(("munderover_upper_kept", "^{N}" in f0["latex"] and "_{i=1}" in f0["latex"]))
        out.append(("greek_not_split", "alpha" in vvars and not {"l", "p", "h"}.issubset(vvars)))
        out.append(("derivation_step_extracted", len(rx.get("derivation_steps", [])) >= 1 and "E2" in rx["derivation_steps"][0].get("referenced_equations", [])))

        # 3. Dimensional mismatch + numeric mismatch detection
        d_bad_phys = t / "dimfail"; d_bad_phys.mkdir(); o_bp = t / "dimfail-out"
        (d_bad_phys / "case.json").write_text(json.dumps({"case_id": "dimfail"}), encoding="utf-8")
        (d_bad_phys / "paper.md").write_text(
            r"$$F = m \cdot v$$" + "\nwhere F is force in N. where m is mass in kg. where v is speed in m/s.\n"
            + "With m = 2.0 kg, v = 3.0 m/s, F = 10.0 N.\n",
            encoding="utf-8",
        )
        cp_bp = run(d_bad_phys, o_bp); rbp = json.loads((o_bp / "result.json").read_text(encoding="utf-8"))
        out.append(("dim_mismatch_caught", any(c.get("status") == "dimensional_mismatch" for c in rbp.get("dimensional_checks", []))))
        out.append(("num_mismatch_caught", any(c.get("status") == "numeric_mismatch" for c in rbp.get("numeric_checks", []))))
        out.append(("mismatch_is_partial", rbp.get("status") == "partial"))

        # 4. No definitions -> partial and undefined symbols listed
        d2 = t / "nodefs"; d2.mkdir(); o2 = t / "nodefs-out"
        (d2 / "case.json").write_text(json.dumps({"case_id": "nodefs"}), encoding="utf-8")
        (d2 / "paper.xml").write_text(MATH, encoding="utf-8")
        cp = run(d2, o2); r2 = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        out.append(("nodefs_partial", r2.get("status") == "partial"))
        out.append(("nodefs_undefined", len(r2.get("symbol_checks", [])) >= 1 and bool(r2["symbol_checks"][0].get("variables_without_prose_definition"))))

        # 5. Missing-formula branch with explicit metrics/conditions -> partial, zero fabrication
        d_miss = t / "missmetrics"; d_miss.mkdir(); o_miss = t / "missmetrics-out"
        (d_miss / "case.json").write_text(json.dumps({"case_id": "missmetrics"}), encoding="utf-8")
        (d_miss / "paper.md").write_text("Reported accuracy = 0.91 under threshold >= 0.5 with sample size n = 120. No equation XML or raw data provided.\n", encoding="utf-8")
        cp_m = run(d_miss, o_miss); rm = json.loads((o_miss / "result.json").read_text(encoding="utf-8"))
        vm = val_mod.validate_formula_result(o_miss / "result.json", d_miss / "case.json")
        out.append(("missing_formula_partial_metrics", rm.get("status") == "partial" and rm.get("formulas") == [] and len(rm.get("explicit_metrics_and_conditions", [])) >= 1))
        out.append(("validator_passes_missing_branch", vm["passed"] and rm["validation"]["passed"]))

        # 6. No formula and no metrics -> unable_to_determine
        d3 = t / "noformula"; d3.mkdir(); o3 = t / "noformula-out"
        (d3 / "case.json").write_text(json.dumps({"case_id": "noformula"}), encoding="utf-8")
        (d3 / "paper.txt").write_text("A paper with no equation and no numeric data.", encoding="utf-8")
        cp = run(d3, o3); r3 = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        out.append(("noformula_honest", r3.get("status") == "unable_to_determine" and r3.get("formulas") == []))

        # 7. Bad and empty inputs -> input_error
        d4 = t / "bad"; d4.mkdir(); o4 = t / "bad-out"
        (d4 / "case.json").write_text("{bad", encoding="utf-8")
        cp = run(d4, o4); r4 = json.loads((o4 / "result.json").read_text(encoding="utf-8"))
        out.append(("bad_no_fabrication", cp.returncode == 0 and r4.get("status") == "input_error"))
        d5 = t / "empty"; d5.mkdir(); o5 = t / "empty-out"
        cp = run(d5, o5); r5 = json.loads((o5 / "result.json").read_text(encoding="utf-8"))
        out.append(("empty_no_fabrication", cp.returncode == 0 and r5.get("status") == "input_error"))

        # 8. CLI validate.py exit 0
        cp_v = subprocess.run([sys.executable, "-B", str(VAL), "--result", str(o / "result.json"), "--case", str(d / "case.json")], capture_output=True, text=True, encoding="utf-8", timeout=120)
        out.append(("validate_cli_exit0", cp_v.returncode == 0))

    for n, ok in out:
        print(("PASS  " if ok else "FAIL  ") + n)
    k = sum(1 for _, ok in out if ok)
    print(f"SUMMARY: {k}/{len(out)} checks passed")
    return 0 if k == len(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
