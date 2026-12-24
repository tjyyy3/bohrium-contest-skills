# Harbor Runtime Contract & Multi-Source Ingestion Guide

When evaluated by the official Harbor harness, the Skill is installed at `/skills/weekly-skill` and executed against fixed concrete multi-source cases.

## 1. Filesystem Layout

- **Skill root**: `/skills/weekly-skill` (invoke scripts via relative path from skill root or absolute `/skills/weekly-skill/scripts/...`)
- **Input directory**: `/input`
  - `/input/case.json`: Contains `case_id`, `output_contract`, research question/proposal, constraints, and references to source materials.
  - `/input/task.md`: Case-specific instructions and evaluation constraints.
  - Additional source materials (JSON/JSONL records, Markdown/text excerpts, CSV/TSV tables, or raw PDF files).
- **Working directory**: `/app/work` (intermediate parsed texts, normalized `case_normalized.json`, `corpus_normalized.json`, `analysis.json`).
- **Output directory**: `/app/output`
  - Must contain `/app/output/result.json` with `case_id`, `status`, `sources`, `uncertainty`, `change_records`, and **every key declared in `output_contract`**.
  - Must contain every deliverable file named by `output_contract` (e.g., Markdown report, evidence matrix JSON/CSV, uncertainty summary).

## 2. Reading Actual Sources (Never Infer from Filenames)

1. Run `inspect_case.py --input-dir /input --out /app/work/inspection.json` first to list all files, `case_id`, `output_contract`, and PDF extraction capability.
2. For `.pdf` materials, extract actual text (e.g., via `pdftotext`, `pypdf`, or `fitz`) into `/app/work/extracted/` and read the real sections/pages before citing any locator. Never fabricate page numbers or quotes from file titles.
3. For multi-source JSON/Markdown records, preserve each source's exact `source_id`, `locator` (section/page/table/record index), and verbatim `quote_snippet`.

## 3. Handling Missing Materials, Conflicts, and Failures

- If the input corpus is empty or extraction fails for key PDFs:
  - Set `corpus_completeness` to `"empty"` or `"severely_incomplete"`.
  - Never claim `global_novelty_claimed: true` or `GO`.
  - Record exact extraction/access failures in `uncertainty.corpus_gaps` and `uncertainty.cannot_determine_items`.
- If `case.json` is malformed or unreadable:
  - Emit a valid `/app/output/result.json` with `status: "failed"` and exact diagnostic message in `gate_reasons` and `uncertainty.cannot_determine_items` rather than crashing silently.
- Before exiting, always run `validate_output.py --out-dir /app/output --case /input/case.json` to ensure zero `NaN`/`Inf`/`null`/placeholder values and 100% `output_contract` compliance.
