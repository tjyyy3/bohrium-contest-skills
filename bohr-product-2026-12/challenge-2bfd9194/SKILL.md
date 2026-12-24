---
name: science-file-library
description: End-to-end scientific file library management, repair, indexing, deduplication, version-chain reconstruction, broken-link auditing, verified archiving, and provenance reporting. Use when organizing research handoffs, repairing document libraries with aliases/administrative version notes/PDF/BibTeX/RIS/Markdown/companion tables, answering library queries, or generating reproducible manifests, recovery plans, and verified archives without deleting source files or fabricating metadata.
---

# Science File Library (`science-file-library`)

## 1. When to Use & Scope

Trigger this Skill whenever a task involves:
- **Research handoff / project closeout / archival**: inventorying raw instrument data, manuscripts, PDFs, BibTeX/RIS bibliographies, Markdown notes, scripts, figures, and archives.
- **Document library repair & indexing**: reconciling aliases, administrative version notes (`CHANGELOG`, `VERSION_NOTES`, `README`), companion metadata tables (`.csv`/`.tsv`/`.json`/`.yaml`), broken internal/citation links, and orphan files.
- **Content-first deduplication & version-chain reconstruction**: separating byte-identical copies (by SHA-256) from same-name different-content collisions, reconstructing who supersedes whom, and flagging timestamp/version inversions.
- **Auditable recovery & retrieval**: producing a reproducible directory tree, verified `archive.zip`, JSONL provenance ledger, searchable `index.json`, tabular `metadata_catalog.csv`, `recovery_plan.json`, and contract-compliant `result.json`.

### Hard Safety & Honesty Boundaries
1. **Non-destructive**: Copy-only into `/app/output/organized/`; NEVER modify or delete source files under `/input/`.
2. **No symlink traversal**: Always `followlinks=False`; record symlinks and broken symlinks explicitly.
3. **Zero silent skipping**: Capture unreadable files and permission-denied directories (`os.walk(onerror=...)`) in `skipped`, `errors`, `risk_flags`, and `recovery_plan.json`.
4. **No fabrication**: Never guess author, DOI, instrument, project ID, or semantic answers from labels when content/companion evidence is absent. Record exact field-level provenance (`metadata_sources`) and report `partial` or `input_error` honestly when anything is incomplete or missing.

---

## 2. Step-by-Step Execution Protocol (Harbor & Standalone)

Follow these 5 phases (Phase 0–4) in order. Save verified outputs early under `/app/output` (Harbor budget: 64 requests / 900 s).

### Phase 0 — Inspect Task Contract & Actual Inputs
1. Read `/input/case.json` and `/input/task.md` completely. Inspect every key, especially:
   - `case_id` / `id`
   - explicit input root keys (`root`, `input_root`, `source_dir`, `library_dir`, `materials_dir`, `files_dir`, etc.)
   - `layout`, `options` (`dedupe`, `archive`, `unpack_archives`, `normalize_names`, `retention_policy`, `access_scope`)
   - `aliases`, `queries` / `searches` / `questions`
   - `output_contract` (every required output field name and expected shape)
2. List `/input/` to see the real file tree before running any transformation. Never assume file contents from directory labels alone.

### Phase 1 — Run Deterministic Ingestion, Metadata Extraction, Audit & Organization
Invoke the bundled engine (zero external dependencies; automatically uses `pypdf`/`PyPDF2`/`fitz`/`pdftotext` when preinstalled, with stdlib PDF fallback):

```bash
# Full pipeline (inventory -> content & companion extraction -> dedupe -> version chains -> link/orphan audit -> copy+verify -> archive+verify -> index & reports)
python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py run --case /input/case.json --out /app/output

# Optional overrides if /input/task.md specifies a root, layout, or dedupe mode absent from case.json:
#   --root <dir> --layout project/year/type --dedupe drop_duplicates --normalize-names --unpack-archives --no-archive

# Read-only preview / dry-run (plans exact final paths & audits links/versions without copying files or writing archive.zip)
python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py run --case /input/case.json --out /app/work/preview --dry-run

# Standalone read-only inventory & metadata scan
python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py scan --root <dir> --out /app/work/scan.json
```

*(When running outside Harbor, replace `/skills/weekly-skill` with the local Skill directory path.)*

