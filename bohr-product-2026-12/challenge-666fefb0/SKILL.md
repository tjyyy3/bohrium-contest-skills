---
name: research-library-classifier
description: Automatically inspect, classify, tag, normalize filenames, deduplicate, distinguish preprint/revised/published/supplementary versions, and reversibly organize mixed scientific literature and research material libraries with provenance-backed metadata, rollback manifests, and contract-verified outputs. Use when organizing paper collections, repairing document libraries with aliases or administrative version notes, generating searchable catalogs/indexes, or resolving duplicate and version conflicts without data loss.
---

# Research Library Auto-Classifier & Reversible Organizer (`research-library-classifier`)

## 1. Scope & Non-Goals

This Skill turns heterogeneous scientific material folders (journal articles, conference papers, preprints, theses, supplementary materials, tabular/JSON datasets, BibTeX/RIS bibliographies, administrative version notes, Office documents, and degraded/scanned/encrypted files) into an **actually organized, searchable, provenance-backed, and fully reversible** research library.

**In scope:**
1. **Multi-facet Document Classification & Directory Organization** — content-grounded classification across configurable domains, multi-label secondary facets, boundary-ambiguity flagging, out-of-scope quarantine, and real directory materialization.
2. **Controlled Tag Generation** — normalized, synonym-merged, parent-linked faceted tags (`topic`, `method`, `research_object`, `material_or_data`, `document_type`, `version_stage`) with per-facet caps and verbatim evidence quotes.
3. **Deterministic Safe Auto-Naming** — configurable templates (`author_year_title`, `year_author_title`, `venue_year_author_title`, `doi_or_fallback`) with CJK/multilingual sanitization, length truncation, explicit missing-field degradation (`UnknownAuthor`, `Undated`, `Untitled`), and zero-overwrite collision avoidance.
4. **Deduplication & Version Lineage Resolution** — 4-tier linking (exact SHA-256 -> DOI/arXiv base ID -> title+author similarity -> administrative version notes) that cleanly separates **exact duplicates**, **preprints**, **revised/accepted manuscripts**, **published Versions of Record (VoR)**, **supplementary materials**, **datasets**, and **unrelated same-filename collisions**.
5. **Reversible, Idempotent Batch Execution & Audit** — `dry-run` / `copy` / `move` modes, `--resume` recovery, `operation_log.jsonl`, `rollback_manifest.json`, `before_after_diff.json`, `rollback_plan.py`, searchable `query_index.py`, and strict `validate_output.py`.

**Out of scope:** Single-paper deep reading or critique, full-text translation, manuscript writing/polishing, and external literature discovery/search.

---

## 2. Hard Invariants (Anti-Failure Guardrails)

Every execution MUST obey five non-negotiable rules:

1. **Act, don't just advise:** Materialize the actual organized directory tree (or staged output under `/app/output/organized_library/`) together with machine-readable (`result.json`, `catalog.json`, `catalog.csv`) and human-readable (`INDEX.md`, `conflicts_and_versions.md`) deliverables.
2. **Read actual files; never guess from filenames or fabricate metadata:** Classify and extract metadata from real file bytes/text/PDF/Office/BibTeX/notes. Never invent missing authors, years, venues, or DOIs. Every populated core field (`title`, `authors`, `year`, `venue_or_journal`, `doi`) MUST carry a `metadata_provenance` anchor (`source_file`, `method`, `locator`, `quote`); every absent field MUST be `null` and listed in `missing_fields`.
3. **Never silently overwrite or destructively delete:** Exact duplicates and superseded versions (e.g., an earlier arXiv preprint when the published VoR is present) are **non-destructively archived** under `90_Archive_Duplicates_And_Old_Versions/` with full SHA-256 lineage. Supplementary materials and datasets are preserved as `keep_linked_companion` — NEVER archived as duplicates of the main paper.
4. **Cover all 6 required audit elements for 100% of input files:**
   - `file_type` (extension, magic bytes, spoofing/corruption/encryption/OCR state, semantic document type)
   - `metadata` + `metadata_provenance` + `missing_fields`
   - `directory_placement` + `classification` + `tags`
   - `deduplication` (`sha256`, `size_bytes`, exact cluster, duplicate status)
   - `version_lineage` (`version_stage`, `version_tag`, `work_group_id`, retention decision, conflict rationale)
   - `permissions_and_provenance` (original relative path, POSIX mode, readable/writable/symlink, mtime, origin hint, access errors)
