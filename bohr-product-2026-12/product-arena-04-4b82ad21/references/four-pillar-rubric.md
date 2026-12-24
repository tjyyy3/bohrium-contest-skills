# Four-Pillar Quality Standard (`立得住 · 分得清 · 说得实 · 对得上`)

Every Introduction and Related Work deliverable produced under this Skill must satisfy four verifiable pillars grounded directly in `task.md`:

## 1. 立得住 — Grounded Research Background
- **Prohibited**: Empty throat-clearing openings such as *"近年来……受到广泛关注"* or *"In recent years, X has attracted increasing attention"* / *"With the rapid development of..."* without immediate problem grounding.
- **Required**:
  1. **Concrete Research Lineage**: Anchor the problem in an actual technical or scientific evolution with verifiable citations.
  2. **Specific Problem & Constraint**: State what physical, algorithmic, experimental, or practical bottleneck exists right now and why existing paradigms hit a wall under specific operating constraints.
  3. **Why Now**: Explain what new capability, dataset, instrumentation, or theoretical insight makes addressing this problem timely.

## 2. 分得清 — Grouped & Comparative Related Work
- **Prohibited**: Chronological or paper-by-paper summary chains (*"Author A (2020) proposed X. Author B (2021) proposed Y. Author C (2022) proposed Z."*).
- **Required**:
  1. **Explicit Grouping Dimensions**: Partition cited works into thematic/methodological routes (`route_id` / `group_name`), comparing along shared dimensions:
     - **Problem Setting** (`problem_setting`)
     - **Method Route** (`method_route`)
     - **Data & Evaluation Protocol** (`data_and_eval_protocol`)
  2. **Trade-off Synthesis**: Compare routes side-by-side within the same paragraph or matrix (accuracy vs. cost, assumptions vs. generality, scale vs. interpretability).
  3. **Source-Faithful Paraphrasing**: Accurately preserve each work's core conclusion, **applicability conditions**, and **limitations** without distorting scope or inventing claims not present in the source.

## 3. 说得实 — Evidence-Derived Research Gap
- **Prohibited**: Free-floating gap claims (*"However, few studies have explored..."*) disconnected from the preceding literature review.
- **Required**:
  1. **Explicit Derivation Chain**: Every gap (`gap_id`) must explicitly trace to one of three literature-backed origins:
     - `common_limitation`: shared bottleneck across multiple cited works;
     - `uncovered_regime`: specific scenario/regime/condition left unaddressed by cited routes;
     - `conflicting_conclusions`: unresolved tension or empirical contradiction across cited works, with condition boundaries analyzed.
  2. **Bridge to Current Work**: State clearly how the current manuscript's design targets that specific gap.
  3. **Epistemic Separation**: Any interpretive synthesis or priority judgment not directly stated in a source must be tagged `[AUTHOR_JUDGMENT]`; if cited materials lack evidence for a gap, tag `[GAP_LACKS_EVIDENCE]` rather than fabricating justification.

## 4. 对得上 — Aligned Contributions & Verifiable Citations
- **Prohibited**: Unsupported superlatives (*"first ever"*, *"completely solves"*, *"outperforms all methods in all cases"*), orphaned contributions with no method/figure/table backing, or hallucinated/mismatched citations.
- **Required**:
  1. **1-to-1 Contribution Mapping**: Every contribution bullet must map to actual method modules, figures/tables (`Fig. X`, `Table Y`), and measured results or explicit scope boundaries in the paper materials.
  2. **100% Citation Resolution & Metadata Integrity**: Every inline citation must resolve to an ingested bibliography record with verified `authors`, `year`, `title`, and `venue/source` (or carry `[MISSING_METADATA]` / `[UNVERIFIED_CITATION]` if incomplete).
  3. **Balanced Coverage**: Cover foundational/key works, representative competing routes, and recent advances present in the supplied corpus.
