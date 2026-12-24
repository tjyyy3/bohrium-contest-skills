# Paper Reproduction & Numerical Method Verification Protocol

## 1. Seven-Stage Reproduction Pipeline

1. **Material & Claim Inventory (`找得齐`)**:
   - Inventory every claimed result, table/figure target metric, equation, code repository/script, dataset, license, and dependency.
   - Bind each claim to a `source_locator` (paper page, section, table, figure, equation, or file path + line number).
   - Explicitly register missing code, missing data, or unreported parameters in `missing_artifacts` rather than silently skipping them.
2. **Environment & Provenance Snapshot (`环境快照`)**:
   - Record real Python executable/version, OS/platform, CPU architecture, installed package versions (`numpy`, `scipy`, `pandas`, `scikit-learn`, `torch`, etc.), determinism environment variables (`PYTHONHASHSEED`, thread counts), and SHA-256 digests of every input code/data file.
   - Compare against paper-declared hardware, driver, and package versions; flag mismatches with severity (`info`, `warning`, `blocker`).
3. **Parameter Recovery & Conflict Audit (`跑得对`)**:
   - Align parameters across `paper_text`, `appendix`, `code_default`, and `runtime_override`.
   - Classify each parameter's provenance strictly:
     - `paper_explicit`: explicitly stated in paper body, table, or appendix.
     - `inferred_from_code`: absent or ambiguous in paper; inferred from repository code/config.
     - `self_set`: chosen by the verifier or execution harness without explicit paper/author specification.
   - Flag conflicts whenever `paper_value` disagrees with `appendix_value`, `code_default`, or candidate runtime parameters.
4. **Controlled Candidate Execution (`双候选实跑`)**:
   - Execute each candidate numerical method in an isolated subprocess with deterministic timeout, explicit seed, and captured stdout/stderr/metrics.
   - Never fabricate metrics when a script, dataset, or required dependency is missing or crashes.
   - Record exact CLI command, wall time, exit code, effective parameters, and SHA-256 of executed script.
5. **Pre-Declared Tolerance Comparison (`对得上`)**:
   - Compare observed candidate metrics against paper targets using **a priori** tolerances (`abs_tol`, `rel_tol`, or reported `± std`).
   - Classify every comparison using the 4-tier Discrepancy Taxonomy:
     - `exact`: `|obs - target| <= 1e-12` (or exact discrete match).
     - `within_tolerance`: outside exact equality, yet `|obs - target| <= abs_tol` or `|obs - target| / max(|target|, 1e-12) <= rel_tol`.
     - `divergent`: candidate executed cleanly with finite output, yet exceeds both `abs_tol` and `rel_tol` (or flips sign/direction).
     - `unreproducible`: missing code/data, crashed run, non-finite output (`NaN`/`Inf`), or missing paper target reference.
6. **Discrepancy Attribution & Sanity/Ablation Checks (`讲得清`)**:
   - Attribute every non-`exact` observation to concrete evidence-backed root causes:
     - `parameter_mismatch`
     - `environment_or_dependency_drift`
     - `implementation_or_numerical_difference`
     - `data_or_split_difference`
     - `insufficient_evidence_in_paper`
     - `missing_code_or_data`
   - Run bounded sanity & ablation checks (seed repeatability, parameter-alignment cross-check between candidates) when candidates are runnable.
7. **Graded Reproducibility Verdict & Scope Boundaries**:
   - `reproducible`: paper-aligned candidate(s) run cleanly and meet all verifiable targets within pre-declared tolerances.
   - `partially_reproducible`: some claims/candidates pass while others diverge or lack full upstream artifacts/data.
   - `not_reproducible`: paper-aligned candidate executes validly yet diverges beyond tolerance on core claims.
   - `insufficient_evidence`: missing code/data/target prevents verification.
   - `failed`: malformed input JSON or unrecoverable contract error.
   - **Scope Cap**: When running on organizer synthetic trials rather than full original author datasets/repos, always set `full_original_reproduction_claimed: false` and state the exact trial boundary.
