# Template Adaptation, Layout, Typography & Figure Rules

## 1. Template Inheritance & Master Hygiene
- **Single Target Master**: When migrating a starting deck or authoring from a paper, instantiate every slide from the target template's `slideLayouts`. Never copy slide XML across decks with mismatched masters (`mixed_masters` must be `false`).
- **Placeholder Priority**: Map `title`/`ctrTitle` -> slide title, `subTitle` -> cover subtitle or slide takeaway, `body`/`obj` -> left/right bullet columns, `pic` -> figure container, `ftr` -> running footer, `sldNum` -> `i / N`.
- **Clean Sample-Slide Removal**: Remove template example slides cleanly by dropping both `<p:sldId>` and its presentation relationship (`rId`) so PowerPoint and LibreOffice report zero repair warnings.

## 2. Layout Constraints & Overflow Prevention
- **Font Hierarchy**:
  - Cover title: `28–34 pt` bold; Cover subtitle: `16–18 pt`
  - Content slide title: `20–24 pt` bold
  - Body / bullet text: `13–16 pt` (adaptive floor `11 pt` — never shrink below `11 pt`)
  - Figure captions / footnotes / slide numbers: `10–11 pt`
- **Overflow Mitigation**:
  1. Tighten verbose bullets to `<= 2` lines per bullet and `<= 5–6` bullets per slide.
  2. Set `"allow_auto_split": true` in `deck_plan.json` when slide count is flexible so long bullet lists split cleanly into `(1/2)`, `(2/2)` continuation slides.
  3. Re-check `layout_audit.overflow_slides` and `overlap_slides` in `/app/output/audit_report.json` until empty.

## 3. CJK + Latin Font Pairing & Contrast
- Always set both `<a:latin typeface="..."/>` and `<a:ea typeface="..."/>` on text runs so mixed Chinese/English academic slides do not trigger fallback font metrics shifts during LibreOffice PDF export.
- `inspect_and_plan.py` probes `fc-list`; `build_and_audit_ppt.py` maps missing theme fonts to installed equivalents (`DejaVu Sans`/`Liberation Sans` + `Noto Sans CJK SC`/`WenQuanYi Zen Hei`) and logs every substitution in `change_records`.
- Maintain WCAG AA text contrast (`>= 4.5:1`) between text color (`dk1`) and slide background (`lt1`).

## 4. Figure Aspect-Ratio & Citation Alignment
- Fit every image into its target box `(box_x, box_y, box_w, box_h)` via uniform scale:
  `scale = min(box_w / img_w, box_h / img_h)`
  centered inside the container (`max_aspect_distortion_pct == 0.0%`).
- For `.pdf` or `.svg` figures, rasterize to `>= 200 DPI` PNG via `pymupdf`/`pdftoppm`/`cairosvg`/`rsvg-convert` before embedding; if no converter is available, record `*_conversion_unavailable` in `uncertainty` rather than inserting broken links.
- Keep figure captions (`Fig. X` / `图 X`) and slide text citations aligned with the exact source figure numbers.

## 5. Batch Consistency & Export Rendering
- Enforce consistent running footer (`footer`) and page index (`i / N`) on all non-cover slides, plus speaker notes (`speaker_notes` + `Evidence: ...`) on every slide.
- When `soffice` and `pdftoppm` are installed, convert the final `.pptx` to PDF and PNG thumbnails, verify `pdf_page_count == pptx_slide_count` and slide-title preservation in PDF text, and inspect rendered PNGs for visual clipping.
