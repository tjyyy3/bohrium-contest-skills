---
name: evidence-anchored-literature-quality-appraisal
description: Source-bound literature screening, retained reference-graph tracing, and evidence-anchored study quality appraisal ("维度—判断—证据—等级") with study-type scales, verbatim sentence/table localization, 4-level bias risk taxonomy, strict abstention on missing evidence, and human adjudication support.
---

# Evidence-Anchored Literature Quality Appraisal & Source-Bound Screening

You are executing inside Harbor (`/app/work` working directory, `/input/case.json`, `/input/task.md`, `/app/output/result.json`). Follow this exact two-step CLI workflow using `/skills/weekly-skill/scripts/...` so every judgment is traceable, schema-compliant, and free of hallucinated quotes or unsupported claims.

## Mandatory Execution Workflow

### Step 1: Ingest Local Corpus & Pre-Locate Evidence (Run First)
Execute from any working directory (such as `/app/work`):

```bash
python3 -B /skills/weekly-skill/scripts/intake_corpus.py \
  --case /input/case.json \
  --task /input/task.md \
  --input-dir /input \
  --out-dir /app/work
```

What this produces:
- `/app/work/intake_bundle.json`: unified index of all local inputs (PDF page-by-page text, Crossref/EuropePMC/publisher JSONs, retained reference graph, incremental import states, metadata conflicts, BM25 screening scores, study-type classification, and candidate verbatim sentences/table rows mapped to `/skills/weekly-skill/scales/quality_scales.json`).
- `/app/work/draft_result.json`: schema-compatible scaffold matching `case_id` and every field in `/input/case.json`'s `output_contract`.

Inspect `/app/work/intake_bundle.json` and `/app/work/draft_result.json`. If a document has long full text and you need additional context beyond the pre-located candidate quotes, inspect `raw_text_for_verification` or `units` in `intake_bundle.json` (or read the original file in `/input`).

### Step 2: Deep Appraisal, Refinement & Mandatory Validation
Write your finalized result to `/app/output/result.json` (building from `/app/work/draft_result.json`, replacing every preliminary `"待LLM核验原文后定级"` entry), then run:

```bash
python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --case /input/case.json \
  --result /app/output/result.json \
  --intake /app/work/intake_bundle.json
```

Optional human-auditable Markdown summary (recommended when reports/artifacts help inspection):

```bash
python3 -B /skills/weekly-skill/scripts/render_markdown_report.py \
  --result /app/output/result.json \
  --out /app/output/appraisal_report.md
```

Fix any error reported by `validate_output.py` until `"ok": true` (exit code 0).

## Core Appraisal Rules (Non-Negotiable)

1. **Study-Type Scale Selection (`/skills/weekly-skill/scales/quality_scales.json`)**:
   - Match each document to the appropriate scale: `rct` (CONSORT/RoB-2), `observational` (STROBE/ROBINS-I), `systematic_review` (PRISMA/AMSTAR-2), `diagnostic_benchmark` (STARD/TRIPOD), or `general_empirical`.
   - Every `evaluation_table` MUST cover all 4 required dimensions: `研究设计`, `证据充分性`, `偏倚风险`, `报告完整性`.
2. **Verbatim Evidence & Location Anchoring**:
   - Every non-abstained row in `evaluation_table` MUST contain an exact `evidence_quote` copied verbatim from the source text and an `evidence_location` (`source_path`, `page`, `section`, `paragraph_or_table`).
   - Never paraphrase a quote inside `evidence_quote`; `validate_output.py` checks quote grounding against `intake_bundle.json`.
3. **4-Level Bias Taxonomy & Mandatory Abstention**:
   - Use strictly: `明确存在` (direct evidence of bias/flaw), `可能存在` (ambiguous/partial reporting), `未见迹象` (explicit methodological safeguard reported verbatim), or `证据不足` (full text unavailable or detail omitted).
   - If `fulltext_status` is `abstract_only`, `metadata_only`, `ocr_required_or_empty`, or `pending_import`, mark full-text-dependent checkpoints (e.g., allocation concealment, blinding, attrition, statistical power, confounder adjustment) as `证据不足` and cap `overall_grade` at `indeterminate_insufficient_evidence`. NEVER fabricate missing design or statistical details.
4. **Explainable Aggregation Thresholds**:
   - `high_quality_low_risk`: full text available, >= 80% checkpoints supported, 0 critical `明确存在`, <= 1 non-critical `可能存在`, 0 critical `证据不足`.
   - `moderate_quality_some_concerns`: full text available, >= 50% supported, 0 critical `明确存在`.
   - `low_quality_high_risk`: >= 1 critical `明确存在` or >= 2 `可能存在` with weak design/stats.
   - `indeterminate_insufficient_evidence`: missing full text or >= 50% critical checkpoints `证据不足`.
   - Always record the explicit calculation in `aggregation_rationale`.
