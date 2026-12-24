---
name: constrained-experimental-parameter-optimization
description: Source-grounded constrained experimental parameter optimization, 3-version candidate plan auditing, prospective resource/price/booking arithmetic verification, LOOCV surrogate uncertainty modeling, and infeasibility conflict diagnosis for Harbor scientific planning cases.
---

# Constrained Experimental Parameter Optimization

Use this skill whenever asked to design, audit, compare, or optimize experimental parameter plans under explicit equipment ranges, material/safety limits, coupled constraints, historical measurements, and prospective resource/price/booking contracts.

## Runtime Contract & File Layout

- **Skill root**: `/skills/weekly-skill`
- **Read-only inputs**: `/input/case.json`, `/input/task.md`, and any attached scientific sources (PDFs, CSVs, Markdown, JSON, specs) under `/input/`
- **Working directory**: `/app/work` (`case_manifest.json`, `extracted_sources/`, `optimization_spec.json`)
- **Final deliverables**: `/app/output/result.json` (must satisfy `case_id` and every dynamic `output_contract` field) and `/app/output/optimization_plan.md`

## Mandatory 3-Step Execution Workflow

Execute **every** step in order. Do not skip scripts, do not do manual mental arithmetic for costs/booking/constraints, and do not guess source content from filenames or labels.

### Step 1 — Inspect All Inputs & Extract Sources (Command 1)

Run:

```bash
python3 -B /skills/weekly-skill/scripts/inspect_case.py \
  --input-dir /input \
  --work-dir /app/work
```

This command inventories `/input/`, extracts text from `.md`/`.txt`/`.json`/`.csv` and `.pdf` files into `/app/work/extracted_sources/`, parses the dynamic `output_contract` in `/input/case.json`, and creates `/app/work/case_manifest.json` plus a starter `/app/work/optimization_spec.json`.

### Step 2 — Read Real Sources & Populate `/app/work/optimization_spec.json`

Read `/app/work/case_manifest.json`, `/input/task.md`, `/input/case.json`, and **every actual source file** (including extracted PDF pages and parsed CSVs in `/app/work/extracted_sources/`). Edit `/app/work/optimization_spec.json` (schema in `/skills/weekly-skill/templates/optimization_spec_schema.json`) so every numeric bound, constraint, response metric, historical data row, resource/price/booking parameter, and candidate plan is strictly grounded in `/input/`:

1. **Sources (`sources`)**: List every consulted file with exact `source_id`, file path, and page/table/section `location`.
2. **Finite Parameter Domains (`parameters`)**: For each parameter, set `name`, `unit`, `kind` (`continuous` | `integer` | `categorical`), `domain_min`/`domain_max` (or `allowed_values`), `step` + `step_origin`, and every individual hard/soft bound in `bounds` tagged by `category` (`equipment_range`, `material_limit`, `safety_threshold`, `protocol_bound`) and `source_id`.
3. **Coupled & Mutex Constraints (`coupled_constraints`)**: Encode cross-parameter equations (e.g., `temperature_c * residence_time_min <= 10800`) or mutual-exclusion rules (`type: "mutex"`, `if`, `forbid`) with `hard: true/false` and `source_id`.
4. **Response Metrics & Historical Data (`responses`, `historical_data`)**: Specify exact units, `goal` (`maximize` | `minimize` | `target_range`), target thresholds, `weight`, `measurement_method`, and `acceptable_cv_pct`. Include only actual measured rows in `historical_data`; if no tabular history exists, leave `historical_data: []` and document the gap in `data_gaps`.
5. **Prospective Resource/Price/Booking Contract (`resource_contract`)**: Copy exact organizer planning rates (`max_budget`, `max_machine_hours`, `max_runs`, `max_days`, `fixed_setup_cost`, `cost_per_run`, `analysis_cost_per_run`, `machine_hourly_rate`, `booking_block_hours`, `setup_hours_per_session`, `run_hours_per_batch` or `run_hours_expression`, `variable_cost_expression`, `batch_capacity`, `max_hours_per_session`, `replicates_per_candidate`, `control_runs_per_round`, `consumables`). Keep `contract_basis: "organizer_prospective_planning_contract"`.
6. **Versioned Candidate Plans (`candidate_plans`)**:
   - If the case provides 3 (or N) versioned candidate plans (`v1`, `v2`, `v3`), encode all of them faithfully with their exact points, replicates, controls, rounds, and sessions so every violation and trade-off is audited. Set `preserve_exact_candidate_plans: true` only when the case forbids adding a repaired version.
   - If fewer than 3 plans are provided, `optimize_plan.py` automatically synthesizes complementary feasible versions (`v1` screening baseline, `v2` surrogate/UCB-guided optimized, `v3` conservative low-cost fallback) for structured comparison.