5. **Honest failure & uncertainty reporting:** Corrupted files, encrypted PDFs, image-only scanned PDFs without text layer, mojibake/non-UTF-8 encodings, ambiguous boundaries, out-of-scope documents, and permission errors are explicitly recorded in `failures_and_recovery` and `uncertainty` with actionable recovery commands — NEVER reported as cleanly completed.

---

## 3. Repository Layout & Dependencies

```text
<SKILL_ROOT>/
├── SKILL.md                          # Primary Agent instructions (this file)
├── SUBMISSION.md                     # Competition summary (好任务 / 好作品 / 好效果)
├── GITHUB_URL.txt                    # Public repository link
├── config/
│   ├── taxonomy.json                 # Multi-facet domain taxonomy, weights, controlled tag vocabulary
│   ├── naming_rules.json             # Filename templates, hierarchy presets, sanitization & degradation
│   └── output_schema.json            # Output contract & anti-hallucination schema rules
├── references/
│   ├── methodology.md                # Full scoring, confidence calibration, dedup & edge-case spec
│   └── runtime_checklist.md          # Harbor execution checklist (64 requests / 900s budget)
├── scripts/
│   ├── text_extractors.py            # Magic bytes, encoding/mojibake, PDF/Office/Bib/RIS/CSV/JSON/MD/admin notes
│   ├── classifier_engine.py          # Scoring, tagging, 4-tier dedup/version graph, safe naming, renderers
│   ├── inventory_extract.py          # Step 1 CLI: scan input directory -> inventory.json
│   ├── classify_organize.py          # Step 2 CLI: generate result.json, catalog.*, INDEX.md, conflicts_and_versions.md
│   ├── apply_plan.py                 # Step 3 CLI: dry-run/copy/move execution + operation_log.jsonl + rollback_manifest.json
│   ├── rollback_plan.py              # Rollback CLI: reverse copy/move & verify SHA-256
│   ├── query_index.py                # Search/audit CLI over catalog & extracted text with line provenance
│   └── validate_output.py            # Step 4 CLI: contract, conservation, anti-hallucination, hash & idempotency audit
├── examples/
│   ├── sample_library/               # Minimal 6-file illustrative demo library (not formal test cases)
│   └── sample_output_result.json     # Illustrative output sample (marked example_only=true)
└── tests/
    └── run_self_tests.py             # Exhaustive offline test suite (normal + multi-label + edge + rollback + hygiene)
```

- **Dependencies:** Python 3.10+ standard library ONLY (100% offline-capable).
- **Optional environment accelerators (auto-detected if preinstalled):** `pdftotext`, `pdfinfo`, `pypdf`, `fitz` (PyMuPDF) for richer PDF extraction; `pdftoppm` + `tesseract` when `--enable-ocr` is explicitly enabled on image-only scanned PDFs. Always run Python with `python -B -X utf8` to guarantee UTF-8 I/O and avoid bytecode pollution.

---

## 4. End-to-End Execution Workflow

Assume `SKILL_ROOT=/skills/weekly-skill` (or local path to this Skill directory), `INPUT_DIR` is the source material folder, `WORK_DIR=/app/work`, and `OUT_DIR=/app/output`.

### Step 0 — Inspect Case Contract & Real Environment
1. Read `/input/case.json`, `/input/task.md` (if present), and `environment/resources.yaml` (if present).
2. Identify:
   - exact `case_id` and any custom `output_contract` fields required in `/app/output/result.json`,
   - exact input file root directory,
   - any case-specific directory hierarchy, naming template, taxonomy customization, or audit/search questions.