5. **Source-Bound Search, Reference Graph & Incremental Import Honesty**:
   - Operate strictly on local `/input` materials (`live_remote_coverage: false`).
   - Report `imported`, `pending`, `failed`, `abstract_only`, `restricted`, `metadata_conflicts`, and `unresolved_external_refs` accurately. Never claim live remote search coverage, global novelty, or unread external citation content.
6. **Human Adjudication Queue**:
   - List all `可能存在`, critical `证据不足`, conflicting metadata, and borderline tier items in `review_adjudication.flagged_items` with an override template so a second reviewer can audit and refine scale thresholds.

## Exception & Edge-Case Handling

- **Scanned or Unreadable PDFs (`ocr_required_or_empty` / `unreadable_pdf`)**: Record the affected page numbers in `uncertainty` and `search_scope.coverage_gaps_and_omissions`; abstain (`证据不足`) on unreadable checkpoints rather than guessing table/figure values.
- **Preprints & Non-Peer-Reviewed Manuscripts**: Note preprint status under `报告完整性` and `uncertainty`; do not treat preprints as peer-reviewed final publications.
- **Cross-Source Metadata Conflicts (`metadata_conflicts`)**: When Crossref, EuropePMC, or local files disagree on year, title, or OA status, report both values in `metadata_conflicts` and flag for adjudication instead of silently overwriting.
- **Empty or Zero-Match Screening**: Set `screening_decision` honestly, record zero-hit terms in `uncertainty`, and never fabricate candidate papers.

## Key Fields in `/app/work/intake_bundle.json`

- `output_contract`: parsed required fields and type hints from `/input/case.json`.
- `documents`: deduplicated records with `doc_id`, identifiers, `fulltext_status`, `relevance_score`, `units` (sentence/table spans), and `raw_text_for_verification`.
- `reference_graph`: in-corpus citation links (`resolved_in_corpus`) vs `external_unfetched` references.
- `import_states` & `metadata_conflicts`: incremental import manifests and cross-source discrepancies.
- `preliminary_appraisals`: study-type detection and top candidate verbatim quotes per scale checkpoint.

## Four Mandatory Appraisal Dimensions

| Dimension (`dimension`) | Core Verification Target | Mandatory Abstention Trigger (`证据不足`) |
|---|---|---|
| `研究设计` | Design fit, eligibility, comparator, protocol/split | Methods/protocol omitted or abstract-only |
| `证据充分性` | Sample size/power, outcomes, CIs, statistical model | Sample N, endpoints, or uncertainty missing |
| `偏倚风险` | Randomization/blinding/confounding/attrition/leakage | Safeguards unreported in available text |
| `报告完整性` | Checklist adherence, limitations, ethics, funding/COI | Declarations or limitations omitted |

## Output Contract & Accountability

- Preserve `case_id` and **every** field required by `/input/case.json`'s `output_contract`.
- Always include honest `status` (`completed` | `partial` | `blocked`), `sources`, `uncertainty`, and `change_records`.
- Ensure strictly finite JSON (`NaN`/`Infinity` forbidden) and zero credentials/secrets.
- Save early partial deliverables if approaching the 64-request / 900s runtime budget, then refine incrementally.
- Before finishing, confirm `validate_output.py` returns `"ok": true` (exit code 0) with zero placeholder strings (`"待LLM核验原文后定级"`, `"TODO"`).

## Minimal Illustrative Example (Not Formal Case Data)

Illustrative input snippet: a 2-arm RCT abstract-only Crossref/EuropePMC JSON record (`fulltext_status: "abstract_only"`) reporting `"n = 120 patients were randomly assigned"` with no Methods details on blinding or attrition.

Illustrative evaluation row (abbreviated):
```json
{
  "checkpoint_id": "RCT-BR-01",
  "dimension": "偏倚风险",
  "checkpoint_name": "Blinding (participants, personnel, outcome assessors)",
  "judgment": "证据不足",
  "bias_or_risk_level": "证据不足",
  "evidence_quote": null,
  "evidence_location": {"source_path": "/input/sample_epmc.json", "page": null, "section": "Abstract", "paragraph_or_table": "para_1"},
  "rationale": "Only abstract available; blinding status is unreported.",
  "needs_human_review": true
}
```
Illustrative overall grade: `"indeterminate_insufficient_evidence"` (because full text is absent and critical bias/sample checkpoints are `证据不足`).
