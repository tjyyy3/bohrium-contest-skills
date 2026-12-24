---
name: paper-reproduction-and-method-verification
description: >
  Run and validate numerical methods from scientific research papers with strict
  parameter provenance, environment snapshotting, pre-declared tolerance
  comparison, discrepancy attribution, and honest missing-artifact boundaries.
  Audits paper claims, target metrics, code defaults, random seeds, and
  dependencies; executes candidate numerical implementations safely; classifies
  outcomes into exact, within_tolerance, divergent, or unreproducible; runs
  bounded determinism/sensitivity sanity checks; and preserves synthetic-trial vs
  original-author scope boundaries without fabricating missing runs or data.
  Use for Harbor paper-reproduction cases, method verification, and discrepancy
  audits.
license: MIT
---

# Paper Reproduction & Numerical Method Verification (`paper-reproduction-and-method-verification`)

Verify numerical methods from research papers end-to-end across **material/claim inventory (`找得齐`)**, **environment & parameter recovery (`跑得对`)**, **pre-declared tolerance comparison (`对得上`)**, and **evidence-backed discrepancy attribution (`讲得清`)**.

## Core Protocol (Non-Negotiable)

1. **Read Actual Inputs First**: Inspect `/input/case.json`, `/input/task.md`, candidate scripts (`.py`), data files, and PDFs directly. Never assume file contents or paper claims from filenames or domain labels.
2. **Claim & Metric Inventory with Locators**: Record every target claim/metric with its `target_value`, `source_locator` (section/page/table/equation), and a priori `abs_tol` / `rel_tol`. Missing targets or unreported tolerances must be explicitly flagged.
3. **Parameter Provenance & Conflict Audit**: Classify every parameter as `paper_explicit`, `inferred_from_code`, or `self_set`. Explicitly surface conflicts between `paper_value`, `appendix_value`, `code_default`, and each candidate's executed configuration.
4. **Environment & Artifact Dependency Audit**: Snapshot real Python version, OS/platform, CPU count, installed scientific package versions, determinism environment variables, and SHA-256 digests of code/data files. Register missing repositories, missing datasets, or unavailable dependencies in `missing_artifacts` — never silently skip them.
5. **Real Execution Only (Never Fabricate)**: Execute candidate numerical methods in isolated subprocesses with explicit seeds and timeouts. If code, data, or packages are missing or a candidate crashes / emits `NaN`/`Inf`, report `unreproducible` / `insufficient_evidence` honestly without inventing metrics.
6. **Four-Tier Discrepancy Taxonomy**:
   - `exact`: `|obs - target| <= 1e-12` (or exact discrete match).
   - `within_tolerance`: outside exact float equality, yet `|obs - target| <= abs_tol` or `|obs - target| / max(|target|, 1e-12) <= rel_tol`.
   - `divergent`: candidate executed cleanly with finite output, yet exceeds both `abs_tol` and `rel_tol`.
   - `unreproducible`: missing code/data, crashed/timed-out execution, non-finite output, or missing target value.
7. **Discrepancy Attribution & Sanity/Ablation Checks**: Link every non-`exact` item to concrete causes (`parameter_mismatch`, `environment_or_dependency_drift`, `implementation_or_numerical_difference`, `data_or_split_difference`, `insufficient_evidence_in_paper`, `missing_code_or_data`) and run bounded sanity checks (same-seed repeatability, alternate-seed sensitivity, cross-candidate parameter diff).
8. **Scope Honesty**: Organizer synthetic trials compare candidate implementations inside a controlled verification harness — never claim `full_original_reproduction_claimed: true` when `trial_scope == "synthetic_proxy"` or when `missing_artifacts` is non-empty.

## Harbor & Offline CLI Workflow

All scripts use Python standard library only (`python -B -X utf8`). Assume the skill root is `/skills/weekly-skill` in Harbor (or the package root locally).

### Step 1: Inspect Input Case & Contract

```bash
python -B -X utf8 scripts/inspect_case.py --input-dir /input --out /app/work/inspection.json
```

- Reads `/input/case.json` and `/input/task.md`, resolves `case_id` and `output_contract`, hashes all files under `/input`, inspects `.py` candidate scripts via AST, and probes offline PDF text extraction (`pdftotext`, `pymupdf`, `pypdf`).

### Step 2: Extract Claims, Parameter Provenance & Missing Artifacts

```bash
python -B -X utf8 scripts/extract_claims.py --input-dir /input --out /app/work/claims_and_params.json
```

- Extracts `claims`, pre-declared tolerances, `parameters` (`paper_explicit` / `inferred_from_code` / `self_set`), `parameter_conflicts`, `artifact_inventory`, `missing_artifacts`, and `trial_scope`.

### Step 3: Capture Runtime Environment Snapshot

