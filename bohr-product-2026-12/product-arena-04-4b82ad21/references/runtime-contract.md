# Harbor Runtime Contract & Execution Budget

## 1. Directory & File Contract
- **Skill installation path**: `/skills/weekly-skill` (UTF-8 text only; <= 50 files, <= 500 KB/file, <= 2 MB total; no symlinks, no binaries, no `__pycache__`).
- **Inputs**: `/input/case.json` and `/input/task.md`, plus whatever real material files exist under `/input/` (`.pdf`, `.bib`, `.ris`, `.json`, `.md`, `.txt`, `.tex`, `.csv`, `.docx`).
- **Working directory**: `/app/work` (intermediate artifacts: `case_inspection.json`, `literature_catalog.json`, `manuscript_facts.json`, `writing_blueprint.json`, `related_work_matrix.csv`, `draft_sections.json`, `trace.jsonl`).
- **Output directory**: `/app/output`
  - Required primary JSON: `/app/output/result.json` containing `case_id`, `status`, all standard Skill sections (`target_deliverable`, `fact_and_source_mapping`, `version_and_boundaries`), AND **every field/file declared dynamically in `/input/case.json`'s `output_contract`**.
  - Editable manuscript artifacts: `intro_and_related_work.md` (and `intro_and_related_work.tex` when LaTeX requested).
  - Provenance & verification artifacts: `related_work_matrix.csv`, `citation_claim_map.json`, `gap_derivation.json`, `contribution_alignment.json`, `audit_report.json`, `review_checklist.md`, `change_records.json`, `trace.jsonl`.

## 2. Execution Budget Discipline
- **Hard budget**: 64 model requests, 900 seconds total, 16,384 tokens per response (including reasoning).
- **Save early, verify incrementally**:
  1. Run `inspect` + `ingest` immediately (1 turn) to see exact files and constraints.
  2. Build and verify `writing_blueprint.json` before prose generation — catching grouping/gap/contribution flaws early saves multiple rewrite turns.
  3. Draft sections cleanly with `[CITE:ref_id]` and `[EVID:ev_id]` anchors, then run `finalize` + `audit` + `validate` deterministically in Python.
  4. Resolve any `CRITICAL` audit findings and re-run `finalize` + `validate` once.

## 3. Anti-Fabrication Redlines
- Never copy or cite hidden test answers or external benchmarks.
- Never assert `status: "ok"` when `CRITICAL` audit errors, `[UNVERIFIED_CITATION]`, `[EMPTY_LITERATURE_BASE]`, or missing required `output_contract` files remain.
- Never emit `NaN`, `Infinity`, `TODO`, `TBD`, or unrendered `{{...}}` / `[CITE:...]` placeholders into final deliverables.
