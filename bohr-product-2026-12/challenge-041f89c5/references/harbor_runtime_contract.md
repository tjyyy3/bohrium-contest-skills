# Harbor Runtime Contract & Multi-Source Ingestion Guide

When evaluated by the official Harbor harness (DeepSeek Harness, 64 turns / 900s budget), the Skill is mounted at `/skills/weekly-skill` while commands execute from `/app/work`.

## 1. Filesystem Layout & Absolute Invocation

- **Skill root**: `/skills/weekly-skill` (ALWAYS invoke scripts via absolute `/skills/weekly-skill/scripts/...` and `python3 -B -X utf8`).
- **Input directory**: `/input`
  - `/input/case.json`: `case_id`, dynamic `output_contract`, research question/proposal (arbitrary nested or flat layouts), constraints, and embedded or referenced source materials.
  - `/input/task.md`: Case-specific instructions and evaluation constraints.
  - Multi-format literature/source files: `.json`, `.jsonl`, `.ndjson`, `.csv`, `.tsv`, `.bib`, `.md`, `.txt`, `.pdf`, Crossref (`message.items`), and EuropePMC (`resultList.result`).
- **Working directory**: `/app/work` (`inspection.json`, `/app/work/extracted/*.txt`, optional `agent_review.json`).
- **Output directory**: `/app/output`
  - Must contain `/app/output/result.json` with `case_id`, honest `status`, `sources`, `uncertainty`, `change_records`, and **every required top-level/nested field and deliverable file declared in `output_contract`**.

## 2. Mandatory 2-Command Execution Loop

1. **Command 1 (Inspect + Ingest + Analyze + Emit)**:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/score_topic.py \
     --input-dir /input --work-dir /app/work --out-dir /app/output
   ```
   - Extracts all readable `.pdf` and text sources into `/app/work/extracted/` and writes `/app/work/inspection.json`.
   - Emits an immediate contract-compliant baseline `/app/output/result.json` + `topic_assessment.md` + `output_contract` files.
   - Read `/app/work/inspection.json`, `/input/task.md`, and real extracted texts under `/app/work/extracted/` (never infer content from filenames). When deeper scientific synthesis is needed, write verified refinements to `/app/work/agent_review.json` and re-run Command 1 with `--overrides /app/work/agent_review.json`.
2. **Command 2 (Validate Contract & Epistemic Hygiene)**:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
     --out-dir /app/output --case /input/case.json
   ```
   - Checks dynamic `output_contract` (JSON Schema `properties`/`required`/nested dot-paths, file maps, structured contracts), finite JSON (`allow_nan=False`), zero dangling citations, zero fabricated live-web claims, zero placeholders, and epistemic anti-overclaiming.

## 3. Honest Status & Failure Calibration

- `complete`: All inputs and available sources read cleanly; full assessment delivered (including `CONDITIONAL_GO`, `REFRAME_NEEDED`, and `NO_GO` verdicts).
- `partial`: Some attached files failed extraction (`extraction_unavailable`), documented explicitly in `uncertainty.corpus_gaps` and `uncertainty.cannot_determine_items`.
- `insufficient_evidence`: `0` included prior-art records or severely under-specified proposal (`< 3/8` spec elements); never emits `GO` or `global_novelty_claimed: true`.
- `failed`: `case.json` missing or unparseable; writes an honest diagnostic `result.json` with exit code 1.
