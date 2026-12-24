---
name: scientific-figure-export-preflight
description: Export an existing matplotlib make_figure script to a journal-sized TIFF, PDF or EPS and measure the written artwork for a preflight report.
---

# Export and inspect scientific artwork

Use this skill for one trusted Python plotting script and one UTF-8 journal configuration. Keep the three Python modules together. Use a separate output directory for each job.

```bash
python -B -X utf8 export_artwork.py requirements.json figure.py output
```

The platform can invoke the same entry point without `-B`. Run offline with the installed matplotlib, NumPy, Pillow, PyMuPDF and pypdf. The time budget is 120 seconds per case. No external converter is needed.

## Inputs and outputs

Read the twelve fields before running.

- `journal` identifies the journal. `file_name` is a basename including its extension. `format` selects TIFF, PDF or EPS.
- `width_mm` specifies final width within 0.5 mm. `max_height_mm` caps the height. `dpi` is 300 to 1200. `max_file_size_mb` uses 1,048,576 bytes per MB.
- TIFF takes `color_mode` of RGB, CMYK or Grayscale and `compression` of LZW or null. Set `fonts` and `min_line_width_pt` to null.
- PDF and EPS take `fonts` of embed or outline and a numeric `min_line_width_pt`. TIFF color and compression rules do not apply.
- `transparency_allowed` is a boolean. False requires white compositing of each translucent color. EPS always uses opaque colors.

The input script must provide `make_figure()` returning a matplotlib Figure. It runs in its own directory, so relative data paths work. Only use trusted code. Preserve data, labels and artist order. The exporter writes the requested file and `preflight.json` to the output directory. Reusing the directory replaces files of those names. Any platform-level result envelope is separate.

## Procedure

1. Run the entry point. It selects Agg, calls the factory, then restores print settings including the PDF and PS font modes, bounding box, background, compression and distiller settings. It uses an installed CJK TrueType face or the offline MuPDF fallback for detected East Asian labels.
2. The exporter adjusts type and legend dimensions, measures extents including visible layout opt-outs and centers them in a fixed print box. TIFF dimensions use the nearest width pixel and a height bounded by whole pixels. EPS reserves room for the enclosing integer DSC box.
3. `artwork_render.py` applies color and stroke rules to draw calls after colormapping and tick generation. White blending uses `alpha * color + (1 - alpha)` on each channel. It retains absent edges as unpainted. TIFF is rendered directly at target resolution and encoded by Pillow. PDF and EPS keep vector marks, with sampled images and explicitly rasterized meshes rendered at one dpi above target to cover placement rounding. Text uses embedded TrueType subsets or glyph paths at the renderer's final baseline. EPS also reconciles subset glyph names and checks marker width rounding.
4. `artwork_check.py` reopens the final file. Pillow checks TIFF tags, channels and frames. PyMuPDF and pypdf read page geometry, stroked drawings, patterns, font data, text, opacity and image placements. EPS checks use DSC boxes, page and stroke operators, Type 42 programs, selected glyph names and bitmap scales. The EPS check is specific to matplotlib's PostScript output.
5. Read `all_pass` even when the process exits normally. Review failed checks and the actual artwork. For PDF or TIFF inspect all page edges, legends, math, labels and colorbars. For EPS inspect the font and drawing operators. Do not claim external rendering or printer compatibility. Keep the measured report unchanged. If an input constraint is infeasible, identify it before changing any specification or figure.

## Report contract and limits

The root keys are `file`, `checks`, `all_pass`. Each check contains `required`, `measured` and boolean `pass`. The aggregate is the conjunction of the checks.

- Always include `format`, `width_mm`, `height_mm`, `file_size_mb`.
- TIFF adds `dpi`, `color_mode` and, for LZW only, `compression`.
- PDF and EPS add `fonts` and `min_line_width_pt`. A PDF with bitmaps adds the lowest effective `dpi`. EPS bitmap placement is checked separately.
- Add `transparency` when transparency is forbidden.

A stroke-free figure has no measurable minimum and reports null for that value. Embedding requires readable text. EPS uses glyph operations as evidence of text, without claiming PDF-style extraction. The renderer uses matplotlib backend interfaces tested with 3.10.8. Complex custom artists, uncommon glyphs, extremely small pages and charts with overlapping annotations need visual review. Sampling an image at delivery resolution cannot recover missing source detail. CMYK conversion uses Pillow without press-specific ICC profiling. A size cap can fail even at the required resolution.
