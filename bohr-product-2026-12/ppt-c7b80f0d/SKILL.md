---
name: paper-to-academic-ppt
description: Convert research papers and study materials (PDF, Markdown, TXT, LaTeX) into structured, editable, evidence-grounded academic PPTX presentations adhering to real slide templates or starting decks, audience/time/slide-count limits, non-repetitive speaker notes, layout overflow/overlap checks, PDF/PNG preview rendering, and Harbor output_contract validation.
---

# Paper to Academic Presentation (`paper-to-academic-ppt`)

Convert a scientific paper into a **deliverable, editable, evidence-traceable `.pptx` presentation** tailored to the specified audience, time budget, slide limit, and master/layout template (or starting deck).

## Core Invariants (Non-Negotiable)

1. **Narrative Reconstruction, Not Paragraph Slicing**: Organize the deck around the paper's research problem, gap, method, key evidence, comparisons, limitations, and conclusion—one clear claim (`claim_title`) per slide.
2. **Strict Source Grounding**: Actual files under `/input/` (via `/app/work/extracted_sources/*.txt`) are the sole factual authority. Never fabricate numbers, units, figure IDs, sample sizes, or missing PDF text.
3. **Evidence & Anti-Confusion Discipline**:
   - Every slide carries `evidence_anchors` pointing to exact `source_file`, `page`, `section`/`figure_or_table_id`, and `verbatim_quote`.
   - Never cite a `Fig. N` or `Table N` absent from `paper_structure.json`.
   - Distinguish `schematic` diagrams from `experimental_data`, and `baseline_prior` results from `authors_result`.
   - Preserve exact numbers, percentages, p-values, units, sample sizes, and experimental conditions.
4. **Template & Visual Integrity**: Preserve supplied `.pptx` masters, layouts, themes, and footers. Avoid text overflow, overlapping shapes, tiny fonts (`< 11pt` body / `< 16pt` title), and exceeded slide limits.
5. **Non-Repetitive Speaker Notes**: `speaker_notes` must explain spoken transitions, emphasis points, experimental conditions, and Q&A caveats—never copy slide bullets verbatim.
6. **Honest Runtime & Render Reporting**: If `soffice`/OCR tools are missing, or inputs are encrypted/unreadable, report the exact gap in `uncertainty` and downgrade `status` honestly (`"partial"` or `"cannot_determine"`).

## Package Layout (`/skills/weekly-skill`)

- `scripts/intake_paper_and_template.py` — Command 1: contract, paper, figure, font, and `.pptx` template/starting-deck inspector.
- `scripts/build_and_audit_deck.py` — Command 2: dual-engine `.pptx` builder/adapter, preview renderer, evidence mapper, and QA validator.
- `scripts/ooxml_pptx.py` — Dual-engine OOXML module (`python-pptx` + pure-stdlib `.pptx` writer/template-adapter fallback).
- `scripts/validate_output.py` — Standalone deterministic OOXML, geometry, grounding, and Harbor `output_contract` gate.
- `scripts/common.py` — Shared contract parser, finite JSON guard, text-height estimator, and `fc-list` font discovery.
- `references/deck_plan_schema.md` & `examples/minimal_example.md` — `deck_plan.json` schema and illustrative CLI walkthrough.

## Mandatory Two-Command Workflow (Harbor / Local)

Always invoke Python with `-B -X utf8` using absolute paths under `/skills/weekly-skill/scripts/` so execution is path-independent from `/app/work`.

### Phase 1 — Intake Contract, Paper & Template (Command 1)

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/intake_paper_and_template.py \
  --input-dir /input \
  --work-dir /app/work
