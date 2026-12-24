---
name: systematic-literature-review
description: PRISMA-2020-aligned systematic literature review workflow covering PICO/PEO/PCC decomposition, reproducible Boolean search protocols, versioned eligibility criteria with precedence, deterministic deduplication and two-stage screening logs, structured extraction matrices, domain-based quality/risk-of-bias appraisal, contradiction accounting, and evidence-backlinked synthesis. Use for systematic reviews, scoping reviews, screening audits, and structured evidence synthesis; do not use for single-paper translation, prose polishing, or fabricating unverified searches/full texts.
---

# Systematic Literature Review Skill

Produce auditable, re-runnable systematic literature reviews where every included/excluded decision has a traceable criterion and locator, every synthesis claim backlinks to verified included studies, and every missing full text, disagreement, or contradiction is reported honestly.

## 1. Read First — Contract & Source Materials (No Assumptions)

1. Read `/input/case.json` and `/input/task.md` completely. Inspect every key, especially `case_id`, research question, constraints, available material paths, and `output_contract` (or `output_contract_fields` / `required_fields`).
2. Read the actual provided source files (PDFs, text, bibliographic exports, metadata tables) under the case material directory. Do **not** infer study methods or outcomes solely from filenames, titles, or labels.
3. Do **not** invent missing literature, search results, full texts, sample sizes, or statistical outputs. If materials or full texts are missing or unreadable, record them explicitly in `unverified_or_missing_full_texts`, `limits`, and `uncertainties`.

## 2. Scope & Non-Scope

- **In scope**: Research question decomposition, reproducible search query construction, clause-based eligibility criteria, two-stage screening + PRISMA flow accounting, structured data extraction, quality/risk-of-bias appraisal, evidence synthesis with backlinks, contradiction accounting, and research gap identification.
- **Out of scope**: Single-paper full translation, manuscript copy-editing/polishing, or claiming live web/database completeness beyond the provided or verified records.

## 3. Seven-Step Reproducible Workflow

### Step 1: Decompose the Research Question
- Structure the question using **PICO** (`population`, `intervention`, `comparator`, `outcome`, `study_design`), **PEO**, or **PCC** (see `references/protocol_and_rubrics.md`).
- Map every facet to inclusion/exclusion boundaries before looking at study outcomes.

### Step 2: Specify the Search Protocol
- Document each query in `search_strategy`: `query_id`, `database`, `fields`, `expression` (Boolean `AND`/`OR`/`NOT`, controlled vocabulary such as MeSH/Emtree + free-text synonyms), `intent`, `date_range`, `language_limit`, `search_date`, and `hits`.
- If queries were supplied by the case, preserve them verbatim and note any coverage or field limitations.

### Step 3: Freeze Clause-Based Eligibility Criteria (`IC-*` / `EC-*`)
- Define explicit inclusion (`IC-*`) and exclusion (`EC-*`) clauses with `protocol_version` (e.g., `v1.0`) and an ordered `precedence` list for resolving multi-clause conflicts.
- Do **not** silently relax criteria mid-screening; any necessary revision must be logged in `change_records` with reason and impact.

### Step 4: Deduplicate & Run Two-Stage Screening (`scripts/screen_prisma.py`)
- Prepare a structured screening input JSON (see `examples/sample_input.json`) containing `records` and stage decisions (or `--auto-apply-rules` for declarative metadata pre-screening).
- Run:
  ```bash
  python -B -X utf8 scripts/screen_prisma.py /app/work/review_input.json --out /app/work/screen_result.json
  ```
- Deterministic rules enforced by `screen_prisma.py`:
  - Deduplication by normalized DOI -> PMID -> `(normalized_title, year)`. Near-duplicates (`title_jaccard >= 0.88`) with author/year conflict are retained in `ambiguous_duplicates` for manual check.
  - Stage 1 (Title/Abstract) and Stage 2 (Full-Text) decisions record `criterion_id`, `reason`, `locator`, and optional `reviewer_a` / `reviewer_b` + `adjudicated_by` / `adjudication_note`.
  - Records passing Stage 1 whose full text is unavailable (`full_text_status` in `unavailable|missing|metadata_only|paywalled|not_retrieved`) are routed to `reports_not_retrieved` and `unverified_or_missing_full_texts`, **never** to `studies_included` or `full_text_excluded`.
  - Computes exact PRISMA 2020 flow counts (`records_identified` -> `duplicates_removed` -> `records_screened` -> `title_abstract_included`/`excluded` -> `reports_sought_for_retrieval` -> `reports_not_retrieved` -> `reports_assessed_for_eligibility` -> `studies_included`/`full_text_excluded`).

