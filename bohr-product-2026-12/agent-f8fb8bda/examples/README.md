# Illustrative Usage Example (NOT a Formal Competition Case)

> Note: All files in `examples/sample_case/` and `examples/sample_work/` are **synthetic illustrative materials** constructed solely to demonstrate the Skill's CLI, verification rules, and output schema. They are not formal test cases or official answers.

## End-to-End Invocation

Run the full pipeline from `agent-f8fb8bda/` using `python -B -X utf8`:

```bash
python -B -X utf8 scripts/pipeline.py run-bundle \
  --input-dir examples/sample_case \
  --work-dir /tmp/dr_example_work \
  --output-dir /tmp/dr_example_out \
  --work-bundle examples/sample_work
```

Or run step-by-step (recommended during interactive Agent solving):

```bash
python -B -X utf8 scripts/pipeline.py inspect --input-dir examples/sample_case --work-dir /tmp/dr_work
python -B -X utf8 scripts/pipeline.py plan --inspection /tmp/dr_work/case_inspection.json --plan examples/sample_work/research_plan.json --work-dir /tmp/dr_work
python -B -X utf8 scripts/pipeline.py verify --corpus-index /tmp/dr_work/corpus_index.json --plan /tmp/dr_work/research_plan_compiled.json --screening examples/sample_work/screening_log.json --evidence examples/sample_work/evidence_records.json --conflicts examples/sample_work/conflicts.json --uncertainty examples/sample_work/uncertainty_and_gaps.json --synthesis examples/sample_work/synthesis_draft.json --work-dir /tmp/dr_work
python -B -X utf8 scripts/pipeline.py finalize --work-dir /tmp/dr_work --output-dir /tmp/dr_out --case-json examples/sample_case/case.json
```

## Expected Illustrative Output Summary

- `result.json` (`status="ok"`, `case_id="example-li6ps5cl-interface-001"`):
  - `sources`: 4 deduplicated sources (`SRC_CHEN2023`, `SRC_KIM2024`, `SRC_PATEL2024`, `SRC_LIU2022_COMM`)
  - `evidence_matrix`: 6/6 verified locator-pinned items (`citation_trace_rate=1.0`)
  - `conflicts`: 2 condition-explained analyses resolving the `SRC_CHEN2023` (25 MPa) vs `SRC_KIM2024` (1.5 MPa) CCD divergence and the `SRC_PATEL2024` 4.1 V vs >4.3 V cutoff boundary
  - `verification_summary`: `passed=true`, `critical_count=0`, `major_count=0`
- Companion artifacts: `report.md`, `evidence_matrix.csv`, `trace.jsonl`, `validation_report.json`.
