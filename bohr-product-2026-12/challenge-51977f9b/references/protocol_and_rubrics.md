# Systematic Review Protocol, Appraisal & Meta-Analysis Rubrics

This reference defines the schemas, PRISMA 2020 conservation equations, RoB/GRADE rubrics, quantitative pooling gates, and honest-status rules enforced by `scripts/run_review.py` (`screen_prisma.py` -> `extract_synthesize.py` -> `assemble_result.py`) and `validate_output.py`.

## 1. Question Decomposition Frameworks

Select the framework matching the research question (supply under `question_framework` or directly under `pico`, `peco`, `peo`, or `pcc`):
- **PICO** (Intervention / comparative effectiveness): `population`, `intervention`, `comparator`, `outcome`, `study_design`.
- **PECO** (Observational exposure with comparator): `population`, `exposure`, `comparator`, `outcome`, `study_design`.
- **PEO** (Exposure / etiology / prognostic factor): `population`, `exposure`, `outcome`, `study_design`.
- **PCC** (Scoping / prevalence / evidence landscape): `population`, `concept`, `context`.

Every search query block in `search_strategy.queries` must record:
- `query_id`, `database`, `fields` (e.g., `Title/Abstract + MeSH`, `ti,ab,kw`),
- `expression` (executable Boolean query with controlled vocabulary + free-text synonyms),
- `intent` (facet or recall gap targeted),
- `date_range`, `language_limit`, `search_date`, `hits`.

## 2. Eligibility Criteria, Precedence & Versioning

Freeze criteria before screening with `protocol_version` (e.g., `v1.0`):
- **Inclusion (`IC-01`, `IC-02`, ...)**: `id`, `domain`, `rule`, optional `keywords_any`.
- **Exclusion (`EC-01`, `EC-02`, ...)**: `id`, `domain`, `rule`, optional declarative filters (`min_year`, `max_year`, `languages_allowed`, `languages_exclude`, `study_types_exclude`, `exclude_preprints`, `keywords_exclude`).
- **Precedence**: ordered list of `EC-*` IDs so multi-clause conflicts resolve deterministically. Any post-freeze amendment MUST be logged in `change_records` with rationale and affected records.

## 3. PRISMA 2020 Conservation & Deduplication Rules

`screen_prisma.py` and `validate_output.py` enforce exact conservation:
1. `records_identified - duplicates_removed == records_screened`
2. `records_screened == title_abstract_included + title_abstract_excluded + title_abstract_pending`
3. `reports_sought_for_retrieval == title_abstract_included`
4. `reports_sought_for_retrieval == reports_not_retrieved + reports_assessed_for_eligibility`
5. `reports_assessed_for_eligibility == reports_of_included_studies + full_text_excluded + full_text_pending`
6. `studies_included <= reports_of_included_studies` (equal when 1 report = 1 study; strictly less when multiple reports map to one `study_id`)
7. `sum(by_database.values()) == records_identified`, `sum(exclusion_reasons_stage1.values()) == title_abstract_excluded`, `sum(exclusion_reasons_stage2.values()) == full_text_excluded`, `len(duplicates) == duplicates_removed`, `len(unverified_or_missing_full_texts) == reports_not_retrieved`.

### Critical Deduplication & Retrieval Separation
- **Preprint vs Published**: Matched via explicit `supersedes_record_id` / `superseded_by_record_id` or automatic title (`jaccard >= 0.88`) + overlapping author surnames + publication year proximity. The **peer-reviewed published record is always retained**; the superseded preprint is removed into `duplicates` with `method = "preprint_superseded_by_published"`.
- **Exact & Near-Duplicates**: Deduplicate deterministically by normalized DOI -> PMID -> arXiv ID -> `(normalized_title, year)`. Near-duplicates (`title_jaccard >= 0.88`) with author/year conflict are retained and flagged in `ambiguous_duplicates`.
- **Unretrieved Full Texts**: Records passing Stage 1 with `full_text_status` in `{"unavailable", "missing", "metadata_only", "paywalled", "not_retrieved"}` MUST route to `reports_not_retrieved` and `unverified_or_missing_full_texts`. Marking them full-text `include` or content `exclude` raises an error.

