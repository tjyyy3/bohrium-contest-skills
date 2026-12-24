# Paper formula parsing & math-symbol review skill

A compact skill for extracting formulas and reviewing symbol definitions from
text-based paper materials (`.md`, `.txt`, `.tex`, `.json`, `.xml` incl. MathML,
`.yaml/.yml`, `.csv/.tsv`). PDFs are not read directly by the script: convert
them to text first (e.g. with the platform's pdf-text-tool) and place the text
in the input directory. Requires `numpy`/`pandas` (top-level imports in
`scripts/sci_core.py`; provided by the evaluation environment's
scientific-python stack; see `requirements.txt`).

## Run

```bash
python -B scripts/run_formula.py --input <input_dir> --output <output_dir>
```

`result.json` follows the `output_contract` found in `case.json` (or the
contract document), and always contains `case_id`, `status`, formulas with
source locations, variable definitions with `defined_in_text` / `inferred` /
`not_defined_in_material`, symbol consistency checks, and explicit missing
information. The skill never invents unstated definitions; missing symbols lead
to `partial` and are listed.

## Self-test

```bash
python -B scripts/selftest.py
```

Synthetic fixtures only; they are not official cases.
