# Systematic Review Protocol & Appraisal Rubrics

This reference defines the reusable schemas, PRISMA 2020 flow equations, quality appraisal rubrics, and edge-case rules enforced by `scripts/screen_prisma.py`, `scripts/extract_synthesize.py`, `scripts/assemble_result.py`, and `validate_output.py`.

## 1. Question Decomposition Frameworks

Choose the structure matching the research question:
- **PICO** (Intervention / comparative effectiveness): `population`, `intervention`, `comparator`, `outcome`, `study_design`.
- **PEO** (Exposure / observational etiology): `population`, `exposure`, `outcome`, `study_design`.
- **PCC** (Scoping / prevalence / landscape): `population`, `concept`, `context`.

Every search query block must trace directly to one or more PICO/PEO/PCC elements and record:
- `query_id`, `database`, `fields` (e.g., `Title/Abstract + MeSH`, `ti,ab,kw`),
- `expression` (exact Boolean query with controlled terms and synonyms),
- `intent` (what facet/recall gap this query targets),
- `date_range`, `language_limit`, `search_date`, `hits`.

## 2. Eligibility Criteria & Precedence

Define clauses before screening and freeze `protocol_version` (e.g., `v1.0`):
- **Inclusion (`IC-01`, `IC-02`, ...)**: `id`, `domain`, `rule`, optional `keywords_any`.
- **Exclusion (`EC-01`, `EC-02`, ...)**: `id`, `domain`, `rule`, optional declarative bounds (`min_year`, `max_year`, `languages_allowed`, `languages_exclude`, `study_types_exclude`, `keywords_exclude`).
- **Precedence**: ordered list of `EC-*` IDs so conflicting triggers resolve deterministically. Any post-freeze rule change must be logged in `change_records` with timestamp, reason, and affected records.

## 3. PRISMA 2020 Flow Balance Equations

`screen_prisma.py` and `validate_output.py` enforce five exact arithmetic invariants:
1. `records_identified - duplicates_removed == records_screened`
2. `records_screened == title_abstract_included + title_abstract_excluded + title_abstract_pending`
3. `reports_sought_for_retrieval == title_abstract_included`
4. `reports_sought_for_retrieval == reports_not_retrieved + reports_assessed_for_eligibility`
5. `reports_assessed_for_eligibility == studies_included + full_text_excluded + full_text_pending`

### Critical Separation Rules
- **Duplicates**: Deduplicate deterministically by normalized DOI -> PMID -> `(normalized_title, year)`. Near-duplicates (`title_jaccard >= 0.88`) with author or year conflicts are retained and flagged in `ambiguous_duplicates`, never silently dropped.
- **Unretrieved Full Texts**: Records passing Stage 1 whose full text cannot be retrieved (`full_text_status` in `{"unavailable", "missing", "metadata_only", "paywalled", "not_retrieved"}`) MUST enter `reports_not_retrieved` and `unverified_or_missing_full_texts`. They must NOT enter `full_text_excluded` or `studies_included`.
- **Dual-Reviewer Disagreements**: When `reviewer_a != reviewer_b` without `adjudicated_by`/`adjudication_note`, `unresolved_disagreements` increments and `status.code` cannot be `"success"`.

## 4. Quality / Risk-of-Bias Appraisal Rubrics

Select the rubric matching included study designs:
- **Randomized trials**: RoB 2 domains (randomization, deviations from intended interventions, missing outcome data, outcome measurement, selective reporting).
- **Non-randomized / observational**: ROBINS-I or Newcastle-Ottawa (selection, confounding/comparability, exposure/outcome ascertainment, follow-up/reporting).
- **Computational / benchmark / reader evaluations**: dataset split & leakage control, corpus/retrieval confounding, baseline parity, outcome grading blinding, selective metric reporting.

Each study entry records:
- `study_id`, `tool`, `domains` (`[{domain, judgment, evidence_locator}]`),
- `overall_quality` in `{"high", "moderate", "low", "unclear"}`,
- `evidence_locator` (concrete file/page/section),
- `synthesis_impact` (how study quality weights or limits claims).

## 5. Contradiction & Heterogeneity Accounting

`extract_synthesize.py` groups `extraction_matrix` rows by `(outcome_domain, comparison_axis)`. When non-`unclear` `effect_direction` values diverge (e.g., `positive` vs `negative` or `null`), it creates a `conflict_matrix` entry listing all conflicting studies, design/quality/population differences, `moderator_hypotheses`, and `resolution_status` (`unresolved_conflict`, `explained_by_moderator`, or `bounded_conditional`).

## 6. Edge-Case & Failure Handling Matrix

| Condition | Handling | Honest `status.code` |
|---|---|---|
| `records` missing / null and no queries | No counts fabricated; `limits` explains missing corpus | `unable_to_determine` |
| `queries` present, `records == []` | All PRISMA counts `0`; `limits` distinguishes zero hits vs missing export | `partial` |
| Full text unavailable after Stage 1 | Counted in `reports_not_retrieved` + `unverified_or_missing_full_texts` | `partial` |
| Unresolved dual-reviewer disagreement | Logged in `disagreements`; blocks finalization | `partial` |
| Opposing study findings | Recorded in `conflict_matrix` + `uncertainties` | `success` (if accounted & bounded) or `partial` |
| Claim cites excluded/missing study | Flagged in `backlink_errors`; `validate_output.py` exits `1` | `partial` / invalid |
