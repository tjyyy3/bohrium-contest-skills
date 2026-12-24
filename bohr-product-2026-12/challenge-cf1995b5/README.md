# Experimental Plan Generator & Optimizer (`challenge-cf1995b5`)

Offline, stdlib-only Python Skill package for generating, revising, optimizing, and verifying experimental protocols across 3 versioned candidate plans (`v1` full reference, `v2` resource-optimized, `v3` minimal contingency).

## Directory Layout

- `SKILL.md`: Agent execution contract and Harbor runtime workflow (`/skills/weekly-skill`).
- `SUBMISSION.md`: Challenge submission summary (`好任务` / `好作品` / `好效果`).
- `schemas/plan_schema.json`: Canonical JSON schema covering hypotheses, variables, controls, steps, parameters, resources, statistics, 3 candidate plans, risks, confirmations, provenance, uncertainty, and change records.
- `templates/`:
  - `protocol_checklist.md`: Six-element protocol audit checklist.
  - `parameter_matrix_template.csv`: Finite parameter domain & safety/equipment limit template.
  - `risk_register_template.md`: Failure-mode, observable-trigger, stop-loss & fallback template.
- `scripts/`:
  - `stats_power.py`: Offline statistical power, required sample size, degrees of freedom, and MDE calculator (`two_sample_t`, `paired_t`, `one_way_anova`, `two_proportion`).
  - `protocol_optimizer.py`: Finite parameter/safety evaluator, DAG + exclusive-equipment critical-path scheduler, itemized cost arithmetic, substitute switching, and 3-version optimizer.
  - `constraint_checker.py`: Independent re-verification of arithmetic, control coverage, statistical rigor, and parameter/safety bounds.
  - `contract_validator.py`: Schema, dynamic `case.json` `output_contract`, finiteness, placeholder, epistemic honesty, and package hygiene auditor.
  - `cli.py`: CLI entrypoint (`power`, `optimize`, `check`, `validate`, `package-audit`).
- `examples/`:
  - `electrocatalysis_oer_case.json`: Illustrative OER catalyst screening case under finite parameter domains, potentiostat booking blocks, and budget constraints.
  - `qpcr_expression_case.json`: Illustrative RT-qPCR dose-response case with reagent stockout substitution and tight budget.
  - `run_example_demo.py`: Demo script generating clearly labeled illustrative output (`expected_illustrative_output.json`).
- `tests/run_self_tests.py`: Offline unittest suite covering normal, resource-constrained, stockout-revision, unsafe/infeasible, cyclic-DAG, dynamic `output_contract`, malformed/empty inputs, and package hygiene.

## Quickstart (Offline, Python 3.12+ Stdlib Only)

```bash
python -B -X utf8 scripts/cli.py power --design one_way_anova --groups 4 --effect-size 0.85 --alpha 0.05 --target-power 0.80
python -B -X utf8 scripts/cli.py optimize --spec examples/electrocatalysis_oer_case.json --out examples/expected_illustrative_output.json
python -B -X utf8 scripts/cli.py validate --result examples/expected_illustrative_output.json
python -B -X utf8 scripts/cli.py package-audit --dir .
python -B -X utf8 tests/run_self_tests.py
```

## Boundaries & Limitations

- Requires normalized JSON inputs (when run by an Agent in Harbor on raw PDFs/Markdown/JSON, the Agent extracts source facts and prospective contracts into `/app/work/normalized_case.json` before invoking `cli.py`).
- Prospective prices, machine-hour bookings, and power estimates are planning artifacts—not executed lab data, binding vendor quotes, or EHS/IRB approvals.
- Statistical power calculations assume standard parametric/normal-approximation models (`two_sample_t`, `paired_t`, `one_way_anova`, `two_proportion`) with homogeneous variance; complex hierarchical/mixed models require domain-specific simulation.
