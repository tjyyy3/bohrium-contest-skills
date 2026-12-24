# Evaluation Rubric, Innovation Taxonomy, and Decision Gates

This reference defines the methodological standards used by `research-topic-novelty-assessment` to move a research idea from vague intuition to an auditable Go / Conditional-Go / Reframe / No-Go decision.

## 1. Five-Part Testable Problem Decomposition

Every topic evaluation must rewrite the raw research idea into five inspectable components:

1. **Research Object (`research_object`)**: Exact system, population, material class, model family, or task setting under study.
2. **Key Variables (`key_variables`)**:
   - *Independent*: interventions, architectural choices, hyperparameters, or treatment conditions.
   - *Dependent*: primary quantitative and qualitative outcomes.
   - *Confounders / Controls*: nuisance variables, scale mismatches, data leakage, or compute/hardware differences held constant.
3. **Baseline Comparators (`baseline_comparators`)**: Named prior methods or standard benchmarks against which improvement will be tested.
4. **Expected Claim (`expected_claim`)**: Directional, bounded hypothesis (avoiding universal claims unless justified).
5. **Falsification Conditions (`falsification_conditions`)**: Explicit empirical outcomes that would **refute** the hypothesis (e.g., "fails to outperform Baseline B by >= 1.5% on held-out benchmark X under matched compute budget").

## 2. Prior-Art Comparison Matrix & Comparability Rules

Compare candidate work against each included prior record along five aligned axes:
- `task` (problem formulation and scope)
- `method` (algorithm, mechanism, experimental protocol)
- `data_corpus` (dataset identity, size, domain, split)
- `metrics` (evaluation metric and statistical test)
- `conclusion` (claimed finding and boundary conditions)

Always record `comparability_caveat`: if two studies use different datasets, metrics, hardware budgets, or evaluation protocols, mark why raw numbers cannot be compared directly.

## 3. Five-Class Innovation Taxonomy

Classify every claimed innovation into exactly one primary category:
1. `method_innovation`: New mechanism, algorithm, theoretical derivation, or experimental design not covered by closest prior art.
2. `data_innovation`: New benchmark, curated corpus, measurement modality, or annotation schema enabling previously untestable questions.
3. `domain_or_scenario_transfer`: Applying an established method to a new domain, material, organism, or deployment setting. **Never mislabel pure scenario transfer as `method_innovation`.**
4. `conclusion_revision`: Empirically or theoretically overturning, narrowing, or correcting an accepted claim in prior work.
5. `engineering_integration`: Combining existing components for practical efficiency, reproducibility, or deployment gains.

### Coverage States
- `novel_gap`: Not covered by closest prior works in the examined corpus (tagged `reasonable_inference`, never `fact` of global novelty unless the corpus is exhaustive).
- `partially_covered`: Overlaps substantially in one axis (e.g., method or task) while differing in another (e.g., boundary condition or data regime).
- `already_covered`: Core mechanism and claim already solved/reported in closest prior work (`fact` with `source_id` + `locator`).
- `unverifiable_due_to_corpus_gap`: Corpus is empty or severely incomplete, making coverage determination impossible without further retrieval (`unverified_or_unknown`).

## 4. Feasibility Premise Audit

Check five mandatory operational premises:
1. `data_availability` (access, license, sample size, label quality)
2. `compute_budget` (GPU/CPU hours, memory, cost ceiling)
3. `experimental_conditions` (wet-lab instruments, simulators, API/software dependencies)
4. `time_window` (schedule vs iteration & validation latency)
5. `team_expertise` (domain & implementation capability)

Tag every premise strictly:
- `verified_from_input`: Backed by explicit input specification or numeric resource check (`available >= required`).
- `explicit_assumption`: Not verified in input materials; must appear in `uncertainty.unverified_assumptions`.
- `blocker`: Violates hard budget, access, or physical constraint (`required > available` or `unavailable`).

## 5. Five-Axis Scoring & Decision Gates

| Axis | Weight | Core Anchor |
|---|---:|---|
| `novelty` | 25% | Differentiated gap vs closest prior art; penalized for `already_covered` or mislabeled scenario transfer; capped <= 2.5 when corpus is severely incomplete |
| `significance` | 20% | Clarity of expected claim, problem specification completeness, non-trivial incremental value |
| `technical_feasibility` | 20% | Presence of concrete method, data/metrics, baselines, and absence of unresolved blockers |
| `risk_and_falsifiability` | 15% | Explicit falsification conditions, baseline rigor, and accounting for conflicting evidence |
| `resource_fit` | 20% | Premise audit across data, compute, equipment, time, and expertise |

### Decision Gate Hierarchy
1. `INSUFFICIENT_EVIDENCE`: Empty/missing proposal or 0 included prior-art records or `< 3/8` problem specification elements.
2. `NO_GO`: Unresolvable constraint blocker (`infeasible_under_constraints`) OR all claimed innovations `already_covered`.
3. `REFRAME_NEEDED`: Primary innovation `already_covered`, scenario transfer mislabeled as method novelty, or missing baselines/falsification conditions.
4. `CONDITIONAL_GO`: Viable core topic with unverified feasibility assumptions, partial corpus scope, or conflicting prior evidence requiring targeted ablations.
5. `GO`: Complete testable specification, verified novel gap against a comprehensive corpus, zero constraint blockers, and `weighted_score_100 >= 75.0`.

## 6. Epistemic Hygiene Rules

- **Absence != Novelty**: Zero hits in a local or bounded corpus proves only absence within that corpus, never global field priority.
- **Conflict Registry**: Actively record negative/contradictory results (`stance_toward_claim: "conflicts"`) and explain their impact on experimental risk.
- **Source Anchoring**: Every empirical claim must cite `source_id` and `locator` (section, page, table, or record ID).
