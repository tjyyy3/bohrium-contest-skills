---
name: literature-annotation-knowledge-synthesis
description: "Organize, extract, anchor, structure, link, and retrieve scientific reading annotations across PDF, Markdown, TXT, JSON/JSONL, HTML, and DOCX libraries while preserving file hashes, version relations, color/type semantics, conflict records, and honest unread-section boundaries."
---

# Reading Annotation & Knowledge Synthesis Skill (`challenge-c050aaed`)

## 1. Purpose & Scope

This Skill turns scattered scientific reading artifacts (PDF highlights/underlines/margin notes/ink, Markdown/TXT callouts and inline notes, JSON/JSONL annotation exports, HTML web clippings, and DOCX comments/highlights) into a **reproducible, provenance-anchored, searchable knowledge base** without losing page coordinates, version lineage, or unread-document boundaries.

**In scope**:
- File & permission inventory, SHA-256 hashing, administrative metadata/alias/color-legend ingestion.
- Exact byte-duplicate deduplication and cross-version annotation reconciliation.
- Multi-carrier annotation extraction with verbatim quote anchoring (`page`, `bbox`, `line_start`/`line_end`, `section_path`, `context_before`/`context_after`, `anchor_status`).
- Knowledge-card synthesis using the controlled tag taxonomy (`claim`, `evidence`, `method`, `conclusion`, `reusable_point`, `limitation`, `open_question`).
- Explainable cross-note linking (with single-generic-term over-linking suppression) and conflict tracking.
- Offline faceted retrieval (`query`, `tag`, `entity`, `source`, `color`, `annotation_type`, `time_from`/`time_to`) with under-recall and false-recall diagnostics.

**Out of scope**:
- Literature search on external websites, fabricating missing PDF/OCR text, inventing private Zotero/publisher state, or rewriting academic prose beyond source-anchored synthesis.

---

## 2. Input Reading Order & Runtime Contract

When invoked on a case directory (e.g., `/input` in Harbor runtime, producing outputs under `/app/output` with working files under `/app/work`):

1. **Read `/input/case.json` and `/input/task.md` first**: extract `case_id`, `output_contract` (`result_json_fields` / `required_fields`), declared `questions`/`queries`/`searches`, and any task-specific metadata or rules.
2. **Inventory every file under `/input`** (`scripts/doc_inventory.py`) before parsing content: record `rel_path`, `size_bytes`, `sha256`, readability/permissions, `format_status`, and symlinks (`skipped_symlink`).
3. **Ingest administrative files**: read manifests (`*manifest*`), version notes (`*version_note*`, `*changelog*`), alias maps (`*alias*`), and declared `color_legend` mappings. Never assume undeclared color meanings.
4. **Execute the deterministic pipeline** and inspect `result.json`, `report.md`, `unread_boundaries`, `conflicts`, `recovery_actions`, and `validation`.

---

## 3. Exact CLI Commands

### Full End-to-End Pipeline

```bash
python -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input \
  --output /app/output \
  --work /app/work
```

Local package invocation:

```bash
python -B -X utf8 scripts/run_pipeline.py \
  --input examples/sample_case \
  --output _tmp_demo_out
```

Optional flags:
- `--query "..."` (repeatable): run additional retrieval queries beyond `case.json` / `task.md`.
- `--strict`: exit with code `1` if `validation.passed` is `false` or `status == "failed"`. (Default exit is `0` when an honest structured `result.json` is emitted, even on empty/corrupt input where `status="failed"`.)

### Faceted Search CLI

```bash
python -B -X utf8 scripts/search_engine.py \
  --index /app/output/search_index.json \
  --query "GraphRAG" \
  --tag limitation \
  --entity GraphRAG \
  --source paper_beta \
  --color pink \
  --type highlight \
  --time-from 2025-01-01 \
  --time-to 2025-12-31 \
  --top-k 10
```

### Output Contract & Provenance Validator

```bash
python -B -X utf8 scripts/contract_validator.py \
  --output /app/output \
  --case /input/case.json
```

---

## 4. Structured Synthesis & Governance Workflow

### Step A — Inventory, Deduplication & Version Relations (`scripts/doc_inventory.py`)
- Walk `/input` deterministically in sorted `rel_path` order (`followlinks=False`).
- Compute `sha256` and probe format integrity (`empty_file`, `corrupt_or_non_pdf`, `encrypted_pdf`, `corrupt_docx`, `malformed_json`, `malformed_jsonl`, `permission_denied`).
- Group exact SHA-256 duplicates (`duplicates`), electing one canonical file and preserving all duplicate paths.
- Group document versions (`version_relations`) via `canonical_group`, `doi`, `arxiv_id`, or normalized filename stem; order versions deterministically (`draft < preprint < submitted < revised < accepted < camera_ready < final`, semantic `vN`, or explicit `supersedes` notes).

### Step B — Multi-Carrier Annotation Extraction (`scripts/annotation_parser.py`)
- Preserve `annotation_type` (`highlight`, `underline`, `margin_note`, `sticky_note`, `handwritten_ink`, `web_clip`, `callout_note`, `inline_comment`) and `color` without collapsing distinct annotation kinds.
- **PDF reading-order & boundary safety**:
  - Uses PyMuPDF (`fitz`) with x-coordinate clustering (`multi_column_sorted`) when available, falling back to `pypdf`, then a pure-stdlib PDF stream probe.
  - Pages with zero selectable text are recorded in `unread_boundaries` (`unparsed_or_unread_units`) and any annotations on them are marked `unanchored_no_text_layer`.
