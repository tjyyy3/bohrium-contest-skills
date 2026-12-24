# Multi-document comparison & integration skill

## Quick start

```bash
python -B scripts/run_compare.py --input examples --output /tmp/compare-out
python -B scripts/selftest.py
```

The synthetic example has two short papers with a pollutant conflict and a
workorder with common fields. It is not an official case.

## Files

- `SKILL.md` — agent-facing workflow and output contract.
- `scripts/doc_core.py` — reading, field extraction, matrix and comparability.
- `scripts/run_compare.py` — CLI entry point.
- `scripts/sci_core.py` — output-contract/result builder shared by our skills.
- `examples/` — synthetic input and result shape only; no official answers.
- `requirements.txt` — optional PDF/DOCX readers (`pypdf`, `PyMuPDF`,
  `python-docx`). Note: `scripts/sci_core.py` imports `numpy`/`pandas` at the
  top level, so those two are hard dependencies (provided by the evaluation
  environment's scientific-python stack); text/markdown comparison itself uses
  only the standard library beyond that.

## Method

Values are only taken from structured fields or explicit `Label: value` lines
(including Markdown bold labels and tables), with a quote and page/paragraph
locator. Unreported fields and missing tokens (`NA`, `N/A`, `未报告`, etc.) stay
null. Pairwise comparability is reported for task, metric, units, material,
pollutant and budget. Conflicting dimensions make a pair `noncomparable`; missing
task alignment, missing metric/units, or fewer than three matching dimensions
makes it `insufficient_information`. Conclusion divergences are attributed to
observed condition/method/dataset differences or flagged as unattributed
contradictions. No pooling of unlike datasets/dyes is performed.

## Limitations

Scanned/image-only PDFs without OCR text cannot be read by this skill; they
produce warnings and unreported cells. Field extraction from free prose is
conservative and may miss values not written as labels; the skill reports them
as unreported rather than guessing. No network is used.
