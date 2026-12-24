# Experiment feasibility review

Minimal runnable Skill package (synthetic example only).

Requires `numpy` and `pandas` (imported at the top of `scripts/sci_core.py`;
provided by the evaluation environment's scientific-python stack; see
`requirements.txt`). Optional PDF/Excel readers (`pypdf`, `openpyxl`) are used
only when installed.

## Run
```bash
python -B scripts/run_feasibility.py --input /input --output /app/output
# local example (write to a temporary directory outside the Skill package)
python -B scripts/run_feasibility.py --input examples --output /tmp/feasibility-out
```

## Outputs
- `result.json` — contract fields + seven-category findings, versioned reviews/comparison, 4-state resource check, time/cost/parameter arithmetic, ethics/safety status, evidence, gaps, confirmation items, and post-write `validation`.
- `review_matrix.csv` / `review_matrix.json` / `review.md` — human-reviewable matrix and comparison summary.

## Inputs
Read `/input/case.json`, `/input/task.md`, and all supplied material files. Never treat an unstated or pending condition as met, and never claim planning scenarios as actual live lab capacities, vendor quotes, or granted approvals. The synthetic example in `examples/` uses a made-up plan and inventory; it is not an official case.

## Checks
`python -B -X utf8 scripts/selftest.py` runs complete, missing-category, TBD, malformed-JSON, empty-input, 3-versioned-plan, finite-parameter-domain, time-contradiction, and unreadable-image fixtures. This is an internal test, not a benchmark score.
