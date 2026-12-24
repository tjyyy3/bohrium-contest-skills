---
name: research-frontier-trend-analysis
description: Systematic scientific literature synthesis, temporal bibliometrics, date-basis sensitivity auditing, topic and method evolution tracking, citation-lag normalized representative work selection, and positive-evidence research gap analysis with strict verbatim source back-linking and forecasting boundaries. Use when solving research frontier and trend analysis tasks (研究前沿与趋势分析, 文献综述, 时间趋势, 主题演化, 代表性工作, 研究空白识别), executing Harbor /input/case.json literature review pipelines, or auditing whether claimed trends and gaps are backed by verifiable corpus statistics.
---

# Research Frontier & Trend Analysis Skill

Deliver verifiable, source-grounded literature trend synthesis rather than unverified "top-N search summaries." Every trend claim, phase transition, representative paper, contradiction, methodological bottleneck, and research gap must trace to concrete corpus records (`record_id`, `source_file`, `locator`), disclose its date basis and search scope, and strictly separate **Observed Facts**, **Bounded Inferences**, and **Uncertain / Indeterminate Items**.

## 1. Core Principles & Anti-Pitfalls

Never commit these common LLM literature-review distortions:
1. **Top-K != Frontier**: Never treat top search hits or raw keyword counts as a frontier. Compute continuous annual series, within-window shares, YoY rates, complete-year burst z-scores, turning points, and topic momentum.
2. **Date-Basis Blindness & Partial-Year Crashes**: Distinguish `published_year`, `online_year`, `preprint_year`, `metadata_year`, `inferred_from_text`, and `missing`. Preprints can lead journal publication by 1–2 years (`date_basis_sensitivity`). Guard incomplete final years (`partial_final_year_flagged`) via declared cutoffs, observed months, and >40% drop checks so an indexing cutoff is never reported as a field collapse.
3. **Terminology Drift != New Topic (and Homonyms != Unity)**: Consolidate domain synonyms and test early-vs-late contextual Jaccard (`terminology_drift`) before claiming a renamed concept is new. Flag polysemy (`homonym_warnings`) only when a term splits into two internally cohesive, mutually disjoint domain clusters.
4. **Raw-Citation Bias in Representative Works**: Never rank representative papers solely by raw total citations (which hides recent breakthroughs and long-tail originators). Normalize citations by publication age (`citations_per_year = citations / max(1, ref_year - year + 1)`) and select across roles: `foundational_pioneer`, `topic_originator`, `high_velocity_impact`, `cross_topic_bridge`, and `recent_phase_exemplar`.
5. **Zero Search Hits != Global Gap**: Anchor gaps in positive verbatim evidence (`methodological_bottleneck`, `recurring_unsolved_problem`, `documented_method_or_regime_limitation`, `unresolved_empirical_conflict`) or explicitly scope-bounded unexplored cells (`bounded_matrix_unexplored_cell`) marked as requiring targeted external verification.
6. **Zero Fabrication**: Read actual `/input/` files (Crossref, OpenAlex, EuropePMC, JSON/JSONL, CSV/TSV, BibTeX, RIS, Markdown/TXT, and real PDFs). Never invent years, citations, metrics, or software state.

## 2. Package Architecture (100% Aligned, Zero Unused Scripts)

- **Runtime**: Python 3.12+ standard library only (`python3 -B -X utf8`, `sys.dont_write_bytecode = True`). Zero mandatory third-party dependencies.
- **Installed Harbor Path**: `/skills/weekly-skill` (working directory `/app/work`, inputs `/input/`, outputs `/app/output/`).
- **Mandatory 2-Command CLI Entrypoints**:
  - `/skills/weekly-skill/scripts/run_pipeline.py` (Command 1): Orchestrates ingestion, analysis, contract-aligned `result.json` assembly, Markdown reporting, and initial validation.
  - `/skills/weekly-skill/scripts/validate_contract.py` (Command 2): Strict gatekeeper validating arbitrary `output_contract` schemas (JSON Schema, nested templates, field lists), finite JSON (`allow_nan=False`), zero `null`s, honest `status`, `record_id` grounding, and gap provenance.
- **Internal Pipeline Modules** (imported and executed by `run_pipeline.py`):
  - `/skills/weekly-skill/scripts/common.py`: UTF-8/finite JSON I/O, JATS/HTML stripping, OpenAlex `abstract_inverted_index` reconstruction, multi-basis year/month parsing, verbatim sentence extraction, and PDF text extraction (`pdftotext`/`pypdf`/`PyPDF2`/`fitz` with honest OCR fallback flags).
  - `/skills/weekly-skill/scripts/ingest_corpus.py`: Multi-format ingestor for flat/nested `case.json`, Crossref (`message.items`), OpenAlex (`results`), EuropePMC (`resultList.result`), CSV/TSV, BibTeX, RIS, Markdown/TXT, and PDF with DOI/title deduplication and double-count prevention.
  - `/skills/weekly-skill/scripts/analyze_trends.py`: Temporal bibliometrics, partial-year guard, date-basis sensitivity, topic/method lifecycles (`emerging`, `growing`, `mature_stable`, `plateauing`, `declining`, `transient_mid_phase`) & momentum, terminology drift, two-cluster homonym detection, age-normalized representative works, cross-paper contradictions, methodological bottlenecks, and tripartite conclusion boundaries.
