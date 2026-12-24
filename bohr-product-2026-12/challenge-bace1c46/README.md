# Evidence-Anchored Literature Quality Appraisal Skill (`challenge-bace1c46`)

A compact, offline, source-bound Skill package for structured scientific literature screening, retained reference-graph tracing, and evidence-anchored study quality evaluation (`维度—判断—证据—等级`).

## Package Contents

- `SKILL.md` — Runtime instructions and mandatory 2-step workflow for Harbor / DeepSeek Harness (`/skills/weekly-skill`).
- `SUBMISSION.md` — Challenge submission overview (`好任务`, `好作品`, `好效果`).
- `GITHUB_URL.txt` — Public repository path for this submission.
- `scales/quality_scales.json` — Study-type quality appraisal scales (`rct`, `observational`, `systematic_review`, `diagnostic_benchmark`, `general_empirical`), 4-level bias taxonomy, abstention triggers, aggregation thresholds, and human-review triggers.
- `templates/appraisal_template.json` — Reusable schema template for evaluation tables, screening records, reference graphs, and adjudication logs.
- `scripts/common.py` — Pure Python 3 stdlib helpers (finite JSON, NFKC/hyphen-tolerant verbatim quote matching, bilingual tokenization & BM25, dynamic `output_contract` parsing, study-type classifier).
- `scripts/intake_corpus.py` — Ingests `/input/case.json`, `task.md`, PDFs (`pymupdf`/`pypdf`/`pdfplumber`/`pdftotext` auto-detection), Crossref/EuropePMC/publisher JSONs, retained reference graphs, incremental import states, and text/tabular files; outputs `/app/work/intake_bundle.json` and `/app/work/draft_result.json`.
- `scripts/validate_output.py` — Validates `/app/output/result.json` against `output_contract`, finite JSON, secret hygiene, abstract-only abstention caps, and verbatim quote grounding against `intake_bundle.json`.
- `scripts/render_markdown_report.py` — Renders `/app/output/appraisal_report.md` for second-reviewer audit.
- `tests/run_self_tests.py` — Offline self-test suite.

## Dependencies & Environment

- **Core**: Python 3.10+ standard library only (`sys.dont_write_bytecode = True`).
- **PDF parsing (optional runtime enhancement)**: Automatically detects `fitz` (`pymupdf`), `pypdf`, `PyPDF2`, `pdfplumber`, or `pdftotext` CLI if present in the Harbor container. When none can extract text (or a PDF is scanned), documents are honestly flagged as `unreadable_pdf` or `ocr_required_or_empty` and full-text checkpoints abstain with `证据不足`.

## Minimal Illustrative Usage

```bash
# 1. Ingest local case & pre-locate verbatim checkpoint candidates
python3 -B /skills/weekly-skill/scripts/intake_corpus.py \
  --case /input/case.json \
  --task /input/task.md \
  --input-dir /input \
  --out-dir /app/work

# 2. After refining /app/output/result.json, validate contract & quote grounding
python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --case /input/case.json \
  --result /app/output/result.json \
  --intake /app/work/intake_bundle.json

# 3. Optional Markdown report for human audit
python3 -B /skills/weekly-skill/scripts/render_markdown_report.py \
  --result /app/output/result.json \
  --out /app/output/appraisal_report.md
```

## Running Offline Self-Tests

```bash
python -B -X utf8 tests/run_self_tests.py
```

## Known Boundaries & Limitations

- Strictly offline and source-bound (`live_remote_coverage: false`): does not query live Crossref/PubMed/EuropePMC APIs or claim global novelty/latest-publication coverage.
- Does not replace formal peer review or clinical/policy decision-making; items rated `可能存在`, critical `证据不足`, or metadata conflicts are routed to `review_adjudication` for human confirmation.
