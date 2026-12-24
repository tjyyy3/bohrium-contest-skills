# Research PDF Parsing Skill (`research-pdf-parser`)

A self-contained, layout-aware academic PDF parsing Skill designed for scientific literature reading, structured extraction, and provenance-grounded verification under the Bohrium Playground Harbor runtime (`product-arena-08-3027d350`).

## Features

- **Multi-Column Reading Order**: Full-width spanning-band partitioning (XY-cut) + vertical gutter-histogram column detection (1/2/3 columns), cross-page running header/footer & printed page-number separation, footnote isolation, soft vs. compound de-hyphenation, and cross-column/cross-page sentence stitching with multi-span provenance.
- **Academic Structure Extraction**:
  - Metadata (title, authors, affiliations, abstract, keywords, DOI, arXiv ID; absent fields marked `not_reported`).
  - Nested section hierarchy (`section_path` assigned to every body block, table, equation, and figure).
  - Complex tables (vector grid + Markdown fallback, multi-row headers, `colspan` HTML, Markdown, structured JSON, cross-page continuation merging, and honest `image_only_table` detection).
  - Equations & symbol fidelity (display equation extraction, Symbol-font Greek mapping, PyMuPDF baseline-shift superscript/subscript recovery, CID/PUA/`U+FFFD` glyph-loss flagging).
  - Figure captions with subpanel label extraction and nearest image bbox linkage.
  - Bibliography parsing & in-text numeric/author-year citation linkage.
- **Graceful Backend Cascade & OCR Fallback**:
  - `PyMuPDF (fitz)` -> `pdftotext -bbox-layout` -> `pypdf` -> **Pure-Python stdlib PDF stream parser** -> Structured JSON/MD/TXT.
  - Automatic `tesseract` TSV OCR on scanned/garbled pages when installed; honest `scanned_no_text_layer` / `ocr_unavailable` + optional PNG crop rendering when unavailable.
- **Harbor Contract Bridge**: Dynamic `/input/case.json` inspection, incremental `/app/output/result.json` assembly preserving all `output_contract` fields, and strict validation.

## Directory Layout

```text
product-arena-08-3027d350/
├── SKILL.md                             # Agent-facing Skill specification & playbook
├── SUBMISSION.md                        # Submission summary (好任务 / 好作品 / 好效果)
├── README.md                            # Project overview & usage guide
├── scripts/
│   ├── parse_document.py                # Main CLI (triage, parse, render-crop, query)
│   ├── pdf_backends.py                  # Multi-backend PDF/text ingestion & OCR cascade
│   ├── layout_order.py                  # Header/footer/footnote separation & multi-column order
│   ├── structure_extractors.py          # Metadata, sections, tables, equations, figures, refs
│   ├── fidelity_audit.py                # Independent provenance & fidelity QA auditor
│   └── contract_helper.py               # Harbor case.json / result.json inspect, assemble, validate
├── references/
│   ├── parsing_playbook.md              # Technical heuristics & failure-mode matrix
│   ├── symbol_normalization.json        # Deterministic ligature, Greek, hyphen & garble rules
│   └── output_contract_schema.json      # JSON Schema for parsed output & uncertainty envelopes
├── examples/
│   ├── minimal_case_input.json          # Illustrative Harbor case input (is_example: true)
│   ├── minimal_parsed_output.json       # Illustrative parsed_document.json (is_example: true)
│   └── minimal_result_output.json       # Illustrative result.json (is_example: true)
└── tests/
    ├── pdf_fixture_builder.py           # Ephemeral synthetic PDF generators (cleaned after tests)
    └── run_self_tests.py                # 9-suite offline verification & package hygiene check
```

## Dependencies

- **Required**: Python 3.9+ standard library only.
- **Recommended (auto-detected)**:
  - `PyMuPDF` (`pip install pymupdf`) — primary engine for full span geometry, baseline super/subscripts, vector tables, and crop rendering.
  - `poppler-utils` (`pdftotext`, `pdftoppm`) — CLI layout geometry and rasterization fallback.
  - `pypdf` (`pip install pypdf`) — lightweight Python text fallback.
  - `tesseract-ocr` + `Pillow` (`pip install pillow`) — OCR fallback for scanned/garbled pages.

## Quickstart & Offline Verification

Run the complete 9-suite offline self-test (creates temporary synthetic PDFs inside an OS temp dir and deletes them automatically):

```bash
python -B -X utf8 tests/run_self_tests.py
```

Parse any local PDF:

```bash
python -B -X utf8 scripts/parse_document.py parse \
  --input path/to/paper.pdf \
  --out-dir /tmp/parsed_out \
  --ocr auto --render-flagged --write-tables
```

Search parsed evidence with exact page/section/bbox provenance:

```bash
python -B -X utf8 scripts/parse_document.py query \
  --parsed /tmp/parsed_out/parsed_document.json \
  --q "Table 1" --type all
```

## Limitations

- Multi-line nested fractions, matrices, and custom LaTeX macros with broken ToUnicode font maps cannot be deterministically recovered from PDF character streams alone; such equations are flagged as `math_glyph_loss` with exact bbox coordinates and crop-rendering support.
- Scanned PDFs require `tesseract` in `PATH` for automatic OCR; otherwise affected pages are flagged honestly as `scanned_no_text_layer` / `ocr_unavailable` with zero fabricated text.
