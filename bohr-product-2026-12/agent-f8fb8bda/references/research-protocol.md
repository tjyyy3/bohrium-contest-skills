# Deep Research, Contradiction Reconciliation & Evidence Synthesis Protocol

Operational standard for bounded Harbor runs (`64` model requests, `900 s` wall-clock, `16,384` tokens/response).

## 1. Sub-Question DAG Decomposition
Never flatten a research question into keyword paraphrases. Every `sq_id` in `research_plan.sub_questions` MUST define:
- `parent_rq`: Mapped top-level `RQ` (`RQ1`, `RQ2`, ...). Every declared `RQ` must have `>= 1` sub-question.
- `object`, `mechanism_or_variable`, `method_or_intervention`, `time_range`, `comparison_axis`, `evidence_requirement`.
- `depends_on`: Acyclic prerequisite `sq_id`s separating parallel **Wave 1** passes from dependent **Wave 2+** passes.
- `perspective`: Cover multi-angle / adversarial lenses (`mainstream`, `critic_or_counter`, `methodology_or_confounder`, `application_or_boundary`, `primary_synthesis`).
- `search_query`, `source_scope`, `inclusion_rules`, `exclusion_rules`, `stop_rule`.

## 2. Iterative Evidence Collection & Gap-Driven Replanning
1. Screen every source in `/app/work/corpus_index.json` into `screening_log` with explicit `decision` (`"included"` or `"excluded"`), `sq_ids`, and `reason`. Never cite an excluded source in `evidence_records`.
2. Track per-sub-question coverage (`coverage_matrix`). When Wave 1 reveals a `coverage_gap`, `conflict_detected`, `terminology_shift`, `source_degradation`, or `scope_refinement`, record a structured entry in `replanning_log`:
   `{"round": 2, "trigger_type": "...", "trigger_sq_id": "...", "action_taken": "...", "added_or_refined_sq_ids": [...], "stop_decision": "..."}`.
3. Stop once all corpus sources are screened and follow-up passes yield no new mechanisms or conflicting regimes.

## 3. Claim-to-Source Verification Ladder
Every `evidence_records` row is deterministically checked before entering `evidence_matrix`:
1. **Existence & Screening Guard**: `source_id` exists in `corpus_index.json` and was NOT excluded.
2. **Locator Integrity**: `locator_type` matches source reality (`paragraph_id`, `pdf_page`, `row_id`). **Never** fabricate `pdf_page` when `pdf_page_available` is `false`. **Never** inherit root `case.json` metadata onto separate files.
3. **Verbatim Quote & Fidelity**: `quote` matches verbatim (or whitespace-normalized) inside `locators[locator_value]`. Standalone numeric measurements in `value_or_outcome` and `claim_text` must appear in the cited passage, and negation polarity must never be reversed.
4. **Source Tiers**: `primary_empirical` > `systematic_review` > `preprint_or_working` (flag caveats) > `secondary_citation` (indirect) > `unverified` (never usable).

## 4. Contradiction & Methodological Conflict Reconciliation
When `>= 2` sources diverge on the same normalized metric (direction, magnitude, or feasibility):
- **Never** silently pick one side and **never** dismiss with boilerplate (`"mixed results"` / `"尚存争议"`).
- Record both positions in `conflicts[]` with verified `source_ids`, `evidence_ids`, substantive `condition_analysis` (comparing sample/system, protocol/pressure/temperature/rate, baseline/controls, or endpoint definition), and concrete `scope_boundary`.
- Assign exact `resolution_type`:
  - `condition_explained`: Divergence maps to distinct experimental/contextual regimes.
  - `methodological_confound`: Divergence stems from missing controls, bias, or measurement artifact.
  - `unresolved_genuine_conflict`: Comparable conditions still diverge — **must** also be logged in `uncertainty_and_gaps.cannot_determine`, and the parent `RQ` **must** be downgraded from `"answered"` to `"partially_answered"` or `"cannot_determine"`.

## 5. Non-Boilerplate Research Gaps & Epistemic Calibration
Separate every claim cleanly:
- `material_fact`: Directly stated in verified verbatim evidence with exact locator.
- `reasonable_inference`: Bounded cross-source synthesis explicitly citing `grounded_in` verified `evidence_id`s.
- `cannot_determine`: Unanswered sub-questions, unreadable/corrupted sources, or unresolved genuine conflicts — **never** back-fill from parametric memory.

Every `retrieval_gaps` item must cite `sq_id`, `gap_type` (`corpus_absence` | `protocol_non_comparability` | `unmeasured_regime` | `source_degradation`), concrete `description` (never generic `"more research is needed"`), and `impact`.

## 6. MECE Synthesis & Honest Status Calibration
- Organize `synthesis_draft.taxonomy_branches` by analytical theme/mechanism (MECE), never paper-by-paper summaries.
- Include **in-sentence cross-comparisons** comparing `>= 2` distinct verified sources (by `source_id` or `evidence_id`) in the same sentence along shared comparison dimensions.
- Calibrate `status` honestly: `"ok"` only when `0` CRITICAL/MAJOR issues, `>= 1` verified source & evidence item, and all RQs are `"answered"`; `"partial"` for documented gaps, unresolved conflicts, or corrupted/unreadable files; `"cannot_determine"` when all RQs are undetermined; `"failed"` when no readable corpus exists.
