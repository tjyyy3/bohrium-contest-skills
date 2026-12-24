---
name: paper-formula-parse-check
description: Parse formulas actually present in paper materials (publisher XML/MathML or LaTeX text), preserve exact structures, symbols, and source locators, build an evidence-grounded variable table, audit symbol consistency, dimensional consistency, derivation steps, and numeric assignments, and handle missing-formula branches honestly without reconstruction.
---

# Paper formula parse and check

## Use and limits
Use when `/input` contains paper extracts, publisher XML (`artifacts/publisher-source.xml`, `artifacts/source-formulas.xml`), MathML, formula text, variable definitions, derivation prose, or numeric assignments. This skill extracts and audits **what actually exists**:
- If a case has no formula representation, no per-item predictions, or no raw recomputation data, audit any explicitly stated metrics/conditions and report `partial`, `insufficient_evidence`, or `unable_to_determine` with missing items listed.
- Never infer formulas from discipline/topic labels, never guess unstated definitions as `defined_in_text`, and never fill unknown values with zero.

## Workflow
1. Read `/input/case.json`, `/input/task.md`, and all supplied files.
   - If `artifacts/publisher-source.xml` and `artifacts/source-formulas.xml` are present, use `source-formulas.xml` for verified MathML node IDs/structures and `publisher-source.xml` for surrounding section/paragraph definitions, labels, and assumptions; do not replace structured MathML with linearized prose.
   - If only an unextracted `.pdf` is present, extract text first with the environment's `pdf-text-tool` (or report `pdf_requires_text_extraction` if unavailable).
2. Run:
   `python -B scripts/run_formula.py --input /input --output /app/output`
3. Review `formulas.json`:
   - Every formula must keep its `formula_id`, source `source_id`, structured XML/line `locator`, and LaTeX preserving fractions, sub/superscripts, roots, fences, limits (`<munderover>`), `<semantics>` presentation child, Greek symbols, and units.
   - Verify automated MathML conversion against the original XML/PDF where needed.
4. Review `variable_table.csv`:
   - Distinguish `defined_in_text` (with `first_defined_at` file/line/XML locator), `context_inferred` (e.g., subscripted variant inheriting a defined base symbol), and `not_defined_in_material`.
   - Record explicit `unit` (`stated_in_text` vs `not_stated`) and `value_range` (`stated_in_text` vs `not_stated`). Never promote guesses into `defined_in_text`.
5. Audit symbol consistency and dimensional analysis (`symbol_report.json`):
   - Check `symbol_checks` for undefined symbols across formulas; never silently rename variables.
   - Inspect `dimensional_checks`: `consistent`, `dimensional_mismatch`, or `unable_to_determine` (when units are missing or expression is non-algebraic).
6. Numeric verification (`numeric_checks`):
   - Only when explicit numeric assignments exist in the material. Record substituted values, computed RHS, stated LHS (if any), and discrepancy (`verified`, `sign_error_mismatch`, `numeric_mismatch`, `conflicting_assignments`, or `insufficient_evidence` listing missing inputs).
7. Derivation steps and conditions (`derivation_steps`, `assumptions`, `boundary_conditions`):
   - Cite exact source locators, cross-equation references (`Eq. (...)`), assumptions, approximations, and boundary/initial conditions found in prose. If no derivation steps are present, report `explicit_derivation_steps` in `missing_information`.
8. Missing-formula / missing-raw-data branch:
   - Check `explicit_metrics_and_conditions` (reported metrics, sample sizes, thresholds, inclusion conditions with locators) and set status to `partial` or `insufficient_evidence` when derivation/recomputation objects are absent.
9. Validate and write final `/app/output/result.json`:
   `python -B scripts/validate.py --result /app/output/result.json --case /input/case.json`
   Confirm every original `output_contract` field, `case_id`, honest `status`, `sources`, `uncertainty`, and `missing_information` are populated.

## Output
`formulas`, `variable_table`, `symbol_checks`, `symbol_consistency`, `dimensional_checks`, `numeric_checks`, `derivation_steps`, `boundary_conditions`, `explicit_metrics_and_conditions`, `missing_information`, `evidence`, `sources`, `uncertainty`, `files`.
Allowed statuses: `success`, `partial`, `insufficient_evidence`, `unable_to_determine`, `refused`, `failed`, `input_error` (follow case contract if specified).

## Files
- `scripts/run_formula.py` — CLI entry point producing `result.json`, `formulas.json`, `variable_table.csv`, and `symbol_report.json`.
- `scripts/formula_core.py` — Publisher XML/MathML/LaTeX parser, symbol provenance, dimensional analysis, numeric substitution, and derivation/metric extraction.
- `scripts/sci_core.py` — Input/output-contract binding and schema validation helpers.
- `scripts/validate.py` — Standalone output-contract and formula-audit validator.
- `scripts/selftest.py` — Synthetic test suite (not official cases).
- `examples/` — Minimal synthetic example only; proof of interface, not an official answer.
