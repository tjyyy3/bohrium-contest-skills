# Paper formula parsing & math-symbol review skill

A compact, auditable skill for extracting formulas and reviewing symbol definitions,
dimensions, derivation steps, and numeric assignments from text/XML paper materials
(`.xml` incl. JATS publisher XML & MathML, `.html`/`.xhtml`, `.md`, `.txt`, `.tex`,
`.json`, `.yaml/.yml`, `.csv/.tsv`).

PDFs are not parsed directly by the scripts: extract text first (e.g. with the
environment's `pdf-text-tool`) and place the extracted text in the input directory.
`scripts/sci_core.py` imports `numpy` and `pandas` (provided by the evaluation
environment's scientific-python stack; see `requirements.txt`).

## Run

```bash
python -B scripts/run_formula.py --input <input_dir> --output <output_dir>
python -B scripts/validate.py --result <output_dir>/result.json --case <input_dir>/case.json
```

`result.json` binds all `output_contract` fields from `case.json` (or the contract
document), and always records `case_id`, honest `status`, `formulas` with XML/line
locators, `variable_table` distinguishing `defined_in_text` / `context_inferred` /
`not_defined_in_material` (plus units, value ranges, and `first_defined_at` locators),
`symbol_checks`, `dimensional_checks`, `numeric_checks`, `derivation_steps`,
`explicit_metrics_and_conditions`, and `missing_information`.

## Minimal Synthetic Example (`examples/`)

Invocation (synthetic fixture only; not an official challenge case):

```bash
python -B scripts/run_formula.py --input examples --output /tmp/formula_demo_out
```

Illustrative synthetic output excerpt (`示例输出（合成）`):

```json
{
  "case_id": "synthetic-formula-demo",
  "status": "success",
  "formulas": [
    {
      "formula_id": "E1",
      "latex": "E=\\frac{mc^{2}}{2}",
      "source": {"source_id": "materials/formula.md", "locator": "line 5 (char 67)"},
      "variables": ["E", "c", "m"]
    }
  ],
  "dimensional_checks": [
    {"formula_id": "E1", "status": "unable_to_determine", "missing_units_for": ["c"]}
  ],
  "numeric_checks": [
    {"formula_id": "E1", "status": "insufficient_evidence", "assigned_inputs": {"c": 3.0}, "missing_values_for": ["m"]}
  ]
}
```

## Self-test

```bash
python -B scripts/selftest.py
```

All fixtures in `examples/` and `scripts/selftest.py` are synthetic interface checks,
not official competition cases or answers.