3. Never hardcode assumptions that conflict with `task.md` or `case.json`; customize via `--taxonomy`, `--naming-config`, `--template`, `--hierarchy`, or `--overrides`.

### Step 1 — Inventory & Evidence-Anchored Extraction
```bash
python -B -X utf8 "$SKILL_ROOT/scripts/inventory_extract.py" \
  --input-dir "$INPUT_DIR" \
  --out "$WORK_DIR/inventory.json"
```
Add `--enable-ocr` if the case contains scanned image-only PDFs and `pdftoppm` + `tesseract` are available. Inspect `inventory.json` warnings, `admin_directives`, `extension_mismatch_warning`, `is_encrypted`, `ocr_needed`, and `encoding_warnings`.

### Step 2 — Classify, Tag, Deduplicate, Resolve Versions & Draft Plan
```bash
python -B -X utf8 "$SKILL_ROOT/scripts/classify_organize.py" \
  --inventory "$WORK_DIR/inventory.json" \
  --out-dir "$OUT_DIR" \
  --template author_year_title \
  --hierarchy by_topic_type \
  --case-json /input/case.json
```
*(Omit `--case-json` when running locally outside Harbor.)*

**Reconciling Administrative Notes & Custom Case Rules:**
If `admin_directives_detected` in `result.json` (or manual inspection of `README`/`version_notes`/alias files) reveals verified provenance—for example, "file `doc_A.pdf` is actually the 2024 camera-ready revision of paper X"—record those verified facts in `$WORK_DIR/overrides.json` with explicit `provenance_source` and `provenance_quote`, and re-run Step 2 with `--overrides "$WORK_DIR/overrides.json"`:
```json
{
  "files": {
    "incoming/doc_A.pdf": {
      "metadata": {"title": "Exact Title From Note", "year": 2024},
      "version_stage": "revised_manuscript",
      "version_tag": "R2",
      "provenance_source": "admin/version_notes.txt",
      "provenance_quote": "Line 4: doc_A.pdf is the R2 revised manuscript of ..."
    }
  }
}
```

### Step 3 — Materialize Organized Library (Safe & Reversible)
Preview first or execute non-destructive staging (`--mode copy` by default; use `--mode move` only if the task explicitly requires in-place reorganization):
```bash
python -B -X utf8 "$SKILL_ROOT/scripts/apply_plan.py" \
  --plan "$OUT_DIR/result.json" \
  --source-dir "$INPUT_DIR" \
  --target-dir "$OUT_DIR/organized_library" \
  --mode copy \
  --evidence-dir "$OUT_DIR"
```
This writes `operation_log.jsonl`, `rollback_manifest.json`, `before_after_diff.json`, verifies SHA-256 before and after every file operation, and updates `operation_evidence` inside `result.json`.

To roll back an applied run at any time (and verify restored SHA-256 hashes):
```bash
python -B -X utf8 "$SKILL_ROOT/scripts/rollback_plan.py" \
  --manifest "$OUT_DIR/rollback_manifest.json"
```

### Step 4 — Search / Audit & Case-Specific Q&A
If the task asks factual audit or search questions over the library (e.g., "which files are duplicates?", "which file is the official version of work X?", "which files lack DOI?"), query the structured index directly instead of relying on memory:
```bash
python -B -X utf8 "$SKILL_ROOT/scripts/query_index.py" \
  --result "$OUT_DIR/result.json" \
  --inventory "$WORK_DIR/inventory.json" \
  --only-uncertain
```
Supported filters: `--category`, `--tag`, `--stage`, `--duplicate-status`, `--work-group`, `--missing-field`, `--only-uncertain`, `--text`.

