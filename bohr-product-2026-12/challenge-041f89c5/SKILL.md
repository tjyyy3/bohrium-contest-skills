---
name: research-topic-novelty-assessment
description: >
  Evaluate scientific research topics, proposals, and novelty claims against
  bounded multi-source literature corpora. Decomposes vague ideas into
  testable hypotheses with falsification conditions, builds source-anchored
  prior-art comparison matrices, distinguishes method/data innovation from
  scenario transfer, registers conflicting evidence, audits operational
  feasibility premises, and enforces honest uncertainty boundaries (never
  equating corpus absence with global novelty). Use for Harbor topic/novelty
  evaluation cases, research proposal screening, and literature-gap audits.
license: MIT
---

# Research Topic & Novelty Assessment (`research-topic-novelty-assessment`)

Convert a research topic or proposal plus a bounded multi-source literature corpus into an auditable, source-anchored Go / Conditional-Go / Reframe / No-Go evaluation.

## Core Principles (Non-Negotiable)

1. **Testable Problem First**: Never evaluate a vague idea as-is. Decompose it into `research_object`, `key_variables` (independent, dependent, confounders), `baseline_comparators`, `expected_claim`, and explicit `falsification_conditions`.
2. **Closest Prior-Art Matrix with Comparability Caveats**: Align prior work by `task`, `method`, `data_corpus`, `metrics`, and `conclusion`, explicitly stating why studies with mismatched datasets, scales, or metrics cannot be directly compared.
3. **Innovation Taxonomy & Anti-Inflation**: Classify every claim (`method_innovation`, `data_innovation`, `domain_or_scenario_transfer`, `conclusion_revision`, `engineering_integration`). Never mislabel scenario transfer as method innovation.
4. **Source-Anchored Claims & Conflicting Evidence**: Every `already_covered` or `partially_covered` determination must cite `source_id` + `locator` (section/page/table/record). Explicitly register contradicting/negative studies (`stance_toward_claim: "conflicts"`).
5. **Absence Is Not Global Novelty**: Missing hits in a bounded or empty corpus means `unverifiable_due_to_corpus_gap` or bounded local gap — **never** `global_novelty_claimed: true`.
6. **Premise-Level Feasibility**: Audit `data_availability`, `compute_budget`, `experimental_conditions`, `time_window`, and `team_expertise`, tagging each premise as `verified_from_input`, `explicit_assumption`, or `blocker`.

## Harbor & Offline Workflow

All scripts use Python standard library only (`python -B -X utf8`). Assume skill root is `/skills/weekly-skill` in Harbor (or the package root locally).

### Step 1: Inspect Input Contract & Source Materials

```bash
python -B -X utf8 scripts/inspect_case.py --input-dir /input --out /app/work/inspection.json
```

- Reads `/input/case.json`, `/input/task.md`, and lists all files in `/input` (including PDF text-extraction availability).
- Always read actual extracted source text from `/input` files rather than guessing from filenames or labels.
- If `/input` provides raw `.pdf` or `.md`/`.txt` articles without a consolidated JSON corpus, extract text into `/app/work/extracted/` and build a normalized corpus JSON (`records[]` with `source_id`, `title`, `year`, `task`, `method`, `data_corpus`, `metrics`, `conclusion`, `stance_toward_claim`, `comparability_caveat`, `locator`, `quote_snippet`, `inclusion_status`).

### Step 2: Run Prior-Art Overlap & Gap Analysis

```bash
python -B -X utf8 scripts/prior_art_analyzer.py \
  --case /app/work/case_normalized.json \
  --corpus /app/work/corpus_normalized.json \
  --out /app/work/prior_art_analysis.json
```

- Supports bilingual English/Chinese technical tokenization and component-weighted similarity (`method`, `task`, `data`, `metric`, `full_text`).
- Flags scenario-transfer warnings when method similarity is high (`>= 0.42`) while data/domain similarity is low (`< 0.30`).
- Tracks included vs excluded records per screening rules and captures `conflicting_evidence`.

### Step 3: Score, Audit Feasibility, and Emit Contract Deliverables

```bash
python -B -X utf8 scripts/score_topic.py \
  --case /app/work/case_normalized.json \
  --corpus /app/work/corpus_normalized.json \
  --out-dir /app/output
```

