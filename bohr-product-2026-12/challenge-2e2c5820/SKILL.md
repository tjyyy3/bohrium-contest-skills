---
name: experiment-feasibility-review
description: Review an experimental plan (including versioned candidate plans) against seven feasibility constraints (hypotheses/variables, controls, equipment/materials, time/cost, parameter ranges, risks/exceptions, ethics/safety), cite exact source lines, run real resource/time/parameter arithmetic, and distinguish missing or pending information from met conditions. Use when the task asks for an experimental-plan feasibility review, resource/condition audit, or go/no-go readiness check.
---

# Experiment feasibility review

## When to use
Use for an experimental plan, candidate protocol, or versioned candidate plans, together with resource, price, booking, schedule, sample, parameter-domain, safety, or approval information. Do not use this to execute experiments or to invent expected results.

## Workflow
1. Read `/input/case.json`, `/input/task.md`, and **all actual supplied materials** (PDFs/images/tables). Never infer content from file labels.
2. Run the deterministic reviewer for a traceable first pass:
   `python -B scripts/run_feasibility.py --input /input --output /app/output`
3. Read `review_matrix.csv` / `review.md` and return to the source to verify every row. The reviewer reports only explicit plan text. If the plan says "TBD", "未定", "未说明", "待确认", or "pending", it is a gap or pending condition, not a pass.
4. For each of the seven categories, state: `covered` / `partial` / `missing`; exact `source_id` + `locator` (page/section/line); the missing condition; and an executable next action. Never write that an unstated equipment item, approval, sample, duration, or tolerance is available or approved.
5. Resource & condition check: match plan-requested equipment, models, and consumables against supplied resource/price/booking contracts using four explicit states: `已具备`, `可外协`, `需采购`, `不具备` (plus `未在供给文本中查到` when absent from supplied text—never equate unstated with "absent in the lab").
6. Versioned candidate plans: when multiple candidate plans or versions are supplied (e.g., 3 versions per case), audit each version **independently** in `version_reviews` and compare them in `version_comparison`; never merge conditions or evidence across versions.
7. Real arithmetic & finite parameter domains: compute step-sum vs stated total duration with explicit conversion assumptions, add contract procurement/booking lead times when evaluating deadlines, sum known contract costs against budget limits, and verify numeric parameters (including tolerances) against finite parameter domains. Flag internal contradictions (e.g., stated total < sum of steps) and out-of-domain parameters as blockers.
8. Ethics/safety & planning-scenario boundaries: distinguish "plan mentions ethics/approval" from "approval granted". Record approval type and status exactly as supplied. Explicitly state that planning scenarios and prospective resource/price/booking contracts are evaluation assumptions, not claimed actual lab capacities, binding vendor quotes, granted regulatory approvals, or measured future outcomes.
9. Write final `result.json` under `/app/output` with a stable `case_id`, honest status, evidence, uncertainty, and confirmation items, then verify with post-write validation (`validation.passed`). Preserve every field from the case's `output_contract`; the script binds fields and records `output_contract_binding`.

## Output
Canonical top-level sections: `findings` / `review_matrix` (seven categories), `decision`, `missing_information`, `blockers`, `conditions_to_proceed`, `confirmation_items`, `risks`, `resource_check`, `time_assessment`, `cost_assessment`, `parameter_check`, `ethics_safety`, `version_reviews`, `version_comparison`, `unreadable_materials`, `evidence`, `sources`, `assumptions`, `uncertainty`, `validation`.
Status vocabulary: `success`, `partial`, `unable_to_determine`, `refused`, `failed`, `input_error` (or the case contract's own values).

## Boundaries and failure handling
- Empty/malformed input (including malformed `case.json` even when `task.md` exists): write `status=input_error` (or the contract value) with an explicit error; do not fabricate a review.
- Do not merge different plan versions or experimental conditions; cite the version/source id.
- If a PDF/image/attachment cannot be read, record it in `unreadable_materials` and `missing_information`, downgrade status, and report the affected scope instead of guessing.
- The deterministic script is a locator and arithmetic checker, not a scientific oracle; the agent must still read the original text before finalizing.

## Files
- `scripts/run_feasibility.py` — CLI entry point and unified post-write validator.
- `scripts/feasibility_core.py` — version-isolated 7-category audit, 4-state resource matching, time/cost/parameter arithmetic, and ethics/boundary checks.
- `scripts/sci_core.py` — UTF-8 JSON/file helpers, output-contract binding, and `validate_result_basic`.
- `examples/` — synthetic example only; not an official case answer.
