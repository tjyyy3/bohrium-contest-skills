---
name: multi-document-comparison
description: Build a common-field comparison matrix from multiple scientific documents, retain document/paragraph evidence, and test comparability of task, metric, units, material, pollutant and budget before synthesis. Use for literature comparison, method matrices and conflict explanation.
---

# Multi-document comparison and integration

Use this skill when the user supplies several papers/documents and a comparison
workorder. It never fills missing cells from domain labels, never pools unlike
datasets/units/materials, and always keeps the source document + paragraph
locator for every reported value.

## Inputs

- `/input/case.json` (case_id and any `output_contract`)
- `/input/comparison-workorder.json` (task, `fields`, `comparability_dimensions`,
  optional `documents` list) or the workorder embedded in `case.json`
- corpus files under `/input/materials`, `/input/corpus`, `/input/docs`,
  `/input/papers` or `/input/documents`: Markdown/text/JSON/XML/HTML, PDF
  (pypdf, PyMuPDF fallback) and DOCX when python-docx is available.

## Run

```bash
python -B scripts/run_compare.py --input /input --output /app/output
```

## Output (`/app/output/result.json`)

- `status`: `success` (≥2 readable documents with a matrix), `partial` (one
  document or incomplete workorder), `unable_to_determine` (no readable
  documents), `input_error` (unreadable/malformed input case). Never fabricated.
- `validation`: contract pre-check (`output_contract_fields`) plus a post-write
  re-read check (`post_write`) of the written `result.json`. Empty container
  fields pass only when the output contract explicitly allows them
  (`allow_empty_fields` / per-field `allow_empty: true`); missing, null or
  blank-string contract fields always fail the check.
- Every original `output_contract` field (resolved from `case.json`,
  `output-contract.md` or contract-like files) plus `case_id`.
- `workorder`, `documents`, `field_definitions`, `comparison_matrix` (per-document
  cells with value/paragraph_id/locator/quote/status/source_document_id),
  `comparison_table`, `comparability_pairs`, `comparability_summary`,
  `conclusion_comparisons` (consistent vs divergent_or_conflicting with
  condition/method attribution or unattributed contradiction flag),
  `conflicts`, `noncomparable_conditions`, `unreported_conditions` (both matrix
  fields and comparability dimensions), `synthesis` (explicitly
  `performed: false` when pooling is blocked, listing `comparable_subgroups`
  and `blocked_pairs`), `evidence`, `sources`, `warnings`, `errors`,
  `uncertainty`, `changes`, `files`.
- Files: `result.json`, `comparison.md`, `comparison_matrix.csv`,
  `evidence.json`.

## Method

1. Read the actual workorder and documents; do not trust titles or domain labels.
2. Align fields from the workorder (`fields` / `common_fields` /
   `field_dictionary`); defaults are study_object, data_source, method,
   conditions, metric, units, conclusion, limitations.
3. Extract values only from structured fields or explicit `Label: value` lines;
   quote the line and record paragraph id. Unreported cells stay null with
   status `unreported`.
4. Compare requested dimensions pairwise with NFKC/unit-synonym normalization.
   A conflict makes the pair `noncomparable`; missing `task` alignment, missing
   `metric`/`units`, or fewer than three matching dimensions makes it
   `insufficient_information`; only full sufficient alignment is
   `comparable_conditions_observed`. Assess `conclusion` consistency and
   attribute divergences to observed condition/method/dataset differences (or
   flag unattributed contradictions). Never average or pool across groups.
5. Detect duplicate or multi-version documents and write honest limits and
   unreported conditions into `result.json`.

## Limits and failure handling

PDF scans without a text layer cannot be read; the document is listed with a
warning and excluded fields remain unreported. Missing workorder uses defaults
and warns. Invalid JSON case yields `input_error` without invented content.
No network access is required.
