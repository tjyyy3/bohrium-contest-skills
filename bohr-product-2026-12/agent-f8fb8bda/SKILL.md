---
name: deep-research-evidence-synthesis
description: Disciplined, verifiable deep-research and literature evidence-synthesis workflow with structured question decomposition (DAG dependencies & screening rules), wave-planned multi-angle/adversarial retrieval, multi-format source ingestion (JSON/XML/MD/CSV/PDF), locator-pinned evidence matrix compilation, deterministic claim-to-source and contradiction auditing, MECE synthesis with in-sentence cross-comparison, epistemic boundary tagging (material_fact vs reasonable_inference vs cannot_determine), and strict Harbor output_contract validation. Use whenever solving multi-step literature reviews, systematic screening, trend analysis, or research-evaluation tasks requiring reproducible tool traces and verifiable evidence chains.
---

# Deep Research & Literature Evidence Synthesis Skill

This Skill enforces an auditable, offline-verifiable workflow for scientific deep research: **decompose first -> plan retrieval waves -> ingest & screen actual files -> compile locator-pinned evidence matrix -> verify every claim & contradiction -> synthesize MECE conclusions with explicit uncertainty boundaries**.

## When to Trigger

Use this Skill whenever a scientific task requires:
- Multi-step literature synthesis, systematic screening, trend analysis, or bounded topic evaluation across multiple papers/records (`/input/case.json`, `/input/task.md`, JSON/XML/MD/CSV/PDF files).
- Explicit research question decomposition with sub-question dependencies, inclusion/exclusion rules, and stopping criteria.
- Locator-pinned evidence matrices where every claim maps 1-to-1 to a real source and verbatim quote, contradictions are resolved by condition analysis rather than averaged away, and research gaps are grounded in retrieval/coverage evidence.
- Strict compliance with the Harbor runtime contract (`/input/case.json` -> `/app/work` -> `/app/output/result.json`).

Do NOT use this Skill to fabricate missing experimental results, guess unreadable scanned PDFs, or bypass single-paper detailed methodology audits / full-paper translation.

## Package Layout

Relative to the Skill root (`/skills/weekly-skill` in Harbor):
- `scripts/pipeline.py` — Unified CLI (`inspect`, `plan`, `verify`, `finalize`, `validate`, `run-bundle`).
- `scripts/ingest_sources.py` — Multi-format ingestion (`json`, `xml`, `md`, `txt`, `csv`, `tsv`, `pdf`), root-metadata isolation, multi-format deduplication, and unreadable-PDF guarding.
- `scripts/plan_compiler.py` — Research-plan DAG compiler (topological execution waves, cycle detection, duplicate-query detection, perspective audit) and evidence-matrix / CSV compiler.
- `scripts/verify_claims.py` — Deterministic claim-to-source verification ladder (existence, locator type guard, verbatim quote match, numeric/negation drift), contradiction & condition-analysis auditor, coverage checker, and in-sentence cross-comparison counter.
- `scripts/validate_output.py` — Dynamic `/input/case.json` `output_contract` validator, finiteness/placeholder guard, honest-status guard, and final report/CSV/JSON assembler.
- `scripts/common.py` — Shared UTF-8 I/O, hashing, trace logging (`trace.jsonl`), and normalization helpers.
- `config/output_schema.json` — Formal schema for `result.json`.
- `references/research-protocol.md` — Question decomposition, verification ladder, epistemic calibration, and MECE synthesis standards.
- `references/contradiction-and-gap-guide.md` — Condition-analysis rules for conflicts and non-boilerplate gap taxonomy.
- `examples/` — Clearly labeled illustrative synthetic example (`examples/sample_case`, `examples/sample_work`, `examples/README.md`).
- `tests/run_self_tests.py` — Offline self-test suite.

Always invoke Python scripts with `python -B -X utf8` to ensure UTF-8 I/O and prevent `__pycache__` artifacts.

## End-to-End Execution Protocol

### Step 1: Inspect Input Contract & Ingest Actual Sources
Never assume source contents from folder names or domain labels. Read `/input/task.md` and run:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py inspect \
  --input-dir /input \
  --work-dir /app/work
```

Inspect `/app/work/case_inspection.json` and `/app/work/corpus_index.json`:
1. Record exact `case_id`, declared `research_questions`, `constraints`, and every key/file in `output_contract`.
2. Check `source_count`, `corrupted_files`, and `unreadable_pdfs`.
3. If `status == "failed"` (no readable inputs), do NOT fabricate evidence: proceed directly to Step 5 (`finalize`) to emit an honest `status: "failed"` deliverable.

### Step 2: Question Decomposition & Wave-Planned Search Protocol
Author `/app/work/research_plan.json` (see `references/research-protocol.md`), decomposing each top-level `RQ` into structured sub-questions (`sq_id`) with:
- `parent_rq`, `object`, `mechanism_or_variable`, `method_or_intervention`, `time_range`, `comparison_axis`, `evidence_requirement`
- `depends_on` (acyclic dependencies separating parallel **Wave 1** passes from dependent **Wave 2+** passes)
- `perspective` covering **multi-angle / adversarial lenses**: `mainstream`, `critic_or_counter`, `methodology_or_confounder`, `application_or_boundary`
- `search_query`, `source_scope`, `inclusion_rules`, `exclusion_rules`, `stop_rule`

Compile and validate the DAG:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py plan \
  --inspection /app/work/case_inspection.json \
  --plan /app/work/research_plan.json \
  --work-dir /app/work
```

