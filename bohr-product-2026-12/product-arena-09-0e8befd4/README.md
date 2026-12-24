# Nanopublication Evidence-Grounding Skill (`nanopub-evidence-grounder`)

An offline, Python 3 standard-library-first Agent Skill for scientific literature reading, atomic assertion decomposition, verbatim evidence binding, bibliographic provenance isolation, and deterministic quality auditing under Harbor (`DeepSeek Harness`) and local CLI workflows.

## Package Structure

- `SKILL.md`: Agent execution contract and 2-command workflow (`prepare_case.py` -> semantic authoring -> `build_nanopubs.py`).
- `SUBMISSION.md`: Challenge submission summary (`好任务`, `好作品`, `好效果`).
- `GITHUB_URL.txt`: Public GitHub repository path.
- `scripts/common.py`: Shared UTF-8 JSON I/O, finiteness assertions, dynamic `output_contract` parser, and predicate normalization helpers.
- `scripts/prepare_case.py`: Schema-agnostic input discovery (`case.json`, `task.md`, `.pdf`, `.json`, `.md`, `.txt`, `.csv`, `.html`), multi-backend PDF cascade (`fitz` -> `pdftotext` -> `pypdf` -> stdlib stream fallback) with scanned/encrypted/garble detection, isolated per-source metadata, and candidate cue mining.
- `scripts/build_nanopubs.py`: Normalizes draft nanopublications, verifies verbatim quotes with unit-recovery fallback, audits atomicity, minimal sufficiency, numeric consistency, polarity, citation attribution, and cross-claim conflicts, and emits `/app/output/result.json`, `nanopublications.json`, `audit_report.md`, and `validation_report.json`.
- `scripts/validate_output.py`: Standalone validator enforcing `case_id`, all dynamic `output_contract` keys, finiteness (`NaN`/`Infinity` ban), placeholder bans, and provenance-status consistency.
- `references/relation_vocabulary.json`: Controlled scientific predicate taxonomy with aliases, polarities, opposites, and atomicity thresholds.
- `references/nanopub_schema.json`: Formal field dictionary for Nanopublication objects and result envelopes.
- `references/benchmark_assertions_sample.json`: Reusable synthetic 20-assertion reference pattern set (`is_example: true`).
- `tests/run_self_tests.py`: Comprehensive offline verification suite.

## Quick Verification

```bash
python -B -X utf8 tests/run_self_tests.py
```

## Runtime Dependencies & Limits

- **Core**: Python 3.10+ standard library only (zero network access required).
- **Optional PDF/OCR backends**: Uses `PyMuPDF (fitz)`, `pdftotext`, `pypdf`/`PyPDF2`, or `tesseract` automatically if installed in the evaluation image, falling back cleanly to a pure-stdlib PDF stream extractor when absent.
- **Known limits**: Scanned PDFs without an installed OCR binary (`tesseract`) or complex image-only figures without captions are flagged honestly in `uncertainty` for visual takeover rather than guessed.
