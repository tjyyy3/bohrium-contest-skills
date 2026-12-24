# Minimal Invocation Example (Illustrative Only)

> **Note**: This example uses the synthetic fixture `examples/minimal_case.json` solely to demonstrate the interface, commands, and output structure. It is **not** a formal evaluation case or pre-generated test answer.

## Commands

```bash
# 1. Inspect case schema, output_contract, candidate fields, and conflict clues
python -B -X utf8 scripts/screen.py inspect --case examples/minimal_case.json

# 2. Run deterministic screening, version merging, conflict adjudication, and ranking
python -B -X utf8 scripts/screen.py run --case examples/minimal_case.json --out /tmp/lit_example_out

# 3. Validate all outputs, score arithmetic, verbatim quotes, and coverage
python -B -X utf8 validate_output.py --dir /tmp/lit_example_out --case examples/minimal_case.json
```

## Expected Behavior on `examples/minimal_case.json`

- **Version merging**: `ex_preprint` (`bioRxiv`, 2022, `10.1101/...`) is merged into canonical published record `ex_pub` (`Journal of Applied Physics`, 2023, `10.1063/...`) with `merge_reason="preprint_published_match"`, reducing 7 raw records to 6 unique canonical papers.
- **Core evidence (`#1`)**: `ex_pub` satisfies `I1`, `I2`, and `I3` with verbatim abstract and title quotes and achieves the highest weighted score.
- **Title-keyword trap handling**: `ex_title_trap` matches `I1`/`I2` only in its title with zero abstract support; its `evidence_depth` sub-score is penalized (`0.35`) and it is downgraded to `method_reference` with `title_only_match_risk` and `needs_human=true` rather than falsely ranked as `core_evidence`.
- **Conflict adjudication**: `ex_conflict` has `R1=include` vs `R2=exclude`, so it is escalated to `pending` (`triage_bucket="conflict_adjudication"`, `needs_human=true`) with an explicit `human_review_prompt` and `suggested_label="core_evidence"`.
- **Stub abstract detection**: `ex_no_abs` (`"No abstract available."`) is recognized as a non-informative stub abstract and routed to `pending` (`triage_bucket="insufficient_info"`).
- **Clean exclusions**: `ex_review` is excluded by `E1`/`E_STUDY_TYPE` (`review`), and `ex_offtopic` is excluded cleanly (`no_inclusion_criteria_matched`) instead of bloating the `pending` queue.
- **Generated files**: `result.json`, `screened.json`, and `screening_report.md`.
