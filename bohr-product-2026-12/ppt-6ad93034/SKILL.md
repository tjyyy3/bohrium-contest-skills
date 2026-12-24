---
name: academic-presentation-generation-editing
description: Grounded academic PPTX generation, template-preserving slide authoring, surgical deck editing, figure/table insertion, layout/contrast auditing, and PDF/PNG export verification from research materials and slide workorders. Use whenever creating or revising academic presentations with claim-to-source mapping, speaker notes, and honest fallback reporting.
---

# Academic Presentation Generation and Editing (`ppt-6ad93034`)

Create or surgically edit an editable academic PowerPoint deck (`/app/output/presentation.pptx`) from `/input/` research materials, `artifacts/slide-workorder.json`, `target-template.pptx`, and/or `starting-deck.pptx`, with slide-level evidence mapping, speaker notes, layout/grounding checks, and rendered previews.

## Core Rules & Boundaries

- **Read actual inputs first**: Inspect `/input/case.json`, `/input/task.md`, `material.json`, `artifacts/slide-workorder.json`, actual PDFs, CSV/TSV/LaTeX/Markdown files, images, and `.pptx` files. Never infer content from filenames or domain labels.
- **Zero fabrication**: Never invent metrics, units, sample sizes (`n`/`N`), `p`-values, confidence intervals, equations, citations, or placeholder figures. Insert real input figures or native `a:tbl` PowerPoint tables built from verified data.
- **Preserve templates & untouched slides**:
  - When `target-template.pptx` is provided, inherit its slide size, masters, layouts, theme colors, fonts, and footers.
  - When `starting-deck.pptx` is edited, keep untouched slides, masters, layouts, and media byte-for-byte intact via surgical `operations`.
- **No text walls**: Distill prose into scannable slide claims (typically 3–5 concise bullets per content box, <= 80 tokens) and put full narration in speaker `notes`, calibrated to `audience` and `duration_minutes`.
- **Honest status & fallbacks**: If `case.json` is invalid (`input_error`), materials are missing (`insufficient_evidence`), a scanned PDF has no text layer, a bitmap figure lacks raw numbers for replotting, or LibreOffice (`soffice`) is unavailable, record the exact gap in `exceptions` and `uncertainties` without fabricating outputs.
- **Out-of-scope boundaries**: This Skill does not perform online literature search, execute new scientific experiments/simulations, fabricate missing data from raster plots, or rewrite full manuscript prose outside presentation slides and speaker notes.

## Workorder & Dynamic Output Contract

- `prepare` automatically merges `/input/case.json`, `/input/material.json`, and `/input/artifacts/slide-workorder.json` to detect `mode`, `target_slide_count`, `audience`, `duration_minutes`, `language`, `template_path`, and `starting_deck_path`.
- `finalize` dynamically populates every key declared in `case.json`'s `output_contract` (`list`, `dict`, or `str` format) alongside `case_id`, `status`, `sources`, `uncertainties`, and `change_records`.
- Always check `/app/work/material_brief.md` for custom `output_contract` keys and pass any extra domain-specific fields via `extra_contract_fields` in `/app/work/slide_plan.json`.

## Mandatory 2-Command Runtime Workflow

Execute from `/app/work` using absolute `/skills/weekly-skill/scripts/...` paths:

### Step 1: Inspect & Index Inputs (`prepare`)

```bash
python -B -X utf8 /skills/weekly-skill/scripts/ppt_workflow.py prepare \
  --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work
```

`prepare` scans `/input/` recursively and generates:
- `/app/work/material_brief.md` — digest of `case_id`, `mode` (`generate` / `edit` / `adapt`), `target_slide_count`, `audience`, `duration_minutes`, `language`, dynamic `output_contract` fields, detected template layouts, starting-deck slide/shape IDs (`name`, `id`, `ph_type`, text preview, notes), image pixel sizes, source excerpts, and indexed numbers/figure/table labels.
- `/app/work/material_brief.json` and `/app/work/baseline_snapshot.json` (used for page-by-page diff).
- `/app/work/slide_plan_template.json` — pre-populated plan skeleton matching the detected mode.

Read `/app/work/material_brief.md` completely. If any PDF reports `no_text_layer` or `tool_unavailable`, or if raster images need visual inspection, inspect those files directly before planning.

### Step 2: Author `/app/work/slide_plan.json`

Copy/adapt `/app/work/slide_plan_template.json` into `/app/work/slide_plan.json` following `references/slide_rules.md`:

- **Generate / Template mode (`"mode": "generate"`, populate `"slides"`)**:
  - Set `"slide_no"`, `"role"` (`title`, `motivation`, `problem_gap`, `method`, `experiments`, `results`, `ablation`, `limitations`, `conclusion`), and `"layout"` (exact layout name from `material_brief.md` or alias `title`, `title_and_content`, `two_content`, `blank`).
  - Set `"title"`, optional `"subtitle"` (title slide), `"bullets"` (or `"left_bullets"` / `"right_bullets"`), `"footer"`, `"notes"` (speaker talking points), and `"evidence_sources"` (e.g. `["paper.pdf#p4 Fig. 2", "results.csv#row1-4"]`).
  - Attach verified visuals via `"images": [{"path": "...", "caption": "...", "bbox_in": [x, y, w, h]}]` (omit `bbox_in` for automatic aspect-preserving right/center placement) and `"tables": [{"headers": [...], "rows": [[...]], "caption": "..."}]`.