7. **Scientific Protocol & Confirmation Gates**: Populate `hypotheses`, `controls` (blank/baseline/positive/negative), `equipment_and_materials`, `protocol_steps`, and `confirmations_required` (safety, ethics, equipment availability/calibration, live vendor quote check, expert sign-off).
8. **Dynamic `output_contract` Alignment (`output_overrides`)**: Check `required_output_contract_fields` from Step 1. Most standard fields map automatically; use `output_overrides` for any bespoke contract keys requiring case-specific wording or structure.

### Step 3 — Solve, Audit, Write Outputs & Validate (Command 2)

Run:

```bash
python3 -B /skills/weekly-skill/scripts/optimize_plan.py \
  --spec /app/work/optimization_spec.json \
  --case-json /input/case.json \
  --output-dir /app/output
```

This command runs `scripts/core_optimizer.py` and automatically executes the deterministic verification gate in `scripts/validate_output.py`:
- Intersects all multi-source hard bounds and enumerates the finite feasible domain.
- Evaluates every candidate point against hard bounds, step resolution, and coupled/mutex constraints.
- Computes Minimal Conflict Subsets (IIS) whenever no feasible solution exists.
- Computes exact prospective cost, batch, session, booking-block rounding, and consumable stock arithmetic.
- Fits regularized RBF-kernel & linear-ridge surrogates with LOOCV RMSE/MAE/R² and 95% predictive intervals (or marks predictions `unmeasured_no_historical_data` when history is absent).
- Audits and Pareto-ranks all versioned candidate plans, records version-to-version deltas in `change_records`, binds all dynamic `output_contract` fields, writes `/app/output/result.json` and `/app/output/optimization_plan.md`, and runs `validate_output.py`.

If Command 2 returns exit code `1`, inspect the printed `validation.errors`, fix the underlying issue in `/app/work/optimization_spec.json`, and re-run Command 2 until `"valid": true`.

## Output Structure & Status Semantics (`/app/output/result.json`)

Every run emits both `/app/output/result.json` and `/app/output/optimization_plan.md`. `result.json` always contains:

| Top-level Block | Purpose & Verification Requirement |
|---|---|
| `case_id`, `status`, `decision_action`, `decision_summary` | Exact input `case_id`; honest status in `{completed, partial, infeasible, blocked}` |
| Dynamic `output_contract` fields | Every key declared in `/input/case.json`'s `output_contract` populated and non-empty |
| `experimental_plan` | `hypotheses`, `parameter_domains` (with units, steps, binding min/max), `coupled_constraints`, `response_metrics`, `controls`, `equipment_and_materials`, `protocol_steps`, `recommended_plan`, `interpretation_and_stopping_criteria` |
| `candidate_plans_audit` | Side-by-side audit of all versioned candidate plans (`v1`/`v2`/`v3`), exact constraint/resource violations, surrogate predictions (`is_measured=false`), and Pareto dominance flags |
| `resource_budget_audit` | Itemized prospective cost, runs (experimental + controls), batch count, session count, raw vs booking-block rounded machine hours, consumable stock checks, and budget headroom |
| `search_strategy` | Selected method (`sequential_bayesian_ucb`, `constrained_grid_pareto`, `staged_screening`, or `budget_adaptive_batch`), initial-point rule, per-round update rule, and quantitative stopping criteria |
| `evidence_and_risks`, `exception_handling` | Source provenance, LOOCV surrogate metrics (`loocv_rmse`, `loocv_mae`, `loocv_r2`), `objective_conflicts`, IIS `infeasibility_conflicts`, `data_gaps`, and exception playbooks |
| `confirmations_required`, `planning_disclaimers` | Blocking safety/ethics/calibration/availability sign-offs and explicit disclaimers separating prospective planning contracts & model predictions from live quotes, approvals, and measured outcomes |
| `sources`, `uncertainty`, `change_records` | Complete file/page/table citations, epistemic/extrapolation uncertainty, and version-to-version delta audit trail |

### Status Selection Matrix

- `completed`: At least one candidate plan passes **all** hard bounds, step/coupled constraints, and prospective resource/booking limits, with historical data grounding surrogate uncertainty.
- `partial`: A feasible parameter and resource plan exists, but material or historical `data_gaps` remain (e.g., no tabular history -> space-filling screening without fabricated predictions).
- `infeasible`: Hard parameter bounds conflict (`effective_min > effective_max`), coupled/mutex constraints empty the finite domain, or prospective budget/booking caps cannot fund any feasible batch. Must report exact IIS conflicts and never recommend an infeasible plan as executable.
- `blocked`: Required input specifications (such as finite parameter domains) are missing or unreadable.

## Strict Scientific Honesty & Exception Policy