- **Markdown / TXT / HTML / JSON / JSONL / DOCX**:
  - Pure Python stdlib parsers (`html.parser`, `zipfile` + `xml.etree.ElementTree` for DOCX `word/document.xml` & `word/comments.xml`, `json`) require zero third-party packages.
  - Every extracted item records `verbatim_quote`, `note_text`, `context_before`, `context_after`, `page` (`0` if unpaginated), `line_start`/`line_end`, `bbox`, `section_path`, `anchor_status`, and `anchor_confidence`.

### Step C — Version Reconciliation & Knowledge-Card Synthesis (`scripts/knowledge_card_builder.py`, `scripts/link_and_conflict.py`)
- Check every annotation from an older version against the canonical latest document text (`preserved_exact`, `modified_in_newer_version`, or `dropped_or_diverged_in_newer_version`).
- Synthesize Knowledge Cards (`KC-0001`, ...) with controlled `card_type` tags assigned in strict precedence:
  1. Explicit tag (`#claim`, `#evidence`, `#method`, `#conclusion`, `#reusable_point`, `#limitation`, `#open_question`)
  2. Declared `color_legend` mapping from administrative metadata
  3. Deterministic lexical cues (`tagging_basis` logged explicitly)
  4. Default `claim`
- Deduplicate exact byte-identical duplicate annotations into one canonical card while retaining **all** `provenance_anchors`.

### Step D — Cross-Note Linking & Conflict Tracking (`scripts/link_and_conflict.py`)
- **Anti-over-linking rule**: compute entity document frequency across cards; suppress pairs that share only a single generic or high-frequency term (`suppressed_link_candidates`).
- Emit links only for:
  - `same_work_cross_version` (shared `canonical_doc_id`)
  - `explicit_reference` (explicit `doc_id`, filename, DOI, or arXiv ID citation)
  - `shared_method_or_entity` (`>= 2` specific shared concepts)
  - `potential_conflict` (shared specific concepts + opposing claim/limitation polarity)
- Preserve all conflicts (`metadata_conflict`, `version_drift_conflict`, `duplicate_alias_conflict`, `claim_conflict`, `color_convention_conflict`) without silently overwriting either source.

### Step E — Retrieval & Honest Boundary Answering (`scripts/search_engine.py`, `scripts/run_pipeline.py`)
- Execute all queries in `case.json` / `task.md` / `--query` against `search_index.json`.
- If `hits` is empty, mark the answer `status: "unsupported"` and report `under_recall_suggestions` (e.g., relaxed filters, known aliases, unread document boundaries). Never invent unsupported answers.

---

## 5. Anti-Hallucination & Honest Unread-Section Rules

1. **Verbatim quote fidelity**: Every `anchored_verified` knowledge card must contain at least one `provenance_anchors` entry whose `verbatim_quote` exists verbatim (modulo whitespace) in the readable source file.
2. **Unread boundary transparency**: Scanned PDFs lacking a text layer, encrypted/corrupt files, permission errors, and OCR annotations with `ocr_confidence < 0.75` must appear in `unread_boundaries` and `recovery_actions`, and downgrade card `verification_status` to `needs_ocr_or_human_review` or `unanchored` with an explicit `[NEEDS_VERIFICATION:...]` prefix.
3. **Honest overall status**:
   - `"ok"`: readable materials exist, all were parsed with full coverage, zero parse/inventory errors.
   - `"partial"`: at least one reading material succeeded, but some files were unreadable/corrupt or had partial unread pages/units.
   - `"failed"`: empty/missing input or zero readable reading materials.
4. **No nulls, NaNs, or placeholders**: `contract_validator.py` rejects `null`, `NaN`, `Infinity`, `TODO`, `TBD`, or `PLACEHOLDER` tokens in `result.json`.

---

## 6. Output Artifacts & `result.json` Schema

Generated inside `--output`:
- `result.json`: Full structured payload binding `case_id` and all `output_contract` fields from `case.json`.
- `report.md`: Human-readable audit report covering inventory, version relations, links, conflicts, unread boundaries, query answers, and validation checks.
- `knowledge_cards.json` & `knowledge_cards.md`: Structured cards conforming to `schemas/knowledge_card_schema.json`.
- `annotations.jsonl`: Line-delimited extracted annotations with full coordinates and hashes.
- `search_index.json`: Faceted offline search index.
- `trace.jsonl` & `trace.md`: Real execution log of every pipeline stage.

Required top-level keys in `result.json` (see `schemas/result_schema.json`):
`case_id`, `status`, `skill_version`, `summary`, `inventory`, `metadata`, `duplicates`, `version_relations`, `annotations`, `knowledge_cards`, `cross_links`, `conflicts`, `search_index_meta`, `query_results`, `answers`, `unread_boundaries`, `recovery_actions`, `error_handling`, `uncertainty`, `operations_log`, `validation`, `reproduce`, `files`.

---

## 7. Dependencies & Self-Check

- **Runtime**: Python `>= 3.10` standard library only (`json`, `hashlib`, `html.parser`, `zipfile`, `xml.etree.ElementTree`, `difflib`, `re`, `pathlib`).
- **Optional**: `PyMuPDF` (`fitz`) or `pypdf` for full PDF text/coordinate/annotation extraction; when absent, a pure-stdlib PDF stream probe marks unparsed pages in `unread_boundaries`.
- **Self-test suite**:

```bash
python -B -X utf8 tests/run_self_tests.py
```