- **References**:
  - `/skills/weekly-skill/references/default-taxonomy-aliases.json`: Baseline synonym, bottleneck, and conflict lexicon (extended/overridden by `case.json` or `--taxonomy`).
  - `/skills/weekly-skill/references/methodology-and-metrics.md`: Exact mathematical formulas and lifecycle/gap thresholds.
  - `/skills/weekly-skill/references/harbor-execution-guide.md`: Harbor runtime paths, scanned-PDF OCR recovery, and custom `output_contract` alignment.

## 3. Supported Raw Inputs & Date-Basis Priority

`run_pipeline.py` ingests heterogeneous inputs automatically without double-counting files already attached via `case.json`:
- **Structured & API Corpora**: Flat or nested `case.json` (`records`, `papers`, `inputs`, `corpus`, `materials`, string-path `sources`), Crossref (`message.items`, `date-parts`, JATS XML abstracts), OpenAlex (`results`, `abstract_inverted_index`, `authorships`), EuropePMC (`resultList.result`, `pubYear`, `abstractText`, `pubTypeList`), JSONL/NDJSON, CSV/TSV, BibTeX (`.bib`), RIS (`.ris`).
- **Full-Text Documents**: Markdown (`.md`), plain text (`.txt`), and real PDFs (`.pdf`) via `pdftotext` or installed Python PDF libraries (harness root prompts such as `/input/task.md` are preserved as metadata context, never mis-ingested as papers).
- **Date-Basis Resolution Order**: `published_year` -> `online_year` -> `preprint_year` -> `metadata_year` -> `inferred_from_text` -> `missing`. Whenever multiple date bases exist (or preprint + journal duplicates merge), both dates are preserved to compute `date_basis_sensitivity`.

## 4. Mandatory 2-Command Execution Workflow

Always invoke scripts via absolute `/skills/weekly-skill/...` paths and `python3 -B -X utf8` so execution is 100% CWD-independent from `/app/work`.

### Step 1 — Inspect Inputs & Run Command 1 (Deterministic Baseline Pipeline)
Read `/input/case.json` and `/input/task.md` first to confirm `case_id`, `research_question`, `search_scope`, screening rules, and `output_contract`. Then run Command 1 immediately to secure a complete, contract-validated baseline early inside the 64-turn / 900s budget:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --case /input/case.json \
  --input-dir /input \
  --out-dir /app/output
```

Command 1 writes `/app/output/result.json`, `/app/output/normalized_corpus.json`, `/app/output/analysis.json`, `/app/output/evidence_matrix.json`, `/app/output/trend_report.md`, and `/app/output/validation_report.json`.
- **Scanned PDF recovery**: If `normalized_corpus.json` logs `pdf_empty_or_scanned_needs_ocr:<file.pdf>`, render pages with `pdf-render-tool` + `ocr-tool` into `/app/work/ocr/<stem>.txt` and re-run Command 1 with `--files /app/work/ocr/<stem>.txt`.
- **Domain alias refinement**: If domain-specific synonyms or rebranding emerge during inspection, save them to `/app/work/custom_taxonomy.json` and re-run Command 1 with `--taxonomy /app/work/custom_taxonomy.json`.

### Step 2 — Qualitative Full-Text Verification & Result Enrichment
Inspect `/app/output/trend_report.md`, `/app/output/analysis.json`, and `/app/output/evidence_matrix.json`, and read actual `/input/` source documents when deep technical detail is needed:
1. Verify any `terminology_drift` (`candidate_unlabeled_rebranding`) and `homonym_warnings` against original abstracts/full text.
2. Confirm that every temporal claim reflects `year_basis_breakdown`, `date_basis_sensitivity`, and `partial_final_year_flagged`.
3. Enrich narrative synthesis (`executive_summary`, `research_product`, `evidence_matrix`, `uncertainty`, and any custom nested `output_contract` fields) in `/app/output/result.json` using verbatim source quotes and exact locators from `/app/output/normalized_corpus.json`.
4. Enforce strict tripartite separation across all prose:
   - **Observed Facts**: Verifiable counts, shares, dates, and verbatim quotes with `record_id` + `locator`.
   - **Bounded Inferences**: Lifecycle shifts, momentum, merges/splits, and paradigm transitions explicitly conditioned on `search_scope` and date basis.
   - **Uncertain / Indeterminate**: Undated works, preprint lag, partial-year cutoffs, conflicting findings, bottlenecks, and retrieval limits.

### Step 3 — Run Command 2 (Mandatory Final Contract & Provenance Gate)
After any edit to `/app/output/result.json` (and always as the final verification step), run Command 2:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/validate_contract.py \
  --result /app/output/result.json \
  --case /input/case.json \
  --corpus /app/output/normalized_corpus.json \
  --out /app/output/validation_report.json
```

