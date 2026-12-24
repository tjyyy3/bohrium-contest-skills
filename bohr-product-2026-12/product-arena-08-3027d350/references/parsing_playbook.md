# Academic PDF Parsing Technical Playbook

This reference documents the deterministic layout, table, equation, OCR, and provenance algorithms implemented in `scripts/`. Use it when diagnosing tricky academic PDF layouts or interpreting audit flags.

## 1. Backend Selection & Degradation Cascade

`scripts/pdf_backends.py` inspects the runtime environment and chooses the highest-fidelity available extraction engine per page:

| Priority | Engine | Geometry / BBox | Font / Span Baseline | Vector Table Lines | Notes |
|---|---|---|---|---|---|
| 1 | PyMuPDF (`fitz`) | Exact PDF pt | Yes (enables super/subscript detection) | Yes (`find_tables()` + drawings) | Primary engine for layout, math spans, tables, and crop rendering |
| 2 | Poppler `pdftotext -bbox-layout` | Exact PDF pt | Partial (block/line/word) | No (whitespace-cluster table fallback) | Strong CLI fallback when `fitz` is unavailable |
| 3 | `pdfplumber` | Exact PDF pt | Char-level | Yes | Alternate Python geometry backend |
| 4 | `pypdf` / `PyPDF2` | None (`bbox: null`) | No | No | Marks `degraded_backend_no_bbox` in `uncertainty` |
| 5 | Stdlib PDF stream parser | Approximate / `null` | No | No | Zero-dependency emergency fallback for simple uncompressed/FlateDecode PDFs |
| OCR | `fitz`/`pdftoppm` + `PIL` + `tesseract --psm 6 tsv` | Word/Block px → PDF pt | No | No | Activated per-page when `scanned_no_text` or `garbled_font` exceeds threshold |

If a page is scanned (`scanned_no_text`) or severely CID-garbled (`garbled_font`) and `tesseract` is not installed, the parser **never guesses missing text**: it logs an `ocr_unavailable` / `scanned_no_text_layer` / `cid_garbled_font` entry in `uncertainty` with exact page, bbox, and human-takeover instructions (and optionally saves a PNG crop under `/app/work/crops/` when `--render-flagged` is passed).

## 2. Multi-Column Reading Order Algorithm (`scripts/layout_order.py`)

Naive text extraction reads across columns horizontally (`Left line 1 + Right line 1`), corrupting sentences. Our algorithm prevents cross-column interleaving via four stages:

1. **Band Separation (Headers, Footers, Page Numbers, Footnotes)**:
   - Candidate blocks in the top 9% or bottom 9% of page height are fingerprinted by masking digits (`Page 12` → `page #`).
   - Blocks whose normalized fingerprint repeats across `>= 2` pages (or match standalone page-number patterns in top/bottom bands) are moved to `headers_footers` and stripped from body prose.
   - Printed page numbers (Arabic `12`, Roman `iv`, hyphenated `S-3`) are attached to each page alongside physical 1-indexed `pdf_page`. Any mismatch between `pdf_page` and `printed_page` is preserved explicitly so citations never confuse physical vs printed pages.
   - Bottom-of-body blocks smaller than body median font size (ratio `<= 0.88`) and beginning with footnote markers (`*`, `†`, `‡`, `§`, `1`, `2`, `a`) or sitting below a horizontal footnote rule are isolated into `footnotes`.

2. **Full-Width Spanning Band Partitioning (Horizontal XY-Cut)**:
   - Blocks whose width exceeds `58%` of the page content width (e.g., Title, Author block, full-width Abstract, two-column spanning Figures/Tables) are tagged `column_index = 0`.
   - Spanning blocks partition the remaining page blocks into vertical zones: `zone_above`, `spanning_block`, `zone_below`.

3. **Vertical Gutter-Histogram Column Detection**:
   - Within each non-spanning zone, the horizontal content interval `[content_x0, content_x1]` is discretized into 100 bins.
   - Bins covered by body text blocks are counted; interior zero-coverage (or very low-coverage) troughs near `0.50` (2-column) or `0.33 / 0.67` (3-column) with width `>= 2.5%` of content width and balanced block counts on both sides establish column boundaries.
   - Blocks are ordered zone-by-zone, then column-by-column (`1..N`), then top-to-bottom (`y0`, `x0`).

