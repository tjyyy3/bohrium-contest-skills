# Six-Pillar Methods & Experiments Checklist

Use this checklist after running `intake_extract.py` to ensure every deliverable is **complete (写得全)**, **accurate (写得准)**, **reproducible (做得着)**, and **defensible (说得住)**. Omit a pillar only if `task.md` explicitly scopes the deliverable to a subset, and still record the scope boundary in `result.json`.

## 1. Method Steps (方法步骤)
- Organize scattered logs/notes/code into an ordered, executable sequence (Step 1, Step 2, ...).
- For every step, state four items where supported by materials:
  1. **Input** (artifact, data subset, sample state)
  2. **Operation** (exact transformation, algorithm, assay, or command)
  3. **Output** (intermediate artifact, metric, or state)
  4. **Decision / Stop Criterion** (early stopping, convergence tolerance, QC pass/fail threshold)
- Do not compress multi-stage procedures (e.g., preprocessing + training + calibration) into one vague sentence.

## 2. Experimental Setup (实验设置)
- Explicitly separate **Training / Fitting**, **Validation / Model Selection**, and **Testing / Final Evaluation** (or **Preparation / Execution / Measurement** in non-ML domains). Never let conditions bleed across phases (条件串台).
- Record:
  - **Hardware / Instruments**: GPU/CPU model and count, RAM, precision (FP16/BF16/FP32), or lab instrument model/calibration.
  - **Software / Environment**: OS, language runtime, key library versions, container/environment lockfile.
  - **Stochasticity Controls**: exact random seeds (or seed list), number of independent repeats/replicates, determinism flags.

## 3. Parameters & Provenance (参数与来源)
- Build a unified parameter table containing: `Parameter`, `Value`, `Unit`, `Scope / Target`, `Source (file:line or key)`, and `Status (Verified / Conflict / TO_CONFIRM)`.
- Align **every** numerical value across three places: **Raw Source Material <-> Parameter Table <-> Prose Draft**.
- Never invent a plausible default to make prose read smoothly. If a parameter is absent from all materials, write `[TO_CONFIRM: <parameter>]` and log it in `author_confirmations`.
- When two sources disagree (e.g., `config.yaml` vs. `train.log` vs. `draft.md`), report **both** values with exact anchors, distinguish intended configuration from actual runtime record if observable, and flag the conflict for author confirmation rather than silently choosing one.

## 4. Datasets & Splits (数据集与划分)
- Specify: dataset name, exact version / release date / commit / accession ID, total and per-subset sizes, filtering/preprocessing rules, split ratios and splitting strategy (random, stratified, group-aware, temporal, k-fold), split seed, and exact role of each subset.
- Check for leakage risks (e.g., fitting scalers/imputers before splitting, overlapping patient/molecule/time IDs across train and test). If split rules or versions are unspecified, mark `[TO_CONFIRM]`.

## 5. Baselines & Controlled Comparisons (对照实验)
- Name every baseline/control with its exact version, source implementation, and hyperparameter/tuning policy.
- Check **fairness / budget parity**: same dataset version and splits? same compute/tuning/sample budget? same preprocessing and hardware? Explicitly state any asymmetry observed in materials (or mark parity as `[TO_CONFIRM]` if unrecorded).
- Specify exact evaluation metrics (including averaging scheme such as macro vs. micro F1, threshold selection rule) and statistical reporting (mean ± SD, median/IQR, CI, significance test, multiple-comparison correction, repeat count $n$).

## 6. Reproducibility & Limitations (可复现性与限制条件)
- Provide a concrete **Reproducibility Checklist**: repository/code commit or version, environment specification, exact execution commands (or script entry points), data acquisition/access path, and seed/repeat configuration.
- Write **Limitations** anchored to concrete failure modes, observed log anomalies (e.g., OOM, divergence, class imbalance, sensor drift, small sample subgroup), and explicit applicability boundaries.
- **Reject generic boilerplate** such as "future work will further improve performance" or "larger datasets are needed" unless tied to a specific mechanism and observable boundary in the study.

## Eight Common Failure Modes to Avoid
1. **Smooth-prose fabrication**: silently filling in `AdamW`, `lr=1e-4`, `80/10/10`, or `3 seeds` when absent from files.
2. **Silent conflict resolution**: picking `config.yaml` over `train.log` (or vice versa) without reporting the mismatch.
3. **Label-driven hallucination**: trusting a mislabeled topic tag in `case.json` instead of reading the actual files/PDFs.
4. **Phase conflation (条件串台)**: mixing train batch size / augmentation / metric threshold with validation or test evaluation.
5. **Versionless datasets/baselines**: naming "ImageNet" or "Baseline-A" without version, preprocessing, or budget parity.
6. **Table-prose drift**: updating a number in the table but leaving an outdated number from the original draft in prose.
7. **Unverified citations/anchors**: citing a filename or line number that does not exist in `/input`.
8. **Empty limitation clichés**: writing non-falsifiable boilerplate instead of concrete failure scenarios and scope limits.
