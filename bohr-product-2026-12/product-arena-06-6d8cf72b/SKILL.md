---
name: paper-summaries-and-structured-notes
description: >
  Source-grounded scientific reading, section-aligned paper summarization, structured paper cards,
  searchable knowledge-unit extraction, and deterministic provenance-anchor verification. Enforces
  the four Reading-10 standards: section-order alignment (对得上), condition/limitation retention
  (留得住), fine-grained page/section/paragraph/figure back-linking (找得回), and machine-vs-human
  reusable structured notes (用得上). Works under Harbor (/skills/weekly-skill, /input, /app/work,
  /app/output) and standalone repositories using Python 3 stdlib-first scripts.
---

# Paper Summaries & Structured Notes

## Purpose & Core Standards
Use this Skill when reading scientific papers, technical reports, preprints, or mixed research materials (`/input/case.json`, `/input/task.md`, PDF/Markdown/TXT/LaTeX/CSV/JSON) to answer reading questions, build section-aligned summaries, construct comparable Paper Cards, or extract searchable Knowledge Units.

Every deliverable enforces four verifiable standards:
1. **对得上 (Section-Order Alignment)**: Preserve the paper's actual section hierarchy and argumentation sequence instead of forcing a generic summary template.
2. **留得住 (Conditions & Boundaries Retained)**: Record research questions, datasets, method preconditions/assumptions, key quantitative/qualitative findings, and concrete limitations.
3. **找得回 (Fine-Grained Provenance Anchors)**: Anchor every claim, number, variable, and answer to its exact source location (`[src: file#pX:LY-LZ]` or `file:L1-L2`, plus section/paragraph/figure/table/equation).
4. **用得上 (Reusable & Auditable Notes)**: Output machine-readable structured JSON/CSV alongside clean Markdown notes, separating `machine_verified` facts from `needs_human_review` judgments, and logging `unreported` or `conflicting` items honestly.

## Non-Negotiable Grounding Rules
1. **Actual Files Override Metadata Labels**: Read extracted sources under `/app/work/extracted_sources/` and raw files under `/input/`. Never infer scientific facts from domain tags or titles alone.
2. **Zero Fabricated Anchors or Values**: Never invent page numbers, line ranges, statistics, sample sizes, or conditions. Mark absent information explicitly as `unreported` (`未报告`) or `uncertain` (`无法判断`).
3. **Conflict & Condition Fidelity**: When conclusions depend on preconditions (temperature, pH, split, dataset version, assumptions) or when two sections/sources disagree, preserve all conditions and conflicting anchors explicitly.
4. **Honest Runtime Status**: Use `status: "partial"` (never `"completed"`) if primary materials are missing, encrypted/restricted, or image-only (`ocr_required`) with insufficient readable text.

## Mandatory Two-Command Workflow

### Phase 1 — Intake, PDF/Text Extraction & Structural Indexing (Command 1)
Run Command 1 first from `/app/work` (path-independent):

```bash
python3 -B /skills/weekly-skill/scripts/intake_and_index.py \
  --input-dir /input \
  --work-dir /app/work
```

What Command 1 produces in `/app/work/`:
- `intake_manifest.json`: File inventory, SHA-256 hashes, extracted PDF/text metadata, anomalies (`ocr_required`, `encrypted_or_restricted`, `two_column_order_risk`, `missing_visual_elements`, `ultra_long_paper`, `missing_material`, `empty_or_corrupt`), visual/equation index, acronym/term conflict candidates, and condition/limitation cues.
- `contract_plan.json`: Parsed `case_id`, all dynamic `output_contract` required fields, and expected artifact paths.
- `section_chunks.json`: Paper sections in original order with page/line ranges for targeted reading.
- `source_index.md`: High-signal navigation brief (anomalies, contract targets, section skeleton, term conflicts, and file paths).
- `extracted_sources/*.txt`: Page- and line-numbered text extractions (`=== SOURCE: ... | PAGE N / M ===`, `[pN:Lk] ...`) for exact anchor citing.
- `result_skeleton.json`: Valid finite JSON starter with `status: "partial"` and all detected `output_contract` keys.

Immediately read `/app/work/source_index.md` and `/input/task.md`. Copy `result_skeleton.json` to `/app/output/result.json` early on long tasks so a valid partial checkpoint exists.