Fix any dependency cycles, unmapped `RQ`s, missing fields, or duplicate high-overlap query warnings before screening.

### Step 3: Systematic Screening & Evidence Extraction
Read the actual paragraphs/pages inside `/app/work/corpus_index.json` wave by wave and author:
1. `/app/work/screening_log.json` — Every `source_id` in `corpus_index.json` receives `decision` (`"included"` or `"excluded"`), `sq_ids`, and explicit `reason` tied to inclusion/exclusion rules.
2. `/app/work/evidence_records.json` — Extract comparable evidence rows (`evidence_id`, `sq_id`, `source_id`, `locator_type`, `locator_value`, exact verbatim `quote`, `epistemic_level`, `claim_text`, and `comparison_fields`: `system_or_population`, `intervention_or_method`, `condition_or_context`, `metric`, `value_or_outcome`, `direction`).
   - **Never** invent `pdf_page` locators when `pdf_page_available` is `false`.
   - **Never** copy root `case.json` metadata onto independent source records.
3. `/app/work/conflicts.json` — Whenever sources diverge on the same `(sq_id, metric)`, document both positions with `resolution_type` (`condition_explained` | `methodological_confound` | `unresolved_genuine_conflict`), concrete `condition_analysis`, and `scope_boundary`. Never collapse contradictions or dismiss them with boilerplate ("尚存争议" / "mixed results").
4. `/app/work/uncertainty_and_gaps.json` — Separate `material_facts`, `reasonable_inferences`, `cannot_determine`, `biases`, and evidence-backed `retrieval_gaps` (`corpus_absence`, `protocol_non_comparability`, `unmeasured_regime`, `source_degradation`).

### Step 4: MECE Synthesis & Deterministic Verification Gate
Author `/app/work/synthesis_draft.json` containing:
- `taxonomy_branches`: MECE analytical themes (never paper-by-paper summaries), each citing verified `evidence_ids` and containing **in-sentence cross-comparisons** comparing `>= 2` distinct `source_id`s along shared dimensions.
- `cross_branch_insights`: Bounded integrative conclusions emerging from the evidence matrix.
- `rq_answers`: Explicit answer per `RQ` with `answer_status` (`answered` | `partially_answered` | `cannot_determine`) and `supporting_evidence_ids`.

Run compilation and verification:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py verify \
  --corpus-index /app/work/corpus_index.json \
  --plan /app/work/research_plan_compiled.json \
  --screening /app/work/screening_log.json \
  --evidence /app/work/evidence_records.json \
  --conflicts /app/work/conflicts.json \
  --uncertainty /app/work/uncertainty_and_gaps.json \
  --synthesis /app/work/synthesis_draft.json \
  --work-dir /app/work
```

Inspect `/app/work/verification_report.json`:
- Repair any `CRITICAL` (`MISSING_SOURCE`, `FABRICATED_PDF_PAGE`, `LOCATOR_MISMATCH`, `UNVERIFIED_QUOTE`, `UNADDRESSED_CONFLICT`, `BOILERPLATE_CONFLICT_DISMISSAL`, `UNSUPPORTED_RQ_ANSWER`) or `MAJOR` (`NUMERIC_UNGROUNDED`, `NEGATION_POLARITY_ALERT`, `SILENT_COVERAGE_GAP`, `NO_IN_SENTENCE_CROSS_COMPARISON`, `OVERCLAIMED_RQ_STATUS`) defects and re-run `verify`.
- Log intentional revisions in `/app/work/change_records.json`.

### Step 5: Assemble & Validate Final Output Bundle
Save early and validate cleanly against `/input/case.json`:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py finalize \
  --work-dir /app/work \
  --output-dir /app/output \
  --case-json /input/case.json
```

This writes `/app/output/result.json`, `report.md`, `evidence_matrix.csv`, `trace.jsonl`, and `validation_report.json`, enforcing `NaN`/`Inf`-free JSON, zero placeholders, uniform CSV columns, and honest `status` (`ok` / `partial` / `cannot_determine` / `failed`).

## Budget & Failure Handling

- Respect Harbor limits (`64` requests / `900 s`): compile the plan in Turn 1–2, extract & verify incrementally, and run `finalize` early so an honest partial result is always persisted before timeout.
- **Corrupted or unreadable files**: Isolated in `corpus_index.json`; valid sources proceed with `status: "partial"`.
- **Zero coverage on a sub-question**: Recorded in `retrieval_gaps` / `cannot_determine`; never back-filled from parametric memory.
- **Offline verification**: Run `python -B -X utf8 tests/run_self_tests.py` inside the Skill directory to verify all modules offline.
