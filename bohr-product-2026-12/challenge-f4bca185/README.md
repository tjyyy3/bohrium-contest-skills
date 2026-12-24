# Literature extraction cleaning

Minimal runnable Skill package. The example is synthetic, not an official case.

Requires `numpy` and `pandas` (top-level imports in `scripts/sci_core.py` and
`scripts/run_cleaning.py`; see `requirements.txt`). `openpyxl` is an optional
xlsx reader; CSV/JSON paths need no extra readers.

## Run
```bash
python -B scripts/run_cleaning.py --input /input --output /app/output
# local example
python -B scripts/run_cleaning.py --input examples/example_input --output examples/out
```

## Outputs
- `result.json` — bound output-contract fields, honest status, files, sources.
- `tables/cleaned_*.csv`, `tables/audit_*.csv`, `tables/field_issues.csv`, `tables/dq_field_summary.csv`
- `data_quality_report.json`, `report.md`, `trace.jsonl`, `environment.json`, `snapshot_manifest.json`, `rules_effective.json`
- code snapshot in `code/` for reproducibility.

## Guarantees
Original raw files are snapshotted; missing/invalid values are not imputed; unknown units stay unresolved; outliers are flagged, not dropped; duplicates are removed only by the declared identity key and every removal is audited; units keep original value plus conversion metadata.

## Checks
`python -B scripts/selftest.py` covers the synthetic example, empty input, and malformed JSON. Internal tests are not formal scores.
