---
name: deep-research-evidence-synthesis
description: Disciplined, offline-verifiable multi-step deep research and literature evidence-synthesis workflow featuring acyclic sub-question DAG decomposition, iterative gap-driven replanning with an explicit coverage matrix, multi-format corpus ingestion (JSON/JSONL/XML/HTML/MD/CSV/PDF), locator-pinned verbatim quote grounding, cross-source contradiction and methodological conflict reconciliation, epistemic boundary separation (material_fact vs reasonable_inference vs cannot_determine), and strict dynamic Harbor output_contract validation. Use whenever solving literature reviews, systematic screening, trend analysis, or research-evaluation tasks requiring reproducible tool traces and verifiable evidence chains.
---

# Deep Research & Literature Evidence Synthesis Skill

Enforces an auditable, offline-verifiable deep-research pipeline inside Harbor (`/skills/weekly-skill`, working in `/app/work`, reading `/input/`, writing `/app/output/result.json`): **inspect actual files -> decompose acyclic DAG & screen sources -> iteratively replan gaps -> compile locator-pinned evidence & reconcile conflicts -> deterministically verify & finalize**.

## When to Trigger

Use this Skill whenever a scientific task requires:
- Multi-step literature synthesis, systematic screening, trend analysis, or bounded topic evaluation over `/input/case.json`, `/input/task.md`, and multi-file corpora (`.json`, `.jsonl`, `.xml`, `.html`, `.md`, `.txt`, `.csv`, `.tsv`, `.pdf`).
- Verifiable sub-question DAG decomposition (`depends_on`, multi-angle/adversarial lenses, inclusion/exclusion rules, stopping rules) and an explicit sub-question `coverage_matrix` with `replanning_log`.
- Locator-pinned evidence matrices where every claim maps 1-to-1 to a real source and verbatim quote, contradictions and methodological conflicts are reconciled by condition analysis (never averaged away or dismissed with boilerplate), and unanswered sub-questions are honestly marked `cannot_determine`.
- Strict compliance with dynamic `/input/case.json` `output_contract` (JSON Schema `properties`/`required`, nested dot-paths, required files) and finite `allow_nan=False` JSON.

Do NOT fabricate external facts, invent `pdf_page` numbers on non-PDF or unreadable-PDF sources, cite excluded studies, or assume source content from folder/domain labels.

## Package Layout (`/skills/weekly-skill`)

- `/skills/weekly-skill/scripts/pipeline.py` — Unified 2-command CLI (`inspect`, `finalize`) plus dynamic `output_contract` validator and Harbor bundle assembler.
- `/skills/weekly-skill/scripts/ingest_sources.py` — Multi-format ingestion, collision-safe IDs, root-metadata isolation, multi-format deduplication, unreadable-PDF guard, and workspace template generator.
- `/skills/weekly-skill/scripts/plan_compiler.py` — Kahn topological DAG compiler (waves, cycle check, query-overlap check, perspective audit), `coverage_matrix`, and uniform CSV exporter.
- `/skills/weekly-skill/scripts/verify_claims.py` — Deterministic verification ladder (source/screening guard, locator/quote match, standalone numeric & negation polarity fidelity, normalized-metric contradiction & methodological conflict audit, non-boilerplate gap check, CJK-safe in-sentence cross-comparison, honest status calibration).
- `/skills/weekly-skill/scripts/common.py` — Shared UTF-8 I/O, `allow_nan=False` JSON, `trace.jsonl`, and schema-aware `output_contract` parser.
- `/skills/weekly-skill/config/output_schema.json` — Formal `result.json` schema.
- `/skills/weekly-skill/references/research-protocol.md` — Full decomposition, replanning, contradiction reconciliation, gap taxonomy, and MECE synthesis protocol.
- `/skills/weekly-skill/examples/` — Clearly labeled synthetic illustrative example (`sample_case/`, `sample_work/research_workspace.json`, `README.md`).
- `/skills/weekly-skill/tests/run_self_tests.py` — Offline + adversarial self-test suite.

Always invoke scripts with `python3 -B -X utf8` and absolute `/skills/weekly-skill/...` paths so execution is CWD-independent and never emits `__pycache__`.

## Mandatory 2-Command Execution Workflow

### Command 1: Inspect Input Contract & Ingest Actual Sources
Read `/input/task.md` (if present) and run Command 1 first:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/pipeline.py inspect \
  --input-dir /input \
  --work-dir /app/work