```

Outputs in `/app/work/`:
- `contract_plan.json`: `case_id`, all dynamic `output_contract` fields/files, `output_pptx_name`, and parsed `audience`/`duration_min`/`max_slides`/`language` constraints.
- `source_index.md` & `paper_structure.json`: detected sections, `Fig. N`/`Table N` index, schematic hints, and any anomalies (`encrypted_pdf`, `unreadable_scan_page`, `missing_paper_material`).
- `extracted_sources/*.txt`: page- and line-numbered source text (`[pN:Lk] ...`).
- `extracted_figures/*`: extracted embedded images or vector figure region crops (when PyMuPDF is available).
- `template_inspection.json`: slide dimensions, masters/layouts, placeholder bounds, existing slides (for starting-deck adaptation), and `fc-list` font check.
- `result_skeleton.json`: early valid partial checkpoint (copy to `/app/output/result.json` if approaching Harbor budget limits).

### Phase 2 — Read Sources & Author `/app/work/deck_plan.json`

1. Read `/input/task.md`, `/app/work/source_index.md`, `/app/work/template_inspection.json`, and `/app/work/extracted_sources/*.txt`.
2. Consult `/skills/weekly-skill/references/deck_plan_schema.md` and `/skills/weekly-skill/examples/minimal_example.md` if needed.
3. Map narrative arc to the requested `duration_min` and `max_slides`:
   - **Short talk (5–8 min / 4–6 slides)**: Title & Problem -> Core Insight/Method -> Key Result -> Limitations & Takeaway.
   - **Standard talk (10–20 min / 7–14 slides)**: Title -> Motivation & Gap -> Architecture/Method (schematic labeled clearly) -> Main Experimental Results -> Ablation/Analysis -> Limitations & Scope -> Conclusion.
4. Write `/app/work/deck_plan.json`:
   - Set `deck_meta`: `title`, `audience`, `duration_min`, `max_slides`, `language`, `template_mode` (`"adapt_starting"`, `"from_template"`, or `"clean_master"`), `template_path` (if provided in `/input/`), and `output_pptx_name` (exact filename from `contract_plan.json`).
   - Author `slides`: keep `len(slides) <= max_slides`, `<= 6` concise bullets per slide (`<= 115` words / `<= 220` CJK chars), matching `layout_index` / `layout_name` from `template_inspection.json`, optional `visual` (verified paths in `extracted_figures/` or `/input/`) or native `table`, non-repetitive `speaker_notes`, and verified `evidence_anchors`.
5. If `contract_plan.json["required_fields"]` expects extra top-level keys in `result.json`, write them to `/app/work/extra_fields.json`.

### Phase 3 — Build PPTX, Render Previews, Audit & Validate (Command 2)

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/build_and_audit_deck.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --strict
```

What Command 2 produces in `/app/output/`:
- `<output_pptx_name>` (editable `.pptx` via `python-pptx` or pure-stdlib OOXML fallback).
- `previews/*.pdf` and `previews/slide*.png` (when LibreOffice `soffice` + `pdftoppm`/`fitz` are available; otherwise logs `preview_tool_unavailable` honestly).
- `evidence_map.md` & `evidence_map.json` (slide-to-paper provenance table).
- `render_and_version_report.json` (sources, template, engine, fonts, layout adaptations, render status).
- `validation_report.json` & `qa_report.md` (deterministic OOXML, overflow, overlap, font, Fig/Table ID, numeric, schematic, speaker-note, and contract checks).
- `result.json` (finite JSON validated against dynamic `output_contract`).

### Phase 4 — Inspect & Repair Loop (Budget Discipline: 64 Requests / 900s)

If Command 2 exits non-zero or `/app/output/qa_report.md` reports `CRITICAL` or `MAJOR` findings:
1. Inspect `/app/output/qa_report.md` (and `/app/output/previews/*.png` when rendered).
2. Fix text length (`TEXT_OVERFLOW` / `SLIDE_DENSITY_HIGH`), shape geometry, missing/mismatched `Fig.`/`Table` citations, numeric mismatches, or repetitive `speaker_notes` in `/app/work/deck_plan.json`.
3. Re-run Command 2 until exit code is `0` (`"passed": true`). If you edit `result.json` directly, re-verify with:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output --strict
```

## Harbor Budget & Template Mode Rules

- **Budget (64 model requests / 900s)**: Complete Command 1 in turn 1, inspect `source_index.md` + extracted pages in turns 2–3, author `deck_plan.json` and run Command 2 by turn 5, and reserve remaining turns for QA repairs. If nearing 75% of budget, copy `/app/work/result_skeleton.json` or run Command 2 early on completed slides with `status: "partial"`.
- **Template mode selection**:
  - Use `"adapt_starting"` when `/input/` contains an existing `.pptx` deck to edit/update (`role_hint == "starting_deck"`), preserving its masters, layouts, and theme while updating/trimming slides.
  - Use `"from_template"` when `/input/` supplies an organizational or conference `.pptx` template (`role_hint == "template"`), clearing sample placeholder slides while retaining masters, footers, and color schemes.
  - Use `"clean_master"` when no `.pptx` template is provided (generates a 16:9 widescreen academic deck with `python-pptx` or pure-stdlib OOXML).

## Exception & Boundary Matrix

| Condition | Detection | Required Action | `status` |
|---|---|---|---|
| **Encrypted / missing paper** | `encrypted_pdf` or `missing_paper_material` in `intake_manifest.json` | Do not guess or bypass; emit minimal provenance deck/report documenting the block. | `"cannot_determine"` or `"partial"` |
| **Scanned PDF / unreadable page** | `unreadable_scan_page` (`[UNREADABLE_SCAN]`) | Keep verbatim OCR warning; do not invent text/numbers for unreadable pages. | `"partial"` |
| **Unextractable figure / image equation** | No image extracted for cited `Fig. N` or equation is raster-only | Summarize verified caption/text only; list missing visual asset in slide `uncertainty`. | `"partial"` or `"completed"` (with note) |
| **Insufficient template placeholders** | Single content placeholder when slide needs text + figure/table | Script auto-splits left text / right visual safely and logs `layout_adaptation`. | `"completed"` |
| **Missing fonts or `soffice` unavailable** | `missing_fonts` in `template_inspection.json` or `tool_unavailable` in `render_report` | Record exact font/tool gap in `uncertainty`; never fabricate preview files. | `"completed"` or `"partial"` (per contract) |
| **Slide count exceeds limit** | `len(slides) > max_slides` | Condense secondary details into speaker notes or merge supporting slides before re-running Command 2. | Must fix before finishing |
