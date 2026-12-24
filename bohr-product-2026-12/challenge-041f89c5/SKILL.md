---
name: research-topic-novelty-assessment
description: >
  Evaluate scientific research topics, proposals, and novelty claims against
  bounded multi-source literature corpora (JSON, JSONL, CSV/TSV, BibTeX, MD/TXT,
  PDF, Crossref, EuropePMC). Decomposes vague ideas into testable hypotheses with
  falsification conditions, runs 5-dimensional novelty decomposition (problem,
  method, data, scenario, theory vs incremental overlap), builds source-anchored
  prior-art evidence tables with verbatim quotes and explicit gap derivation,
  registers conflicting evidence, audits operational/ethics feasibility and risk
  mitigation, outputs calibrated Go/Conditional-Go/Pivot/No-Go verdicts with
  actionable pivot options, satisfies dynamic output_contract schemas, and
  enforces strict epistemic hygiene (never equating corpus absence with global
  novelty or fabricating citations/live-web claims).
license: MIT
---

# Research Topic & Novelty Assessment (`research-topic-novelty-assessment`)

Convert a research topic/proposal plus bounded multi-source literature materials into an auditable, source-anchored Go / Conditional-Go / Pivot-Reframe / No-Go evaluation that satisfies dynamic Harbor contracts.

## Non-Negotiable Epistemic & Domain Rules

1. **Testable Problem First**: Decompose every topic into `research_object`, `key_variables` (`independent`, `dependent`, `confounders_or_controls`), `baseline_comparators`, `expected_claim`, and explicit `falsification_conditions`.
2. **5D Novelty Decomposition & Anti-Inflation**: Separately evaluate `problem_novelty`, `method_novelty`, `data_novelty`, `scenario_novelty`, and `theory_novelty` plus `incremental_overlap_risk`. Never inflate `domain_or_scenario_transfer` into `method_innovation` or `theory_innovation`.
3. **Closest-Prior-Art Evidence Table with Verbatim Quotes & Gap Derivation**: Align prior works by `task`, `method`, `data_corpus`, `metrics`, and `conclusion`. Anchor every overlap, gap, and conflict to real `source_id` + `locator` (section/page/table/row/DOI/PMID) + verbatim quote (`quote_provenance`) + `comparability_caveat` + `explicit_gap_derivation`.
4. **Conflict Registry & Zero Fabrications**: Actively register contradicting/negative studies (`stance_toward_claim: "conflicts"`). Never fabricate citations, quotes, metrics, or live-web search claims during offline execution.
5. **Absence Is Not Global Novelty**: Missing hits in a bounded or empty corpus means `unverifiable_due_to_corpus_gap` or bounded local gap — **never** `global_novelty_claimed: true`.
6. **Feasibility, Ethics, Risk Mitigation & Actionable Pivots**: Audit `data_availability`, `compute_budget`, `experimental_conditions`, `time_window`, `team_expertise`, and conditional `ethics_and_compliance` (`verified_from_input` / `explicit_assumption` / `blocker`), produce a concrete `risk_mitigation_plan`, and emit evidence-anchored `pivot_options`.
7. **Honest Status Calibration**: Set `status: "complete"` for valid full assessments (even when the verdict is `CONDITIONAL_GO`, `REFRAME_NEEDED`, or `NO_GO`); reserve `"partial"` strictly for actual source extraction failures (`extraction_unavailable`), `"insufficient_evidence"` for empty corpora or `< 3/8` problem specs, and `"failed"` for unparseable `case.json`.

## Mandatory 2-Command Harbor Workflow

All scripts use Python standard library only (`sys.dont_write_bytecode = True`). In Harbor, Skill files are mounted at `/skills/weekly-skill`, working files belong in `/app/work`, inputs live in `/input`, and deliverables go to `/app/output`. Always invoke scripts via absolute `/skills/weekly-skill/...` paths and `python3 -B -X utf8` (CWD-independent).

