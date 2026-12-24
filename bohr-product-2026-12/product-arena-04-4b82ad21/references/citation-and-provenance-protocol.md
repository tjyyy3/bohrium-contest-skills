# Citation & Provenance Protocol

## 1. Supported Bibliography Formats & Ingestion Priority
`scripts/ingest_literature.py` parses references from:
1. Structured bibliography files: `.bib` (BibTeX), `.ris` (RIS), `.json` (catalog/CSL-JSON/case embedded `references`).
2. Structured tables/notes: `.csv`, `.md`, `.txt`, `.tex` (including `\bibitem` or Markdown reference lists).
3. Primary papers/manuscripts: `.pdf`, `.docx`, `.tex`, `.md`, `.txt`.

**Precedence rule**: Actual verified files in `/input` ALWAYS override domain labels or summary hints in metadata.

## 2. Canonical Reference Record Fields
Every reference receives a stable `ref_id` (e.g., `REF_001`) and `cite_key`:
- `authors` (list or formatted string)
- `year` (4-digit integer or `null` + `[MISSING_METADATA]`)
- `title` (exact string from source)
- `venue` (journal, conference, preprint server, or `""` + `[MISSING_METADATA]`)
- `doi_or_url` (exact string if present; never guessed)
- `source_locator` (file name + line/entry/page index)
- `metadata_completeness`: `complete` | `partial` | `missing_source`

## 3. Inline Provenance Anchoring (Two-Layer Design)
During drafting and verification, claims use explicit anchor tokens:
- Citation anchor: `[CITE:REF_001]` (or `[CITE:smith2023]`)
- Manuscript fact/figure anchor: `[EVID:FIG_2]`, `[EVID:TABLE_1]`, `[EVID:METRIC_ACC]`

`scripts/draft_renderer.py` renders `[CITE:...]` into the requested target style while recording every `(claim_id, section, sentence_text, ref_ids, evidence_ids, source_locators)` entry into `citation_claim_map.json`:
- `ieee`: `[1]`, `[1, 2]` (sequential appearance order)
- `nature`: `[1]` (or superscript marker when requested)
- `gb7714`: `[1]` (sequential numeric per GB/T 7714-2015)
- `author_year`: `(Smith et al., 2023)` / `(Smith & Lee, 2023)` / `(Smith, 2023)`
- `latex`: `\cite{smith2023}` / `\cite{ref1,ref2}`
- `unknown_fallback`: defaults to `ieee` numeric AND attaches `[UNKNOWN_CITATION_STYLE]` for human confirmation.

## 4. Forbidden Citation Behaviors
1. Never invent a `DOI`, publication year, page range, or venue name when absent from input materials.
2. Never mix citation styles inside the same manuscript (e.g., `[1]` in paragraph 1 and `(Smith, 2022)` in paragraph 3).
3. Never drop a citation key from a claim that relies on prior work, and never attach a `ref_id` to a claim that contradicts that source's stated conclusion or conditions.
