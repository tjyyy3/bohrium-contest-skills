# Constrained Experimental Parameter Optimization Skill (`challenge-ec02b694`)

A self-contained, pure Python 3 stdlib Agent Skill for source-grounded **bounded experimental parameter optimization**, versioned candidate plan auditing, prospective resource/price/booking arithmetic verification, surrogate response modeling with LOOCV uncertainty, and infeasibility conflict diagnosis.

## Package Structure

- `SKILL.md` — Runtime Skill specification and mandatory 2-command workflow for Harbor (`/skills/weekly-skill`).
- `SUBMISSION.md` — Structured submission summary (`好任务`, `好作品`, `好效果`).
- `GITHUB_URL.txt` — Public GitHub repository link.
- `scripts/inspect_case.py` — Command 1: inspects `/input/` (JSON, Markdown, text, CSV/TSV, PDF via local extractors), extracts dynamic `output_contract`, and initializes `/app/work/case_manifest.json` + `/app/work/optimization_spec.json`.
- `scripts/core_optimizer.py` — Pure-stdlib mathematical engine (multi-source hard-bound intersection, safe AST coupled constraints & mutex checks, IIS conflict diagnosis, exact prospective cost/booking-block arithmetic, RBF-kernel & linear-ridge LOOCV surrogates, Pareto dominance, and 3-version candidate plan auditing/synthesis).
- `scripts/optimize_plan.py` — Command 2: runs `core_optimizer.py`, maps all dynamic `output_contract` keys, writes `/app/output/result.json` + `/app/output/optimization_plan.md`, and executes `validate_output.py`.
- `scripts/validate_output.py` — Deterministic verification gate (UTF-8 finiteness, dynamic contract check, independent constraint & arithmetic re-verification, epistemic honesty & placeholder checks).
- `templates/optimization_spec_schema.json` — JSON Schema reference for `optimization_spec.json`.
- `examples/example_case.json` & `examples/example_output.json` — Illustrative synthetic example input and pipeline-generated output (not a formal evaluation case).
- `tests/run_self_tests.py` — Offline self-test suite covering normal, edge, infeasible/IIS, missing-data, malformed, dynamic contract, and package-hygiene checks.

## Dependencies & Compatibility

- **Runtime**: Python 3.8+ standard library only (`sys.dont_write_bytecode = True`, zero external pip dependencies required).
- **Optional PDF Extraction**: Automatically uses `pdftotext`, `pypdf`, `PyPDF2`, `fitz` (PyMuPDF), or `pdfplumber` if installed in the execution container; reports explicit extraction status if unavailable and never fabricates PDF text.

## Running Offline Self-Tests

```bash
python -B -X utf8 tests/run_self_tests.py
```

## Minimal Example Invocation

```bash
python -B -X utf8 scripts/inspect_case.py --input-dir examples_in --work-dir work_tmp
python -B -X utf8 scripts/optimize_plan.py --spec work_tmp/optimization_spec.json --case-json examples_in/case.json --output-dir out_tmp
```
