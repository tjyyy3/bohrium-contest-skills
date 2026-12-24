---
name: research-frontier-trend-analysis
description: Systematic scientific literature synthesis, temporal bibliometrics, topic and method evolution tracking, multi-criteria representative work selection, and evidence-anchored research gap analysis with strict source back-linking and forecasting boundaries. Use when solving research frontier and trend analysis tasks (研究前沿与趋势分析, 文献综述, 时间趋势, 主题演化, 代表性工作, 研究空白识别), executing Harbor /input/case.json literature review pipelines, or auditing whether claimed trends and gaps are backed by verifiable corpus statistics.
---

# Research Frontier & Trend Analysis Skill

Deliver verifiable, source-grounded literature trend synthesis rather than unverified "top-N search summaries." Every trend claim, topic transition, representative paper, and research gap must trace back to concrete corpus records (`record_id`, `source_file`, `locator`), explicitly disclose its date basis and search scope, and separate **Observed Facts**, **Bounded Inferences**, and **Uncertain / Indeterminate Items**.

## 1. Core Principles & Anti-Pitfalls

Never commit these common LLM literature-review errors:
1. **Top-K != Frontier**: Never treat top search hits or keyword frequency alone as a research frontier. Compute annual counts, within-window shares, YoY changes, burst z-scores, and inflection points.
2. **Date-Basis Blindness**: Always distinguish `published_year`, `online_year`, `preprint_year`, `inferred_from_text`, and `missing`. Preprint dates can lead journal publication by 1–2 years; partial final years can mimic decline.
3. **Terminology Drift = Fake Novelty**: Consolidate known aliases and check early-vs-late contextual similarity (`terminology_drift`) before declaring a renamed concept a brand-new topic. Watch for homonyms (`homonym_warnings`).
4. **Raw-Citation Bias in Representative Works**: Never select representative works solely by raw total citations (which penalizes recent breakthroughs and hides long-tail method originators). Select across four explicit roles: `foundational_pioneer` / `topic_originator`, `high_velocity_impact` (age-normalized), `cross_topic_bridge`, and recent-phase exemplars.
5. **Zero Search Hits != Research Gap**: Never infer a global gap just because a keyword did not appear. Anchor gaps in positive evidence (recurring unsolved limitations, scale/regime failures, unresolved empirical conflicts) or explicitly scope-bounded unexplored cells (`bounded_matrix_unexplored_cell`) marked as requiring targeted retrieval verification.
6. **Zero Fabrication**: Read actual `/input/` files (including PDFs). Never invent years, citations, metrics, or software state. Emit honest partial/insufficient statuses when data are sparse, single-year, undated, or malformed.

## 2. Repository Layout & Dependencies

- **Runtime**: Python 3.12+ standard library only (`python -B -X utf8`). Zero mandatory third-party packages.
- **Optional PDF text extraction**: Uses `pdftotext` (Poppler), `pypdf`, `PyPDF2`, or `fitz` if installed; if unavailable or scanned-image PDF returns empty text, logs `pdf_extractor_unavailable` or `pdf_empty_or_scanned_needs_ocr` so the agent can invoke `pdf-render-tool` / `ocr-tool` cleanly.
- **Scripts**:
  - `scripts/ingest_corpus.py`: Multi-format ingestor (`.json`, `.jsonl`, `.ndjson`, `.csv`, `.tsv`, `.bib`, `.ris`, `.md`, `.txt`, `.pdf`), DOI/title deduplicator, date-basis auditor, screening metadata preserver.
  - `scripts/analyze_trends.py`: Temporal bibliometrics, phase segmentation, topic/method evolution, terminology drift & homonym detector, multi-role representative selector, conflict & gap analyzer, tripartite boundary builder.
  - `scripts/validate_contract.py`: Strict validator for arbitrary `output_contract` schemas (JSON Schema, template dict, field list, or default Harbor contract), numeric finiteness (`no NaN/Inf`), zero `null` policy, and `record_id` citation grounding.
  - `scripts/run_pipeline.py`: Single-command end-to-end pipeline producing `normalized_corpus.json`, `analysis.json`, `evidence_matrix.json`, `trend_report.md`, `result.json`, and `validation_report.json`.
- **References**:
  - `references/methodology-and-metrics.md`: Formal definitions for burst z-scores, turning points, phase segmentation, lifecycle labels, age-normalized impact, and gap rules.
  - `references/harbor-execution-guide.md`: Exact Harbor `/input/case.json`, `/app/work`, `/app/output/result.json` workflow and `output_contract` mapping.
  - `references/default-taxonomy-aliases.json`: Baseline scientific terminology-drift and method-alias lexicon (overridden/extended by `case.json`).

## 3. Standard Execution Workflow

