# Canonical Directory Taxonomy, Naming & Versioning Rules

## 1. Layout Template Grammar

`layout` is a `/`-delimited template string in `case.json` (default: `project/year/type`).

Supported dynamic tokens:
- `project`: Resolved project identifier (content/companion metadata > top-level folder > `default_project` > `root`).
- `year`: Resolved 4-digit year (content/companion metadata > filename year > `mtime` year).
- `type`: Canonical file type (`data`, `document`, `bibliography`, `script`, `image`, `archive`, `other`).
- `ext`: Extension without dot (e.g. `csv`, `pdf`, `bib`, `noext`).
- `access`: Resolved `access_scope` (or `unspecified`).
- Any other segment is treated as a literal directory name (sanitized against path traversal).

## 2. Safe Filename Normalization

When `options.normalize_names` is `true` (default: `false` to preserve exact author filenames unless unsafe):
- Strip control characters and cross-platform forbidden characters (`<>:"|?*`).
- Collapse repeated whitespace into single underscores `_`.
- Preserve Unicode/Chinese characters cleanly (UTF-8).

Always active safety guards (even when `normalize_names` is `false`):
- Reject path traversal segments (`..`) in layout tokens or zip members.
- Replace Windows/POSIX illegal path characters (`\x00`..`\x1f`, `:`, `*`, `?`, `"`, `<`, `>`, `|`) in generated target basenames and record `renamed_for_safety: true`.
- Truncate overly long filenames (`> 160` UTF-8 bytes) or relative paths (`> 180` chars, or `> 235` full destination path) deterministically to `<stem_prefix>[__dup<N>]__<sha256[:8]><ext>` during layout planning and record `renamed_for_length: true`.

## 3. Content-First Deduplication & Collision Rules

1. **Exact Duplicates**: Grouped strictly by 64-char SHA-256 hash. Two files with different names or directories but identical SHA-256 are exact duplicates (`duplicate_of` points to the lexicographically/chronologically primary canonical file).
2. **Same-Name Collisions (Different Content)**: NEVER overwrite! Rename the colliding target to `<stem>__<sha256[:8]><ext>`, mark `status="conflict_renamed"`, and record `conflict_with` in `operations.json` and `provenance_ledger.jsonl`.
3. **Same-Target Duplicates under `dedupe="keep_all"`**: When two byte-identical files map to the exact same target path and `dedupe="keep_all"` is requested, append `__dup<N>__<sha256[:8]>` to the secondary copy's target filename so all copies are preserved without duplicate archive members or silent overwrites.
4. **Dedupe Mode `drop_duplicates`**: Secondary exact duplicates are marked `action="skip"`, `status="duplicate_skipped"`, `duplicate_of="<canonical>"` and omitted from `organized/` and `archive.zip`, while remaining fully indexed in `manifest.json`.

## 4. Version-Chain Reconstruction Rules

Unlike naive suffix strippers that mistakenly merge `sample_01.csv` and `sample_02.csv`, version chains are built using a 3-tier evidence hierarchy:

1. **Tier 1 — Explicit Graph Edges**: `supersedes` in Markdown frontmatter, companion tables, or administrative version notes (`CHANGELOG`, `VERSION_NOTES`, `old.md -> new.md`, `A supersedes B`, `renamed from X to Y`).
2. **Tier 2 — Explicit Version Tokens**: Only explicit revision markers are stripped to compute `version_base`:
   - Numeric version tags with prefix: `_v1`, `-v2.3`, `.ver4`, `_rev2`, ` r3`, `_edition2`
   - Lifecycle tags: `_draft`, `_wip`, `_final`, `_revised`, `_updated`, `_copy`, `_backup`, `_bak`, `_old`, `_副本`, `_初稿`, `_修改版`, `_修订版`, `_定稿`, `_最终版`
   - Duplicate counter parentheses: ` (1)`, ` (2)`
   - Explicit revision date stamps (`_20240501`, `_2024-05-01`) when sharing a stem with another revision.
   - Bare trailing numbers (`sample_01`, `fig_2`, `plate3`) are NOT stripped unless linked by Tier 1 evidence.
3. **Tier 3 — Ordering & Anomaly Detection**:
   - Order within a chain follows: Tier-1 topological supersession order → explicit semantic version rank (`draft < v1 < v2 < v10 < final`) → `mtime` → `path`.
   - If a semantically newer version has an OLDER `mtime` than its predecessor (common after file copy/restore), preserve the semantic/admin order and emit a `mtime_version_inversion` warning/risk flag!
