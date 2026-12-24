# Fidelity Red Lines and Rewriting Tactics

## 1. The Six Fatal Fidelity Errors (Zero Tolerance)

Any single violation below collapses factual fidelity (`R1 = 0`, overall `R <= 40`) and fails the task:

1. **Fabricating or altering data, objects, methods, or citations**: Never invent numbers, sample sizes, p-values, thresholds, baselines, experiments, or references. Never swap technical terms for loose synonyms (e.g., do not replace `zero-model null expectation` with `random baseline`).
2. **Promoting plans, constructed examples, or explanations to completed studies**:
   - *Plan*: "拟通过三阶段试验验证…" -> MUST NOT become "通过三阶段试验证明了…".
   - *Constructed example*: "For instance, a hypothetical exchange between a lecturer and student..." -> MUST NOT become "Our classroom transcripts show...".
   - *Self-report vs. interaction*: "Students reported feeling..." -> MUST NOT become "Classroom interaction sequences demonstrated...".
3. **Reversing core comparison direction**: Do not flip higher/lower, positive/negative, increase/decrease, or lose exception clauses (e.g., "most traits showed X, **except seed mass**, which showed Y").
4. **Upgrading correlation/description to causality**:
   - "A was associated with B" / "correlated with" -> MUST NOT become "A drove B" / "A caused B".
5. **Shifting citation attribution**: Never detach a citation from Clause A and attach it to Clause B, merge two differently-cited claims under one citation, or drop a citation while compressing "redundant" prose.
6. **Over-generalizing bounded findings**: Never drop scope qualifiers ("in this EMI seminar", "under 50 Hz loading", "within the sampled species", "待冻结指标").

## 2. Rewriting Tactics That Actually Improve Prose

Do NOT settle for cosmetic synonym replacement. Use structural prose surgery:

- **Strip boilerplate openers, promote the core proposition**:
  - *Before (AI-ish)*: "近年来，随着风电装机容量的快速攀升，叶片结构健康监测发挥着至关重要的作用。值得注意的是，本方案拟在第一阶段建立基线模型……"
  - *After (Faithful)*: "针对风电叶片结构监测需求，本方案拟在第一阶段建立基线模型……" (Removes empty opening and filler while keeping `拟` and `第一阶段`.)
- **Break mechanical symmetry and compress trend restatement**:
  - *Before (AI-ish)*: "具体而言，比叶面积呈上升趋势，而叶片干物质含量则呈下降趋势；这一上升与下降的协同变化趋势充分体现了植物资源的权衡策略。然而值得注意的是，种子质量并不遵循这一趋势，呈现出例外特征。"
  - *After (Faithful)*: "其中，比叶面积升高而叶片干物质含量降低，符合资源权衡假说，但种子质量未遵循该规律（存在例外）。" (Compresses repeated trend narration and filler "充分体现了/值得注意的是" while preserving both directions and the seed-mass exception.)
- **Separate observation, comparison baseline, and mechanistic interpretation**:
  - Keep explicit epistemic verbs (`Observed`, `Compared against the null model`, `This pattern may reflect...`) rather than blending them into one sweeping claim.
- **Distinguish harmful AI repetition from necessary scientific recurrence**:
  - *Harmful repetition*: Restating the same numeric trend twice in consecutive clauses ("increased by 12%, showing a significant upward trajectory of 12%"), or repeating "it is important to note" / "this highlights".
  - *Necessary recurrence*: Repeating exact variable names (`seed mass`, `EMI`, `tip-deflection threshold`), condition qualifiers, or stage identifiers (`Phase 1` -> `Phase 2`) to prevent pronoun ambiguity. NEVER replace an unambiguous technical noun with "it/this" if doing so blurs which variable an exception or citation applies to.
- **The No-Op / Light-Touch Gate**:
  - If a flagged passage (such as `C01` `E01` or any concise technical statement) already states the method, status, and conditions directly without AI filler, **keep it verbatim** (`preserved_verbatim`) or apply only minimal punctuation/connective cleanup, and explain why in `edit_rationale` and `fidelity_checklist.notes`.

## 3. Section & Genre Calibration

| Genre | Register & Priority |
|---|---|
| Engineering / Feasibility Report (`feasibility_report`) | Crisp, operational, unambiguous status (`拟验证`, `待冻结`, `验收条件`), ordered phases, zero marketing hype. |
| Quantitative Empirical Paper (`empirical_research`) | Direct reporting of directions, effect boundaries, null-model comparisons, exceptions, and calibrated interpretation (`may`, `suggests`). |
| Qualitative / Classroom Discourse (`qualitative_interaction`) | Clear attribution between participant self-reports, observed interaction turns, constructed illustrative examples, and cited literature; tight generalization boundaries. |