### Phase 2 — What the Engine Verifies Automatically
1. **Inventory & Integrity**: Streaming 1 MB-chunk SHA-256, byte size, UTC `mtime`, POSIX octal `permissions`, directory `depth`, encoding (`utf-8` / `utf-8-sig` / `gb18030` / `non-utf8` / `binary`), `empty_dirs`, symlinks, broken symlinks, unreadable files, and `permission_denied_dir` via `os.walk(onerror=...)`.
2. **Multi-Format Metadata & Structure Extraction** (`/skills/weekly-skill/scripts/extractors.py`; see `/skills/weekly-skill/references/field_dictionary.md`):
   - **PDFs (`.pdf`)**: real content reading via `pypdf` / `PyPDF2` / `fitz` / `pdftotext` / stdlib `/Info` + DOI fallback; flags `corrupt_pdf`, `encrypted_pdf`, and `pdf_no_extractable_text`.
   - **BibTeX (`.bib`) & RIS (`.ris`)**: parses entries, citekeys, titles, authors, years, DOIs, journals, and local file links (`file=`, `L1`/`L2`); flags malformed/unclosed entries and duplicate citekeys.
   - **Markdown (`.md`)**: YAML frontmatter, `# H1` title, inline DOIs, Markdown/Wiki links (including spaces and URL-encoded paths), and explicit `supersedes`/`alias` directives.
   - **Companion Tables (`.csv`, `.tsv`, `.json`, `.yaml`, `.yml`)**: maps path/alias columns (including YAML lists and JSON `{path: {meta}}` maps) and enriches file metadata with row-level provenance (`companion_table:<file>:row<N>`).
   - **Administrative Version Notes**: extracts `old -> new`, `A supersedes B`, `renamed from X to Y`, `alias: X = Y`, and `deprecated: X` (bare or backticked/quoted) with exact line numbers (`admin_note:<file>:L<N>`).
   - **ZIP Archives (`.zip`)**: checks CRC integrity, zip-slip (`..`/absolute paths), and zip-bomb thresholds before optional unpacking (`options.unpack_archives: true` or `--unpack-archives`).
3. **Content-First Deduplication & Collision Safety** (`/skills/weekly-skill/references/directory_taxonomy.md`):
   - Exact duplicates grouped by 64-char SHA-256 (catching renamed copies across folders).
   - Metadata near-duplicates (shared DOI across distinct files/bib records) reported separately in `near_duplicates`.
   - Same-name / different-content collisions are NEVER overwritten: renamed deterministically with `__<sha256[:8]>` and logged as `conflict_renamed`.
   - Same-target identical copies under `dedupe="keep_all"` receive `__dup<N>__<sha256[:8]>` so zero archive member collisions occur.
4. **Version-Chain Reconstruction**:
   - Combines Tier-1 explicit edges (frontmatter `supersedes`, companion table, admin version notes) with Tier-2 strict explicit version tokens (`_v1`, `-v2.1`, `_draft`, `_final`, `_修改版`, `_修订版`, `_定稿`, `_终稿`, `_副本`, date stamps), including across staging folders (`drafts/`, `final/`, `old/`, `archive/`, `backup/`).
   - Deliberately does NOT merge unrelated numbered series (`sample_01.csv`, `sample_02.csv`, `fig_1.png`, `fig_2.png`).
   - Detects and flags **`mtime_version_inversion`** whenever a semantically/administratively newer version carries an older filesystem `mtime`, and computes unified text diffs (`added_lines`, `removed_lines`, `hunks`, `preview`).
5. **Broken-Link, Orphan & Recovery Audit**:
   - Checks every Markdown, Wiki, BibTeX `file=`, RIS `L1`, companion table, and admin note reference against ingested files + alias maps (preserving relative `../` resolution and valid directory links).
   - Emits `broken_links.json` (with deterministic filename-similarity recovery suggestions), `orphan_files`, and prioritized `recovery_plan.json` (see `/skills/weekly-skill/references/recovery_playbook.md`).
6. **Canonical Copy, Provenance Ledger, Rollback Manifest & Verified Archiving**:
   - Copies into `/app/output/organized/<layout>`, re-hashes every destination file against source SHA-256, logs every action to `provenance_ledger.jsonl`, writes `rollback_manifest` inside `operations.json`, `metadata_catalog.csv`, and `HANDOFF_REPORT.md`, and builds `archive.zip` with embedded `MANIFEST.json` verified via streaming member SHA-256 read-back.

