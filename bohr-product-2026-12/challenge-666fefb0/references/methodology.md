# Methodology Specification: Research Library Auto-Classification, Tagging, Naming, and Version-Safe Deduplication

## 1. Anti-Hallucination & Evidence-Provenance Architecture

Conventional LLM classification prompts fail in scientific library management because they infer topics and citations from filenames or fill missing BibTeX fields from parametric memory. This Skill enforces a strict **Evidence-Before-Metadata** contract:

1. **Physical Inspection First**: Every file is hashed (`SHA-256`), `stat()`-checked for POSIX mode/readability/symlinks, and checked via magic bytes (`%PDF-`, `PK\x03\x04`, PNG/JPEG/GIF/GZIP/OLE2, HTML, UTF-16 BOM, NUL-byte binary scan). Extension mismatches (such as an HTML paywall page saved with a `.pdf` suffix) are caught before text classification.
2. **Multi-Format Extraction Hierarchy**:
   - **PDF**: Checks `/Encrypt` and structural integrity first; prefers `pdftotext`/`pdfinfo` or `pymupdf`/`pypdf` when installed in the runtime container; falls back cleanly to a pure-Python `/Info` + `FlateDecode`/text-operator stream extractor offline. Flags `ocr_needed=true` when `page_count > 0` and extractable text `< 25` characters; supports optional `--enable-ocr` via `pdftoppm` + `tesseract`.
   - **OpenXML (`.docx`, `.xlsx`, `.pptx`)**: Stdlib `zipfile` + `xml.etree.ElementTree` extraction of `docProps/core.xml` and body XML.
   - **Bibliography (`.bib`, `.ris`)**: Deterministic line-anchored entry parsing preserving cite keys, fields, and line numbers.
   - **Structured Data (`.csv`, `.tsv`, `.json`)**: Distinguishes metadata objects from tabular/numerical datasets by header/key inspection.
   - **Markdown / LaTeX / Plain Text / Notes**: Parses YAML frontmatter, LaTeX `\title`/`\author`, Markdown headings, explicit metadata header lines (`Title:`, `Authors:`, `Journal:`, `DOI:`, `arXiv:`, `Keywords:`, `Abstract:`), and **administrative version notes** (`supersedes`, `alias of`, `renamed from`, `supplement of`, `deprecated`).
   - **Encoding & Mojibake Protection**: Ordered codec decoding (`utf-8-sig` -> `utf-16` -> `utf-8` -> `gb18030` -> `gbk` -> `cp1252` -> `latin-1`) coupled with replacement-character (`U+FFFD`) and UTF-8/GBK/Latin-1 mojibake heuristics.
3. **Field-Level Provenance**: Every populated field in `metadata` receives a corresponding object in `metadata_provenance` containing `source_file`, `method`, `locator` (e.g., `line:12`, `yaml_frontmatter:doi`, `embedded_properties:title`, `$.journal`), and a verbatim `quote`. Every absent core field (`title`, `authors`, `year`, `venue_or_journal`, `doi`) stays `null` and is explicitly recorded in `missing_fields`.

---

## 2. Multi-Facet Classification, Multi-Labeling, and Confidence Calibration

### 2.1 Field-Weighted Evidence Scoring
For each candidate topic $t \in \mathcal{T}$ defined in `config/taxonomy.json`, matched terms are weighted by where they appear:

| Field | Weight | Rationale |
|---|---:|---|
| `title` | 3.5 | Highest topical precision |
| `keywords` | 3.0 | Author-curated descriptors |
| `abstract` | 2.2 | Concise problem/method summary |
| `headings` | 2.0 | Section-level structural cues |
| `venue` | 1.8 | Journal/conference domain signal |
| `body` | 1.0 | Broad full-text evidence |
| `filename_hint` | 0.35 | Weak tie-breaker ONLY |

**Filename Override Guard**: If a topic has zero content-body/metadata score (`content_score == 0`) and only matches `filename_hint`, its score is capped at `0.5` (below the `primary_min_score = 2.0` threshold). Therefore, a misleading filename (e.g., `quantum_physics_2025.txt` containing an electrocatalysis manuscript) can NEVER dictate classification, and sets `filename_content_conflict = true`.

