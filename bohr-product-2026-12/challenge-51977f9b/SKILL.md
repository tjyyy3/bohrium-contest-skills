---
name: systematic-literature-review
description: PRISMA-2020-aligned systematic literature review and evidence synthesis workflow covering PICO/PECO/PEO/PCC decomposition, reproducible Boolean search protocols, versioned IC/EC eligibility criteria with precedence, deterministic deduplication (including preprint-vs-published and multi-report tracking), two-stage screening logs, structured extraction with verbatim quotes and exact locators, RoB2/ROBINS-I/NOS appraisal, GRADE certainty calibration, gated quantitative meta-analysis (I^2, fixed-effect IV, DerSimonian-Laird random-effects) vs narrative synthesis, contradiction accounting, and dynamic output_contract assembly. Use for systematic reviews, scoping reviews, prospective review protocols, screening audits, and evidence synthesis; do not use for single-paper translation, prose polishing, or fabricating unverified searches/full texts.
---

# Systematic Literature Review Skill

Deliver auditable, re-runnable PRISMA 2020 systematic literature reviews and prospective review protocols where every screening decision cites a frozen criterion and source locator, every synthesis claim backlinks to verified included studies with verbatim quotes, incompatible outcomes are never pooled, and every missing full text, conflict, or scope limit is reported honestly.

## 1. Read First — Contract & Actual Source Materials

1. Inspect `/input/case.json` and `/input/task.md` completely. Check `case_id` (or `id`), the concrete research question, domain constraints, provided file paths, and every required field in `output_contract` / `required_fields` / `schema` (including nested dotted paths).
2. Read **every actual source file** provided under `/input/` (PDFs, `.txt`, `.md`, `.csv`, `.json`, `.bib`, `.ris`). For PDFs, extract real page-indexed text using `pdftotext` or Python (`pypdf` / `fitz` / `pdfplumber`) rather than inferring study design, outcomes, or sample sizes from filenames, titles, or labels.
3. Never fabricate search hits, bibliographic records, full texts, sample sizes, effect sizes, confidence intervals, or p-values. Do not claim global literature completeness or completed experiments beyond verified inputs.
4. Save honest progress under `/app/work` early and write the final validated deliverable to `/app/output/result.json`.

## 2. Scope & Non-Scope

- **In scope**: PICO/PECO/PEO/PCC decomposition, executable Boolean search strategies, versioned eligibility rules with precedence, deduplication (exact + preprint-vs-published + ambiguous near-duplicate retention), two-stage screening & PRISMA 2020 conservation, multi-report study tracking, structured extraction with verbatim quotes, RoB2/ROBINS-I/NOS quality appraisal, GRADE certainty calibration, gated meta-analysis vs narrative synthesis, contradiction matrices, research gaps, and prospective review protocols.
- **Out of scope**: Single-paper full translation, manuscript copy-editing/polishing, or claiming live external database coverage not present in verified records.

## 3. Mandatory 2-Command Harbor Workflow

Work under `/app/work`; write final validated output to `/app/output/result.json`.

### Step A — Inspect `/input/` & Build `/app/work/review_input.json`
1. List all files in `/input/` and read `/input/case.json`, `/input/task.md`, and every actual source document:
   - Text/table/bib exports (`.txt`, `.md`, `.csv`, `.json`, `.ris`, `.bib`): read directly in UTF-8.
   - PDFs: extract real page-indexed text with `pdftotext -layout <file.pdf> -` or Python `pypdf`/`fitz` so every quote and table value carries an exact page/section locator (`<filename>#p<N>-<section>`).
2. Create `/app/work/review_input.json` (schema template in `/skills/weekly-skill/examples/sample_input.json` and `/skills/weekly-skill/references/protocol_and_rubrics.md`) with:
- `case_id`, `review_mode` (`"full_review"`, `"prospective_protocol"`, or `"screening_only"`), `research_question`, `question_framework` (or `pico` / `peco` / `peo` / `pcc`), `protocol_version`,
- `search_strategy`: `search_date`, `date_range`, `language_limit`, `databases`, and `queries` (`query_id`, `database`, `fields`, `expression`, `intent`, `hits`),
- `eligibility_criteria`: `version`, ordered `precedence`, `inclusion` (`IC-*`), and `exclusion` (`EC-*`),
- `records`: bibliographic metadata (`record_id`, `study_id`, `title`, `authors`, `year`, `doi`/`pmid`/`arxiv_id`, `source_db`, `publication_status`, `full_text_status`, `source_locator`) plus Stage 1 (`title_abstract`) and Stage 2 (`full_text`) decisions (`decision`, `criterion_id`, `reason`, `locator`, optional `verbatim_quote`, `reviewer_a`, `reviewer_b`, `adjudicated_by`, `adjudication_note`),
- `extractions`: included studies only — `study_id`, `source_locator`, `verbatim_quote`, `study_design`, `population_or_object`, `intervention_or_exposure`, `comparator`, `outcome_domain`, `comparison_axis`, `metric_name`, `metric_unit`, `effect_scale`, `effect_size`/`metric_value`, optional `se`/`variance`/`ci_low`/`ci_high` (only when reported in source), `effect_direction`, `sample_size`, `key_finding`, `study_limitations`,
- `quality_appraisals`: `study_id`, `tool` (`RoB 2`, `ROBINS-I`, `Newcastle-Ottawa Scale`, or domain rubric), `domains` (`domain`, `judgment`, `evidence_locator`), `overall_quality`, optional `nos_score`, `evidence_locator`, `synthesis_impact`,
- `contradictions` (moderator hypotheses & `resolution_status`), `synthesis_claims` (`claim_id`, `statement`, `supporting_study_ids`, `evidence_locators`, GRADE `certainty`, optional `grade_domains`, `boundary`), `material_facts`, `reasonable_inferences`, `undetermined`, `research_gaps`, `change_records`, and optional `contract_fields` for any extra top-level or nested `output_contract` fields.

