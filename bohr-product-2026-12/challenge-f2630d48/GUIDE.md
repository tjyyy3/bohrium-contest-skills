# Plan and rendering reference

## Synthetic example

Supply measured coordinates and the current case ID. Source paths are relative to the case input directory. This sample assumes the fonts can be found locally.

```json
{
  "case_id": "synthetic-local", "source": "original.png",
  "language": "bilingual", "dpi": 600,
  "protect": [[40,236,1027,28],[519,275,3,205]],
  "labels": [
    {
      "id": "heading", "old": "Old title",
      "zh": "气体通量与离子浓度",
      "en": "[[chem:CO2]]   [[chem:SO4^2-]]   [[greek:alpha]] = 5.2 [[unit:cm-2]]   n = 24",
      "markup": true,
      "box": [60,45,980,177], "erase": [433,90,220,100],
      "min": 23, "max": 41, "ink": "#19344a"
    },
    {
      "id": "correction", "old": "MAPs", "neutral": "MMPs",
      "box": [60,300,421,145], "erase": [96,311,200,99],
      "min": 28, "max": 36, "ink": "#215e5e"
    },
    {
      "id": "threshold", "old": "cutoff < 0.4", "delete": true,
      "box": [640,329,315,111], "erase": [640,329,315,111]
    }
  ]
}
```

## Text and notation

- Use language `zh`, `en`, `bilingual` or `keep`. Supply the requested language keys. For unchanged language use keep with `text`. Use `neutral` alone for invariant identifiers, symbols and quantities. Bilingual defaults to Chinese over English. Per-row `"order":["en","zh"]` reverses the order. Use explicit JSON newlines for approved phrase breaks.
- Literal text is the default. Only when conversion is allowed, enable per-row `markup` and mark confirmed spans. `[[chem:CO2]]` gives CO₂, `[[chem:Fe3+]]` gives Fe³⁺, `[[chem:NH4+]]` gives NH₄⁺, `[[chem:SO4^2-]]` gives SO₄²⁻, `[[unit:cm-2]]` gives cm⁻², and `[[greek:Delta]]` gives Δ. Digits before a sign on a single element indicate charge. Use a caret for molecular ions such as `[[chem:O2^+]]`. Check the intended charge explicitly. Numeric `[[sup:14]]` and `[[sub:6]]` are available. Use confirmed Unicode for more complex formulas.
- Derive source pixel sizes from the stated font rules and print dimensions. Provide a required `max` for each replacement. Default `min` is 12, hard floor 6. Set `align` to left, center or right. Default `pad` is 2. Check number-unit pairs and punctuation after wrapping. Use the smallest allowed range that matches adjacent text.

## Coordinates and masking

All rectangles are integer [left, top, width, height] on the original canvas with exclusive right and bottom edges. Include clearance in `protect` for every nearby non-target object. Enclose all old antialiasing in `erase` with a clean rim. Place `box` only on verified free space, normally around the original anchor. Only the same label's two rectangles may overlap. For a deletion repeat the erase rectangle as the box and omit replacement text.

On a flat field the renderer checks the erase rim against its corner pixel or an explicit `bg` color. It checks for remaining graphics inside the layout box after clearing. Manually inspect interiors because a uniform rim can surround an unrelated symbol. Raster `old` is the operator's transcription.

For textured areas use per-row absolute work paths `patch` and `mask`. Supply an aligned, full-size clean PNG and an 8-bit grayscale PNG with 255 on authorized repair pixels and 0 elsewhere. The mask must stay inside erase. Use scale 1. Review the clean field and remaining free space before drawing.

Example localized model request, with actual coordinates and scope supplied separately:

> Keep dimensions, alignment, palette, axes, line widths and links. Within the mask remove only the identified letters and antialiasing. Continue the visible background locally. Preserve the original outside the mask. Return a registered clean plate without new text or invented data.

When a complete model edit is required, replace the clean-plate instruction with the exact correction ledger, styles, line breaks and explicit deletions. Compare the candidate against the original outside authorized regions and transcribe the rendered crops back against the ledger. If only model output is permitted, retain the actual candidate, use a separate check in work for its pixels and labels, and serialize its real evidence and paths. Do not certify a different local rendering in its place.

## Offline requirements and checks

- Use Python 3.10+ with Pillow 10+ and FreeType. FontTools supplies cmap coverage and is required for SVG. Without it PNG uses a missing-glyph mask comparison that needs visual confirmation. Set top-level `fonts` to an ordered array of local paths, for example `["/work/Latin.ttf",["/work/CJK.ttc",2]]`. Verify collection index, regional forms, license and weight. Prefer static faces. Without this key a short list of installed fonts is searched. No fonts or libraries are fetched.
- Use ordinary static 8-bit sRGB PNGs. PNG ink is rasterized. Default print density is 300 dpi. Use scale 1 to preserve outside RGBA pixels. When permitted, integer `scale` 2–4 resamples the baseline with Lanczos and redraws labels at higher resolution. This adds no source detail. Inspect the resized rim for ringing.
- For an SVG contract use a static default-namespace SVG source, a zero-origin integer viewBox, explicit fonts, and plain text elements with unique IDs and exact old strings. Set `embed_allowed` true only after confirming rights. Use viewBox coordinates and omit erase. Text IDs remain in place. Tspans reference embedded font subsets. Reserve nearby shapes with protection rectangles. The script does not infer shape intersections. Check actual rendering because some readers ignore embedded fonts. Complex styling, transforms, rotations, text paths and vertical layouts need separate handling.
- The verifier reconstructs PNG edits and checks outside pixels including alpha. For SVG it checks subsets and runs, then restores the original text in memory and compares the DOM. Neither test establishes an accurate transcription, correct translation, clean background or visual readability. Put unresolved limitations in the plan's `limitations` array.