```

Inspect `/app/work/case_inspection.json`, `/app/work/corpus_index.json`, and `/app/work/research_workspace.template.json`:
1. Record exact `case_id`, `questions`, `constraints`, `result_json_fields`, `field_types`, and `required_files`.
2. Check `source_count`, `readable_source_count`, `corrupted_files`, and `unreadable_pdfs`.
3. If `status == "failed"` (no readable inputs), do NOT fabricate evidence: proceed directly to Command 2 (`finalize`) to emit an honest `status: "failed"` bundle cleanly.

### Author `/app/work/research_workspace.json`
Read the actual source paragraphs in `/app/work/corpus_index.json` wave by wave and author `/app/work/research_workspace.json` (refer to `/skills/weekly-skill/references/research-protocol.md` for full rules):

```json
{
  "research_plan": {
    "research_brief": {
      "topic": "...",
      "research_questions": [{"rq_id": "RQ1", "question": "..."}],
      "scope": "...",
      "intended_reader": "...",
      "core_angle": "..."
    },
    "sub_questions": [
      {
        "sq_id": "SQ1", "parent_rq": "RQ1", "question": "...",
        "object": "...", "mechanism_or_variable": "...", "method_or_intervention": "...",
        "time_range": "...", "comparison_axis": "...", "evidence_requirement": "...",
        "depends_on": [], "perspective": "mainstream", "search_query": "...",
        "source_scope": ["primary_empirical"], "inclusion_rules": ["..."],
        "exclusion_rules": ["..."], "stop_rule": "..."
      }
    ]
  },
  "replanning_log": [
    {
      "round": 2, "trigger_type": "conflict_detected", "trigger_sq_id": "SQ1",
      "action_taken": "...", "added_or_refined_sq_ids": ["SQ2"], "stop_decision": "..."
    }
  ],
  "screening_log": [
    {"source_id": "SRC_1", "decision": "included", "sq_ids": ["SQ1"], "reason": "..."}
  ],
  "evidence_records": [
    {
      "evidence_id": "EV001", "sq_id": "SQ1", "source_id": "SRC_1",
      "locator_type": "paragraph_id", "locator_value": "P1",
      "quote": "exact verbatim text", "epistemic_level": "material_fact", "claim_text": "...",
      "comparison_fields": {
        "system_or_population": "...", "intervention_or_method": "...",
        "condition_or_context": "...", "metric": "...",
        "value_or_outcome": "...", "direction": "positive"
      }
    }
  ],
  "conflicts": [
    {
      "sq_id": "SQ2", "metric": "...", "source_ids": ["SRC_1", "SRC_2"],
      "evidence_ids": ["EV001", "EV002"], "resolution_type": "condition_explained",
      "condition_analysis": "...", "scope_boundary": "..."
    }
  ],
  "uncertainty_and_gaps": {
    "material_facts": [], "reasonable_inferences": [],
    "cannot_determine": [], "biases": [], "retrieval_gaps": []
  },
  "synthesis_draft": {
    "taxonomy_branches": [
      {"theme": "...", "evidence_ids": ["EV001", "EV002"], "narrative": "In-sentence comparison of SRC_1 vs SRC_2..."}
    ],
    "cross_branch_insights": ["..."],
    "rq_answers": [
      {"rq_id": "RQ1", "answer_status": "answered", "answer": "...", "supporting_evidence_ids": ["EV001"]}
    ]
  },
  "change_records": [],
  "extra_fields": {}
}
```

Mandatory authoring rules:
1. **Acyclic DAG & Adversarial Lenses**: Decompose every `RQ` into structured `sq_id`s with acyclic `depends_on` waves and include at least one `critic_or_counter` or `methodology_or_confounder` sub-question.
2. **Iterative Replanning & Full Screening**: Screen every `source_id` in `corpus_index.json` (`"included"` or `"excluded"`). Whenever Wave 1 reveals a `coverage_gap`, `conflict_detected`, `terminology_shift`, or `source_degradation`, log the Wave 2+ adjustment in `replanning_log`.
3. **Strict Evidence Grounding**: Every `evidence_records` row must cite an `"included"` source, use its real `locator_type`/`locator_value` (never `pdf_page` when `pdf_page_available` is `false`), copy a verbatim `quote`, keep standalone numeric values faithful to the passage, and preserve negation polarity.
4. **Conflict & Methodological Reconciliation**: Never smooth over cross-source disagreements or write boilerplate (`"尚存争议"` / `"mixed results"`). Cite verified `source_ids`/`evidence_ids`, set `resolution_type` (`condition_explained` | `methodological_confound` | `unresolved_genuine_conflict`), and write substantive `condition_analysis` + `scope_boundary`. Any `unresolved_genuine_conflict` MUST also appear in `cannot_determine` and downgrade the parent `RQ` from `"answered"`.
5. **MECE Synthesis & Honest Abstention**: Group `taxonomy_branches` by analytical theme (never paper-by-paper) with **in-sentence cross-comparisons** comparing `>= 2` distinct sources in the same sentence. Document unanswered sub-questions via non-boilerplate `retrieval_gaps` (`corpus_absence` | `protocol_non_comparability` | `unmeasured_regime` | `source_degradation`) and honest `cannot_determine` — never back-fill from memory.
6. **Dynamic `output_contract`**: Populate `extra_fields` (supporting nested dot-paths like `"custom_metrics.score"`) for any case-specific required fields reported by Command 1.

## Deliverable Completeness Check (Six Core Pillars)

Before finishing, confirm `/app/output/result.json` cleanly covers all six deep-research pillars:
- **Question Decomposition (`question_decomposition`)**: Acyclic DAG with waves, dependencies, and inclusion/exclusion/stop rules.
- **Retrieval Coverage & Replanning (`search_plan`, `coverage_matrix`, `replanning_log`, `screening_log`)**: Every source screened and every sub-question tracked.
- **Evidence Grounding (`evidence_matrix`, `evidence_matrix.csv`)**: 100% verbatim-verified, locator-pinned quotes (`citation_trace_rate == 1.0`).
- **Conflict Analysis (`conflicts`)**: Cross-source and methodological disagreements explained by regime/protocol or honestly marked unresolved.
- **MECE Synthesis (`synthesis`, `rq_answers`, `report.md`)**: Theme-structured prose with in-sentence cross-source comparisons.
- **Epistemic Boundaries (`uncertainty_and_gaps`, `limitations`, `status`)**: Material facts, inferences, non-boilerplate gaps, and honest status calibration.

### Command 2: Compile, Deterministically Verify & Finalize Output Bundle
Run Command 2 early to persist a valid bundle, inspect any audit flags, refine, and re-run:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/pipeline.py finalize \
  --work-dir /app/work \
  --output-dir /app/output \
  --case-json /input/case.json
```

