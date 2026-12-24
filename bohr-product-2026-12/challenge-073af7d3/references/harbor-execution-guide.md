# Harbor Execution & Output-Contract Guide

When the evaluator runs this Skill under DeepSeek Harness:

## 1. Directory & Input Layout

- Skill installation path: `/skills/weekly-skill` (all commands MUST use absolute `/skills/weekly-skill/scripts/...` paths and `python3 -B -X utf8`).
- Working scratch directory: `/app/work`.
- Task inputs: `/input/case.json` and `/input/task.md` plus attached literature files (`.pdf`, `.json`, `.jsonl`, `.ndjson`, `.csv`, `.tsv`, `.bib`, `.ris`, `.md`, `.txt`) under `/input/`. Raw API dumps from Crossref (`message.items`), OpenAlex (`results` + `abstract_inverted_index`), and EuropePMC (`resultList.result`) as well as nested `case.json` structures (`inputs`, `corpus`, `materials`, string-path `sources`) are ingested automatically without double-counting.
- Final deliverable directory: `/app/output` (must contain `/app/output/result.json`).

## 2. Mandatory 2-Command Execution Sequence

1. **Command 1 (Deterministic Pipeline)**:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
     --case /input/case.json \
     --input-dir /input \
     --out-dir /app/output
   ```
   Produces `/app/output/normalized_corpus.json`, `/app/output/analysis.json`, `/app/output/evidence_matrix.json`, `/app/output/trend_report.md`, `/app/output/result.json`, and `/app/output/validation_report.json`.

2. **Qualitative Verification & Enrichment**:
   Inspect `/app/output/trend_report.md` and actual `/input/` source documents, refine domain narratives or custom `output_contract` fields in `/app/output/result.json` while keeping every claim strictly anchored to existing `record_id`s and verbatim locators.

3. **Command 2 (Strict Contract & Provenance Validation)**:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/validate_contract.py \
     --result /app/output/result.json \
     --case /input/case.json \
     --corpus /app/output/normalized_corpus.json \
     --out /app/output/validation_report.json
   ```

## 3. Handling PDFs Without Pre-Extracted Answer Layers

- `scripts/ingest_corpus.py` (orchestrated by `run_pipeline.py`) automatically invokes `pdftotext` (or `pypdf`/`PyPDF2`/`fitz` if installed) on any `.pdf` found in `/input/` or referenced via `file_path` / `pdf_path` / `path` inside `/input/case.json`.
- If `ingestion_audit.warnings` contains `pdf_empty_or_scanned_needs_ocr:<file.pdf>`:
  1. Do NOT guess paper content from filename or domain label.
  2. Render pages with `pdf-render-tool` and extract text with `ocr-tool` into `/app/work/ocr/<stem>.txt`.
  3. Re-run Command 1 with `--files /app/work/ocr/<stem>.txt` (or document exact OCR limits in `uncertainty` if unreadable).

## 4. Adapting to Arbitrary `output_contract` Schemas

`case.json` may define `output_contract` as:
- A nested JSON Schema (`type`, `required`, `properties`, `items`, `enum`, `minItems`, `maxItems`, `minimum`, `maximum`, `additionalProperties`),
- A nested template dict (`{"case_id": "...", "metrics": {"count": 0, ...}}`), or
- A list of required field names / descriptors.

`run_pipeline.py` recursively aligns both top-level and nested contract structures while preserving Harbor core fields (`case_id`, `status`, `sources`, `uncertainty`, `change_records`, `research_product`, `evidence_matrix`). Never emit `NaN`, `Inf`, `null`, or placeholder strings (`"TBD"`, `"N/A"`).

## 5. Budget & Incremental Saving

- Execution budget: 64 model requests, 900 seconds, 16,384 tokens/response.
- Running Command 1 immediately secures a complete, contract-validated `/app/output/result.json` in ~1–2 seconds and 1 turn, leaving nearly the entire budget for full-text reading, nuanced qualitative synthesis, and final Command 2 verification.
