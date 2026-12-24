# Experimental Protocol Design & Review Checklist

Use this checklist before finalizing any experimental plan (`result.json` or human-readable protocol).

## 1. Hypotheses & Variables
- [ ] Every research objective is decomposed into at least one falsifiable hypothesis ($H_1$) and explicit null ($H_0$).
- [ ] Independent variables (IV), dependent variables (DV), controlled variables, and confounders are separated.
- [ ] Every variable has an **operational definition**, **measurement method**, **unit**, and **expected range / precision** (not just a bare name).

## 2. Controls & Statistical Design
- [ ] Controls match the hypothesis (blank/vehicle, negative, positive/reference benchmark, or gradient as appropriate).
- [ ] Every control explicitly states **which confounder or failure mode it rules out** and its expected readout window.
- [ ] Replicates ($n$) distinguish biological/independent runs from technical repeats.
- [ ] Randomization / run-order blocking (e.g., Latin square or randomized block) and blinding (if applicable) are specified to prevent drift/batch bias.
- [ ] Statistical power / minimum detectable effect (MDE) is computed with real arithmetic, not guessed.

## 3. Equipment, Materials & Finite Parameter Domains
- [ ] Every step binds to specific equipment (`model`, `operating_range`, `calibration_status`) and materials (`spec`, `purity/grade`, `replaceable` vs `non_replaceable`).
- [ ] Every critical parameter defines `value`, `unit`, `domain_type` (discrete vs continuous), `allowed_range`, `out_of_range_action`, and `source_basis`.
- [ ] No parameter exceeds equipment limits, reagent stability limits, or safety thresholds.

## 4. Schedule & Budget Arithmetic
- [ ] Step durations, dependencies, and resource-exclusive bottlenecks yield an exact critical-path calendar time and total machine hours.
- [ ] Sample/run counts include experimental conditions + all controls + QC/calibration runs.
- [ ] Itemized cost (`equipment_cost + material_cost + fixed_setup_cost`) equals `total_estimated_cost` exactly and is checked against the budget cap.

## 5. Risks, Stop-Loss & Versioned Trade-offs
- [ ] At least 3–5 concrete failure modes (e.g., no signal, contamination/drift, low reproducibility, insufficient sample, slot/reagent unavailability) have quantitative triggers, stop-loss thresholds, and fallback paths.
- [ ] When constraints tighten (budget cut, slot loss, reagent stockout), version deltas (`change_records`) state exact parameter/sample changes, rationale, and **impact on conclusion scope**.

## 6. Epistemic Honesty & Confirmations
- [ ] Missing parameters, unverified assumptions, and prospective pricing/booking assumptions are explicitly listed under `uncertainty` and `confirmations_required`.
- [ ] Planning estimates are never presented as executed lab measurements, binding vendor quotes, or official EHS/IRB approvals.