Do NOT finish until `/app/output/validation_report.json` reports `"valid": true` (`exit code 0`), confirming:
- Exact `case_id` match and every `output_contract` key, nested path, enum, and type constraint satisfied.
- Zero `NaN`, `Inf`, or `null` values (`allow_nan=False`).
- Honest `status` calibration (`completed` forbidden on empty corpora; `partial_with_warnings` when sparse/single-year/undated/partial-year/malformed).
- Zero orphan `record_id` citations (every cited work exists in `sources` / `evidence_matrix`).
- Every `research_gap` carries both `search_scope_checked` and `evidence_record_ids` / `evidence_refs`.

## 5. Deliverable Output Contract Reference

Every run writes verifiable artifacts under `/app/output/` with strict schema alignment:

| Output Artifact / Key | Required Content & Grounding Contract |
|---|---|
| `result.json` -> `case_id`, `status` | Exact `case_id` from `/input/case.json`; honest `status` (`completed`, `partial_with_warnings`, or `insufficient_data`). |
| `result.json` -> `research_product` | `temporal_trends` (with `date_basis_sensitivity` & `partial_final_year_flagged`), `topic_evolution` (phases, lifecycles, momentum, drift, homonyms, merges/splits, `method_evolution`), `representative_works` (age-normalized), `conflicting_evidence`, `research_gaps`, and `conclusion_boundaries`. |
| `result.json` -> `evidence_matrix` | Per-record screening status, `year_basis`, `age_years`, `citations_per_year`, topics/methods, verbatim excerpts, `source_file`, and `locator`. |
| `result.json` -> `sources`, `uncertainty`, `change_records` | Complete source provenance list, aggregated warnings/indeterminate items/forecasting boundaries, and UTC stage execution log. |
| `trend_report.md` & `validation_report.json` | Human-auditable synthesis tables with inline `record_id` locators plus machine-verifiable contract validation receipt (`"valid": true`). |

## 6. Edge-Case & Failure Handling Protocol

| Condition | Automated Detection & Behavior | Agent Action Required |
|---|---|---|
| Empty input (`0` usable records) | Emits `status="insufficient_data"`, `temporal_adequacy="empty"`, zero fabricated trends/gaps. | Report scanned paths and missing inputs honestly in `uncertainty`. |
| Single-year or sparse (`<3` yrs / `<4` recs) | Sets `status="partial_with_warnings"`, `temporal_adequacy="single_year"` or `"sparse"`; suppresses CAGR/burst z-scores on single year. | Frame as cross-sectional snapshot or low-power window; do not extrapolate slopes. |
| Missing or multi-basis dates | Logs `missing_years`, `date_basis_spread`, and `date_basis_sensitivity`; excludes undated works from annual curve while retaining them in `evidence_matrix`. | Report how preprint/online lag shifts or preserves peak/phase conclusions. |
| Partial final year | Detects via `partial_final_year`, `date_window`/`cutoff_date`, observed months, or `>40%` drop; flags `is_partial_year=true` and excludes from CAGR & burst baseline. | Never present an incomplete indexing year as field decline. |
| Cross-paper contradictions & bottlenecks | Detects explicit/inferred opposing findings, sub-corpus divergence, contradiction cues, and `methodological_bottleneck` with verbatim sentence snippets. | Preserve both sides with `record_id` locators; never force false consensus. |
| Malformed rows / scanned PDFs | Skips corrupt JSONL/CSV rows with line locators; flags scanned/unextractable PDFs and downgrades `status` to `partial_with_warnings`. | Recover scanned PDFs via OCR tools or document exact degraded coverage. |

## 7. Applicability Boundaries

- **Appropriate for**: Scoped scientific literature reviews, cross-year bibliometric trend audits, subfield/method evolution mapping, multi-role representative paper curation, and positive-evidence gap/conflict/bottleneck synthesis over local corpora (Crossref, OpenAlex, EuropePMC, JSON, CSV, BibTeX, RIS, Markdown, PDF).
- **Not appropriate for**: Unbounded global novelty claims without external database verification, live web scraping in offline containers, or formal statistical effect-size meta-analysis when primary studies omit numerical variance/sample tables.
