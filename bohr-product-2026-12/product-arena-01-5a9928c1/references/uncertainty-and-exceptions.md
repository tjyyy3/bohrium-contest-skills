# Canonical Uncertainty Tags & Degraded-Input Exception Matrix

Never hide missing data, garbled text, or ambiguous terminology behind smooth guesswork. Use these exact canonical tags inside `target_text` (when localized to a span) and in the segment's `uncertainty` array.

## 1. Canonical Tags

| Tag | Meaning | Required Follow-Up |
|---|---|---|
| `[UNRESOLVED_TERM]` | Term has no established target equivalent or conflicting domain senses | Keep original term in parentheses, explain options in `rationale`, add to human review checklist |
| `[OCR_LOW_CONF]` | Page text was recovered via OCR from a scanned/image PDF | Verify symbols, subscripts, numbers, and chemical/math notation against the rendered PDF page |
| `[VISUAL_ONLY_FORMULA]` | Formula is embedded as a bitmap/vector graphic absent from text layer | Preserve equation number and location anchor; do NOT guess hidden symbols |
| `[VISUAL_ONLY_TABLE]` | Table exists only as an image or unrecoverable broken cell grid | Translate visible caption; mark body as visual-only with page locator |
| `[AMBIGUOUS_REF]` | Pronoun, antecedent, or cross-reference target is genuinely ambiguous in source | State candidate antecedents in `uncertainty` |
| `[SOURCE_TRUNCATED]` | Source contains U+FFFD replacement chars, `(cid:...)` artifacts, or abrupt cut-off | Translate intact portion verbatim and flag damaged span |
| `[UNREADABLE_SCAN]` | Scanned PDF page with no text layer and unavailable/failed OCR | Emit placeholder segment; downgrade overall `status` to `partial` or `cannot_determine` |
| `[CONFLICTING_SOURCE]` | Metadata/domain label conflicts with actual paper text, or internal numbers contradict | Trust primary paper text; log both conflicting values |
| `[MIXED_LANGUAGE_KEEP]` | Source contains embedded target-language passages, code, or proper nouns | Preserve embedded target-language text cleanly without awkward back-translation |

## 2. Exception Handling Decision Matrix

| Failure / Edge Case | Detection Signal | Pipeline Behavior | Resulting `status` |
|---|---|---|---|
| Missing / empty input file | `segments_in_scope == 0` | Emit valid `result.json` explaining empty/missing source; zero fabricated segments | `cannot_determine` |
| Scanned PDF without text layer | `meaningful_chars < 40` or `garbled_ratio > 0.15` | Auto-attempt `pdftoppm` + `tesseract`; tag `[OCR_LOW_CONF]` if OCR succeeds, else `[UNREADABLE_SCAN]` | `partial` (or `cannot_determine` if all pages fail) |
| Image-only formula / table | Caption present or broken blank gap where equation/table belongs | Translate caption/surrounding text; insert `[VISUAL_ONLY_FORMULA]` / `[VISUAL_ONLY_TABLE]` with page & caption anchor | `partial` or `needs_review` |
| Unparseable / corrupted references | Garbled bibliography entries or missing DOI/year | Keep source citation numbers verbatim; tag damaged reference items `[SOURCE_TRUNCATED]` | `needs_review` |
| Mixed Chinese-English input | `language_profile.mixed == true` | Preserve existing Chinese prose and technical identifiers; translate English spans smoothly; tag `[MIXED_LANGUAGE_KEEP]` if needed | `success` (if QA passes) |
| Two-column PDF reading order | Left & right block clusters detected by PyMuPDF | Column-sort blocks (top full-width -> left col -> right col -> bottom full-width) and stitch cross-page continuations | `success` |
| Wrong domain label in metadata | Paper content differs from task tag | Translate strictly from actual paper text; log `[CONFLICTING_SOURCE]` in `uncertainty` | `success` or `needs_review` |