- **Surgical Edit mode (`"mode": "edit"`, populate `"operations"`)**:
  - Preserve untouched slides explicitly: `{"action": "keep", "slide_index": N}`.
  - Edit only requested slides: `{"action": "edit", "slide_index": N, "title": "...", "bullets": [...], "shape_updates": [{"target": "<name|id|ph_type|idx:k|contains:txt>", "text": "..."}], "image_updates": [{"target": "<pic_name>", "path": "..."}], "table_updates": [...], "notes": "..."}`.
  - Add, remove, or reorder slides cleanly: `{"action": "add", "after_slide": N, "layout": "...", ...}`, `{"action": "delete", "slide_index": N}`, `{"action": "reorder", "order": [1, 3, 2]}`.
- **Template Adaptation (`"mode": "adapt"`)**:
  - When migrating `starting-deck.pptx` onto `target-template.pptx`, provide `"slides"` mapped to `target-template.pptx` layouts (carrying forward verified text, images, tables, and notes) or `"operations"` if editing in place.
- **Audience & Language Adaptation**:
  - Group meeting / peer review: emphasize assumptions, ablations, exact metrics, and error bars.
  - Advisor / committee / grant review: foreground motivation, key quantitative gain, novelty boundary, and limitations.
  - Keep technical symbols, chemical formulas, dataset names, and units faithful to the source when translating or compressing.
- **Provenance & Custom Contract Fields**:
  - Fill `"content_map"` (if overriding the auto-built slide-to-evidence map), `"change_records"`, `"exceptions"`, `"uncertainties"`, and any custom `output_contract` fields in `"extra_contract_fields"`.

### Step 3: Build, Audit, Render & Validate (`finalize`)

```bash
python -B -X utf8 /skills/weekly-skill/scripts/ppt_workflow.py finalize \
  --case /input/case.json --work-dir /app/work --out-dir /app/output \
  --plan /app/work/slide_plan.json
```

`finalize` executes the pure-stdlib OOXML engine (`ooxml_pptx.py`, cross-checked with `python-pptx` if installed), runs `layout_audit.py`, exports `presentation.pdf` and `previews/slide-*.png` via LibreOffice (`soffice`) + PyMuPDF/`pdftoppm` when installed, computes `page_diff`, writes `/app/output/result.json`, and invokes `validate_output.py`.

Automated checks enforced before completion:
1. **Geometry & visual hygiene**: zero out-of-bounds shapes, zero text-box overflow, zero shape overlaps (> 8% min area), WCAG contrast >= 4.5:1 (body) / >= 3.0:1 (large title), and image aspect distortion <= 25%.
2. **Grounding & contract**: slide count matches `target_slide_count`, numeric tokens trace to indexed materials, `case_id` and every `output_contract` key are present, finite JSON (`NaN`/`Inf` forbidden), and no secrets appear.
3. **Preview inspection**: when `presentation.pdf` and `previews/slide-*.png` are produced, inspect the rendered PNGs for font substitution, cropped labels, or visual crowding; if issues remain, update `/app/work/slide_plan.json` and re-run `finalize`.

Standalone re-validation command (if checking `/app/output/result.json` after inspection):

```bash
python -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
  --result /app/output/result.json --case /input/case.json --out-dir /app/output
```

## Edge-Case & Troubleshooting Guide

- **Text overflow or shape overlap reported**: Split dense slides, trim bullets to <= 5 short phrases, move details to `notes`, or specify explicit non-overlapping `bbox_in`.
- **Missing figure raw data (bitmap only)**: Insert the original figure image as-is with its exact caption and source anchor; never fabricate underlying numbers to replot.
- **Font missing in PDF export**: Keep standard cross-platform sans-serif stacks (`Arial` / `Calibri` / `Noto Sans CJK SC`) from the template and note any LibreOffice font substitution in `exceptions`.
- **LibreOffice (`soffice`) unavailable**: `finalize` records `render_status: "tool_unavailable"` and sets `status: "partial"` honestly without fabricating PDFs.

## Status Semantics

- `completed`: Valid `/app/output/presentation.pptx`, `layout_audit.passed == true`, real `presentation.pdf` exported, all sources parsed cleanly, and all `output_contract` keys non-null.
- `partial`: Valid `presentation.pptx` generated, but PDF renderer unavailable (`soffice` missing), layout errors remain, a source lacked extractable text, or a contract field is `null`.
- `insufficient_evidence`: No usable research material or starting deck found under `/input/`.
- `input_error`: `/input/case.json` missing or invalid JSON.

## Bundled Files

- `scripts/ppt_workflow.py` — `prepare` and `finalize` CLI orchestrator
- `scripts/ooxml_pptx.py` — Pure-stdlib OOXML `.pptx` inspector, template-inheritor, generator, and surgical editor
- `scripts/material_parser.py` — Recursive `/input/` workorder, PDF, CSV, image, and PPTX indexer
- `scripts/layout_audit.py` — Bounds, overflow, overlap, contrast, aspect-ratio, grounding, and page-diff auditor
- `scripts/validate_output.py` — Standalone `/app/output/result.json` + `.pptx` + export validator
- `references/slide_rules.md` — Academic slide structure, evidence mapping, and layout rules
- `references/example_io.md` — Synthetic minimal calling example (`SYN-SLIDES`)
- `tests/run_self_tests.py` — Offline self-test and package hygiene suite