- Computes 5 axes (`novelty`, `significance`, `technical_feasibility`, `risk_and_falsifiability`, `resource_fit` in `[0, 5]`) and `weighted_score_100` in `[0, 100]`.
- Applies deterministic Decision Gates:
  - `INSUFFICIENT_EVIDENCE`: empty/under-specified proposal (`< 3/8` elements) or 0 included prior-art records.
  - `NO_GO`: hard resource/constraint `blocker` or all claims `already_covered`.
  - `REFRAME_NEEDED`: primary claim covered, scenario transfer mislabeled as method innovation, or missing baselines / falsification conditions.
  - `CONDITIONAL_GO`: viable topic with unverified feasibility assumptions, partial corpus coverage, or conflicting prior evidence requiring ablation controls.
  - `GO`: complete testable spec, verified novel gap over `comprehensive_verified` corpus, zero blockers, `weighted_score_100 >= 75.0`.
- Writes `/app/output/result.json`, `/app/output/topic_assessment.md`, and every file declared in `case.json`'s `output_contract`.

### Step 4: Validate Output Contract & Epistemic Hygiene

```bash
python -B -X utf8 scripts/validate_output.py --out-dir /app/output --case /input/case.json
```

- Verifies `case_id` match, valid `status` (`complete | partial | insufficient_evidence | failed`), all `output_contract` keys and non-empty files, finite numbers (`allow_nan=False`), zero forbidden placeholders, anchored coverage claims, and anti-overclaiming under incomplete corpora.

## Input & Output Schemas

### Normalized Case JSON (`--case`)

- `case_id` (string)
- `title`, `domain`, `research_object`, `key_variables` (`independent`, `dependent`, `confounders_or_controls`), `baseline_comparators`, `expected_claim`, `falsification_conditions`
- `method`, `data_corpus`, `metrics`, `claimed_innovations` (`[{claim_id, statement, claimed_type, keywords}]`)
- `search_protocol` (`query_terms`, `date_range`, `inclusion_criteria`, `exclusion_criteria`, `sources_searched`, `corpus_completeness`)
- `constraints` (`data_availability`, `compute_budget`, `experimental_conditions`, `time_window`, `team_expertise`)
- `output_contract` (optional dict `{deliverable_key: filename}`)

### Output `result.json`

- `case_id`, `status`, `decision_gate`, `gate_reasons`, `scores`
- `problem_decomposition`, `search_protocol`, `corpus_boundary`, `closest_prior_works`, `comparison_matrix`, `claim_assessments`, `conflicting_evidence`, `feasibility_audit`
- `sources`, `uncertainty` (`global_novelty_claimed`, `corpus_gaps`, `conflicting_evidence_count`, `unverified_assumptions`, `cannot_determine_items`), `change_records`, `output_contract`, `delivered_files`

## Error & Edge-Case Handling

- **Empty / 0-record corpus**: Never emits `GO` or `global_novelty_claimed: true`; caps novelty `<= 2.5` and sets `INSUFFICIENT_EVIDENCE` (`insufficient_evidence`).
- **Malformed JSON**: `score_topic.py` catches parse errors and writes an honest `status: "failed"` `result.json` with exact parse diagnostics (exit code 1).
- **PDF extraction unavailable**: `inspect_case.py` reports `status: "extraction_unavailable"` per file rather than crashing or fabricating content; record missing PDF coverage in `uncertainty.corpus_gaps`.

## Illustrative Minimal Example (Offline)

See `examples/sample_case_novel.json`, `examples/sample_corpus.json`, and `examples/sample_output_novel.json` (illustrative synthetic example, not a formal test output):

```bash
python -B -X utf8 scripts/score_topic.py \
  --case examples/sample_case_novel.json \
  --corpus examples/sample_corpus.json \
  --out-dir /tmp/topic_eval_demo
python -B -X utf8 scripts/validate_output.py \
  --out-dir /tmp/topic_eval_demo \
  --case examples/sample_case_novel.json
```

For detailed scoring anchors and Harbor runtime notes, read `references/evaluation_rubric_and_gates.md` and `references/harbor_runtime_contract.md`.