### Step 1 — Inspect the Task Contract & Raw Inputs
Read `/input/case.json` and `/input/task.md` (or local case files) before running scripts:
- Extract `case_id`, `research_question`, `search_scope`, `inclusion_rules`, `exclusion_rules`, and `output_contract`.
- Check what actual source files exist in `/input/` (PDFs, BibTeX, CSV, JSON, Markdown). If PDFs are scanned images (`pdf_empty_or_scanned_needs_ocr`), extract text via available OCR/render tools into `.txt` sidecars or structured records before re-running ingestion.

### Step 2 — Run the Deterministic Analysis Pipeline
Run the one-shot pipeline into `/app/work` (intermediate) or `/app/output` (final):

```bash
python -B -X utf8 scripts/run_pipeline.py \
  --case /input/case.json \
  --input-dir /input \
  --out-dir /app/output
```

Or run stages individually when customizing `taxonomy`:

```bash
python -B -X utf8 scripts/ingest_corpus.py \
  --case /input/case.json --input-dir /input --out /app/work/corpus.json

python -B -X utf8 scripts/analyze_trends.py \
  --corpus /app/work/corpus.json \
  --taxonomy references/default-taxonomy-aliases.json \
  --out /app/work/analysis.json
```

### Step 3 — Domain-Specific Qualitative Verification & Enrichment
Inspect `/app/output/trend_report.md`, `/app/output/analysis.json`, and `/app/output/evidence_matrix.json`:
1. Verify any `terminology_drift` (`candidate_unlabeled_rebranding`) and `homonym_warnings` against the source abstracts/full text. Add domain-specific aliases to a temporary taxonomy JSON in `/app/work/custom_taxonomy.json` if needed and re-run.
2. When full-text PDFs/Markdown contain deep qualitative details (exact equations, experimental regimes, boundary conditions, nuanced reviewer disagreements) beyond structured fields, enrich the narrative fields (`executive_summary`, `research_product`, `evidence_matrix`, `uncertainty`) in `/app/output/result.json` while keeping every claim strictly anchored to existing `record_id`s and exact locators.
3. Ensure strict tripartite separation in all prose:
   - **Observed Facts**: Counts, shares, dates, explicitly stated quotes/values.
   - **Bounded Inferences**: Phase shifts, paradigm rises, convergence/branching conditioned on corpus scope.
   - **Uncertain / Indeterminate**: Undated papers, preprint lag, partial-year truncation, conflicting findings, retrieval coverage limits.

### Step 4 — Validate Contract & Provenance Before Finishing
Always run the strict contract validator after any manual or scripted edit to `/app/output/result.json`:

```bash
python -B -X utf8 scripts/validate_contract.py \
  --result /app/output/result.json \
  --case /input/case.json \
  --corpus /app/output/normalized_corpus.json \
  --out /app/output/validation_report.json
```

Do not finish until `validation_report.json` reports `"valid": true` (`exit code 0`), confirming:
- Exact `case_id` match and all `output_contract` fields satisfied.
- Zero `NaN`, `Inf`, or `null` values.
- Zero orphan `record_id` citations (every cited work exists in `sources` / `evidence_matrix`).
- Every claimed `research_gap` carries both `search_scope_checked` and `evidence_record_ids` / `evidence_refs`.

## 4. Edge-Case & Failure Handling Protocol

| Condition | Automated Detection & Behavior | Agent Action Required |
|---|---|---|
| Empty input (`0` usable records) | Emits `status="insufficient_data"`, `temporal_adequacy="empty"`, zero fabricated trends. | Report exact scanned paths and missing data honestly in `uncertainty`. |
| Single-year or `<3` distinct years | Sets `temporal_adequacy="single_year"` or `"sparse"`; suppresses YoY/CAGR/burst z-scores. | Do not invent multi-year slopes; frame output as cross-sectional snapshot. |
| Missing or conflicting dates | Logs `missing_years` and `date_basis_spread`; excludes undated works from annual curve while keeping them in `evidence_matrix`. | Explain how missing/preprint dates bound temporal conclusions. |
| Partial final year | Flags `partial_final_year_warning` when final year drops `>40%` below prior 2-year average; excludes it from CAGR endpoint. | Never interpret an incomplete indexing year as field decline. |
| Conflicting trends / findings | Emits `conflicting_evidence` (stance opposition, sub-corpus directional divergence, contradiction cues). | Preserve both sides with `record_id` citations; escalate to `unresolved_empirical_conflict` gap. |
| Malformed records / scanned PDFs | Skips broken JSON/CSV rows with line locators in `ingestion_audit.warnings`; flags scanned PDFs. | Repair via OCR/render tools if available, or document exact degraded coverage. |

## 5. Applicability Boundaries

- **Appropriate for**: Scoped scientific literature reviews, cross-year bibliometric trend checks, subfield evolution mapping, representative paper curation, and gap/conflict auditing over local corpora (JSON, CSV, BibTeX, RIS, Markdown, PDF).
- **Not appropriate for**: Unbounded global novelty claims without external database verification, live web crawling when offline, or statistical effect-size meta-analysis when primary studies lack numerical variance/sample tables.
