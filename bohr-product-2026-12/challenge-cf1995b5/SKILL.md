---
name: experimental-plan-generator-optimizer
description: Generate, compare, optimize, and verify source-grounded experimental plans (实验方案生成与优化). Use whenever a task requires turning research objectives into testable hypotheses, operationalized variables, confounder-matched controls, finite-domain parameters, critical-path schedules, itemized budgets, statistical power/replicate trade-offs, failure-mode stop-loss plans, 3 versioned candidate plans, or Harbor /input/case.json execution under prospective resource/booking/price contracts.
---

# Experimental Plan Generator & Optimizer (`challenge-cf1995b5`)

## Purpose & Scope Boundaries

This Skill converts research objectives, scientific source materials, and prospective resource/booking/pricing contracts into **schedulable, auditable, executable experimental protocols** with explicit verification and 3 versioned candidate plans (`v1` full reference, `v2` resource-optimized, `v3` minimal contingency).

**In-scope:**
- Hypothesis formulation ($H_1$ / $H_0$ + quantitative decision rule) and operationalized variable definitions.
- Multi-arm control design (blank, vehicle/sham, negative, positive/benchmark, gradient) mapped explicitly to confounders ruled out.
- Finite parameter domain validation, equipment/safety bound checks, and out-of-range disposition rules.
- Real-arithmetic DAG critical-path scheduling (respecting exclusive-instrument contention and booking blocks) and itemized budgeting.
- Statistical power, degrees of freedom, and Minimum Detectable Effect (MDE) trade-off optimization across 3 versioned candidate plans with explicit `change_records` explaining conclusion-scope impact.
- Structured failure modes, observable triggers, stop-loss thresholds, fallback paths, and mandatory confirmation items.

**Out-of-scope (do not claim or replace):**
- Literature survey synthesis, downstream empirical data analysis/modeling, or manuscript drafting.
- Authoritative EHS, biosafety, or IRB/IACUC approvals, binding commercial vendor quotes, or claims of executed experimental results. Planning scenarios are **prospective estimates only**.

---

## Harbor Runtime Execution Protocol

When invoked inside Harbor (`/skills/weekly-skill`):

1. **Inspect actual inputs first (never assume from filenames or domain labels):**
   - Read `/input/case.json` and `/input/task.md` completely.
   - List and read all accompanying source files in `/input/` (PDFs via `pdftotext`/Python extraction, CSV/JSON/Markdown directly).
   - Extract the exact `case_id` and `output_contract` (required keys, schema types, candidate count, numeric/precision rules).

2. **Extract facts & prospective contracts into `/app/work/normalized_case.json`:**
   - Ground every parameter range, equipment spec, rate, booking window, and material price in the actual `/input/` files, recording exact `sources` (`source_id`, `location`, `claim_supported`).
   - **Never fabricate missing specs, prices, or literature values.** Any missing parameter or unverified assumption must be recorded in `missing_parameters` / `unverified_assumptions` and reflected honestly in `status` (`partial` or `infeasible` rather than `complete` if blocking).

3. **Compute verified 3-version candidate plans offline:**
   - Run the bundled stdlib-only CLI (zero external network/packages needed):
     ```bash
     python -B -X utf8 /skills/weekly-skill/scripts/cli.py optimize \
       --spec /app/work/normalized_case.json \
       --case /input/case.json \
       --out /app/work/draft_result.json
     ```
   - Use `power` subcommand whenever you need standalone power / required-$n$ / MDE exploration:
     ```bash
     python -B -X utf8 /skills/weekly-skill/scripts/cli.py power \
       --design one_way_anova --groups 4 --effect-size 0.85 --alpha 0.05 --target-power 0.80
     ```

4. **Enrich domain semantics & verify contract compliance:**
   - Ensure every hypothesis, variable, control, step, parameter, risk, and confirmation item in `draft_result.json` contains concrete domain-specific details from `/input/` (no generic textbook placeholders).
   - Ensure `/app/output/result.json` includes **all** fields demanded by `/input/case.json`'s `output_contract` alongside `case_id`, `status`, `epistemic_notice`, `experimental_plan`, `candidate_plans` (3 versioned plans), `basis_and_risks`, `confirmations_required`, `sources`, `uncertainty`, `change_records`, and `validation_summary`.
   - Save `/app/output/result.json` early and run final validation before finishing:
     ```bash
     python -B -X utf8 /skills/weekly-skill/scripts/cli.py validate \
       --result /app/output/result.json \
       --case /input/case.json
     ```

---

## Six-Element Design Standards

1. **Hypotheses & Variables**: Every variable must specify `role` (`independent`, `dependent`, `controlled`, `confounder`), `operational_definition`, `measurement_method`, `unit`, and `levels_or_range` (plus `confounder_mitigation` for confounders).
2. **Controls**: Never rely solely on a blank control when assay/instrument failure or vehicle effects are possible. Explicitly state `confounder_ruled_out`, `expected_readout`, and `n_runs` for every control.
3. **Equipment & Materials**: Bind each step (`step_id`) to concrete `equipment_ids` and `material_ids`, specifying `operating_range`, `replaceable` vs `non_replaceable_reason`, and approved substitutes when available.
4. **Time & Cost Arithmetic**: Respect DAG `depends_on`, exclusive-instrument serialization, `setup_overhead_hours`, `min_booking_block_hours`, `available_hours`, and exact itemized material pricing (`per_run`, `per_condition`, `per_batch`, `fixed`, `pack_size`).
5. **Finite Parameter Domains & Safety**: Check every parameter against `allowed_range_or_values`, `equipment_limit`, and `safety_limit`. Any safety excursion makes that candidate **unsafe & infeasible** — never silently pass an unsafe setting.
6. **Risks, Revision & Confirmations**: Provide quantitative `observable_trigger`, `stop_loss_threshold`, and `fallback_path` for failure modes. Document every trade-off between `v1`, `v2`, and `v3` in `change_records` with explicit `impact_on_conclusion_scope`.

---

## Bundled Resources

- [schemas/plan_schema.json](schemas/plan_schema.json): Canonical JSON schema for Skill results.
- [scripts/stats_power.py](scripts/stats_power.py): Stdlib-only power, sample-size, and MDE calculator (`two_sample_t`, `paired_t`, `one_way_anova`, `two_proportion`).
- [scripts/protocol_optimizer.py](scripts/protocol_optimizer.py): Finite-domain evaluator, DAG + exclusive-equipment scheduler, itemized budget calculator, and 3-version optimizer.
- [scripts/constraint_checker.py](scripts/constraint_checker.py): Independent arithmetic, control-coverage, statistical, and safety checker.
- [scripts/contract_validator.py](scripts/contract_validator.py): Canonical & dynamic `output_contract` validator, finiteness/placeholder scanner, and package hygiene auditor.
- [scripts/cli.py](scripts/cli.py): Unified CLI (`power`, `optimize`, `check`, `validate`, `package-audit`).
- [templates/](templates/): Reusable protocol checklist, parameter matrix CSV, and risk register template.
- [examples/](examples/): Two illustrative scenarios + demo runner (clearly labeled as illustrative examples, not official test cases).
