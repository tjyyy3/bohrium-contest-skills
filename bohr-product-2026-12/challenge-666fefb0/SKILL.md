---
name: research-library-classifier
description: Automatically inspect, classify, tag, normalize filenames, deduplicate, distinguish preprint/revised/published/supplementary versions, and reversibly organize mixed scientific literature and research material libraries with provenance-backed metadata, rollback manifests, and contract-verified outputs. Use when organizing paper collections, repairing document libraries with aliases or administrative version notes, generating searchable catalogs/indexes, or resolving duplicate and version conflicts without data loss.
---

# Research Library Auto-Classifier & Reversible Organizer (`research-library-classifier`)

## 1. Scope & Non-Goals

Turns mixed scientific folders (journal/conference PDFs, preprints, theses, supplementary materials, CSV/TSV/JSON datasets, BibTeX/RIS bibliographies, Office/ODF docs, admin version notes, and corrupted/encrypted/scanned files) into an **organized, searchable, provenance-backed, and reversible** library.

- **In scope:** Multi-facet classification & real directory materialization; controlled synonym-merged tagging; safe CJK/multilingual naming; 4-tier deduplication & version lineage (`published_vor` vs. `revised_manuscript` vs. `preprint` vs. `exact_duplicate` vs. `linked_companion` vs. unrelated same-filename collision); reversible `copy`/`move`/rollback; provenance-grounded catalog queries.
- **Out of scope:** Single-paper deep reading, full-text translation, manuscript writing/polishing, and online literature discovery.

## 2. Hard Invariants

1. **Act on real files:** Materialize `/app/output/organized_library/` plus `result.json`, `catalog.json`, `catalog.csv`, `INDEX.md`, `conflicts_and_versions.md`, `operation_log.jsonl`, `rollback_manifest.json`, and `before_after_diff.json`.
2. **Never guess from filenames or fabricate metadata:** Extract strictly from file bytes/content. Every populated core field (`title`, `authors`, `year`, `venue_or_journal`, `doi`) MUST carry `metadata_provenance` (`source_file`, `method`, `locator`, `quote`); absent fields MUST remain `null` and appear in `missing_fields`.
3. **Never overwrite or delete:** Archive exact duplicates (`Exact_Duplicates/`) and superseded versions (`Superseded_Versions/`) non-destructively under `90_Archive_Duplicates_And_Old_Versions/`. Keep supplementary materials and datasets as `keep_linked_companion`.
4. **Cover all 6 audit elements on 100% of input files:** `file_type`, `metadata`+`metadata_provenance`+`missing_fields`, `directory_placement`+`classification`+`tags`, `deduplication`, `version_lineage`, and `permissions_and_provenance`.
5. **Honest status reporting:** Corrupted/spoofed files, encrypted PDFs, image-only scanned PDFs, mojibake, ambiguous boundaries, out-of-scope files, and permission errors go into `failures_and_recovery` & `uncertainty` without falsely degrading clean runs to `partial`.

## 3. Mandatory 2-Command Harbor Workflow

Run inside Harbor (`/skills/weekly-skill`, `/input/case.json`, `/input/task.md`, `/app/work`, `/app/output`). Python 3.10+ stdlib only (auto-uses preinstalled `pdfinfo`/`pdftotext`/`pymupdf`/`pypdf`/`tesseract`). Always invoke with `python3 -B -X utf8`.

### Step 0 — Read Contract Briefly
Read `/input/case.json` and `/input/task.md` once to note `case_id`, any custom taxonomy/naming rules, `output_contract` fields, and any search/audit questions.

### Command 1 — Schema-Agnostic Intake, Classification, Deduplication & Safe Materialization
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --case-json /input/case.json \
  --task-md /input/task.md \
  --work-dir /app/work \
  --out-dir /app/output \
  --mode copy
```
- **Auto-discovery:** Finds the real source directory from any `/input/case.json` shape (`input_dir`, `materials_dir`, `library_dir`, `files`, `/input/materials`, or `/input/` excluding control files). Pass `--input-dir <DIR>` only if explicitly overriding.
- **Options:** `--enable-ocr` for scanned image-only PDFs (`ocr_needed: true`); `--mode move` only if the task requires in-place moves; `--template <key>` / `--hierarchy <key>` for custom layouts.
- **Outputs:** `/app/work/inventory.json` (plus `question_evidence.json` if `case.json` has questions) and `/app/output/{result.json, catalog.json, catalog.csv, INDEX.md, conflicts_and_versions.md, tags_summary.json, uncertainty_and_recovery.json, operation_log.jsonl, rollback_manifest.json, before_after_diff.json, organized_library/}`.

### Optional Refinement Pass (Admin Notes, Custom Categories, or Case Q&A)
Inspect `/app/output/INDEX.md`, `conflicts_and_versions.md`, `uncertainty_and_recovery.json`, and admin/alias notes. If verified evidence adds metadata, alias links, custom topics, or case Q&A answers:
1. Query the index/full text with line provenance if needed:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py --query \
     --result /app/output/result.json --inventory /app/work/inventory.json --only-uncertain
   ```
   *(Filters: `--category`, `--tag`, `--stage`, `--duplicate-status`, `--work-group`, `--missing-field`, `--only-uncertain`, `--text`.)*