### Command 1: Inspect, Ingest Multi-Source Materials, Analyze & Emit Deliverables

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/score_topic.py \
  --input-dir /input \
  --work-dir /app/work \
  --out-dir /app/output
```

- Automatically invokes `inspect_case.py` and `prior_art_analyzer.py` (zero unused/optional scripts):
  - Inventories `/input/case.json`, `/input/task.md`, dynamic `output_contract` (JSON Schema `properties`/`required`/nested paths, structured contracts, or file maps), and all source files (`.json`, `.jsonl`, `.csv`, `.tsv`, `.bib`, `.md`, `.txt`, `.pdf`, Crossref `message.items`, EuropePMC `resultList.result`).
  - Extracts real PDF/text contents into `/app/work/extracted/` and writes `/app/work/inspection.json` (never guessing content from filenames).
  - Normalizes unseen `/input/case.json` layouts, runs bilingual tokenization with compound sub-terms, computes 5D novelty decomposition + claim-type-aware overlap + feasibility/ethics/risk-mitigation + calibrated verdict (`GO` / `CONDITIONAL_GO` / `REFRAME_NEEDED` / `NO_GO` / `INSUFFICIENT_EVIDENCE`) + `pivot_options`.
  - Immediately writes an honest, finite (`allow_nan=False`) `/app/output/result.json`, `/app/output/topic_assessment.md`, and every file/field required by `output_contract`.
- **Evidence-Grounded Agent Refinement (Required when raw PDFs/prose need deep reading)**:
  1. Read `/app/work/inspection.json`, `/input/task.md`, and the real extracted source texts under `/app/work/extracted/`.
  2. Save verified semantic refinements (tightened `proposal` decomposition, exact verbatim `quote_snippet` + `locator` records in `additional_prior_art`, verified `constraints`, tailored `pivot_options`, or `custom_fields` for task-specific schema properties) to `/app/work/agent_review.json`.
  3. Re-run **Command 1** with `--overrides /app/work/agent_review.json` to deterministically merge refinements, re-check all epistemic gates, and regenerate `/app/output/*`:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/score_topic.py \
  --input-dir /input \
  --work-dir /app/work \
  --overrides /app/work/agent_review.json \
  --out-dir /app/output
```

### Command 2: Validate Dynamic Output Contract & Epistemic Hygiene

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
  --out-dir /app/output \
  --case /input/case.json
```

- Verifies `case_id` match, valid `status` & `decision_gate`, all dynamic `output_contract` required fields (including nested JSON Schema dot-paths & types) and non-empty deliverable files, strictly finite JSON (`allow_nan=False`), zero dangling/fabricated `source_id` citations, zero fabricated live-web claims, zero placeholders, anchored coverage claims, and anti-overclaiming rules (`GO` requires `comprehensive_verified` corpus, 0 blockers, `weighted_score_100 >= 75.0`, and `novel_gap`).
- If `validate_output.py` exits non-zero, inspect its JSON `errors[]`, fix the root cause, and re-run Command 1 + Command 2 until `ok: true` (exit code 0).

## Input, Override & Output Contract Reference

### Accepted Inputs (`/input/`)
- `/input/case.json`: Supports flat or nested layouts (`proposal`, `scenario`, `research_proposal`, `idea`, `project`, `problem`) and dynamic `output_contract` (JSON Schema `properties`/`required`/nested dot-paths, structured contracts, or key-to-filename maps).
- `/input/task.md`: Case instructions and domain constraints read alongside `case.json`.
- **Multi-format prior-art sources**: Embedded arrays (`prior_art`, `corpus`, `literature_records`, `references`, `papers`, `sources`) OR standalone files in `/input/` (`.json`, `.jsonl`, `.csv`, `.tsv`, `.bib`, `.md`, `.txt`, `.pdf`, Crossref `message.items`, EuropePMC `resultList.result`).

### Optional Agent Refinement Schema (`/app/work/agent_review.json`)
- `proposal`: refined problem decomposition fields (`research_object`, `key_variables`, `baseline_comparators`, `expected_claim`, `falsification_conditions`, `claimed_innovations`).
- `additional_prior_art`: list of source-anchored records extracted from real `/app/work/extracted/` texts (`source_id`, `title`, `year`, `task`, `method`, `data_corpus`, `metrics`, `conclusion`, `stance_toward_claim`, `comparability_caveat`, `locator`, `quote_snippet`).
- `constraints`: verified resource/ethics entries (`data_availability`, `compute_budget`, `experimental_conditions`, `time_window`, `team_expertise`, `ethics_and_compliance`).
- `pivot_options` / `custom_fields`: curated pivot actions or extra schema-required fields (never bypassing deterministic epistemic guards).

### Core Output Deliverables (`/app/output/`)
- `/app/output/result.json`: `case_id`, `status`, `decision_gate`, `verdict_label`, `gate_reasons`, `scores`, `problem_decomposition`, `search_protocol`, `corpus_boundary`, `novelty_decomposition`, `closest_prior_works`, `comparison_matrix`, `claim_assessments`, `conflicting_evidence`, `feasibility_audit` (incl. `risk_mitigation_plan`), `pivot_options`, `sources`, `uncertainty`, `change_records`, `delivered_files`, plus all dynamic `output_contract` keys.
- `/app/output/topic_assessment.md` plus every deliverable file declared in `output_contract` (`.md`, `.json`, `.csv`, `.tsv`, `.txt`, including nested subpaths).

## Decision Gate Calibration

| Gate | Verdict Label | Trigger Conditions |
|---|---|---|
| `INSUFFICIENT_EVIDENCE` | Insufficient Evidence | Empty/under-specified proposal (`< 3/8` spec fields) or `0` included prior-art records |
| `NO_GO` | No-Go | Unresolved resource/ethics `blocker` (`infeasible_under_constraints`) OR all claims `already_covered` (without transfer pivot) |
| `REFRAME_NEEDED` | Pivot / Reframe | Any claim `already_covered`, scenario transfer mislabeled as method innovation, or missing baselines / falsification conditions |
| `CONDITIONAL_GO` | Conditional-Go | Viable core topic with unverified feasibility assumptions, non-comprehensive corpus, conflicting prior evidence, or `weighted_score_100 < 75.0` |
| `GO` | Go | Complete testable spec, verified `novel_gap` over `comprehensive_verified` corpus, 0 blockers, 0 unresolved conflicts, `weighted_score_100 >= 75.0` |

## Error & Edge-Case Handling

- **Empty / 0-record corpus**: Caps `novelty <= 2.5`, forces `global_novelty_claimed: false`, emits `INSUFFICIENT_EVIDENCE` (`status: "insufficient_evidence"`).
- **Malformed `case.json`**: Emits an honest `status: "failed"` `/app/output/result.json` with exact parse diagnostics (exit code 1).
- **PDF extraction unavailable**: Records `extraction_unavailable` per file in `/app/work/inspection.json` and `uncertainty.corpus_gaps`, sets `status: "partial"` (never fabricating PDF text).

## Illustrative Offline Example

See `/skills/weekly-skill/examples/sample_case_novel.json`, `examples/sample_corpus.json`, and `examples/sample_output_novel.json` (synthetic illustrative example, not a formal hidden test):

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/score_topic.py \
  --case /skills/weekly-skill/examples/sample_case_novel.json \
  --corpus /skills/weekly-skill/examples/sample_corpus.json \
  --out-dir /app/work/demo_out
python3 -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
  --out-dir /app/work/demo_out \
  --case /skills/weekly-skill/examples/sample_case_novel.json
```

For full scoring anchors and runtime details, see `/skills/weekly-skill/references/evaluation_rubric_and_gates.md` and `/skills/weekly-skill/references/harbor_runtime_contract.md`.