### Step 5: Extract Data, Appraise Quality & Account for Contradictions (`scripts/extract_synthesize.py`)
- Populate `extractions` (only for `included_studies`), `quality_appraisals`, `synthesis_claims`, `material_facts`, `reasonable_inferences`, `undetermined`, and `research_gaps`.
- Run:
  ```bash
  python -B -X utf8 scripts/extract_synthesize.py /app/work/review_input.json --screen /app/work/screen_result.json --out /app/work/synthesis_result.json
  ```
- Enforced checks:
  - Every `extraction_matrix` row carries `study_id`, `source_locator`, `study_design`, `population_or_object`, `intervention_or_exposure`, `comparator`, `outcome_domain`, `comparison_axis`, `metric_name`, `metric_value`, `effect_direction` (`positive|negative|null|mixed|unclear`), `sample_size`, `key_finding`, `study_limitations`.
  - Every `quality_appraisal` entry carries `tool`, `domains` (`domain`, `judgment`, `evidence_locator`), `overall_quality` (`high|moderate|low|unclear`), `evidence_locator`, and `synthesis_impact`.
  - Opposing `effect_direction` values within the same `(outcome_domain, comparison_axis)` are automatically flagged in `conflict_matrix` with study comparison tables and moderator hypotheses.
  - Every `synthesis.claims` item is audited against `included_studies` and `evidence_locators`; citing excluded or unretrieved studies raises `backlink_errors`.

### Step 6: Assemble Final Output (`scripts/assemble_result.py`)
- Merge screening, synthesis, and `/input/case.json` contract alignment:
  ```bash
  python -B -X utf8 scripts/assemble_result.py --screen /app/work/screen_result.json --synthesis /app/work/synthesis_result.json --case /input/case.json --out /app/output/result.json
  ```
- `assemble_result.py` automatically enforces honest `status.code`:
  - `unable_to_determine` when records are missing and no queries exist,
  - `partial` when queries return 0 hits, full texts are unretrieved, dual-reviewer disagreements are unresolved, screening is pending, extractions/appraisals are incomplete, or backlink errors exist,
  - `success` only when the full closed loop passes cleanly.

### Step 7: Validate Against `output_contract` & PRISMA Invariants (`validate_output.py`)
- Always validate before finishing:
  ```bash
  python -B -X utf8 validate_output.py /app/output/result.json --case /input/case.json
  ```
- Exit `0` confirms `RESULT: VALID` across arbitrary `case.json` `output_contract` schemas, PRISMA arithmetic equations, screening log counts, backlink integrity, contradiction accounting, finiteness (no `NaN`/`Inf`), and status honesty.

## 4. Output Schema Summary

Final `/app/output/result.json` contains:
- `case_id` (exact match to `/input/case.json`)
- `result`: `research_question`, `pico`, `protocol_version`, `search_strategy`, `eligibility_criteria`, `prisma_flow`, `duplicates`, `ambiguous_duplicates`, `screening_log`, `included_studies`, `unverified_or_missing_full_texts`, `disagreements`, `unresolved_disagreements`, `criterion_conflicts`, `extraction_matrix`, `quality_appraisal`, `heterogeneity_summary`, `conflict_matrix`, `synthesis` (`claims`, `material_facts`, `reasonable_inferences`, `undetermined`, `research_gaps`), `limits`
- `evidence`: non-empty list of `{material_id, locator, supports}`
- `status`: `{code: "success|partial|unable_to_determine|refused|failed", reason}`
- `uncertainties`: list of unresolved conflicts, missing full texts, and scope boundaries
- `change_records`: list of protocol/criteria amendments (empty `[]` if frozen unchanged)
- Plus any top-level fields required by the active `case.json` `output_contract`.

## 5. Exception & Failure Handling

- **Empty search vs missing export**: If `queries` exist and `records == []`, report `0` PRISMA counts, `status.code = "partial"`, and warn in `limits`; if `records` is null/absent without queries, report `status.code = "unable_to_determine"`.
- **Missing full text**: Route to `reports_not_retrieved` and `unverified_or_missing_full_texts`; never synthesize unverified outcomes.
- **Unresolved reviewer disagreement / clause conflict**: Record in `disagreements` / `criterion_conflicts`; downgrade `status.code` to `partial` until adjudicated.
- **Malformatted inputs**: Scripts exit with code `2` and diagnostic stderr without fabricating partial JSON.