### Phase 3 — Search, Queries & Domain-Specific Synthesis
If the case includes specific searches, repair questions, or domain-specific `output_contract` fields:
1. Inspect `query_answers` in `/app/output/result.json` or run targeted queries against the built index:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py query --dir /app/output --type latest_version --target report
   python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py query --dir /app/output --type search --author "Zhang" --year 2024
   python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py query --dir /app/output --type broken_links
   ```
2. If `result.json` reports any `output_contract_field_unbound` in `uncertainties`, read the relevant actual source files (using Python / `pdftotext` for PDFs if deeper text reading is needed) and populate those fields in `result.json` ONLY with verified, cited evidence — never invent missing data or private external state.

### Phase 4 — Independent Hash Verification & Strict Contract Validation
Always run both verification commands before concluding:
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py verify --dir /app/output
python3 -B -X utf8 /skills/weekly-skill/validate_output.py --dir /app/output --case /input/case.json
```
Confirm `"verified": true` and `"valid": true` with zero errors.

---

## 3. Outputs & Artifact Contract

| Artifact | Purpose |
|---|---|
| `result.json` | Top-level structured deliverable (`case_id`, `status`, `status_reason`, `result`, `claims`, `uncertainties`, `sources`, `errors`, plus all bound `output_contract` fields) |
| `manifest.json` | Complete inventory with SHA-256, permissions, extracted metadata, `metadata_sources`, `bib_records`, `aliases`, `empty_dirs`, `skipped`, `diagnostics`, `errors` |
| `operations.json` | Every planned/executed/renamed/skipped/failed copy operation, unpacked archive record, and copy-only `rollback_manifest` |
| `version_chains.json` | Reconstructed chains, evidence sources, explicit edges, unified diffs, and `mtime_version_inversion` anomalies |
| `broken_links.json` | Resolved/broken link audit, recovery suggestions, orphan files, and alias table |
| `recovery_plan.json` | Prioritized actionable recovery steps for every error, conflict, broken link, or malformed record |
| `provenance_ledger.jsonl` | Line-delimited immutable audit trail (timestamps, actions, source/target paths, expected vs verified SHA-256) |
| `metadata_catalog.csv` | Uniform RFC-4180 tabular catalog ready for spreadsheet/database handoff |
| `index.json` | Searchable structured index used by `filelib.py query` |
| `HANDOFF_REPORT.md` | Concise human-readable handoff & audit report |
| `organized/...` & `archive.zip` | Canonical organized files and round-trip SHA-256 verified zip archive containing `MANIFEST.json` |

---

## 4. Minimal Call Example (Illustrative Only)

Input `case.json` (see `/skills/weekly-skill/templates/case_template.json`):
```json
{
  "case_id": "demo-library-01",
  "root": "files",
  "layout": "project/year/type",
  "options": {"dedupe": "keep_all", "archive": true},
  "queries": [{"id": "q1", "type": "latest_version", "target": "report"}]
}
```
Command (using Harbor mount paths; replace `/skills/weekly-skill` with `.` locally):
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/filelib.py run --case /input/case.json --out /app/output
python3 -B -X utf8 /skills/weekly-skill/validate_output.py --dir /app/output --case /input/case.json
```
Illustrative stdout summary (not an official case result):
```json
{"case_id": "demo-library-01", "status": "answered", "counts": {"scanned_files": 9, "duplicate_groups": 1, "version_chains": 2, "broken_links": 1, "operations_done": 9, "operations_failed": 0}}
```

---

## 5. Honest Limitations & Boundary Conditions
- **No remote network / cloud / Zotero API sync**: Operates strictly on local filesystem inputs; does not authenticate to remote repositories or upload over network.
- **Scanned image-only PDFs**: Without an OCR pass (e.g. `tesseract`), image-only PDFs are flagged with `pdf_no_extractable_text` rather than guessing content. If `ocr-tool` is available in runtime and the case specifically requires reading a scanned PDF, invoke OCR explicitly and record provenance.
- **Semantic versioning without evidence**: Files with completely unrelated names and zero admin-note/frontmatter/companion-table linkage are NOT speculatively merged into a version chain.
- **Large files**: Hashing and zip verification stream in 1 MB chunks (constant memory), though multi-GB files remain I/O-bound.
