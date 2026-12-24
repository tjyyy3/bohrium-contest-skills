# Contradiction Resolution & Research Gap Grounding Guide

## 1. Handling Conflicting Conclusions

When two or more sources report opposing directions, incompatible effect magnitudes, or conflicting feasibility claims on the same `(sq_id, comparison_axis / metric)`:

1. **Never pick one side silently** and **never dismiss with generic boilerplate** (`"results are mixed"` or `"尚存争议"`).
2. **Preserve both positions** in `conflicts[]` with exact `source_id`s, `evidence_ids`, and reported values/directions.
3. **Perform explicit Condition Analysis**:
   - Check sample/system differences (composition, doping, patient cohort, dataset scale).
   - Check protocol/instrument differences (stack pressure, cycling rate, temperature, measurement baseline, blinding/randomization).
   - Check endpoint/metric definitions (initial vs steady-state, nominal vs effective, relative vs absolute).
4. **Assign Conflict Resolution Type**:
   - `condition_explained`: Divergence maps cleanly to distinct experimental/contextual regimes (`scope_boundary` explicitly states when each holds).
   - `methodological_confound`: Divergence stems from bias, missing controls, or measurement artifact.
   - `unresolved_genuine_conflict`: Conditions appear comparable yet results still diverge — mark `cannot_determine` for the contested claim and specify what controlled experiment would settle it.

## 2. Grounding Research Gaps (No Boilerplate)

Generic claims like `"more research is needed"` or `"future studies should use larger samples"` fail verification. Every entry in `uncertainty_and_gaps.retrieval_gaps` or `cannot_determine` MUST specify:
- **Which sub-question (`sq_id`)** or comparison cell is under-covered or empty.
- **Why it is a gap**:
  - `corpus_absence`: Screening ran with explicit query/rules and retrieved 0 qualifying studies.
  - `protocol_non_comparability`: Studies exist but used incompatible baselines/metrics, preventing direct comparison.
  - `unmeasured_regime`: Observed studies cover only a narrow parameter range (e.g., low temperature or short duration), leaving the target regime untested.
  - `source_degradation`: Relevant source PDF/scan was unreadable or truncated (`[UNREADABLE_PDF]`, `[SOURCE_TRUNCATED]`).
- **Impact on RQ**: Which conclusion is bounded or downgraded to `partially_answered` / `cannot_determine` because of this gap.