2. Write `/app/work/overrides.json` (every override MUST cite `provenance_source` & `provenance_quote`):
   ```json
   {
     "files": {
       "incoming/doc_A.pdf": {
         "metadata": {"title": "Verified Title", "year": 2024},
         "version_stage": "revised_manuscript",
         "primary_category": "materials_chemistry",
         "provenance_source": "admin/version_notes.txt",
         "provenance_quote": "Line 4: doc_A.pdf is the R2 revision of ..."
       }
     },
     "work_group_links": [
       {"files": ["doc_A.pdf", "paper_vor.pdf"], "reason": "alias_of", "provenance_source": "admin/version_notes.txt"}
     ],
     "extra_topics": [],
     "extra_result_fields": {}
   }
   ```
3. Re-run **Command 1** with `--overrides /app/work/overrides.json` (in `--mode copy`, staging refreshes cleanly without self-collision). Roll back any `copy`/`move` with SHA-256 verification via:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py --rollback /app/output/rollback_manifest.json
   ```

### Command 2 — Deterministic Post-Audit, Dynamic Contract Validation & Final Write (Mandatory)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/audit_validate.py \
  --result /app/output/result.json \
  --case-json /input/case.json \
  --organized-dir /app/output/organized_library \
  --write-final /app/output/result.json
```
*(Add `--extra-fields /app/work/extra_fields.json` when merging verified custom `output_contract` answers.)*
Exit code `0` confirms: 100% file conservation, 6 rubric sections per record, zero hallucinated metadata, zero target collisions, 100% on-disk SHA-256 match, zero `NaN`/placeholders, and `case_id` + dynamic `output_contract` compliance.

## 4. Edge-Case Handling Matrix

| Condition | Detection | Disposition & Status |
|---|---|---|
| Empty / truncated PDF, bad JSON, spoofed `.pdf` | Magic bytes, `%PDF-`/`%%EOF`, JSON parse | `99_Needs_Review/Quarantine/Quarantine_Corrupted/` (`quarantined_corrupted`) |
| Password-encrypted PDF | `/Encrypt` or `pdfinfo`/`pypdf` | `99_Needs_Review/Quarantine/Quarantine_Encrypted/` (`quarantined_encrypted`) |
| Scanned image-only PDF | `page_count > 0` and text `< 25` chars | Optional `--enable-ocr`; else `Quarantine_OCR_Needed/` (`quarantined_ocr_needed`) |
| GBK / UTF-16 / Chinese mojibake | Codec fallback (`utf-8`..`latin-1`) | Decodes cleanly + attaches `encoding_warnings` |
| Misleading filename vs. content | Filename weight `0.35`, cannot win alone | Classified by content; flags `filename_content_conflict=true` |
| Cross-disciplinary / ambiguous | Secondary `>= 0.55`; margin `<= 0.18` | Primary + secondary facets; confidence reduced (`needs_review_ambiguous`) |
| Out-of-scope / unclassifiable | Top content score `< 2.0` | `99_Needs_Review/Unclassified/` (`needs_review_unclassified`) |
| Same filename across folders | Basename + SHA-256 + work-group check | Exact dup vs. version vs. distinct works; collision-free paths |
| Permission denied | `stat()` / `read_bytes()` `OSError` | Skipped safely (`failed_permission`); `partial` with `--resume` |

## 5. Output Deliverables & Package Resources

| Artifact / Resource | Purpose |
|---|---|
| `/app/output/result.json` | Contract-verified master JSON (6-element `catalog`, `work_groups`, `operation_evidence`, `failures_and_recovery`, `uncertainty`, `change_records`, custom `output_contract` keys) |
| `/app/output/organized_library/` | Materialized, collision-free, SHA-256-verified directory hierarchy |
| `/app/output/{catalog.json, catalog.csv, INDEX.md, conflicts_and_versions.md}` | Machine- & human-readable catalogs and version-conflict audit |
| `/app/output/{operation_log.jsonl, rollback_manifest.json, before_after_diff.json}` | Reversible transaction log & SHA-256 rollback manifest |
| `config/{taxonomy.json, naming_rules.json, output_schema.json}` | Reusable taxonomy, naming templates, and contract schema |
| `references/methodology.md` & `examples/minimal_demo.md` | Full specification and minimal illustrative 2-command demo |

- **Offline self-test suite:** `python3 -B -X utf8 /skills/weekly-skill/tests/run_self_tests.py`
