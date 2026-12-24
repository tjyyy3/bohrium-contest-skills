---
name: scikb-trace
description: Build, index, retrieve, and audit source-linked, version-aware question answering over multi-format scientific research libraries (科研知识库问答). Covers 6-dimension library inventory, SHA-256 duplicate deduplication, administrative version/supersession resolution, hybrid BM25 + TF-IDF + metadata retrieval with multi-hop bridge expansion, verbatim quote/locator anchoring, cross-document conflict preservation, graded strict abstention on insufficient/restricted/unreadable evidence, and 15-invariant result.json validation.
---

# SciKB-Trace: Source-Linked & Version-Aware Research Library QA Skill

## 1. Purpose & Core Capabilities

Use this Skill whenever a task requires organizing a multi-directory, multi-format scientific research library (`.md`, `.txt`, `.json`, `.xml`, `.csv`, `.tsv`, `.tex`, optional `.pdf`) and answering scientific questions with **verifiable, version-accurate, paragraph/locator-anchored evidence** and **honest uncertainty / abstention**.

Designed specifically around five verifiable guarantees:
1. **Six-Dimension Inventory & Provenance**: Inventories `file_types`, `metadata_fields`, `directory_hierarchy`, `duplicate_files` (SHA-256 exact clustering), `version_relations` (`active`, `superseded`, `deprecated`, `draft`, `archived`), and `permissions_and_provenance` (including `VERSION_NOTES.md` and `metadata_registry.json` directives).
2. **Hybrid Lexical + Metadata Retrieval & Multi-Hop Expansion**: Combines BM25 ($k_1=1.5, b=0.75$), TF-IDF cosine similarity, exact scientific/chemical identifier bonuses, title/section metadata overlap, version-policy weighting (`active_first` / `active_only` / `all`), metadata filters, and 2-hop bridge expansion across cross-referenced documents.
3. **Verbatim Multi-Hop Citation Anchoring**: Every affirmative claim and every hop in `multi_hop_chain` must match an exact verbatim substring inside `(doc_id, locator)` using true locators (`line_range`, `paragraph_id`, `json_path`, `xml_xpath`, `csv_row`, or real `pdf_page` only when `pdf_page_available == true`).
4. **Version Freshness & Cross-Document Conflict Preservation**: Blocks citing `superseded`/`deprecated` documents as current truth on `active_current` queries; preserves contradictory measurements across active documents in `conflicts[]` without silent averaging.
5. **Strict Abstention & Graded Uncertainty Protocol**: Enforces explicit abstention (`insufficient_evidence`, `permission_restricted`, `unreadable_or_missing`, `deprecated_only`, `conflicting_evidence`) with non-empty `abstention_reason`, `what_is_missing`, and `recovery_actions` whenever evidence is absent, blocked, scanned without OCR, or corrupted.

## 2. Hard Scientific & Runtime Guardrails (NEVER Violate)

1. **Read Actual Files First**: Inspect `/input/case.json`, `/input/task.md`, and run `scripts/index_kb.py` before drafting any answer. Never infer file contents from filenames or labels.
2. **Zero Fabricated Quotes or PDF Pages**: Every `quote` must appear verbatim in `kb_index.json` at `(doc_id, locator)`. Never emit `locator_type: "pdf_page"` unless `pdf_page_available == true`.
3. **No Duplicate Double-Counting**: Exact-SHA-256 duplicate copies are clustered under one `canonical_doc_id`; never treat a duplicate copy as independent corroboration.
4. **Respect Version Supersession**: On `active_current` questions, never cite `superseded` or `deprecated` files as active policy. Use `query_scope: "historical"` only when comparing versions explicitly.
5. **Never Hide Failures or Restrictions**: Permission-restricted, corrupted, empty, or scanned non-OCR files must stay explicitly listed in `failure_and_recovery` and `uncertainty`.
6. **Abstain Honestly Instead of Guessing**: If verified active evidence does not establish an answer, abstain with the exact status and state **what is missing** or **who/what action is required**.
7. **Invocation Hygiene**: Run all scripts with `python -B -X utf8` (pure Python 3.10+ stdlib; no network required; no `__pycache__`).

## 3. Runtime Paths & Dependencies

