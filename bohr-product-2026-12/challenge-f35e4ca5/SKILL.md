---
name: scientific-chart-extraction
description: Read scientific figures (curves, spectra, statistical plots, microscopy, multi-panel figures, photos/schematics) and paired literal tables into verifiable structured data. Use when a task supplies /input/case.json, /input/task.md, raster images, or material.json tables and asks for numeric extraction, axis/unit identification, error-bar/scale-bar measurement, literal-table verification, or evidence-grounded scientific interpretation. Provides an offline Harbor intake & table extractor (case_intake.py), pixel-to-data calibration, crop-with-pixel-grid zooming, colour-based curve/marker digitisation, peak/interval/scale-bar measurement, and result.json contract verification (chart_tool.py). Do not fabricate values from captions, legends, or unreadable axes.
---

# Scientific chart extraction (evidence-first digitisation)

Trigger this Skill when the input is a scientific figure (PNG/JPEG/TIFF raster, or PDF pages) plus `/input/case.json` and `/input/task.md`, and the output requires structured numbers, coordinates, units, curves, peaks, error bars, scale bars, literal table alignment, or panel-by-panel evidence.

> **Harbor paths**: Installed at `/skills/weekly-skill`. Always run commands from `/app/work` using `/skills/weekly-skill/scripts/...` (for local standalone testing outside Harbor, replace `/skills/weekly-skill` with the package root).

## Hard rules (never break)

1. **Facts come only from actual files.** Read `/input/case.json`, `/input/task.md`, every mandatory image, and every mandatory literal table (`material.json` / CSV). Never infer data values from legends, captions, file names, or topic labels.
2. **Do not fabricate.** If a tick label, unit, error bar, significance mark, scale bar, or file is missing or unreadable, record it in `uncertainties` and `status_reason` instead of guessing.
3. **Photo / schematic figures without quantitative axes**: When an actual image is a photograph, anatomical/mechanical diagram, or schematic without numeric axes or scale bars (e.g. `organizer_supplied_scope` notes no quantitative plot), explicitly mark quantitative axes/curves as **not applicable (`N/A`)** and report only directly visible labels, structures, or callouts. Never force-fit synthetic axes onto a photo.
4. **Literal table fidelity**: Keep table headers, numbers, units, and group/condition labels verbatim. Do not assume an unlabelled column is dimensionless; do not reorder columns or alter numbers from physical intuition. When figure and table conflict, report both and flag in `uncertainties`.
5. **Unprovided captions (v2 scope)**: Mandatory objects are the declared actual image(s) and literal tables. Figure captions mentioned in paper text without pixel files are listed as gaps — never reconstruct them.
6. **Three evidence levels**: Distinguish `directly_read` (pixel-calibrated reading or verbatim table cell), `reasonable_inference` (explicitly supported), and `cannot_determine`. Every key claim needs `location` (file, panel, pixel region/coordinates, or table cell/ID).
7. **Budget & early save**: 64 model requests, 900 s, 16384 tokens/response. `case_intake.py` writes an honest initial `partial` `/app/output/result.json` immediately; refine and overwrite as you verify each item.

## Mandatory 2-Command Core Workflow

### Command 1 — Case Intake, SHA-256 Check, Image Inspect & Literal Table Dump (Mandatory First Step)

```bash
python3 -B /skills/weekly-skill/scripts/case_intake.py \
  --case /input/case.json --task /input/task.md --work /app/work --out /app/output
```

This single command:
- Reads `/input/case.json` and `/input/task.md`, extracts `case_id`, `output_contract` fields, and `organizer_supplied_scope`.
- Verifies existence and SHA-256 of every declared image; runs pixel/color/frame inspection (`inspect_<stem>.json` with `width`, `height`, `dark_row_candidates`, `dark_col_candidates`, and anti-aliasing-aware `color_clusters`). Converts non-PNG images via Pillow (if installed) to `/app/work/converted_<stem>.png`.
- Parses `material.json` / CSV tables verbatim, locates every `required_literal_source_table_ids`, and writes `/app/work/extracted_tables.json` (listing any missing IDs explicitly).
- Writes `/app/work/intake_manifest.json` and an initial honest `partial` (or `insufficient_evidence`) `/app/output/result.json` if none exists.

### Visual Reading + Targeted Digitisation (between Command 1 and Command 2)

Inspect `/app/work/intake_manifest.json` and open every actual image visually:

