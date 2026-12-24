# Harbor Execution & Output-Contract Guide

When the evaluator runs this Skill under DeepSeek Harness:

## 1. Directory & Input Layout

- Skill installation path: `/skills/weekly-skill` (scripts live under `/skills/weekly-skill/scripts/`).
- Task inputs: `/input/case.json` and `/input/task.md` plus attached literature files (`.pdf`, `.json`, `.jsonl`, `.csv`, `.tsv`, `.bib`, `.ris`, `.md`, `.txt`) under `/input/`.
- Working scratch directory: `/app/work`.
- Final deliverable directory: `/app/output` (must contain `/app/output/result.json`).

## 2. Handling PDFs Without Pre-Extracted Answer Layers

- `scripts/ingest_corpus.py` automatically invokes `pdftotext` (or `pypdf`/`PyPDF2`/`fitz` if available) on any `.pdf` found in `/input/` or referenced via `file_path` / `pdf_path` / `path` inside `/input/case.json`.
- If `ingestion_audit.warnings` contains `pdf_empty_or_scanned_needs_ocr:<file.pdf>`:
  1. Do NOT guess the paper's content from its filename or label.
  2. Render pages using the environment's `pdf-render-tool` and extract text with `ocr-tool` into `/app/work/ocr/<stem>.txt`.
  3. Re-run `ingest_corpus.py` / `run_pipeline.py` pointing to the extracted text or record the exact OCR failure in `uncertainty` if OCR fails.

## 3. Adapting to Arbitrary `output_contract` Schemas

`case.json` may specify `output_contract` as:
- A JSON Schema (`{"type": "object", "required": [...], "properties": {...}}`),
- A nested template dict (`{"case_id": "...", "trends": [...], ...}`), or
- A list of required field names.

`scripts/run_pipeline.py` preserves all standard Harbor fields (`case_id`, `status`, `sources`, `uncertainty`, `change_records`, `research_product`, `evidence_matrix`) AND populates any custom `output_contract` keys deterministically via `scripts/validate_contract.py`.

If `output_contract` defines custom nested domain schemas (e.g., specific table columns or domain-specific rubric keys):
1. Inspect `case.json["output_contract"]`.
2. Populate those exact keys in `/app/output/result.json` using facts from `/app/work/analysis.json` and `/app/work/normalized_corpus.json`.
3. Never emit `NaN`, `Inf`, `null`, or placeholder strings (`"TBD"`, `"N/A"`).
4. Re-run `python -B -X utf8 /skills/weekly-skill/scripts/validate_contract.py --result /app/output/result.json --case /input/case.json --corpus /app/output/normalized_corpus.json` and verify `"valid": true`.

## 4. Budget & Incremental Saving

- Execution budget: 64 model requests, 900 seconds, 16,384 tokens/response.
- Running `scripts/run_pipeline.py` first establishes a complete, validated baseline `/app/output/result.json` in 1–2 seconds and 1 command call, leaving almost the entire request & time budget for deep full-text reading, qualitative synthesis refinement, and contract validation.
