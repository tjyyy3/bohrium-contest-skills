---
name: research-pdf-parser
description: Layout-aware academic PDF parsing Skill for scientific literature reading and evidence-grounded extraction. Reconstructs multi-column reading order without cross-column interleaving, separates running headers/footers and footnotes, recovers multi-level section hierarchy, merges cross-page complex tables into Markdown/HTML/JSON, extracts numbered equations with Greek and super/subscript fidelity, parses figure captions and references, attaches page and bounding-box provenance to every element, and handles scanned, encrypted, image-only, or CID-garbled PDFs with honest uncertainty reporting.
---

# Research PDF Parsing Skill (`research-pdf-parser`)

## 1. Purpose & Core Principles

Use this Skill whenever a task requires parsing, reading, structuring, verifying, or answering evidence-grounded questions from real scientific PDF documents (or academic text fixtures).

Every parse enforces four strict guarantees:

1. **Complete Extraction (提得全)**: Extract body prose, section headings, table cells, equations, figure captions, footnotes, and bibliography entries verbatim; isolate running headers, running footers, and page numbers from body prose without discarding them.
2. **True Reading Order (排得对)**: Partition full-width spanning elements (title, authors, abstract, wide floats) and detect 1-, 2-, or 3-column vertical gutters per horizontal zone so columns are read strictly column-by-column; de-hyphenate soft line breaks while preserving genuine compound hyphens (`self-consistent`, `two-column`); stitch cross-column and cross-page incomplete sentences while keeping every contributing span.
3. **Clean Structural Decomposition (拆得清)**: Produce nested section trees, synchronized table formats (**Markdown + `rowspan`/`colspan` HTML + structured JSON**) with automatic cross-page continuation merging, numbered equations with Greek and baseline-shifted superscript/subscript reconstruction (`^{...}` / `_{...}`), figure captions with subpanel labels, footnotes, and parsed bibliography entries with in-text citation links.
4. **Verifiable Provenance & Honest Boundaries (核得回)**: Attach physical 1-indexed `page`, `printed_page` (when offset or Roman), `bbox` (PDF points), `bbox_norm`, `column_index`, `section_path`, and `source_method` to every extracted element. Never fabricate missing values, unreadable scanned text, or garbled symbols — record exact `uncertainty` entries with `page`, `bbox`, reason code, and human-takeover instructions.

> **Ground-Truth Rule**: The actual input PDF and files under `/input/` are the sole factual authority. Never infer content from filenames, topic labels, or prior assumptions. Treat figures and formulas as structural elements unless verbatim text/captions support a specific answer requested by `task.md`.

---

## 2. Runtime Environment & Budget Strategy (Harbor / DeepSeek Harness)

When invoked inside the evaluation harness:
- **Skill root**: `SKILL_DIR=/skills/weekly-skill` (or the directory containing this `SKILL.md` when run locally).
- **Inputs**: `/input/case.json`, `/input/task.md`, and the actual PDF/material files under `/input/`.
- **Workspace**: Perform all intermediate extraction, logs, and optional rendered PNG crops under `/app/work/`.
- **Deliverables**: Write final verified outputs under `/app/output/`, including `/app/output/result.json` with `case_id`, **every** field required by `output_contract`, plus `status`, `sources`, `uncertainty`, and `change_records`.
- **Budget discipline** (64 model requests / 900 s):
  1. Run deterministic Python scripts first to avoid wasting turns writing ad-hoc parsers.
  2. Write an honest checkpoint `/app/output/result.json` as soon as the initial structured parse finishes, then refine task-specific fields and re-validate before completing.

---

## 3. Standard Execution Playbook

Set `SKILL_DIR` once (defaults to `/skills/weekly-skill` inside Harbor):

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work /app/output
```

### Step 1: Inspect the Case Contract & Discover Actual Input Files

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/contract_helper.py" inspect \
  --case /input/case.json \
  --task /input/task.md \
  --out /app/work/case_plan.json
```

Read `/input/task.md` and `/app/work/case_plan.json` carefully to confirm:
- exact `case_id`
- actual PDF/document paths
- every required `output_contract` key and any task-specific question/format constraints.

