# Image-Generation & Raster Unification Protocol

When a test case requires invoking a runtime image-generation model (or provides raster-only figures such as `.png` / `.jpg` / `.webp` that cannot be directly vector-edited in pure Python), follow this deterministic protocol so visual style and scientific content remain locked across every figure in the series.

## 1. Never Fabricate or Silently Alter Raster Figures

- Pure-stdlib scripts **cannot** pixel-edit photographs, hand-drawn bitmaps, or AI-generated illustrations into a new style.
- Inspect every raster input first with `series_style.py inspect-raster` to verify format, pixel dimensions, and file integrity.
- If no image-generation model is available in the runtime environment, do **not** fake a converted image: emit the locked prompt spec (`prompt_specs.json`), record `raster_requires_image_model` in `limitations` and `uncertainties`, and set `status` to `partial` (or `unable` if no editable output could be produced).

## 2. Two-Track Workflow for Image-Generation Models

### Track A — Asset-First Hybrid (Preferred whenever figures are diagrams/schematics)
1. Lock `style.json` / `design_tokens.json` and `mapping.json` first.
2. Invoke the runtime image-generation model **only once per unique semantic object/asset** (e.g., `mixer`, `cell_membrane`, `catalyst`) using a transparent or pure `#FFFFFF` background, flat scientific vector-like shading, and exact hex colors from `style.json.style.palette`.
3. Save each generated object asset into `assets/<asset_id>.png` and bind `asset_file` in `mapping.json` / node specs.
4. Run `series_style.py build` so every figure in the series reuses the exact same asset files inside editable SVG wrappers (`<g data-node-id="...">`), guaranteeing 100% identical icons, typography, strokes, panel labels, legends, node counts, and scientific labels across all figures and future additions.

### Track B — Full-Figure Conditioning (When a raster figure must be restyled as a whole)
1. Generate a machine-readable prompt contract via `series_style.py prompt-spec --case /input/case.json --style /app/output/style.json --out /app/output/prompt_specs.json`.
2. Pass the locked anchor reference figure (or previously confirmed Figure 1) + asset reference images together with the generated prompt contract to the image-generation model.
3. Every prompt MUST explicitly state:
   - **Locked Design Tokens**: exact hex palette, line color, background color, font family, typography scale, stroke weight, panel label style (`A`/`B` or `(a)`/`(b)`), and icon rendering style (flat vector / clean 2D schematic / consistent line weight).
   - **Locked Asset-to-Object Mapping**: exact `asset_id -> semantic_role -> shape/visual motif -> color hex -> count`.
   - **Immutable Scientific Content**: exact layout orientation (`horizontal`/`vertical`/`grid`), exact node/stage count, verbatim scientific labels (zero typos, zero omitted/added elements), exact arrow/edge directions, and shared legend/axis scales.
   - **Forbidden Changes**: no invented scientific objects, no decorative gradients/shadows unless specified in `style.json`, no extra text overlays, no palette drift.
4. Post-generation QA:
   - Verify output file exists, is non-empty, has valid PNG/JPEG header and expected dimensions.
   - Visually inspect (if vision tool is available) or verify side-by-side against the checklist: (a) object count matches, (b) every required asset used accurately, (c) palette/typography/strokes match Figure 1, (d) all scientific text preserved verbatim.
   - If the runtime lacks a vision check or image model, report the exact verification boundary honestly in `limitations` and `uncertainties`.

## 3. Adding or Replacing a Figure Later

1. Load the previously confirmed `style.json` (`--existing-style`) and `mapping.json` (`--existing-mapping`).
2. Reuse all already-generated files in `assets/` for recurring `asset_id`s — do **not** regenerate existing icons.
3. Generate assets only for genuinely new `asset_id`s declared in the new case, using the same palette, line weight, and rendering style as existing assets.
4. Run `series_style.py build` and `series_style.py check` (or `audit` for existing vector figures) and verify zero cross-figure drift.