1. **Zoom & read exact tick pixels (recommended for multi-panel / small labels)**:
   ```bash
   python3 -B /skills/weekly-skill/scripts/chart_tool.py crop \
     --image /input/artifacts/fig1.png --box 40,20,520,360 --scale 2 --grid 50 \
     --out /app/work/fig1_grid.png
   ```
   Read the axis type (`linear` / `log10` / `broken` / `dual` / `categorical` / `reversed`), tick values, units/prefixes (`mV` vs `V`, `nm` vs `μm`), legend swatches, error-bar semantics (`SD`/`SEM`/`CI` only if stated), significance marks, and scale bars directly from the image (see `references/axis-and-units.md`). If the image is a photo/schematic with no numeric axes, skip calibration/extraction and document visible components + `N/A` axes.

2. **Calibrate pixels → data values** (≥ 2, preferably ≥ 3 ticks per axis; separate spec per panel/segment):
   ```bash
   python3 -B /skills/weekly-skill/scripts/chart_tool.py calibrate --spec /app/work/calib.json > /app/work/calib_fit.json
   ```
   Check `rms_residual_data_units`, `rms_residual_axis_units`, and `warnings` (non-monotonic or high-residual ticks trigger warnings).

3. **Extract curves/markers and/or measure peaks, bars, error bars, scale bars**:
   - Curves / scatter markers (always pass explicit `plot_region` excluding axes, text, and legend swatches; use `--csv` for `/app/output/*.csv`):
     ```bash
     python3 -B /skills/weekly-skill/scripts/chart_tool.py extract \
       --spec /app/work/extract.json --out /app/work/extract_out.json --csv /app/output/extracted_series.csv
     ```
   - Single pixel or pixel-interval projection (`--x`, `--y`, `--px2`, `--py2`):
     ```bash
     python3 -B /skills/weekly-skill/scripts/chart_tool.py project --calib /app/work/calib_fit.json --x 158 --y 190
     ```
   - Scale bars, error bars / box plots / bar heights, or spectrum peak + FWHM detection:
     ```bash
     python3 -B /skills/weekly-skill/scripts/chart_tool.py measure --spec /app/work/measure.json --out /app/work/measure_out.json
     ```

4. **Cross-check with `/app/work/extracted_tables.json`**: compare figure-derived values against verbatim table cells, unify units explicitly with conversion factors, and log any discrepancy in `uncertainties`.

### Command 2 — Final Contract & Evidence Verification (Mandatory Before Returning)

Update `/app/output/result.json` (preserving `case_id` and every `output_contract` field at top level or inside `result`; see `references/result_contract.md` and `references/checklist.md`), then run:

```bash
python3 -B /skills/weekly-skill/scripts/chart_tool.py verify \
  --result /app/output/result.json --case /input/case.json
```

Fix all `errors` and review every `warnings` item (`verify` checks schema, `case_id` match, `status`/`status_reason`, `claims` locations, `output_contract` fields inside top-level/`result`, and `organizer_supplied_scope` image/table coverage).

## Quick Failure Handling

| Situation | Action |
|---|---|
| Missing/unreadable image or table, or SHA-256 mismatch | Record in `sources` and `uncertainties`, do not substitute; `status` = `partial` (if other objects done) or `insufficient_evidence` |
| Photo/schematic without axes | Mark numeric axes `N/A`; extract visible labels/callouts only; do not invent scales |
| No readable tick labels / cropped axis | State numeric calibration impossible; qualitative reading only; never guess scale |
| Legend missing/ambiguous or overlapping curves | Extract by colour with `plot_region`, report `multi_cluster_columns` / uncertainty, mark series identity uncertain |
| Unknown unit | Keep literal unit `"unknown"` or verbatim string; never assume dimensionless or invent SI prefix |
| Multi-panel / broken / dual axis | Crop and calibrate each panel/segment/axis independently; never fit across a break |

## Files in this Skill

- `scripts/case_intake.py`: Harbor intake, SHA-256 verification, auto image inspect, verbatim `material.json` / CSV table extraction, initial `result.json` scaffold.
- `scripts/chart_tool.py`: `inspect`, `crop`, `calibrate`, `extract` (`--csv`), `measure`, `project`, `verify`.
- `scripts/make_demo_png.py`: stdlib synthetic chart generator for demos/self-tests only (never formal answers).
- `references/axis-and-units.md`: axis types, unit prefixes, error-bar/significance/microscopy/photo rules.
- `references/result_contract.md`: `result.json` schema and Harbor `output_contract` mapping.
- `references/checklist.md`: pre-return audit checklist.
- `examples/`: `example_only` fixtures and `official_case.json` (read-only copy of `example-input.json`).
- `tests/run_selftest.py`: comprehensive offline self-test suite.
