# Experiment feasibility review

Minimal runnable Skill package (synthetic example only).

Requires `numpy` and `pandas` (imported at the top of `scripts/sci_core.py`;
provided by the evaluation environment's scientific-python stack; see
`requirements.txt`). Optional PDF/Excel readers (`pypdf`, `openpyxl`) are used
only when installed.

## Run
```bash
python -B scripts/run_feasibility.py --input /input --output /app/output
# local example
python -B scripts/run_feasibility.py --input examples --output examples/out
```

## Outputs
- `result.json` — contract fields + seven-category findings, evidence, gaps, confirmation items.
- `review_matrix.csv` / `review_matrix.json` / `review.md` — human-reviewable matrix.

## Inputs
Read `/input/case.json`, `/input/task.md`, and all supplied material files. Never treat an unstated condition as met. The synthetic example in `examples/` uses a made-up plan and inventory; it is not an official case.

## Checks
`python -B scripts/selftest.py` runs good, missing-category, TBD, bad-JSON, and empty-input fixtures. This is an internal test, not a benchmark score.
