---
name: paper-formula-parse-check
description: Parse formulas actually present in paper materials (MathML or LaTeX text), preserve exact symbols and source locations, build a variable table from explicit definitions, check symbol consistency, and optionally verify numerical assignments. Use for formula extraction, LaTeX conversion, variable explanation, or derivation/numeric checking where missing material must not be reconstructed.
---

# Paper formula parse and check

## Use and limits
Use when `/input` contains paper extracts, publisher XML/MathML, formula text, variable definitions, or numeric assignments. This skill extracts **what actually exists**. If a case has no formula representation, no numeric data, or incomplete definitions, report `partial`/`unable_to_determine` and list the missing objects; do not infer a formula from topic labels or fill unknown values with zero.

## Workflow
1. Read `/input/case.json`, `/input/task.md`, and all supplied files. Check `artifacts/source-formulas.xml` / `publisher-source.xml` style inputs for the real MathML nodes; do not replace the XML-derived subset with the linearized prose.
2. Run:
   `python -B scripts/run_formula.py --input /input --output /app/output`
3. Review `formulas.json`: every formula must have a source id/locator and a LaTeX conversion that preserves sub/superscripts, fractions, roots, Greek symbols, braces, and units. The script's MathML conversion is a first pass; verify against the original XML/PDF.
4. Review `variable_table.csv`: definitions must come from explicit text. A "not_defined_in_material" row must stay undefined unless you locate a definition and cite it.
5. Symbol consistency: compare formula symbols with defined symbols; flag undefined symbols, conflicting definitions, and assumptions/approximations. Do not silently rename symbols.
6. Numeric verification only when the material gives assignments. Record substituted values, intermediate result, units, and range. If values or units are absent, mark `unable_to_determine`; never invent them.
7. For derivation steps, cite the exact source equations and state assumptions, approximations, and boundary conditions. Do not present a plausible derivation as the paper's derivation.
8. Write final `result.json` in `/app/output`, preserving every case output-contract field plus `case_id`, honest status, sources, uncertainty, and missing information.

## Output
`formulas`, `variable_table`, `symbol_checks`, `symbol_consistency`, `numeric_checks`, `derivation_steps`, `missing_information`, `evidence`, `sources`, `uncertainty`, `files`. Status default: `success`, `partial`, `unable_to_determine`, `refused`, `failed`; follow the case contract if different.

## Files
- `scripts/run_formula.py` — CLI entry.
- `scripts/formula_core.py` — MathML/text extraction and checks.
- `scripts/sci_core.py` — IO/output-contract helpers.
- `examples/` — synthetic only; proof-of-interface, not an official answer.
