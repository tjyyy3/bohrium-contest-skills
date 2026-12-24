# Illustrative Usage Example (NOT a Formal Competition Case)

> Note: All files in `examples/sample_case/` and `examples/sample_work/` are **synthetic illustrative materials** constructed solely to demonstrate the Skill's 2-command CLI, deterministic audit gates, and output schema. They are not formal test cases or official answers.

## Mandatory 2-Command Invocation

Run from any working directory using `python3 -B -X utf8` (use `python -B -X utf8` on Windows):

```bash
# Command 1: Inspect case.json & ingest corpus sources
python3 -B -X utf8 /skills/weekly-skill/scripts/pipeline.py inspect \
  --input-dir examples/sample_case \
  --work-dir /tmp/dr_example_work

# Command 2: Compile DAG/coverage matrix, audit claims & conflicts, assemble & validate output
python3 -B -X utf8 /skills/weekly-skill/scripts/pipeline.py finalize \
  --work-dir /tmp/dr_example_work \
  --output-dir /tmp/dr_example_out \
  --case-json examples/sample_case/case.json \
  --workspace examples/sample_work/research_workspace.json
```

## Expected Illustrative Output Summary

- `result.json` (`status="ok"`, `case_id="example-li6ps5cl-interface-001"`):
  - `sources`: 4 deduplicated sources (`SRC_CHEN2023`, `SRC_KIM2024`, `SRC_PATEL2024`, `SRC_LIU2022_COMM`)
  - `coverage_matrix`: 3 sub-questions across 2 topological waves (`SQ1_OXIDE_PERF`, `SQ2_HYBRID_PERF` -> `SQ3_PRESSURE_CONF`)
  - `replanning_log`: 1 conflict-driven Wave 2 replanning round
  - `evidence_matrix`: 6/6 verified locator-pinned items (`citation_trace_rate=1.0`, `sq_coverage_rate=1.0`)
  - `conflicts`: 2 condition-explained analyses resolving `SRC_CHEN2023` (25 MPa) vs `SRC_KIM2024` (1.5 MPa) CCD divergence and `SRC_PATEL2024` 4.1 V vs >4.3 V cutoff boundary (`conflict_resolution_rate=1.0`)
  - `verification_summary`: `passed=true`, `critical_count=0`, `major_count=0`
- Companion artifacts: `report.md`, `evidence_matrix.csv`, `trace.jsonl`, `validation_report.json`.