### 2.2 Multi-Label, Ambiguity, and Out-of-Scope Decisions
Let $s_1 \ge s_2 \ge \dots$ be the sorted topic scores, and $c_1, c_2$ be their content-only scores:
- **Out-of-scope / Unclassifiable**: If $c_1 < 2.0$, the file is NOT forced into a wrong category; it is routed to `99_Needs_Review/Unclassified/` with `out_of_scope = true` and `confidence_band = "unclassifiable"`.
- **Multi-label Secondary Facets**: Up to `max_secondary_categories = 2` secondary topics $t_k$ are attached whenever $c_k \ge 2.0$ and $s_k / s_1 \ge 0.55$.
- **Boundary Ambiguity**: When $c_2 \ge 2.0$ and the relative margin $m = (s_1 - s_2)/s_1 \le 0.18$, `ambiguous_boundary = true` is set, status becomes `needs_review_ambiguous`, and confidence is penalized by $0.78\times$.
- **Confidence Calibration**:
  $$\text{conf} = \operatorname{clip}\!\Big(\big(1 - e^{-s_1 / 6}\big)\cdot\big(0.55 + 0.45\min(1, m/0.5)\big)\cdot \gamma_{\text{ambig}},\; 0.15,\; 0.98\Big)$$
  mapped to bands: `high` ($\ge 0.78$ and non-ambiguous), `medium` ($0.52$–$0.78$), `low` ($< 0.52$), and `unclassifiable` (quarantined/out-of-scope).

---

## 3. Controlled Tag Generation (Preventing Tag Explosion)

Tags are emitted across six explicit facets (`document_type`, `version_stage`, `topic`, `method`, `research_object`, `material_or_data`):
1. **Synonym Merging**: Surface variants (e.g., `density functional theory`, `dft`, `kohn-sham`, `vasp`, `密度泛函`) map to one canonical identifier (`method:dft`).
2. **Hypernym Hierarchy**: Every canonical tag carries its parent (`parent: "method:computational_simulation"`) for roll-up queries.
3. **Granularity Cap**: Enforces `max_tags_per_facet = 5` and `max_total_tags = 14`.
4. **Provenance**: Every tag stores `source_field`, `matched_term`, `evidence_quote`, and `source_file`.

---

## 4. Four-Tier Deduplication, Version Lineage, and Conflict Resolution

Documents are linked via deterministic Union-Find across four evidence tiers:
1. **Tier 1 — Exact Byte Duplicate (`SHA-256`)**: Identical files form an `EXACT-NNN` cluster. The copy with the cleanest path/name (avoiding `copy`, `dup`, `(1)`) is `canonical_kept`; all other copies receive `retention_decision = "archive_exact_duplicate"` and are routed to `90_Archive_Duplicates_And_Old_Versions/Exact_Duplicates/`.
2. **Tier 2 — Persistent Identifiers (`DOI` / base `arXiv` ID)**: Files sharing a normalized DOI or version-stripped arXiv ID (`2403.09123v1` <-> `2403.09123v2`) join the same `WORK-NNN` group.
3. **Tier 3 — Normalized Title + Author Consistency**: Non-admin scholarly documents with normalized title length $\ge 16$ and `SequenceMatcher` similarity $\ge 0.88$ (or substring containment for `"Supplementary Information for <Title>"`) join the same work group, guarded against false merges when first-author surnames explicitly conflict.
4. **Tier 4 — Administrative Version Notes**: Directives extracted from version notes / changelogs (`supersedes`, `alias_of`, `supplement_of`) link referenced files that exist in the batch, citing exact `source_file:L<line>` provenance.

### Authority Precedence & Companion Protection
Within each `WORK-NNN` group:
- **Companions (`supplementary`, `dataset`, `erratum_corrigendum`) are NEVER archived as duplicates**; they receive `retention_decision = "keep_linked_companion"` and link to `canonical_primary_file_id`.
- Among main manuscript versions, authority priority is strictly ordered:
  `published_vor (100)` > `accepted_manuscript (85)` > `revised_manuscript (75)` > `preprint (55, higher vN preferred)` > `working_draft (40)` > `unknown (10)`.
- Superseded versions are preserved non-destructively under `90_Archive_Duplicates_And_Old_Versions/Superseded_Versions/` (`archive_superseded_version`).
- **Same-Filename Cross-Folder Collisions** are explicitly audited even for *unrelated* works and classified into `same_filename_exact_duplicate`, `same_filename_different_version`, or `same_filename_distinct_works`, always receiving unique collision-free target paths.

---

## 5. Deterministic Safe Naming & Reversible Batch Execution

- **Templates**: Configurable via `config/naming_rules.json` (default `{first_author}_{year}_{short_title}{stage_suffix}`).
- **Sanitization**: NFKC normalization, forbidden path/control characters stripped, Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`LPT9`) intercepted, CJK preserved safely without corrupting multibyte UTF-8 boundaries, max length enforced (`110` chars).
- **Graceful Degradation**: Missing fields degrade explicitly (`UnknownAuthor`, `Undated`, `Untitled_<orig>`), logged in `directory_placement.degradation_rules_applied`.
- **Reversibility & Idempotency**: `apply_plan.py` verifies `SHA-256` before and after every `copy`/`move`, refuses to overwrite any existing target, supports `--resume`, and writes `operation_log.jsonl` + `rollback_manifest.json`. `rollback_plan.py` reverses either `copy` or `move` while verifying `SHA-256` integrity before removing copies or after moving originals back.
