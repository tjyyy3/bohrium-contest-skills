# Research Topic & Novelty Evaluation Report

- **Case ID**: `<case_id>`
- **Execution Status**: `<complete | partial | insufficient_evidence | failed>`
- **Decision Gate**: `<GO | CONDITIONAL_GO | REFRAME_NEEDED | NO_GO | INSUFFICIENT_EVIDENCE>` (`<Go | Conditional-Go | Pivot / Reframe | No-Go | Insufficient Evidence>`)
- **Feasibility Verdict**: `<feasible_as_scoped | conditionally_feasible | infeasible_under_constraints | insufficient_information>`

## 1. Testable Problem Decomposition
- **Research Object**:
- **Key Variables (Independent / Dependent / Confounders)**:
- **Baseline Comparators**:
- **Expected Claim**:
- **Falsification Conditions**:

## 2. Multi-Axis Scores & 5D Novelty Decomposition
- **Scores (0-5)**: Novelty, Significance, Technical Feasibility, Risk & Falsifiability, Resource Fit (`weighted_score_100`).
- **5D Novelty**: `problem_novelty`, `method_novelty`, `data_novelty`, `scenario_novelty`, `theory_novelty`, `incremental_overlap_risk`.

## 3. Search Protocol & Corpus Boundary
- **Query Terms / Date Range / Sources Searched**:
- **Inclusion & Exclusion Criteria**:
- **Corpus Completeness**: `<comprehensive_verified | complete_scoped | partial_scoped | severely_incomplete | empty>`
- **Boundary Statement**: Explicitly note what the examined corpus does and does not cover; absence of hits does not prove global novelty.

## 4. Closest Prior-Art Evidence Table (Verbatim Quotes & Gap Derivation)
| Source ID | Title | Year | Task | Method | Data | Metrics | Locator | Verbatim / Record Quote | Comparability Caveat | Explicit Gap Derivation |
|---|---|---|---|---|---|---|---|---|---|---|

## 5. Innovation Claims & Coverage Audit
For each claimed innovation:
- **Claim ID & Statement**:
- **Claimed vs Assessed Type**: (`method_innovation`, `data_innovation`, `domain_or_scenario_transfer`, `conclusion_revision`, `engineering_integration`, `theory_innovation`)
- **Coverage Status**: (`novel_gap`, `partially_covered`, `already_covered`, `unverifiable_due_to_corpus_gap`)
- **Closest Prior Work & Source Anchor**: (`source_id`, `locator`, verbatim quote snippet, `quote_provenance`)
- **Explicit Gap Derivation & Epistemic Tag**: (`fact`, `reasonable_inference`, `unverified_or_unknown`)

## 6. Conflicting Evidence, Feasibility, Ethics & Risk Mitigation
- **Conflicting / Negative Evidence Registry**: List contradicting records (`source_id@locator`), verbatim findings, and diagnostic ablations.
- **Premise Audit (`verified_from_input` / `explicit_assumption` / `blocker` / `not_triggered_in_input`)**:
  - `data_availability`, `compute_budget`, `experimental_conditions`, `time_window`, `team_expertise`, `ethics_and_compliance`
- **Risk-Mitigation Plan**: Risk severity, verification gate, and mitigation action per blocker/assumption/conflict.

## 7. Actionable Pivot & De-Risking Options
- Concrete pivot/reframe actions linked to specific prior-art `source_id`s or constraint blockers.

## 8. Honest Uncertainty & Cannot-Determine Items
- **Unverified Assumptions**:
- **Corpus Gaps**:
- **Cannot-Determine Items**:
