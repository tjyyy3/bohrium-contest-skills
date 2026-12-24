# science-file-library (`challenge-2bfd9194`)

Deterministic, zero-dependency Python 3 Skill for scientific file-library ingestion, content/companion metadata extraction with provenance, SHA-256 deduplication, version-chain reconstruction, broken-link/orphan auditing, safe organization, verified archiving, and searchable indexing.

## Directory Structure

- `SKILL.md` — Agent entrypoint, Harbor runtime protocol, rules, and boundaries.
- `scripts/filelib.py` — Core CLI (`run`, `scan`, `query`, `verify`).
- `scripts/extractors.py` — Multi-format content & structure extractors (PDF, BibTeX, RIS, Markdown frontmatter/links, CSV/TSV/JSON/YAML companion tables, administrative version notes, ZIP integrity/zip-slip inspector).
- `validate_output.py` — Strict output contract validator, SHA-256 disk & archive verifier, and submission package hygiene auditor (`--check-package`).
- `references/field_dictionary.md` — Canonical metadata schema and provenance rules.
- `references/directory_taxonomy.md` — Layout grammar, naming safety, collision, and version-chain rules.
- `references/recovery_playbook.md` — Exception taxonomy and concrete recovery actions.
- `templates/case_template.json` & `templates/layout_presets.json` — Reusable configuration templates.
- `tests/run_self_tests.py` — 10-suite deterministic unit, integration, adversarial, and package-hygiene tests.
- `tests/run_benchmark.py` — Controlled A/B comparison (naive filename-only baseline vs `science-file-library`) on 3 synthetic research library batches.
- `SUBMISSION.md` — Required submission overview (`好任务` / `好作品` / `好效果`).
- `GITHUB_URL.txt` — Public GitHub link to this Skill package.

## Quick Start

```bash
# 1. Run end-to-end organization, indexing, audit, and verified archiving
python -B -X utf8 scripts/filelib.py run --case templates/case_template.json --out out

# 2. Independently verify disk & archive.zip SHA-256 integrity
python -B -X utf8 scripts/filelib.py verify --dir out

# 3. Query the generated index
python -B -X utf8 scripts/filelib.py query --dir out --type latest_version --target report

# 4. Validate output schema, counts, CSV/JSONL hygiene, hashes, and output_contract
python -B -X utf8 validate_output.py --dir out --case templates/case_template.json

# 5. Run full self-tests and package audit
python -B -X utf8 tests/run_self_tests.py
python -B -X utf8 validate_output.py --check-package .

# 6. Reproduce controlled synthetic A/B benchmark
python -B -X utf8 tests/run_benchmark.py
```

## Dependencies & Compatibility

- **Runtime**: Python 3.8+ standard library only (cross-platform Linux/macOS/Windows, UTF-8 enforced).
- **Optional PDF acceleration**: Automatically uses `pypdf`, `PyPDF2`, or `pdftotext` when present in the environment; gracefully falls back to a built-in stdlib PDF `/Info` + text scanner with explicit extractor provenance.
