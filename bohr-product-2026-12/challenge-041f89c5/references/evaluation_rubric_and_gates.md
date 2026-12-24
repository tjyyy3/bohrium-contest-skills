# Evaluation Rubric, 5D Novelty Taxonomy, and Decision Gates

This reference defines the methodological standards used by `research-topic-novelty-assessment` to move a research idea from vague intuition to an auditable Go / Conditional-Go / Pivot-Reframe / No-Go decision.

## 1. Five-Part Testable Problem Decomposition

Every topic evaluation rewrites the raw research idea into five inspectable components:

1. **Research Object (`research_object`)**: Exact system, population, material class, model family, or task setting under study.
2. **Key Variables (`key_variables`)**:
   - *Independent*: interventions, architectural choices, hyperparameters, or treatment conditions.
   - *Dependent*: primary quantitative and qualitative outcomes.
   - *Confounders / Controls*: nuisance variables, scale mismatches, data leakage, or compute/hardware differences held constant.
3. **Baseline Comparators (`baseline_comparators`)**: Named prior methods or standard benchmarks against which improvement will be tested.
4. **Expected Claim (`expected_claim`)**: Directional, bounded hypothesis (avoiding universal claims unless justified).
5. **Falsification Conditions (`falsification_conditions`)**: Explicit empirical outcomes that would **refute** the hypothesis.

## 2. Prior-Art Evidence Table, Verbatim Quotes & Explicit Gap Derivation

Compare candidate work against each included prior record along five aligned axes (`task`, `method`, `data_corpus`, `metrics`, `conclusion`) and record:
- `locator`: exact section, page, table, CSV row, BibTeX key, DOI, or PMID.
- `quote_snippet` + `quote_provenance`: verbatim quote (`verbatim_from_source`) or direct record excerpt (`record_conclusion_excerpt`); never fabricate quotes.
- `comparability_caveat`: why raw metrics cannot be directly compared when datasets, splits, hardware budgets, or protocols differ.
- `explicit_gap_derivation`: concrete statement of shared overlap terms, primary overlap axis, and what specifically remains unaddressed.

## 3. Five-Dimensional Novelty Decomposition & Claim Taxonomy

Evaluate novelty across five orthogonal dimensions plus `incremental_overlap_risk` (`low | moderate | high | unverifiable`):
1. `problem_novelty` (new research formulation vs existing task)
2. `method_novelty` (new algorithm, mechanism, or experimental design)
3. `data_novelty` (new benchmark, curated corpus, or measurement modality)
4. `scenario_novelty` (domain/application transfer — explicitly flagged as `domain_or_scenario_transfer`, never inflated to `method_innovation`)
5. `theory_novelty` (new proof, finite-sample bound, or mechanistic derivation; marked `not_claimed` if absent)

Claim classes: `method_innovation`, `data_innovation`, `domain_or_scenario_transfer`, `conclusion_revision`, `engineering_integration`, `theory_innovation`.

### Coverage States
- `novel_gap`: Not covered by closest prior works in the examined corpus (`reasonable_inference`, never global novelty unless corpus is exhaustive).
- `partially_covered`: Overlaps substantially in one axis while differing in regime, boundary condition, or data.
- `already_covered`: Core mechanism and claim already reported in closest prior work (`fact` with `source_id` + `locator`).
- `unverifiable_due_to_corpus_gap`: Corpus is empty or severely incomplete (`unverified_or_unknown`).

## 4. Feasibility, Ethics & Risk-Mitigation Audit

Audit five mandatory operational premises + conditional ethics/compliance:
1. `data_availability` (access, license, sample size, label quality)
2. `compute_budget` (GPU/CPU hours, memory, cost ceiling)
3. `experimental_conditions` (wet-lab instruments, equipment, simulators, software licenses)
4. `time_window` (schedule vs iteration & validation latency)
5. `team_expertise` (domain & implementation capability)
6. `ethics_and_compliance` (audited whenever specified in constraints OR triggered by human-subject/clinical/animal/biosafety/privacy terms; marked `not_triggered_in_input` otherwise)

Tag every premise strictly: `verified_from_input`, `explicit_assumption`, `blocker`, or `not_triggered_in_input`. Map every blocker, unverified assumption, conflicting study, and falsifiability gap to a concrete `risk_mitigation_plan` entry and actionable `pivot_options`.

## 5. Five-Axis Scoring & Decision Gate Hierarchy

| Axis | Weight | Core Anchor |
|---|---:|---|
| `novelty` | 25% | Differentiated gap vs closest prior art; penalized for `already_covered` or mislabeled scenario transfer; capped `<= 2.5` when corpus is severely incomplete |
| `significance` | 20% | Clarity of expected claim, problem specification completeness, non-trivial incremental value |
| `technical_feasibility` | 20% | Concrete method, data/metrics, baselines, and absence of unresolved blockers |
| `risk_and_falsifiability` | 15% | Explicit falsification conditions, baseline rigor, and accounting for conflicting evidence |
| `resource_fit` | 20% | Premise audit across data, compute, equipment, time, expertise, and ethics |

### Decision Gate Hierarchy
1. `INSUFFICIENT_EVIDENCE` (`status: "insufficient_evidence"`): Empty/missing proposal, `< 3/8` spec fields, or `0` included prior-art records.
2. `NO_GO` (`status: "complete"` or `"partial"` on extraction failure): Hard constraint `blocker` OR all claims `already_covered` (without transfer pivot).
3. `REFRAME_NEEDED` (`Pivot / Reframe`): Any claim `already_covered`, scenario transfer mislabeled as method novelty, or missing baselines / falsification conditions.
4. `CONDITIONAL_GO`: Viable core topic with unverified feasibility assumptions, non-comprehensive corpus, conflicting prior evidence, or `weighted_score_100 < 75.0`.
5. `GO`: Complete testable spec, verified `novel_gap` over `comprehensive_verified` corpus, 0 blockers, 0 unresolved conflicts, and `weighted_score_100 >= 75.0`.

## 6. Epistemic Hygiene Rules

- **Absence != Novelty**: Zero hits in a local or bounded corpus proves only local absence, never global priority.
- **Conflict Registry**: Actively record negative/contradictory results (`stance_toward_claim: "conflicts"`) and tie them to diagnostic ablations.
- **Zero Fabrications**: Every cited `source_id` must exist in `sources[]`; never fabricate live-web claims, quotes, or hidden metrics.