### Command 1 — Run Deterministic Review Pipeline
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_review.py /app/work/review_input.json --case /input/case.json --out /app/output/result.json
```
- Atomically runs `screen_prisma` -> `extract_synthesize` -> `assemble_result` from any CWD (`--auto-apply-rules` available for declarative Stage 1 metadata pre-screening).
- Enforces finite JSON (`allow_nan=False`), schema-agnostic `case_id` & `output_contract` alignment, PRISMA 2020 conservation, quantitative pooling gates, `change_records` preservation, and calibrated honest `status`.

### Command 2 — Validate Output Contract & Scientific Invariants
```bash
python3 -B -X utf8 /skills/weekly-skill/validate_output.py /app/output/result.json --case /input/case.json
```
- Must exit `0` (`RESULT: VALID`) before finishing. If exit `1` or `2`, inspect stderr/stdout diagnostics, fix `/app/work/review_input.json`, and re-run Commands 1 and 2.

## 4. PRISMA 2020 & Evidence Synthesis Rules

### A. Question Framing, Search Protocol & Frozen Criteria
- Decompose into **PICO** (intervention), **PECO** (observational exposure with comparator), **PEO** (exposure/etiology), or **PCC** (scoping/landscape) before examining outcomes.
- Write executable Boolean search expressions (`AND`/`OR`/`NOT`, controlled vocabulary such as MeSH/Emtree + free-text synonyms, explicit fields, date range, language limit) per database.
- Freeze `IC-*` / `EC-*` clauses with explicit `precedence`. Never silently relax criteria mid-screening; log every amendment in `change_records` with rationale and affected records.

### B. Deduplication, Preprints, Multi-Report Studies & PRISMA Conservation
- Deterministic deduplication order: **preprint-vs-published** (always retain the peer-reviewed published record; remove superseded preprint as `preprint_superseded_by_published`) -> exact normalized **DOI** -> **PMID** -> **arXiv ID** -> `(normalized_title, year)`. Near-duplicates (`title_jaccard >= 0.88`) with author/year conflict are retained in `ambiguous_duplicates`.
- Multiple reports of the same underlying study (shared `study_id`) merge into one `included_studies` entry with `report_ids`, preserving `studies_included <= reports_of_included_studies`.
- **PRISMA 2020 exact conservation invariants**:
  1. `records_identified - duplicates_removed == records_screened`
  2. `records_screened == title_abstract_included + title_abstract_excluded + title_abstract_pending`
  3. `reports_sought_for_retrieval == title_abstract_included`
  4. `reports_sought_for_retrieval == reports_not_retrieved + reports_assessed_for_eligibility`
  5. `reports_assessed_for_eligibility == reports_of_included_studies + full_text_excluded + full_text_pending`
  6. `sum(by_database) == records_identified`; `sum(exclusion_reasons_stage1) == title_abstract_excluded`; `sum(exclusion_reasons_stage2) == full_text_excluded`; `len(duplicates) == duplicates_removed`; `len(unverified_or_missing_full_texts) == reports_not_retrieved`.
- **Strict unretrieved full-text isolation**: Records passing Stage 1 with `full_text_status` in `{unavailable, missing, metadata_only, paywalled, not_retrieved}` MUST use Stage 2 `decision: "not_retrieved"`. Never include them or perform content-based full-text exclusion on them.

### C. Appraisal (RoB2 / ROBINS-I / NOS) & GRADE Calibration
- Match appraisal tool to study design (RoB 2 for RCTs, ROBINS-I or NOS for observational studies, domain rubric for computational/benchmark studies) with domain-level `evidence_locator` and `synthesis_impact`.
- Enforce worst-domain coherence: any `high_risk` / `serious_risk` / `critical_risk` domain precludes `overall_quality: "high"`.
- Assign **GRADE** claim certainty (`high`, `moderate`, `low`, `very_low`, `unclear`) considering risk of bias, inconsistency, indirectness, imprecision, and publication bias. Never rate certainty `"high"` when resting solely on low-quality studies or unresolved conflicts.

### D. Meta-Analysis vs Narrative Synthesis (Never Pool Incompatible Outcomes)
- `run_review.py` gates quantitative pooling per `(outcome_domain, comparison_axis)`:
  - **Pool ONLY** when `k >= 2` distinct studies share identical `metric_name`, compatible `metric_unit` & `effect_scale`, compatible study design family (never pool RCT + observational silently), AND finite effect size + positive `variance`/`se`/95% CI.
  - Ratio measures (`OR`, `RR`, `HR`) are pooled strictly on the **natural-log scale** and back-transformed via `exp()`. Computes inverse-variance Fixed-Effect, Cochran's $Q$, $I^2$, DerSimonian-Laird $\tau^2$, and Random-Effects estimates + 95% CIs + two-sided p-values. Recommend random-effects when $I^2 \ge 50\%$ or $\tau^2 > 0$; caution when $I^2 \ge 75\%$.
  - Incompatible metrics, units, scales, or study designs—or missing SE/CI/variance—automatically route to `synthesis_method: "narrative_synthesis"` (`pooling_decision: "not_pooled"`) with explicit `pooling_rationale`.
- Opposing `effect_direction` values in any `(outcome_domain, comparison_axis)` are automatically logged in `conflict_matrix` and audited by `validate_output.py`.

## 5. Output Schema, Dynamic `output_contract` & Honest `status.code`

Final `/app/output/result.json` delivers:
- `case_id` (exact match to `/input/case.json`),
- `result`: `review_mode`, `research_question`, `pico`, `question_framework`, `protocol_version`, `search_strategy`, `eligibility_criteria`, `prisma_flow`, `duplicates`, `ambiguous_duplicates`, `screening_log`, `included_studies`, `unverified_or_missing_full_texts`, `disagreements`, `unresolved_disagreements`, `criterion_conflicts`, `extraction_matrix`, `quality_appraisal`, `heterogeneity_summary`, `meta_analysis`, `conflict_matrix`, `synthesis` (`claims`, `material_facts`, `reasonable_inferences`, `undetermined`, `research_gaps`, `certainty_warnings`), `limits`,
- `evidence`: non-empty list of `{material_id, locator, supports, verbatim_quote?}`,
- `status`: `{code, reason}`, `uncertainties`: list, `change_records`: list, plus any top-level or nested fields required by `case.json`'s `output_contract` (supplied via `contract_fields` or auto-surfaced from `result.*`).

### Calibrated `status.code` & Exception Handling

| Scenario | Pipeline Behavior | Honest `status.code` |
|---|---|---|
| Complete review (all retrievable reports assessed, extracted, appraised, valid backlinks) | Full matrices, meta-analysis/narrative synthesis, conflict accounting | `success` |
| Minority unretrieved full text (`0 < not_retrieved <= assessed`, not `strict_retrieval`) | Isolated in `unverified_or_missing_full_texts` + disclosed in `uncertainties`/`limits` | `success` |
| Complete prospective protocol (`review_mode: "prospective_protocol"`, queries + IC/EC frozen) | Protocol delivered; prospective limits explicitly disclosed | `success` |
| `0` of `N` sought full texts assessed, or majority/`strict_retrieval` unretrieved | Tracked in `reports_not_retrieved` + `uncertainties` | `partial` |
| Executed queries with `0` records (`full_review`), pending screening, unresolved disagreement, missing extraction/appraisal, or backlink error | Logged in `limits`/`uncertainties`; `validate_output.py` blocks `success` | `partial` |
| Corpus missing (`records` absent) and no queries | No fabricated counts; explains missing corpus in `limits` | `unable_to_determine` |
| Malformed JSON, `NaN`/`Inf`, or invalid stage decision | Scripts exit code `2` with diagnostic stderr | Exit `2` |

## 6. Source-Reading & Pre-Finish Audit Checklist

Before running Commands 1 and 2 and delivering `/app/output/result.json`, verify every item:
- **Actual files read**: Every provided file in `/input/` (PDFs extracted page-by-page, tables/text/exports parsed directly) was read; zero findings guessed from filenames or labels.
- **Exact record accounting**: Total records identified equals sum of per-database counts; duplicates, superseded preprints, multi-report studies, and unretrieved full texts are explicitly separated and conserved across all PRISMA 2020 boxes.
- **Exclusion & adjudication traceability**: Every excluded record names a frozen `IC-*`/`EC-*` criterion ID, concise reason, and source locator; any dual-reviewer disagreement has `adjudicated_by` / `adjudication_note` or remains flagged as unresolved (`status.code = "partial"`).
- **Verbatim quotes & exact locators**: Every extracted outcome and every `synthesis.claims` entry cites verified included `study_id`s, concrete `source_locator` / `evidence_locators` (file + page/section/table/line), and verbatim source quotes where applicable.
- **RoB, GRADE & pooling discipline**: Appraisal tool matches study design with worst-domain coherence; GRADE certainty matches risk of bias and consistency; incompatible metrics, units, scales, or study designs are never quantitatively pooled.
- **Honest scope & contract compliance**: Distinguish `material_facts`, `reasonable_inferences`, `undetermined`, and `research_gaps`; never claim global literature completeness or unexecuted experiments; record any mid-review protocol amendment in `change_records`; confirm Command 2 exits `0` (`RESULT: VALID`).

Consult `/skills/weekly-skill/references/protocol_and_rubrics.md` for full rubrics, PRISMA equations, and pooling rules.