### Step 5 — Strict Independent Validation (Mandatory Before Finishing)
```bash
python -B -X utf8 "$SKILL_ROOT/scripts/validate_output.py" \
  --result "$OUT_DIR/result.json" \
  --input-dir "$INPUT_DIR" \
  --organized-dir "$OUT_DIR/organized_library" \
  --case-json /input/case.json
```
Exit code `0` confirms:
- 100% file conservation (`input_files == catalog_files`),
- all 6 rubric sections present on every record,
- zero hallucinated metadata (every populated core field has provenance; every null core field is listed in `missing_fields`),
- zero target-path collisions / overwrites,
- every materialized file's on-disk SHA-256 matches its source SHA-256,
- zero `NaN`/`Infinity`/placeholder tokens, and full `case_id` + `output_contract` compliance.

---

## 5. Exception & Edge-Case Handling Matrix

| Condition | Detection Mechanism | Disposition | Honest Status & Recovery |
|---|---|---|---|
| **Corrupted / truncated PDF or malformed JSON / 0-byte file** | Magic bytes, missing `%PDF-`/`%%EOF`, parse error, `size == 0` | Routed to `99_Needs_Review/Quarantine/Quarantine_Corrupted/` | `quarantined_corrupted`; never guesses metadata |
| **Spoofed extension** (e.g., HTML error page or plain text named `.pdf`) | Magic-byte vs. extension check | Flagged `extension_mismatch_warning`, quarantined | `quarantined_corrupted`; reports actual detected format |
| **Password-encrypted PDF** | `/Encrypt` dictionary or `pdfinfo`/`pypdf` encryption signal | Routed to `99_Needs_Review/Quarantine/Quarantine_Encrypted/` | `quarantined_encrypted`; advises authorized decryption (`qpdf`) |
| **Image-only scanned PDF (no text layer)** | `page_count > 0` and extracted text `< 25` chars | Optional OCR with `--enable-ocr`; else `Quarantine_OCR_Needed/` | `quarantined_ocr_needed`; flags `ocr_needed=true` |
| **GBK / UTF-16 / Chinese mojibake** | Ordered codec fallback (`utf-8` -> `gb18030` -> `gbk` -> `cp1252` -> `latin-1`) + mojibake detector | Decodes cleanly when possible; attaches `encoding_warnings` | Preserves encoding diagnostics in `file_type` & `uncertainty` |
| **Misleading filename vs. content** | Filename hint capped at `0.35` weight & blocked from winning without content evidence | Classified strictly by actual body/metadata; sets `filename_content_conflict=true` | Logged in `classification.rationale` and `uncertainty` |
| **Boundary-ambiguous / Cross-disciplinary** | Top-2 margin ratio `<= 0.18` or secondary ratio `>= 0.55` | Primary + up to 2 secondary labels; calibrated confidence reduced | `needs_review_ambiguous` when margin is tight |
| **Out-of-scope / Unclassifiable** | Top content-grounded score `< 2.0` | Routed to `99_Needs_Review/Unclassified/` | `needs_review_unclassified`; never forces a fake domain |
| **Same filename across folders** | Basename collision check + SHA-256 + work-group check | Distinguishes exact duplicate vs. version vs. distinct works; appends hash/stage suffix | Recorded explicitly in `conflict_resolutions` & `conflicts_and_versions.md` |
| **Permission denied / unreadable file** | `stat()` / `read_bytes()` `OSError` handler | Skipped safely during `apply_plan.py`; never crashes batch | `failed_permission` in `failures_and_recovery` + `--resume` guidance |

---

## 6. Reference Documents & Self-Verification

- Detailed algorithm specification: [references/methodology.md](references/methodology.md)
- Harbor runtime execution checklist: [references/runtime_checklist.md](references/runtime_checklist.md)
- Illustrative minimal demo: `examples/sample_library/` and `examples/sample_output_result.json`
- Run the complete offline test suite anytime with:
  ```bash
  python -B -X utf8 "$SKILL_ROOT/tests/run_self_tests.py"
  ```
