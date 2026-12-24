# Harbor Runtime Execution Checklist (64 Requests / 900s Budget)

Use this checklist when executing `research-library-classifier` inside the Harbor evaluation container (`/skills/weekly-skill`, `/input/case.json`, `/app/work`, `/app/output`).

## Phase 1 — Contract & Input Discovery (Requests 1–4)
- [ ] Read `/input/case.json` and `/input/task.md` (and `environment/resources.yaml` if present).
- [ ] Record `case_id`, exact input material directory, any case-specific directory/naming rules, any required `output_contract` fields, and any search/audit questions to answer.
- [ ] Run Step 1 inventory immediately (`python -B -X utf8 /skills/weekly-skill/scripts/inventory_extract.py --input-dir <INPUT_DIR> --out /app/work/inventory.json`).

## Phase 2 — First Honest Deliverable Early (Requests 5–10)
- [ ] Inspect `/app/work/inventory.json` summary: check total file count, warnings, `admin_directives`, encrypted/scanned/corrupted PDFs, and encoding warnings.
- [ ] If scanned image-only PDFs exist (`ocr_needed: true`) and `pdftoppm` + `tesseract` are installed, re-run Step 1 with `--enable-ocr`.
- [ ] Run Step 2 (`classify_organize.py`) with `--case-json /input/case.json` (and custom `--taxonomy` / `--naming-config` / `--template` / `--hierarchy` if the case specifies custom rules) to write an honest initial `/app/output/result.json`, `catalog.json`, `catalog.csv`, `INDEX.md`, `conflicts_and_versions.md`, `tags_summary.json`, and `uncertainty_and_recovery.json`.
- [ ] Run Step 3 (`apply_plan.py --mode copy` unless the case explicitly requires in-place `--mode move`) to materialize `/app/output/organized_library/` with `operation_log.jsonl`, `rollback_manifest.json`, and `before_after_diff.json`.

## Phase 3 — Semantic Reconciliation & Case Questions (Requests 11–30)
- [ ] Read every detected administrative note (`admin_directives_detected`), alias map, or README in the input directory directly.
- [ ] Check every file flagged in `uncertainty.items` or `failures_and_recovery` (e.g., `needs_review_unclassified`, `needs_review_ambiguous`, `filename_content_conflict`, missing metadata on readable PDFs).
- [ ] If actual file contents or administrative notes supply verified metadata, alias links, or version precedence that heuristics missed, create `/app/work/overrides.json` with exact `provenance_source` and `provenance_quote`, then cleanly re-run Step 2 + Step 3 into a fresh target directory (or rollback first) so hashes and rollback manifests remain 100% consistent!
- [ ] If `task.md` or `case.json` includes specific library search/audit questions, answer them using `query_index.py` + direct file verification, citing exact `file_id`, `source_relpath`, `sha256`, and line/page evidence in the required `output_contract` field of `/app/output/result.json`.

## Phase 4 — Final Independent Audit (Last 3–5 Requests)
- [ ] Run `validate_output.py --result /app/output/result.json --input-dir <INPUT_DIR> --organized-dir /app/output/organized_library --case-json /input/case.json`.
- [ ] Confirm exit code `0`, `valid: true`, `error_count: 0`.
- [ ] Verify `/app/output/` contains all required artifacts (`result.json`, `catalog.json`, `catalog.csv`, `INDEX.md`, `conflicts_and_versions.md`, `operation_log.jsonl`, `rollback_manifest.json`, `before_after_diff.json`, `uncertainty_and_recovery.json`, and `organized_library/`).
- [ ] Verify zero fabricated fields, zero placeholder tokens, and honest reporting of any remaining limits or unrecoverable corrupted/encrypted files.
