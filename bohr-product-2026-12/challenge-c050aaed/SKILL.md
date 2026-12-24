---
name: literature-annotation-knowledge-synthesis
description: "Organize, extract, anchor, reconcile, synthesize, and retrieve scientific reading annotations across PDF, DOCX, HTML, Markdown, TXT, CSV/TSV, and JSON/JSONL libraries while preserving SHA-256 provenance, version lineage, strict quote-vs-commentary separation, conflict records, and honest unread-section boundaries."
---

# Literature Annotation & Knowledge Synthesis Skill (`challenge-c050aaed`)

## 1. Purpose & Scope

This Skill transforms scattered scientific reading artifacts into a **reproducible, provenance-anchored, searchable knowledge base** while preserving page coordinates, version lineage, quote-vs-commentary separation, conflict records, and unread-document boundaries.

- **In scope**:
  - Recursive file/permission inventory with SHA-256 hashing and format/encryption/XML health probes.
  - Administrative manifest, alias map, version-note (`supersedes`), and color-legend ingestion without silent conflict overwrite.
  - Exact byte-duplicate grouping and `supersedes`-aware version-lineage resolution.
  - Multi-carrier annotation extraction across `.pdf`, `.docx`, `.html`/`.htm`, `.md`/`.txt`/`.rst`/`.tex`, `.csv`/`.tsv`, and `.json`/`.jsonl`.
  - Strict separation of verbatim original quotes (`verbatim_quotes`), reader commentary (`reader_commentary`), controlled tags (`card_type`), and raw `user_tags`.
  - Cross-version and cross-file quote/page reconciliation, explainable cross-note linking (with single-generic-term suppression), thematic synthesis, and alias-aware IDF faceted search.
- **Out of scope**:
  - External web literature search, fabricating missing PDF/OCR text or private Zotero/publisher state, or rewriting academic prose beyond source-anchored synthesis.

---

## 2. Mandatory 2-Command Harbor Workflow

Run these two CWD-independent commands in exact order under Harbor (`/input` -> `/app/output`, scratch under `/app/work`):

```bash
# Command 1 — End-to-end deterministic inventory, extraction, reconciliation, synthesis, and retrieval
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input \
  --output /app/output \
  --work /app/work

# Command 2 — Validate dynamic output_contract, provenance, finite JSON, and honest status
python3 -B -X utf8 /skills/weekly-skill/scripts/contract_validator.py \
  --output /app/output \
  --case /input/case.json
```

Optional ad-hoc faceted search against the generated index (CWD-independent):

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --search-index /app/output/search_index.json \
  --query "GraphRAG" --tag limitation --source alpha_latest --top-k 10
