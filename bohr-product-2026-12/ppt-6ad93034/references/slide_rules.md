# Academic Presentation Design, Evidence Mapping, and Editing Rules

## 1. Narrative & Slide Budgeting
- Every slide must serve one explicit narrative role (`title`, `motivation`, `problem_gap`, `method`, `experiments`, `results`, `ablation`, `limitations`, `conclusion`) and state one clear takeaway claim in its title or lead bullet.
- Never paste raw abstracts or multi-sentence paper paragraphs into slide textboxes. Compress prose into scannable bullets (typically 3–5 bullets per content box, concise phrases, <= 80 tokens per box).
- Respect fixed constraints from `case.json`, `task.md`, and `artifacts/slide-workorder.json`: exact `mode` (`generate` / `edit` / `adapt`), `target_slide_count`, `audience` (e.g., advisor, peer reviewers, general STEM audience), `duration_minutes`, and `language`.

## 2. Evidence Grounding & Visual Integrity
- **Zero fabrication**: Every number, unit, sample size (`n`/`N`), `p`-value, confidence interval, equation symbol, and figure/table identifier must trace verbatim (or via an explicitly documented calculation) to `/input/` materials or `starting-deck.pptx`.
- **Real figures only**: Insert actual extracted/provided paper figures (`.png`, `.jpg`, `.svg`) or native PowerPoint tables (`a:tbl`) built from verified CSV/table data. Never insert placeholder boxes or fabricated plots.
- **Aspect ratio & captions**: Preserve native image aspect ratios (no stretching/cropping) and keep figure/table numbers, units, and captions consistent with the source material.
- **Content map**: Record every slide's `role`, `title`, `evidence_sources` (e.g., `paper.pdf#p4 Fig. 2`, `results.csv#row1-5`), and `has_notes` in `content_map`.

## 3. Template Inheritance & Surgical Editing
- **Generate with `target-template.pptx`**: Inherit the template's slide size, masters, layouts, theme colors, font families, and footer/slide-number zones. Never overwrite master styles to force arbitrary colors.
- **Edit with `starting-deck.pptx`**: Use `operations` (`keep`, `edit`, `add`, `delete`, `reorder`) so untouched slides, masters, layouts, and embedded media remain byte-for-byte intact.
- **Speaker notes**: Provide concise presenter talking points in `notes` for every slide, aligned with the requested `duration_minutes` and `audience`.

## 4. Layout, Rendering, and Honest Uncertainty
- Avoid out-of-bounds shapes, text overflow, overlapping content boxes, tiny body fonts (< 10 pt), and low-contrast text (< 4.5:1 body, < 3.0:1 large title).
- Render real PDF + PNG previews (`presentation.pdf`, `previews/slide-*.png`) via LibreOffice + PyMuPDF/`pdftoppm` when available and inspect rendered pages for clipping or font substitution.
- If a PDF lacks a text layer (scanned), a figure is missing or unreadable as a bitmap without raw data, or `soffice` is unavailable, record the exact gap in `exceptions` and `uncertainties` and report `status: "partial"` (or `"insufficient_evidence"` / `"input_error"`) honestly rather than fabricating results.
