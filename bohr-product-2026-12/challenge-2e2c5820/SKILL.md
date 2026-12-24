---
name: experiment-feasibility-review
description: Review an experimental plan against seven feasibility constraints (hypotheses/variables, controls, equipment/materials, time, parameter ranges, risks/exceptions, ethics/safety), cite exact source lines, and distinguish missing information from met conditions. Use when the task asks for an experimental-plan feasibility review, resource/condition audit, or go/no-go readiness check.
---

# Experiment feasibility review

## When to use
Use for an experimental plan, candidate protocol, or versioned plan, together with resource, schedule, sample, safety, or approval information. Do not use this to execute experiments or to invent expected results.

## Workflow
1. Read `/input/case.json`, `/input/task.md`, and **all actual supplied materials** (PDFs/images/tables). Never infer content from file labels.
2. Run the deterministic reviewer for a traceable first pass:
   `python -B scripts/run_feasibility.py --input /input --output /app/output`
3. Read `review_matrix.csv` / `review.md` and return to the source to verify every row. The reviewer reports only explicit plan text. If the plan says "TBD", "未定", "未说明", "待确认", it is a gap, not a pass.
4. For each of the seven categories, state: covered / partial / missing; exact source id + page/section/line; the missing condition; and an executable next action. Never write that an unstated equipment item, approval, sample, duration, or tolerance is available or approved.
5. Compare stated resources with the supplied inventory. A non-match means **not found in supplied text**, not "absent in the lab".
6. Time arithmetic: estimate only from stated step durations and state the conversion assumptions; if a step has no duration, report the gap.
7. Ethics/safety: distinguish "plan mentions ethics/approval" from "approval granted". Record the approval type and status exactly as supplied.
8. Write final `result.json` under `/app/output` with a stable `case_id`, honest status, evidence, uncertainty, and confirmation items. Preserve every field from the case's `output_contract`; the script binds fields and records `output_contract_binding`.

## Output
The canonical sections are `findings` / `review_matrix` (seven categories), `decision`, `missing_information`, `confirmation_items`, `risks`, `resource_check`, `time_assessment`, `ethics_safety`, `evidence`, `sources`, `uncertainty`. Status vocabulary: `success`, `partial`, `unable_to_determine`, `refused`, `failed` (or the case contract's own values).

## Boundaries and failure handling
- Empty/malformed input: write `status=input_error` (or the contract value) with an explicit error; do not fabricate a review.
- Do not merge different plan versions or experimental conditions; cite the version/source id.
- If a PDF/image cannot be read, report the missing material and the affected scope instead of guessing.
- The deterministic script is a locator, not a scientific oracle; the agent must still read the original text before finalizing.

## Files
- `scripts/run_feasibility.py` — CLI entry point.
- `scripts/feasibility_core.py` — rule-based extraction and gap audit.
- `scripts/sci_core.py` — UTF-8 JSON/file helpers and output-contract binding.
- `examples/` — synthetic example only; not an official case answer.