```

Flags for Command 1:
- `--query "..."` (repeatable): execute extra queries beyond those declared in `/input/case.json` or `/input/task.md`.
- `--strict`: exit `1` if `validation.passed` is `false` or `status == "failed"` (default exits `0` whenever an honest structured `result.json` is emitted).

---

## 3. Input Reading Order & Pipeline Stages

1. **Read `/input/case.json` and `/input/task.md` first**:
   - Extract `case_id` (root or nested `case`/`task`/`workorder`/`metadata`), dynamic `output_contract` (flat field lists, JSON Schema `properties`/`required`/types, and nested dotted paths), and declared `questions`/`queries`/`searches`.
2. **Inventory & Version Governance (`/skills/weekly-skill/scripts/doc_inventory.py`)**:
   - Walk `/input` in sorted `rel_path` order (`followlinks=False`; symlinks recorded as `skipped_symlink`).
   - Compute SHA-256 and probe integrity (`empty_file`, `corrupt_or_non_pdf`, `encrypted_pdf` via head+tail scan, `corrupt_docx` via ZIP+XML parse, `malformed_json`, `malformed_jsonl`, `malformed_csv`, `permission_denied`).
   - Parse manifests, aliases, version notes, and color legends across JSON, CSV/TSV, MD, TXT, and YAML; preserve conflicting alias/color declarations in `aliases_all` / `color_legend_all` and `conflicts`.
   - Group exact SHA-256 duplicates (`duplicates`) and merge version groups (`version_relations`) via `canonical_group`, DOI, arXiv ID, normalized stem, and Union-Find over explicit `supersedes` edges with topological ordering (flagging cycles as `version_cycle_conflict`).
3. **Multi-Carrier Annotation Extraction (`/skills/weekly-skill/scripts/annotation_parser.py`)**:
   - Preserve distinct `annotation_type` (`highlight`, `underline`, `margin_note`, `sticky_note`, `handwritten_ink`, `web_clip`, `callout_note`, `inline_comment`) and `color`/`color_meaning` (never assuming undeclared color semantics).
   - **Strict quote-vs-commentary separation**: every record stores `verbatim_quote`, `reader_commentary` (mirrored to `note_text`), `tags`, and `content_role` (`quote_only`, `commentary_only`, `quote_with_commentary`, `marker_only`). Pure commentary never fabricates a `verbatim_quote`.
   - **PDF safety**: uses PyMuPDF (`fitz`) with two-column reading-order sorting and tight QuadPoint word matching, falling back to `pypdf`, then a pure-stdlib probe; pages lacking a selectable text layer are logged in `unread_boundaries` (`unparsed_or_unread_units`) and their annotations are marked `unanchored_no_text_layer`.
   - **DOCX / HTML / CSV / TSV / JSON / JSONL / MD / TXT**: pure Python stdlib parsers (`zipfile`+`xml.etree.ElementTree`, `html.parser`, `csv`, `json`). Admin files containing embedded annotations are also extracted.
4. **Reconciliation, Synthesis & Retrieval (`/skills/weekly-skill/scripts/knowledge_synthesis.py`)**:
   - Reconcile legacy annotations against canonical latest text (`preserved_exact`, `modified_in_newer_version`, `dropped_or_diverged_in_newer_version`) and verify cross-file `source_doc_ref` quotes/pages (`page_anchor_mismatch`).
   - Synthesize Knowledge Cards (`KC-0001`, ...) processing canonical files before exact duplicates so duplicates never steal canonical identity while retaining all `provenance_anchors`. Controlled `card_type` tags (`claim`, `evidence`, `method`, `conclusion`, `reusable_point`, `limitation`, `open_question`) follow strict precedence: explicit tag -> declared `color_legend` -> lexical cues -> default `claim`.
   - Build explainable `cross_links` (`same_work_cross_version`, `explicit_reference`, `shared_method_or_entity`, `potential_conflict`), suppressing single high-DF/generic term noise (`suppressed_link_candidates`), preserving intra-file conflicting notes (`conflicting_note_preserved`), and generating `thematic_synthesis`.
   - Build alias-aware, stopword-filtered, IDF-weighted `search_index.json`; zero hits return `status: "unsupported"` with `under_recall_suggestions` and zero invented citations.

---

## 4. Anti-Hallucination, Failure Matrix & Honest Status

| Condition | Recorded Disposition | Effect on Card / Overall Status |
|---|---|---|
| Corrupt/encrypted PDF, corrupt DOCX, malformed JSON/CSV, empty file, symlink | Logged in `unread_boundaries`, `error_handling`, `recovery_actions` | Skipped honestly; overall `status` downgraded to `"partial"` (or `"failed"` if zero readable docs) |
| PDF page without selectable text layer | Page index added to `unparsed_or_unread_units` | Annotations marked `unanchored_no_text_layer`; overall `status = "partial"` |
| Low-confidence OCR (`ocr_confidence < 0.75`) or page mismatch | Flagged in `recovery_actions` / `conflicts` | Card `verification_status = "needs_ocr_or_human_review"` with `[NEEDS_VERIFICATION:...]` prefix |
| Conflicting metadata, aliases, colors, versions, or reviewer notes | Preserved in `conflicts` without overwriting either source | Both perspectives retained; linked as `potential_conflict` where applicable |
| Out-of-scope query (`zero_recall`) | Logged in `query_results.diagnostics` | `answers[].status = "unsupported"`, `provenance_citations = []` |

1. **Source-grounded verification**: Every `anchored_verified` card must match its `verbatim_quote` (or `reader_commentary` when `commentary_only`) verbatim in the readable source file.
2. **Honest `status` calibration**: `"ok"` requires readable materials with zero unreadable docs, zero partial unread boundaries, and zero errors; `"partial"` indicates partial readability/coverage; `"failed"` indicates empty/missing input or zero readable materials.
3. **Strict finite JSON**: Every `json.dumps` enforces `allow_nan=False`; `contract_validator.py` rejects `null`, `NaN`, `Infinity`, and placeholder tokens (`TODO`, `TBD`, `FIXME`, `PLACEHOLDER`, `MOCK_RESULT`).

---

## 5. Output Deliverables & Offline Self-Check

Generated under `--output`:
- `result.json` — full structured payload binding `case_id` and all dynamic `output_contract` paths.
- `report.md` — human-readable audit covering inventory, versions, links, themes, conflicts, boundaries, answers, and validation.
- `knowledge_cards.json` & `knowledge_cards.md` — structured cards with separated `verbatim_quotes` and `reader_commentary`.
- `annotations.jsonl` — line-delimited extracted annotations with coordinates and SHA-256 hashes.
- `search_index.json` — offline alias-aware faceted search index.
- `trace.jsonl` & `trace.md` — real execution trace of every pipeline stage.

Required top-level keys in `result.json`: `case_id`, `status`, `skill_version`, `summary`, `inventory`, `metadata`, `duplicates`, `version_relations`, `annotations`, `knowledge_cards`, `cross_links`, `thematic_synthesis`, `conflicts`, `search_index_meta`, `query_results`, `answers`, `unread_boundaries`, `recovery_actions`, `error_handling`, `uncertainty`, `operations_log`, `validation`, `reproduce`, `files`.

- **Runtime**: Python `>= 3.10` standard library only (`sys.dont_write_bytecode = True` in every script). Optional `PyMuPDF` (`fitz`) or `pypdf` for full PDF extraction; graceful stdlib probe fallback when absent.
- **Offline self-test**:

```bash
python3 -B -X utf8 /skills/weekly-skill/tests/run_self_tests.py
```

### Quick Local Smoke Run (Illustrative Sample Only)

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /skills/weekly-skill/examples/sample_case \
  --output /app/work/demo_out
python3 -B -X utf8 /skills/weekly-skill/scripts/contract_validator.py \
  --output /app/work/demo_out \
  --case /skills/weekly-skill/examples/sample_case/case.json
```