### Step 2: Fast Document Triage (< 2 s)

Check page count, encryption, scanned pages, CID/PUA garble ratios, and available runtime PDF/OCR tools:

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/parse_document.py" triage \
  --input "<ACTUAL_PDF_PATH>" \
  --out /app/work/triage.json
```

If `triage.json` reports `error_code == "encrypted_pdf"` or `invalid_or_empty_input`, **do not guess content**: proceed directly to Step 3 (which emits structured refusal/failure provenance) and Step 5–6.

### Step 3: Run Full Layout-Aware Parse + Fidelity Audit

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/parse_document.py" parse \
  --input "<ACTUAL_PDF_PATH>" \
  --out-dir /app/work/parsed \
  --ocr auto \
  --render-flagged \
  --write-tables \
  --dpi 220
```

This single command produces:
- `/app/work/parsed/parsed_document.json` — full structured document with page/bbox provenance, sections, body blocks, merged tables (MD + HTML + structured JSON), equations, figures, footnotes, headers/footers, references, citations, and `uncertainty`.
- `/app/work/parsed/parsed_document.md` — clean reading-order Markdown with `[p.N, colK]` anchors for fast agent reading and human inspection.
- `/app/work/parsed/audit_report.json` — independent QA metrics (provenance coverage, garble integrity, reading-order header/footer leak check, column monotonicity, uncertainty honesty).
- `/app/work/parsed/tables/table_*.{md,html,json}` — standalone reusable table artifacts.
- `/app/work/parsed/crops/*.png` — rendered crops of any scanned pages, CID-garbled equations, or image-only tables (when `fitz` or `pdftoppm` is installed).

### Step 4: Targeted Verification & Evidence Lookup (As Needed by `task.md`)

1. **Check `audit_report.json`** immediately:
   - Inspect `uncertainty_summary`, `reading_order_audit`, and `character_integrity`.
   - If any `math_glyph_loss`, `cid_garbled_font`, `image_only_table`, or `scanned_no_text_layer` flags appear, inspect the rendered PNG crop in `/app/work/parsed/crops/` or render a custom region crop:
     ```bash
     python3 -B -X utf8 "$SKILL_DIR/scripts/parse_document.py" render-crop \
       --input "<ACTUAL_PDF_PATH>" \
       --page 3 --bbox 54,240,558,420 \
       --out /app/work/crops/verify_p3.png --dpi 260
     ```
2. **Evidence-grounded search** over the parsed document for specific questions, formulas, table values, or citations:
   ```bash
   python3 -B -X utf8 "$SKILL_DIR/scripts/parse_document.py" query \
     --parsed /app/work/parsed/parsed_document.json \
     --q "<KEYWORDS>" --type all --limit 10
   ```
3. **Read `/app/work/parsed/parsed_document.md`** (and raw table HTML/JSON if merging complex cells) to verify any case-specific answers before assembling `/app/output/result.json`. If the task requires task-specific fields beyond standard document structure (such as Q&A answers, translations, or custom extraction schemas), write those verified answers—with explicit page/section/bbox citations—into `/app/work/overrides.json`.

### Step 5: Assemble `/app/output/result.json` (Checkpoint Early, Refine Once Verified)

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/contract_helper.py" assemble \
  --case /input/case.json \
  --parsed /app/work/parsed/parsed_document.json \
  --out /app/output/result.json \
  --overrides /app/work/overrides.json \
  --note "Layout-aware parse verified against audit_report.json and source PDF."
```

Also copy useful readable/editable artifacts requested by `task.md` (e.g., `parsed_document.md`, `audit_report.json`, table `.html`/`.md` files) into `/app/output/` if appropriate for the case contract.

### Step 6: Strict Contract & Provenance Validation (Mandatory Before Finishing)

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/contract_helper.py" validate \
  --case /input/case.json \
  --result /app/output/result.json
```

Exit code **must be `0`** (`"valid": true`). Fix every reported error before completing.

---

## 4. Failure-Mode & Edge-Case Handling