### Phase 2 — Direct Source Reading & Structured Note Authoring
1. **Read Real Sources Section by Section**: Read `/app/work/extracted_sources/*.txt` (and non-PDF sources directly) following `section_chunks.json`. For ultra-long papers, process section chunks sequentially without skipping Methods, Limitations, or Appendix/Notes.
2. **Consult References as Needed**:
   - Field dictionary, anchor syntax & machine-vs-human criteria: `/skills/weekly-skill/references/note_schema_and_dictionary.md`
   - Markdown/CSV/JSON templates: `/skills/weekly-skill/references/templates.md`
   - Illustrative minimal call: `/skills/weekly-skill/examples/minimal_example.md`
3. **Write Editable Deliverables under `/app/output/`**:
   - Honor any exact filenames/formats specified by `/input/task.md` or `contract_plan.json`. Default deliverables when unspecified: `/app/output/structured_notes.md`, `/app/output/paper_card.json`, and `/app/output/knowledge_units.csv`.
   - Include:
     - **Section-Aligned Summary**: Mirrors the paper's actual section sequence and cross-section transitions (`purpose`, `method`, `evidence`, `findings`, `conditions`, `anchors`).
     - **Comparable Paper Card**: Standardized fields (`research_question`, `data_and_scope`, `method_and_conditions`, `main_findings`, `limitations_and_boundaries`, `unreported_items`) with `[src: ...]` anchors.
     - **Searchable Knowledge Units**: Deduplicated concepts, variables, methods, and claims with canonical terms, aliases/acronyms, preconditions, `provenance` anchors, and `verification_level` (`machine_verified` vs `needs_human_review`).
     - **Question Answers (if `task.md`/`case.json` asks specific questions)**: Direct answer + supporting quote/location + applicability conditions + gaps/uncertainty.
   - If an editable Office/diagram/LaTeX file (`.docx`, `.pptx`, `.xlsx`, `.drawio`, `.tex`) is produced, also render a `.pdf` or `.png` preview under `/app/output/` when preinstalled tools permit, or record the tool gap in `uncertainty`.
4. **Assemble `/app/output/result.json`**:
   - Include exact `case_id` and **every required key** in `contract_plan.json`.
   - Include `status` (`"completed"`, `"partial"`, or `"failed"`), `deliverables`, `section_summaries`, `paper_card`, `knowledge_units`, `unreported_items`, `conflicts`, `uncertainty`, and `change_records`.

### Phase 3 — Deterministic Provenance & Contract Gate (Command 2)
Run Command 2 before finishing:

```bash
python3 -B /skills/weekly-skill/scripts/validate_notes.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --strict
```

What Command 2 verifies:
- Strict finite UTF-8 JSON (`allow_nan=False`), `case_id` match, 100% presence of dynamic `output_contract` fields and deliverables (plus preview checks for Office/diagram artifacts).
- **Anchor Grounding**: Every `[src: ...]` tag in deliverables and every `provenance`/`anchors` entry in `result.json` resolves to an ingested source file with valid page/line bounds and verified snippet match when quotes are supplied.
- **Structure & Edge-Case Integrity**: Checks condition/limitation coverage, duplicate/conflicting knowledge units, honest `status` under unreadable/OCR/encrypted source anomalies, and writes `/app/output/verification_report.json`.

If exit code is non-zero or warnings show ungrounded anchors/missing contract fields, repair `/app/output/` deliverables and `result.json`, then re-run Command 2 until clean.

## Exception Handling Quick Reference
- **`ocr_required` (scanned PDF)**: Inspect `intake_manifest.json`; if preinstalled `pdftoppm` + `tesseract` OCR extracted text, mark `ocr_confidence_warning` in `uncertainty`; if no text layer could be extracted, set `status: "partial"` and identify unreadable pages for human/vision review.
- **`encrypted_or_restricted`**: Do not attempt to bypass permissions; report affected files in `uncertainty` and set `status: "partial"` or `"failed"`.
- **`two_column_order_risk`**: Cross-check line-flow vs `-layout` clues in `source_index.md` before merging cross-column sentences.
- **`missing_visual_elements`**: When text cites Figures/Tables/Equations whose graphics or math glyphs are absent from extracted text, record the exact missing figure/equation IDs in `unreported_items`/`uncertainty`.
- **Non-Chinese / Multilingual Papers**: Preserve original technical terms/symbols alongside target-language explanations; link aliases in `knowledge_units`.
