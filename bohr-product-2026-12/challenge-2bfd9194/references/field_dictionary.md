# Metadata Field Dictionary & Provenance Specification

This dictionary defines every canonical field emitted in `manifest.json`, `metadata_catalog.csv`, `index.json`, and `result.json`, together with its provenance rules.

## 1. Core File Inventory Fields (Guaranteed for Every Readable Regular File)

| Field | Type | Description | Provenance |
|---|---|---|---|
| `path` | string | POSIX relative path from input root | `filesystem:walk` |
| `size` | integer | Exact byte size (`st_size`) | `filesystem:stat` |
| `sha256` | string (64 hex) | Streaming 1 MB chunk SHA-256 digest | `content:sha256` |
| `mtime` | ISO-8601 UTC | Last modification timestamp (`YYYY-MM-DDTHH:MM:SSZ`) | `filesystem:stat` |
| `permissions` | string | POSIX octal permission bits (e.g. `0o644`) | `filesystem:stat` |
| `depth` | integer | Directory nesting depth relative to root (`0` = root) | `filesystem:walk` |
| `ext` | string | Lowercase extension including leading dot | `filesystem:path` |
| `file_type` | enum | `data`, `document`, `bibliography`, `script`, `image`, `archive`, `other` | `rule:extension_map` |
| `mime` | string | Standard MIME type | `rule:extension_map` |
| `encoding` | enum | `utf-8`, `utf-8-sig`, `gb18030`, `non-utf8`, `binary`, `unreadable` | `content:sniff` |

## 2. Content & Companion Metadata Fields (Populated Only When Evidenced)

Never fabricate missing metadata from assumptions. Every populated field MUST have a corresponding entry in `metadata_sources[field]`.

| Field | Priority Order (Highest to Lowest) | Allowed Provenance Prefixes |
|---|---|---|
| `title` | Frontmatter → Companion table → BibTeX/RIS → PDF `/Info` → Markdown `# H1` | `content:frontmatter:*`, `companion_*`, `content:bibtex:*`, `content:ris:*`, `content:pdf_info:*`, `content:md_heading:*` |
| `author` | Frontmatter → Companion table → BibTeX/RIS → PDF `/Info` | Same as above |
| `year` | Frontmatter → Companion table → BibTeX/RIS → PDF `/Info`/text → Filename 4-digit year → `mtime` fallback (explicitly tagged) | `content:*`, `companion_*`, `filename:year_regex`, `filesystem:mtime_fallback` |
| `project` | Frontmatter → Companion table → Top-level directory name → `case.default_project` → `root` | `content:frontmatter:*`, `companion_*`, `filesystem:top_dir`, `case:default`, `fallback:root` |
| `doi` | Frontmatter → Companion table → BibTeX/RIS → PDF text → Markdown text | `content:*`, `companion_*` |
| `instrument` | Frontmatter → Companion table | `content:frontmatter:*`, `companion_*` |
| `version` | Frontmatter → Companion table → Filename explicit version token | `content:frontmatter:*`, `companion_*`, `filename:version_token` |
| `supersedes` | Frontmatter → Admin version notes → Companion table | `content:frontmatter:*`, `admin_note:*`, `companion_*` |
| `retention_policy` | Frontmatter → Companion table → `case.options.retention_policy` | `content:frontmatter:*`, `companion_*`, `case:options` |
| `access_scope` | Frontmatter → Companion table → `case.options.access_scope` | `content:frontmatter:*`, `companion_*`, `case:options` |
| `source_origin` | Frontmatter → Companion table → Input root relative path | `content:frontmatter:*`, `companion_*`, `filesystem:input_root` |

## 3. Provenance Honesty Rule

1. If a field has no verifiable evidence in content, companion metadata, or explicit case configuration, leave it omitted or `null` — NEVER hallucinate author, DOI, instrument, or project IDs.
2. When `year` falls back to `mtime`, `metadata_sources["year"]` MUST be `filesystem:mtime_fallback` so downstream reviewers know it was not extracted from document content.
3. Every file copy, rename, deduplication, or archive verification step is appended to `provenance_ledger.jsonl` with timestamp, action, source path, target path, source SHA-256, verified SHA-256, and status.
