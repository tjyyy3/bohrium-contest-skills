# Faithful Academic Rewrite (`ai-e194e609`)

A self-contained, offline-verifiable Skill for **fidelity-preserving scientific manuscript rewriting**: removing AI-style boilerplate, empty hype, and mechanical phrasing from flagged passages (`E01`–`E08` / `E09`) while safeguarding facts, research status, numbers, citation placement, causal calibration, and read-only scope locks.

## Directory Layout

- `SKILL.md`: Agent entry instructions and end-to-end rewriting protocol.
- `SUBMISSION.md`: Challenge submission summary (`好任务` / `好作品` / `好效果`).
- `README.md`: Standalone usage, configuration, and troubleshooting guide.
- `config/rewrite_rules.json`: Bilingual (`zh`/`en`) AI-pattern rules, genre profiles, and protection-anchor definitions.
- `references/output-contract.md`: Required `/app/output/result.json` envelope and checklist contract.
- `references/fidelity-redlines-and-tactics.md`: The six fatal fidelity errors and structural rewriting tactics.
- `scripts/common.py`: UTF-8 I/O, SHA-256 hashing, rule loading, numeric/citation/sentence extraction.
- `scripts/docx_extract.py`: Pure-stdlib `.docx` (paragraphs, tables, yellow highlights, `word/comments.xml`) and `input.json` extractor.
- `scripts/ai_pattern_detector.py`: AI-feature detector, repetition classifier, and protection-anchor extractor.
- `scripts/fidelity_auditor.py`: Deterministic diff auditor generating per-passage `fidelity_checklist` and unified `result.json`.
- `scripts/validate_output.py`: Strict output contract and package-hygiene validator.
- `scripts/run_pipeline.py`: Unified CLI (`extract`, `diagnose`, `audit`, `validate`).
- `examples/`: Synthetic bilingual example inputs and audited reference output.
- `tests/run_self_tests.py`: Offline verification suite (including generated OOXML `.docx` fixtures in temporary directories).

## Quick Start

Requires Python 3.9+ standard library only. Always invoke Python with `-B -X utf8`:

```bash
python -B -X utf8 scripts/run_pipeline.py extract --input examples/sample_case_zh.json --out _tmp_ext.json
python -B -X utf8 scripts/run_pipeline.py diagnose --extracted _tmp_ext.json --genre empirical_research --no-op-ids E01 --out _tmp_diag.json
python -B -X utf8 scripts/run_pipeline.py audit --extracted _tmp_ext.json --rewrites examples/sample_rewrites_zh.json --expected-targets E01,E02,E03 --out _tmp_res.json
python -B -X utf8 scripts/run_pipeline.py validate --result _tmp_res.json --case-id DEMO-ZH --expected-targets E01,E02,E03
```

## Run Self-Tests & Package Hygiene Audit

```bash
python -B -X utf8 tests/run_self_tests.py
python -B -X utf8 scripts/validate_output.py --check-package .
```

## Troubleshooting & Limitations

- **Missing `.docx` material**: If `input.json` points to a `.docx` file not present on disk, `extract` sets `extraction_status = "missing_material"`, and `audit` forces `status = "unable_to_determine"` instead of fabricating text.
- **Scope protection**: Deterministic checks rely on SHA-256 comparison of `readonly_context` blocks and anchor extraction for numbers, citations, and explicit markers. Subtle semantic shifts that avoid explicit marker words still require LLM/human sentence-by-sentence review.
- **Package hygiene**: Never place `.docx`, `.pdf`, `.png`, `.pyc`, `__pycache__`, or credentials inside the Skill package directory.