| Condition | Detection Signal | Required Action | `status` |
|---|---|---|---|
| **Encrypted PDF** | `error_code == "encrypted_pdf"` | Do not brute-force or guess; record `encrypted_pdf` in `uncertainty` with takeover note. | `refused` |
| **Scanned PDF (no text layer)** | `page_class == "scanned_no_text"` (`non_ws_chars < 20`, `image_coverage >= 0.30`) | Automatic `tesseract` TSV OCR if available (flag `ocr_low_confidence` if `< 70%`). If OCR unavailable, log `scanned_no_text_layer` + `ocr_unavailable`, render PNG crop if possible, never invent text. | `partial` (or `completed` if high-conf OCR) |
| **CID / PUA garbled fonts** | `(cid:\d+)`, PUA `U+E000–U+F8FF`, or `U+FFFD` | Preserve verbatim raw text, log `cid_garbled_font` / `math_glyph_loss` with exact `page` + `bbox`, render crop for visual verification. | `partial` |
| **Image-only table** | `Table N` caption adjacent to raster image with no vector table rows | Keep caption + `image_bbox`, set `rows: []`, log `image_only_table` — never fabricate cells. | `partial` |
| **Offset / Roman page numbers** | `printed_page != str(pdf_page)` | Keep both physical `page` (1-indexed) and `printed_page` on every anchor; emit `info`-level `page_number_mismatch`. | `completed` |
| **Degraded backend (no bbox)** | Only `pypdf` or `stdlib_pdf_stream` available | Run structural pipeline cleanly; emit `degraded_backend_no_bbox` warning so downstream users know geometry is limited. | `partial` or `completed` (per task) |
| **Malformed / empty / missing file** | 0-byte file, missing `%PDF-`, or missing path | Return structured error JSON with `invalid_or_empty_input`. | `failed` |

---

## 5. Bundled Scripts & Resources

All paths are relative to `SKILL_DIR`:
- `scripts/parse_document.py` — Main CLI (`triage`, `parse`, `render-crop`, `query`).
- `scripts/pdf_backends.py` — Backend capability probe, PyMuPDF / `pdftotext -bbox-layout` / `pypdf` / pure-stdlib PDF cascade, and `tesseract` TSV OCR runner.
- `scripts/layout_order.py` — Running header/footer & printed page-number detector, footnote isolator, XY-cut spanning-band & vertical gutter multi-column sorter, de-hyphenator, and cross-column/cross-page stitcher.
- `scripts/structure_extractors.py` — Metadata, multi-level section tree, vector + borderless + cross-page merged table extractor (MD/HTML/JSON), equation/symbol extractor, figure caption linker, and bibliography/citation parser.
- `scripts/fidelity_audit.py` — Independent provenance coverage, garble integrity, reading-order coherence, and honesty auditor.
- `scripts/contract_helper.py` — Harbor `/input/case.json` inspector, dynamic `output_contract` assembler, and strict `result.json` validator.
- `references/symbol_normalization.json` — Deterministic ligature, typographic space, Symbol-font Greek, math operator, compound-hyphen, and garble-threshold rules.
- `references/parsing_playbook.md` — Detailed algorithmic heuristics and decision matrix.
- `references/output_contract_schema.json` — JSON Schema for `parsed_document.json` and provenance/uncertainty envelopes.
- `examples/` — Minimal illustrative input/output examples (`is_example: true`).
- `tests/run_self_tests.py` — Offline end-to-end verification suite (`python -B -X utf8 tests/run_self_tests.py`).

---

## 6. Final Pre-Submission Self-Check

Before ending a run, verify:
1. Every key in `/input/case.json`'s `output_contract` is present in `/app/output/result.json` with exact `case_id`.
2. Every factual claim, quote, table cell, and equation traces to a physical `page` (and `bbox` / `section_path` when available).
3. Unreported fields use `"not_reported"`; unreadable/garbled/scanned/image-only regions appear in `uncertainty` with exact location and human-takeover instructions.
4. `contract_helper.py validate` exits with code `0` and zero `NaN`, `Infinity`, or placeholder strings.
