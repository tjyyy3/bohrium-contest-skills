---
name: literature-extraction-cleaning
description: Clean and standardize table rows extracted from papers. Preserve row identity and source context, apply declared unit/number/format rules, flag missing, unknown, conflicting, duplicate, and out-of-range values, and emit row-level audit trails. Use when a task provides extracted experimental records plus a data dictionary, unit rules, QC rules, or a cleaning work order.
---

# Literature extraction cleaning

## When to use
Use on a supplied extraction table (CSV/TSV/XLSX or SQLite-exported table) with a work order, data dictionary, unit/number-region rules, or QC rules. This is **extracted literature records**, not raw experimental data. Do not pool different experiments, conditions, sources, or substances unless the supplied identity/key rules explicitly allow it.

## Workflow
1. Read `/input/case.json`, `/input/task.md`, the work order, dictionary, and rules. Read `/input/materials` too. Record version/source and any missing rule file.
2. Inspect the raw table without changing it. Confirm the row-identity fields; a row must remain traceable to its source sheet/line/paper.
3. Run:
   `python -B scripts/run_cleaning.py --input /input --output /app/output`
4. Check each produced file:
   - cleaned table (must retain source row id and context);
   - `audit`/row-change log (before → after, rule id, source row);
   - field-level issues (`missing`, `unknown_unit`, `out_of_range`, `unresolved_conflict`, `duplicate`);
   - quality/coverage report and `result.json`.
5. Never impute missing or invalid measurements. Keep `missing`, `not_tested`, `below_detection`, and true `0` distinct. Unknown units stay unknown; do not guess. Literal conversion does not decide a scientific conflict; leave a conflict for confirmation.
6. Duplicate detection uses declared identity; "same values" is a merge candidate, not proof of the same experiment. Record rejected merge suggestions.
7. Preserve original units and values; write conversion formula/factor/precision in the audit. Use interval arithmetic for ranges rather than converting only one endpoint.
8. Report mapped/unmapped fields and any column that cannot be identified. Preserve the case output-contract fields and `case_id` in `result.json`; set honest status and uncertainty.

## Boundaries
- Empty/malformed input: `failed` with a reason (or the case contract's own error value), no fabricated rows.
- If no rules/dictionary exist, use only conservative safe operations and list every unnumbered heuristic; do not invent a rule library.
- The script requires numpy/pandas (top-level imports in `scripts/sci_core.py` and `scripts/run_cleaning.py`; see `requirements.txt`). openpyxl is optional for Excel; CSV/JSON paths need no extra readers.
- Result status follows the case contract; this runner emits `ok`, `partial`, or `failed` (empty/unreadable input ends as `failed`).

## Files
`scripts/run_cleaning.py` (entry), `scripts/sci_core.py` (rules/units/IO). See `README.md` and synthetic `examples/`.
