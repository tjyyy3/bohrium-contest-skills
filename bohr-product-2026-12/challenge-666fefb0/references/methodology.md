# Methodology & Runtime Specification (`research-library-classifier`)

## 1. Evidence-Before-Metadata Extraction (`scripts/extractors.py`)

- **Physical Audit**: Every file is `stat()`-checked (mode, readability, symlink, size, mtime), hashed (`SHA-256`), and magic-byte verified (`%PDF-`, OpenXML/ODF ZIP, PNG/JPEG/GIF, GZIP, OLE2, HTML, UTF-16 BOM, NUL scan). Spoofed extensions (e.g., HTML saved as `.pdf`) are intercepted before classification.
- **Multi-Format Parsing**:
  - **PDF**: Checks `/Encrypt` and `%PDF-`/`%%EOF`/`endobj`; auto-uses `pdfinfo`/`pdftotext`/`pymupdf`/`pypdf` when installed; falls back to pure-Python `/Info` + `FlateDecode` `Tj`/`TJ` stream parsing; flags `ocr_needed=true` when `page_count > 0` and text `< 25` chars (optional `--enable-ocr` via `pdftoppm`+`tesseract`).
  - **Office/ODF & Structured**: Stdlib XML extraction for `.docx`/`.xlsx`/`.pptx`/`.odt`; line-anchored `.bib`/`.ris` parsers; delimiter-aware `.csv`/`.tsv`; `.json` metadata vs. dataset routing; YAML frontmatter, LaTeX, Markdown, and EN/ZH headers.
  - **Encoding & Admin Notes**: Codec fallback (`utf-8-sig` -> `utf-16` -> `utf-8` -> `gb18030` -> `gbk` -> `cp1252` -> `latin-1`) + Latin-1/CJK mojibake warnings; parses EN/ZH admin directives (`supersedes`, `alias_of`, `supplement_of`, `deprecated`) with ASCII/Unicode/quoted paths.
  - **Cross-File BibTeX/RIS Enrichment**: Fills missing fields ONLY on exact DOI or normalized title similarity `>= 0.95`, citing the exact bibliography `source_file` + `line`.
- **Schema-Agnostic Discovery**: Auto-locates input files from `--input-dir`, `case.json` directory/file keys, conventional subfolders (`/input/materials`, `/input/library`, etc.), or `/input/` (excluding `case.json`/`task.md`). Parses `output_contract` across `required_fields`, `fields`, JSON Schema `required`+`properties`, flat `{field: type}` maps, or lists.

## 2. Classification, Controlled Tagging & Overrides (`scripts/engine.py`)

- **Field Weights**: `title (3.5) > keywords (3.0) > abstract (2.2) > headings (2.0) > venue (1.8) > body (1.0) >> filename_hint (0.35)`. Topics matching ONLY `filename_hint` are capped at `0.5` (< `2.0`), preventing misleading filenames from winning and setting `filename_content_conflict=true`.
- **Multi-Label, Ambiguity & Out-of-Scope**: `c_1 < 2.0` -> `99_Needs_Review/Unclassified/`; up to 2 secondary facets when `c_k >= 2.0` and `s_k/s_1 >= 0.55`; margin `m = (s_1 - s_2)/s_1 <= 0.18` flags `ambiguous_boundary` with `0.78x` confidence penalty.
- **Controlled Tags**: 6 facets (`document_type`, `version_stage`, `topic`, `method`, `research_object`, `material_or_data`), synonym-merged with `parent` hypernyms, capped at `5/facet` and `14/file`, each citing `source_file` + `evidence_quote`.
- **Dynamic Taxonomy & Overrides**: Custom topics from `case.json` or `overrides.json` merge before scoring; file overrides apply BEFORE tagging, grouping, target naming, and status aggregation.

## 3. Four-Tier Deduplication, Version Lineage & Safe Execution

- **Union-Find Work Groups (`WORK-NNN`)**: (1) Exact `SHA-256` (`EXACT-NNN`), (2) normalized DOI / base arXiv ID, (3) normalized title similarity `>= 0.88` (or SI substring containment) with author guard, (4) admin directives + `work_group_links` overrides.
- **Precedence & Companion Protection**: `published_vor (100) > erratum_corrigendum (95) > accepted_manuscript (85) > revised_manuscript (75) > preprint (55, higher vN) > working_draft (40) > unknown (10)`. Companions (`supplementary`, `dataset`, `erratum_corrigendum`) are always `keep_linked_companion` (never archived as duplicates), and ambiguous/unclassified companions align cleanly with their verified parent work's domain. Cross-folder same-basename collisions are audited into exact-dup / version / distinct-works categories.
- **Safe Naming & Rollback (`scripts/run_pipeline.py`)**: NFKC + forbidden-char + Windows reserved-name sanitization, CJK-safe truncation (`<= 110` chars), explicit fallbacks (`UnknownAuthor`/`Undated`/`Untitled`), SHA-256 pre/post verification, `--resume`, clean copy-staging on iterative `--overrides` re-runs, and SHA-256-verified `--rollback`.
- **Honest Status & Independent Audit (`scripts/audit_validate.py`)**: `empty_input` | `partial` (only on actual permission error or failed file op) | `completed_with_warnings` (quarantined/unclassified/ambiguous/conflict/encoding warnings) | `completed` (clean runs; normal absent fields stay `null` in `missing_fields` without degrading status).