4. **De-Hyphenation & Cross-Column / Cross-Page Continuation**:
   - Line breaks ending in `-` followed by a lowercase letter are joined cleanly **except** when the left stem matches known compound prefixes in `references/symbol_normalization.json` (e.g., `self-consistent`, `two-column`, `cross-page`) or contains digits/uppercase acronyms.
   - When the final body block of column `k` (or page `p`) ends without terminal punctuation and the first body block of column `k+1` (or page `p+1`) begins with a lowercase character or continuation marker (ignoring intervening headers, footers, floats, and captions), the two spans are stitched into one logical paragraph while retaining **both** source spans in `provenance_spans`.

## 3. Complex Table Reconstruction & Cross-Page Stitching (`scripts/structure_extractors.py`)

1. **Vector Grid Extraction**: When `fitz.find_tables()` (or `pdfplumber`) detects vector rulings, cell coordinates and merged spans (`rowspan`, `colspan`) are recovered directly.
2. **Coordinate-Cluster Fallback**: For borderless ("three-line academic") tables lacking vertical rules, text spans below a `Table N` / `表 N` caption are clustered into rows (by baseline `y` tolerance `<= 0.45 * median_line_height`) and columns (by x-interval overlap across rows).
3. **Header Detection**: Multi-row headers are detected from horizontal separator lines, bold/header styling, or transition to numeric-heavy data rows.
4. **Cross-Page Continuation Merge**: If page `p+1` begins with a table captioned `Table N (continued)` / `Table N (cont.)` / `续表 N`, or starts with a captionless table matching the previous page's ending table column count (`±0` columns, compatible x-boundaries), the tables are stitched with `pages: [p, p+1]` and per-row page provenance.
5. **Image-Only Table Safeguard**: If a `Table N` caption has an adjacent raster image bbox and `< 3` extracted table cells, the parser flags `image_only_table` in `uncertainty` instead of fabricating rows.
6. **Three Synchronized Formats**: Every extracted table outputs `markdown`, `html` (preserving `rowspan`/`colspan`), and `structured` (`headers`, `rows`, `cells`) with verbatim numeric strings.

## 4. Equation & Special-Symbol Fidelity

- **Baseline-Shift Super/Subscript Reconstruction**: When span geometry is available (`fitz`), spans with font size `<= 0.82 * line_median_size` are classified as superscript (`^{...}`) if their vertical midpoint lies above the line baseline by `>= 0.15 * line_height`, or subscript (`_{...}`) if below.
- **Display Equation Extraction**: Detects numbered display equations `(1)`, `(2a)`, `[1]` and high-math-density centered blocks, outputting `raw_text`, `normalized_text`, `equation_number`, `symbol_inventory`, `page`, `bbox`, and `section_path`.
- **Irreversible Glyph Loss Detection**: Scans every block and equation for `(cid:\d+)`, Private Use Area characters (`U+E000–U+F8FF`), `U+FFFD`, and abnormal non-printable ratios. Affected regions are tagged `fidelity_status: "degraded_glyphs"` and added to `uncertainty` with crop-rendering guidance.

## 5. Failure-Mode Decision Matrix

| Condition | Detection Signal | Parser Action | Resulting `status` |
|---|---|---|---|
| Encrypted PDF | `is_encrypted == True` & empty password fails | Stop extraction cleanly; log `encrypted_pdf` | `refused` or `cannot_determine` |
| Scanned PDF (no text layer) | `chars_per_page < 20` & `image_coverage > 0.35` | Run OCR if `tesseract` available; else log `scanned_no_text_layer` + `ocr_unavailable` + optional PNG crop | `partial` (or `completed` if high-conf OCR) |
| CID / PUA garbled fonts | `(cid:...)` or PUA ratio `> 3%` | Flag affected pages/bboxes as `cid_garbled_font`; attempt OCR/crop verification | `partial` |
| Image-only table | `Table N` caption + image bbox + `<3` text cells | Record caption & bbox; log `image_only_table`; never fabricate cells | `partial` |
| Offset / Roman page numbers | `printed_page != str(pdf_page)` | Keep both `page` (physical 1-indexed) and `printed_page` on every anchor; log `page_number_mismatch` (severity `info`) | `completed` |
| Malformed / missing file | File missing or non-PDF bytes | Return structured error JSON with `invalid_or_empty_input` | `failed` |