- **Never fabricate data or relax hard limits**: If `effective_min > effective_max`, discrete grids are empty, coupled constraints conflict, or budget/booking caps cannot fund any feasible batch, let the engine emit `status: "infeasible"` with exact IIS conflict diagnostics and escalation guidance (`terminate_or_escalate_for_constraint_revision` or `degrade_scope_or_request_budget_increase`).
- **Distinguish prospective planning from lab facts**:
  - Organizer cost/price/booking contracts are **prospective planning parameters**, never live vendor quotes or confirmed reservations.
  - Safety/ethics/calibration entries are **required expert confirmations**, never granted approvals.
  - Unexecuted surrogate predictions must always carry `is_measured: false` and explicit uncertainty/extrapolation flags, never presented as measured future responses.
- **Handle missing or conflicting evidence transparently**:
  - Missing tabular history -> `status: "partial"` (when parameter-feasible), space-filling screening design, explicit `data_gaps`, zero fabricated surrogate numbers.
  - Missing hard parameter domains -> `status: "blocked"` with escalation for missing specifications.
  - Competing response metrics -> report `objective_conflicts` and Pareto-optimal trade-offs rather than hiding degradations.
  - Unparseable PDF or missing file -> record exact `extraction_status` in `data_gaps` and `uncertainty`; never hallucinate file contents.
- **Save early on large cases**: Once core bounds, contracts, and plans are grounded, run Command 2 early to checkpoint a valid `/app/output/result.json`, then refine iteratively within budget.

## Grounding & Pre-Submission Checklist

Before finishing, verify all seven items against `/app/output/result.json` and `/app/output/optimization_plan.md`:

1. **Exact `case_id` & `output_contract`**: Every required key from `/input/case.json`'s `output_contract` is present and non-empty at top level.
2. **Real Source Grounding**: Every hard bound, coupled constraint, historical measurement, and resource/pricing rate traces to an actual file and location in `/input/` via `source_id`.
3. **Zero Silent Constraint Violations**: Every candidate point in `recommended_plan` passes hard bounds, step resolution, and coupled/mutex constraints; if none exists, `status` is `"infeasible"` with explicit IIS conflict diagnosis.
4. **Exact Prospective Arithmetic**: Experimental runs + control runs, batch rounding, session setup hours, minimum `booking_block_hours` rounding, variable expressions, and consumable stock limits are computed by `optimize_plan.py` and independently re-verified by `validate_output.py`.
5. **Versioned Plan Comparison**: All versioned candidate plans (e.g., `v1`, `v2`, `v3`) are audited side-by-side with Pareto dominance flags and version-to-version deltas in `change_records`.
6. **Honest Uncertainty & Epistemic Boundaries**: Surrogate predictions include LOOCV metrics (`loocv_rmse`, `loocv_mae`, `loocv_r2`), 95% intervals, extrapolation flags, and `is_measured: false`; missing history yields `unmeasured_no_historical_data` (zero fabricated predictions).
7. **Prospective Disclaimers & Confirmations**: `confirmations_required` and `planning_disclaimers` explicitly separate organizer planning contracts and surrogate predictions from live vendor quotes, confirmed bookings, granted safety approvals, and measured experimental results.

## Minimal Illustrative Example

See `/skills/weekly-skill/examples/example_case.json` (synthetic illustrative case with 3 versioned candidate plans, coupled thermal load constraint, LOOCV surrogates, and prospective booking/budget contract) and `/skills/weekly-skill/examples/example_output.json` (illustrative pipeline output, not a formal evaluation case). To test offline:

```bash
python3 -B -X utf8 /skills/weekly-skill/tests/run_self_tests.py
```

## Bundled Scripts & Resources

- `/skills/weekly-skill/scripts/inspect_case.py` — Input inventory, text/CSV/PDF extraction, dynamic `output_contract` parser, starter spec generator.
- `/skills/weekly-skill/scripts/core_optimizer.py` — Pure-stdlib feasibility, IIS conflict, prospective arithmetic, LOOCV surrogate, Pareto & 3-version plan engine (imported by `optimize_plan.py`).
- `/skills/weekly-skill/scripts/optimize_plan.py` — Main optimization runner, dynamic `output_contract` binder, Markdown report writer, and validator invoker.
- `/skills/weekly-skill/scripts/validate_output.py` — Deterministic verification gate invoked automatically by `optimize_plan.py` (also runnable standalone via `python3 -B /skills/weekly-skill/scripts/validate_output.py --result /app/output/result.json --case-json /input/case.json --spec /app/work/optimization_spec.json`).
- `/skills/weekly-skill/templates/optimization_spec_schema.json` — Reference schema for `optimization_spec.json`.
- `/skills/weekly-skill/examples/example_case.json` & `example_output.json` — Illustrative synthetic example (clearly labeled as example, not a formal case).