- **Skill root**: `/skills/weekly-skill` (or the directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `/input/task.md`, and research library files under `/input`.
- **Working directory**: `/app/work` (`kb_index.json`, `retrieval_results.json`, `qa_draft.json`).
- **Final deliverables**: `/app/output/result.json`, `/app/output/inventory_manifest.json`, `/app/output/qa_report.md`, and `/app/output/validation_report.json`.
- **Dependencies**: Python 3.10+ standard library only (`json`, `re`, `csv`, `xml.etree.ElementTree`, `hashlib`, `math`, `pathlib`, `argparse`, `collections`). Optional PDF parsing attempts `pypdf`, `PyPDF2`, `fitz`, or `pdftotext` only on `.pdf` files and falls back honestly to `scanned_no_text` / `unreadable_or_corrupted` if unavailable.

## 4. End-to-End 5-Step Workflow

Let `SKILL_DIR` be the directory containing this `SKILL.md` (at evaluation time: `/skills/weekly-skill`).

### Step 1: Inventory, Deduplicate, Resolve Versions & Index KB
```bash
python -B -X utf8 "$SKILL_DIR/scripts/index_kb.py" \
  --input-dir /input \
  --output-dir /app/work
```
- Produces `/app/work/kb_index.json` with 6-dimension `library_inventory`, `version_graph`, `duplicate_clusters`, `operation_evidence` (SHA-256 hashes), `failure_and_recovery`, chunked passages with exact locators, and BM25/TF-IDF statistics.
- Inspect `status` (`completed`, `partial`, or `failed`), `version_graph`, and `failure_and_recovery` immediately.

### Step 2: Run Hybrid + Multi-Hop Retrieval
```bash
python -B -X utf8 "$SKILL_DIR/scripts/retrieve_kb.py" \
  --index /app/work/kb_index.json \
  --from-index-questions \
  --top-k 6 \
  --hops 2 \
  --version-policy active_first \
  --output /app/work/retrieval_results.json
```
- Use `--queries-file /app/work/queries.json` or `--query "..."` for ad-hoc queries; add `--doc-type`, `--dir-prefix`, `--version-status`, or `--tag` for metadata filtering; use `--version-policy all` for historical version-comparison queries.
- Inspect `hits`, `hop_traces`, and `diagnostics.relevant_inaccessible_docs` / `diagnostics.deprecated_only_signal`.

### Step 3: Author Grounded QA Draft (`/app/work/qa_draft.json`)
Read `references/qa_protocol.md` and `references/query_templates.json`, verify passages against `/app/work/kb_index.json` and `/app/work/retrieval_results.json`, and write `/app/work/qa_draft.json` containing:
- `case_id` and `questions[]`: each with `question_id`, `question`, `query_scope` (`active_current` or `historical`), `answer_status`, `answer`, `claims[]` (each with verbatim `citations[]`), `multi_hop_chain[]`, `conflicts[]`, `abstention_reason`, and `what_is_missing[]`.

### Step 4: Verify Citations, Enforce Guards & Package `/app/output/result.json`
```bash
python -B -X utf8 "$SKILL_DIR/scripts/package_answer.py" \
  --index /app/work/kb_index.json \
  --qa-draft /app/work/qa_draft.json \
  --retrieval /app/work/retrieval_results.json \
  --case-json /input/case.json \
  --output-dir /app/output
```
- Verifies every citation's verbatim quote & locator against `kb_index.json`, rejects `pdf_page` on non-PDF docs, quarantines stale-version citations on `active_current` queries, preserves unresolved conflicts, enforces strict abstention when 0 verified active claims remain, dynamically populates all `/input/case.json` `output_contract` fields, and writes `result.json`, `inventory_manifest.json`, and `qa_report.md`.
- If `rejected_ungrounded_items` is non-empty, inspect the quarantine log, fix quotes/locators in `qa_draft.json` against `kb_index.json`, and re-run Step 4.

### Step 5: Run Independent 15-Invariant Output Validation
```bash
python -B -X utf8 "$SKILL_DIR/scripts/validate_output.py" \
  --result /app/output/result.json \
  --index /app/work/kb_index.json \
  --case-json /input/case.json \
  --output /app/output/validation_report.json
```
- Confirms `passed: true`, `checks_passed: 15`, `checks_total: 15`, and `error_count: 0`.

## 5. Exception & Edge-Case Handling

| Condition | Automated Behavior | Required Follow-Up |
|---|---|---|
| Empty or missing input directory | `index_kb.py` sets `status: "failed"`, logs recovery action; `package_answer.py` enforces `insufficient_evidence`. | Report missing inputs honestly in `uncertainty.manual_takeover_points`. |
| Corrupted JSON / XML / non-UTF8 file | Isolated in `failure_and_recovery.unreadable_or_corrupted`; valid files still indexed (`status: "partial"`). | Document affected paths and repair steps; do not guess broken file contents. |
| Permission-restricted file (OS or registry) | Recorded in `failure_and_recovery.permission_restricted`; `retrieve_kb.py` flags matching title/path in `relevant_inaccessible_docs`. | Abstain with `permission_restricted` and specify required authorization. |
| Scanned PDF without text layer | Sets `pdf_page_available: false`, `access_status: "scanned_no_text"`; blocks `pdf_page` citations. | Abstain with `unreadable_or_missing` and recommend OCR (`ocr-tool`). |
| Deprecated-only evidence | `retrieve_kb.py` raises `deprecated_only_signal`; `package_answer.py` blocks citing it as current active truth. | Abstain with `deprecated_only` and request active confirmation. |
| Conflicting active sources | Preserved side-by-side in `conflicts[]`; `answered` upgraded to `answered_with_conflict`. | State both values, sources, and what experiment/decision resolves the conflict. |

## 6. Applicability Boundaries & Minimal Example

- **Applicable**: Multi-directory scientific documentation, protocols/SOPs with version histories, lab reports (`.md`/`.txt`/`.json`/`.xml`/`.csv`/`.tsv`/`.tex`), and optionally text-extractable `.pdf` files.
- **Not applicable**: Un-OCRed image-only scans, binary proprietary files without converters, or open-world questions outside the provided library.
- **Illustrative Example**: See `examples/sample_library/`, `examples/sample_qa_draft.json`, and `examples/sample_output_summary.md` (synthetic sample only, not a formal competition case).