Command 2 runs DAG/coverage compilation, all verification gates, bundle assembly (`result.json`, `report.md`, `evidence_matrix.csv`, `trace.jsonl`), and strict dynamic `output_contract` validation (`validation_report.json`), printing a compact JSON summary with `status`, `validation_passed`, `verification_passed`, `validation_errors`, and `actionable_issues`.

Repair loop:
- **CRITICAL** defects (`INVALID_RESEARCH_PLAN`, `MISSING_SOURCE`, `EXCLUDED_SOURCE_CITED`, `FABRICATED_PDF_PAGE`, `LOCATOR_MISMATCH`, `UNVERIFIED_QUOTE`, `UNADDRESSED_CONFLICT`, `BOILERPLATE_CONFLICT_DISMISSAL`, `CONFLICT_UNVERIFIED_REF`, `UNSUPPORTED_RQ_ANSWER`, `MISSING_RQ_ANSWERS`) and **MAJOR** defects (`NUMERIC_UNGROUNDED`, `NEGATION_POLARITY_ALERT`, `UNKNOWN_SQ_ID`, `UNLOGGED_UNRESOLVED_CONFLICT`, `OVERCLAIMED_UNRESOLVED_CONFLICT`, `SILENT_COVERAGE_GAP`, `BOILERPLATE_GAP`, `NO_IN_SENTENCE_CROSS_COMPARISON`, `OVERCLAIMED_RQ_STATUS`) must be fixed in `/app/work/research_workspace.json`, logged in `change_records`, and re-verified via Command 2.
- Any `validation_errors` (missing/mistyped contract field or missing required file) must be resolved via `extra_fields` or generating the required artifact in `/app/output/`, followed by re-running Command 2.

## Budget, Failure & Offline Verification Discipline

- **Harbor budget (`64` requests / `900 s`)**: Run Command 1 in Turn 1, write `/app/work/research_workspace.json` and run Command 2 early so an honest, contract-valid `/app/output/result.json` is persisted well before timeout, then iterate cleanly.
- **Corrupted files / unreadable PDFs**: Isolated automatically in `corpus_index.json`; valid sources proceed with `status: "partial"` and explicit `limitations`.
- **Zero coverage or empty corpus**: Emit honest `status: "cannot_determine"` or `status: "failed"` without fabricating sources or external numbers.
- **Offline verification**: Run `python3 -B -X utf8 /skills/weekly-skill/tests/run_self_tests.py` to verify all modules and adversarial guards offline.