## 4. Quality / Risk-of-Bias & GRADE Certainty Rubrics

Select the rubric matching included study designs:
- **Randomized trials (RoB 2)**: randomization process, deviations from intended interventions, missing outcome data, outcome measurement, selective reporting (`low_risk`, `some_concerns`, `high_risk`). Any `high_risk` domain precludes `overall_quality = "high"`.
- **Non-randomized / observational (ROBINS-I / NOS)**: confounding, participant selection, exposure classification, deviations, missing data, outcome measurement, selective reporting (`low_risk`, `moderate_risk`, `serious_risk`, `critical_risk`, `no_information`; or NOS 0-9 stars: `7-9 = high`, `4-6 = moderate`, `0-3 = low`).
- **Computational / benchmark / reader evaluations**: dataset split & leakage control, retrieval/corpus confounding, baseline parity, blinded grading, selective metric reporting.

Each `synthesis.claims` entry carries GRADE `certainty` in `{"high", "moderate", "low", "very_low", "unclear"}`, optional `grade_domains` (`risk_of_bias`, `inconsistency`, `indirectness`, `imprecision`, `publication_bias`, `upgrading_factors`), `supporting_study_ids`, `evidence_locators`, and `boundary`.

## 5. Quantitative Meta-Analysis vs Narrative Synthesis Gate

`extract_synthesize.py` evaluates every `(outcome_domain, comparison_axis)` group:
- **Quantitative Meta-Analysis (`pooling_decision = "pooled"`)** runs ONLY when:
  1. `k >= 2` distinct studies with `poolable != false`,
  2. Identical non-empty `metric_name`, compatible `metric_unit` and `effect_scale`,
  3. Compatible study design family (RCTs are never silently pooled with observational studies),
  4. Finite numeric effect size AND positive `variance`, `se`, or valid 95% CI `[ci_low, ci_high]`.
- **Ratio scales (`OR`, `RR`, `HR`)** are strictly pooled on the natural-log scale and back-transformed via `exp()`.
- Computes exact Inverse-Variance Fixed-Effect, Cochran's $Q$, $df = k - 1$, $I^2 = \max(0, (Q - df)/Q) \times 100\%$, DerSimonian-Laird $\tau^2$, and Random-Effects estimate + 95% CI + two-sided z-test p-value. Recommends `random_effects_DL` whenever $I^2 \ge 50\%$ or $\tau^2 > 0$; flags caution when $I^2 \ge 75\%$.
- **Narrative Synthesis (`pooling_decision = "not_pooled"`)** is enforced whenever metrics, units, scales, or study designs are incompatible, or variance/CI is missing, recording exact `pooling_rationale`.

## 6. Calibrated Honest-Status Matrix

| Condition | Handling | Honest `status.code` |
|---|---|---|
| Full review complete (all retrievable reports assessed, extracted, appraised, valid backlinks) | Complete PRISMA flow, matrices, conflicts, limits | `success` |
| Minority unretrieved full text (`0 < not_retrieved <= assessed`, not `strict_retrieval`) | Isolated in `unverified_or_missing_full_texts` + disclosed in `uncertainties`/`limits` | `success` (caveated) |
| Prospective protocol (`review_mode = "prospective_protocol"`, queries + IC/EC frozen) | Protocol artifacts delivered; prospective scope stated in `limits` | `success` |
| `0` of `N` sought full texts assessed, OR majority/`strict_retrieval` unretrieved | Tracked in `reports_not_retrieved` + `uncertainties` | `partial` |
| Executed queries returned `0` records (`full_review`) | All PRISMA counts `0`; `limits` explains zero-hit search | `partial` |
| Pending screening, unresolved disagreement, missing extraction/appraisal, or backlink error | Logged explicitly; `validate_output.py` blocks `success` | `partial` |
| `records` missing/null and no queries | No counts fabricated; `limits` explains missing corpus | `unable_to_determine` |
