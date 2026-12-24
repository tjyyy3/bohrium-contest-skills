# Illustrative Example Output Summary (Non-Formal Sample)

> **Notice**: This file illustrates the expected interface and output structure on the synthetic corpus in `examples/sample_library/`. It is **not** a formal competition test case or benchmark score.

## Example Invocation (`python -B -X utf8`)

```bash
python -B -X utf8 scripts/index_kb.py --input-dir examples/sample_library --output-dir /tmp/scikb_work
python -B -X utf8 scripts/retrieve_kb.py --index /tmp/scikb_work/kb_index.json --from-index-questions --output /tmp/scikb_work/retrieval_results.json
python -B -X utf8 scripts/package_answer.py --index /tmp/scikb_work/kb_index.json --qa-draft examples/sample_qa_draft.json --retrieval /tmp/scikb_work/retrieval_results.json --case-json examples/sample_library/case.json --output-dir /tmp/scikb_out
python -B -X utf8 scripts/validate_output.py --result /tmp/scikb_out/result.json --index /tmp/scikb_work/kb_index.json --case-json examples/sample_library/case.json --output /tmp/scikb_out/validation_report.json
```

## Illustrative Results Observed on `examples/sample_library`

- **Inventory**: 9 files across 6 directories (`.md`, `.json`, `.xml`, `.csv`, `.restricted`), 1 SHA-256 duplicate cluster (`SOP_catalyst_prep_v2_copy.md` -> `DOC-005`), 1 supersession chain (`DOC-005` supersedes `DOC-004`), 1 permission-restricted asset (`DOC-007`).
- **Q1 (Multi-hop + version freshness)**: `answered` — cites `DOC-005@L13-L13` (`520 deg C for 3 h under flowing Ar`) and hops via `DOC-005@L16-L16` to `DOC-008@$.xrd_acceptance` (`Cu2O (111) reflection at 2theta = 36.4 deg +/- 0.2 deg`).
- **Q2 (Cross-document conflict)**: `answered_with_conflict` — preserves both Team A (`61.2%` at `DOC-002@L13-L13` / `DOC-001@row_2`) and Team B (`47.5%` at `DOC-003@/lab_report/section[1]/p[1][@id='P1']`) without averaging.
- **Q3 (Unanswerable)**: `insufficient_evidence` — abstains honestly and specifies missing XPS Cu 2p3/2 data for `CAT-11`.
- **Q4 (Restricted asset)**: `permission_restricted` — explains PI authorization requirement for `DOC-007`.
- **Q5 (Historical comparison)**: `answered` under `query_scope: "historical"` — compares `DOC-004` (`450 deg C / 2 h`) vs `DOC-005` (`520 deg C / 3 h`) + `VERSION_NOTES.md`.
- **Validator**: `15/15` invariants passed (`error_count: 0`).