```bash
python -B -X utf8 scripts/check_environment.py --input-dir /input --out /app/work/env_snapshot.json
```

- Records actual Python/OS/CPU/package versions, determinism env vars, input SHA-256 digests, and compares them against `environment_requirements`.

### Step 4: Execute Candidate Numerical Methods & Sanity Checks

```bash
python -B -X utf8 scripts/run_candidates.py --input-dir /input --out /app/work/candidate_runs.json
```

- Executes each candidate method (supports explicit `candidates` in `case.json` or auto-discovered `.py` scripts), parses finite numeric metrics, and runs bounded repeatability & parameter-diff sanity checks.

### Step 5: Compare Metrics, Attribute Discrepancies & Emit Deliverables

```bash
python -B -X utf8 scripts/compare_reproduction.py \
  --input-dir /input \
  --claims /app/work/claims_and_params.json \
  --env /app/work/env_snapshot.json \
  --runs /app/work/candidate_runs.json \
  --out-dir /app/output
```

*(Or omit `--claims`/`--env`/`--runs` to run steps 2–5 in one call via `--input-dir` and `--out-dir`.)*

- Writes `/app/output/result.json`, `/app/output/reproducibility_report.md`, and every file declared in `case.json`'s `output_contract`.

### Step 6: Validate Output Contract & Epistemic Hygiene

```bash
python -B -X utf8 scripts/validate_output.py --out-dir /app/output --case /input/case.json
```

- Verifies `case_id` match, valid `status` (`complete | partial | insufficient_evidence | failed`) and `verdict` (`reproducible | partially_reproducible | not_reproducible | insufficient_evidence | failed`), all `output_contract` deliverables present and non-empty, finite JSON floats (`allow_nan=False`), zero forbidden placeholders, consistency between `candidate_runs` and `metric_comparisons`, and anti-overclaiming under `synthetic_proxy` or `missing_artifacts`.

## Input & Output Schemas

### Input `case.json`

- `case_id` (string), `title`, `paper_ref`, `trial_scope` (`synthetic_proxy | author_original | partial_subset | unspecified`)
- `tolerances`: `{"abs_tol": float, "rel_tol": float}`
- `environment_requirements`: `{"python_version": str, "packages": dict|list, "hardware": str, "seed": int}`
- `claims`: list or mapping of `{claim_id, metric_name, target_value, abs_tol, rel_tol, tolerance_source, source_locator}`
- `parameters`: list or mapping of `{name, paper_value, appendix_value, code_default, provenance_category, source_locator}`
- `artifacts`: list or mapping of declared `{artifact_id, kind, local_path, source_ref, license, status}`
- `candidates`: list or mapping of `{candidate_id, label, script_path, dataset_path, source_origin, seed, params, args, pass_seed_flag, pass_out_flag}`
- `output_contract`: optional mapping or list declaring required deliverable files.

### Output `/app/output/result.json`

- `case_id`, `status`, `verdict`, `candidate_verdicts`, `summary`
- `claim_inventory`, `parameter_audit` (`parameters`, `conflicts`), `environment_audit`, `artifact_inventory`
- `candidate_runs`, `metric_comparisons`, `candidate_pairwise_comparisons`, `discrepancy_attributions`, `ablation_and_sanity_checks`
- `sources`, `uncertainty` (`full_original_reproduction_claimed`, `trial_scope`, `missing_artifacts`, `cannot_determine_items`, `scope_boundaries`), `change_records`, `output_contract`, `delivered_files`

## Error & Edge-Case Handling

- **Missing code/data/dependencies**: Candidate run is marked `missing_artifact`, comparisons become `unreproducible`, missing items appear in `uncertainty.missing_artifacts` and `uncertainty.cannot_determine_items`, and `verdict` downgrades to `insufficient_evidence` or `partially_reproducible`.
- **Malformed JSON or non-finite inputs**: `compare_reproduction.py` catches errors, emits an honest `status: "failed"`, `verdict: "failed"` `result.json` with diagnostics, and exits `1`.
- **Empty case (`{}`)**: Emits `status: "insufficient_evidence"`, `verdict: "insufficient_evidence"`, zero fabricated claims or runs.
- **PDF extraction unavailable**: `inspect_case.py` reports `status: "extraction_unavailable"` rather than guessing PDF content.

## Illustrative Minimal Example (Offline)

See `examples/sample_case/` and `examples/sample_output_result.json` (illustrative synthetic example, not a formal evaluation result):

```bash
python -B -X utf8 scripts/compare_reproduction.py \
  --input-dir examples/sample_case \
  --out-dir /tmp/repro_demo
python -B -X utf8 scripts/validate_output.py \
  --out-dir /tmp/repro_demo \
  --case examples/sample_case/case.json
```

For protocol details and Harbor runtime conventions, see `references/reproducibility_protocol.md` and `references/harbor_runtime_contract.md`.
