---
name: faithful-academic-rewrite
description: >-
  Fidelity-preserving academic rewriting Skill for flagged passages in scientific
  manuscripts (.docx, input.json, or structured JSON). Removes AI-style boilerplate,
  empty elevation, mechanical symmetry, and redundant restatement while strictly
  preserving facts, research status, numbers/units, citation placement, causal
  calibration, negations/exceptions, and read-only scope boundaries.
---

# Faithful Academic Rewrite

## 1. Purpose and Scope Boundaries

Use this Skill when an editor or author has flagged numbered passages (`E01`–`E08`, or `E01`–`E09` in development cases) in a scientific manuscript for de-AI-fying and prose improvement, and needs **both**:
1. Ready-to-paste **drop-in replacement text** for each flagged passage.
2. A verifiable **per-passage fidelity checklist** inside the unified output envelope (`case_id`, `result`, `evidence`, `status`, `uncertainties`).

**Strictly out of scope (do NOT perform):**
- Editing unnumbered paragraphs, tables, or explicitly locked ranges (`readonly_context` must remain unchanged).
- Drafting whole papers from scratch or inventing missing experimental results, numbers, citations, or mechanisms.
- Performing cosmetic synonym swaps without resolving the targeted structural/AI-style defect.

## 2. Dependencies and Runtime Environment

- **Runtime**: Offline-capable, Python 3.9+ **standard library only** (zero third-party dependencies).
- **Invocation**: Always run Python scripts with `python -B -X utf8` from the Skill root (in Harbor evaluation, `/skills/weekly-skill`; locally, the Skill package directory).
- **Configuration**: Rules live in `config/rewrite_rules.json` (genre profiles: `feasibility_report`, `empirical_research`, `qualitative_interaction`, `general_academic`; languages: `zh`, `en`, `auto`).

## 3. End-to-End Execution Workflow

### Step 1: Extract Manuscript Structure, Highlights, Comments, and Locks

Read `common/task-instruction.txt`, `common/output-requirements.md`, and the case `input.json` (or `.docx`) first. Run:

```bash
python -B -X utf8 scripts/run_pipeline.py extract \
  --input <path/to/input.json-or-.docx> \
  --out /tmp/extracted_case.json
```

What `docx_extract.py` extracts deterministically using pure stdlib (`zipfile` + `xml.etree.ElementTree`):
- All body paragraphs and table cells in document order.
- Yellow highlights (`w:highlight`, `w:shd`) locating targeted AI-style expressions.
- Native Word comments (`word/comments.xml`) anchored to exact text ranges.
- Numbered targets (`E01`–`En`) separated from `readonly_context` (each read-only block carries a SHA-256 fingerprint).
- Material SHA-256 verification against `input.json`'s `material.sha256`.

If the referenced `.docx` is missing (`extraction_status == "missing_material"`), **stop rewriting**, report `status: "unable_to_determine"`, and record the missing path in `uncertainties`. Never fabricate passages.

### Step 2: Diagnose AI Defects and Lock Protection Anchors

Run the diagnostic analyzer on the extracted case (select `--genre` and `--language` or let `auto` detect):

```bash
python -B -X utf8 scripts/run_pipeline.py diagnose \
  --extracted /tmp/extracted_case.json \
  --genre <feasibility_report|empirical_research|qualitative_interaction|general_academic> \
  --language <auto|zh|en> \
  --no-op-ids E01 \
  --out /tmp/diagnosis.json
```

For every target `E01..En`, inspect:
1. **Detected AI patterns & highlights**: boilerplate openers, empty elevation/hype, mechanical parallelism, vague abstract fillers, and harmful phrase repetition.
2. **Necessary technical recurrence vs. harmful repetition**: keep repeated domain terms, variables, species names, or stage identifiers when replacing them with pronouns would create ambiguity.
3. **Protection anchors** (MUST NOT drift):
   - Exact numbers, units, percentages, thresholds, ranges, and comparison operators.
   - Citations and exact clause/sentence attribution.
   - Research-status markers (`拟`, `计划`, `待冻结`, `待验证`, `概念方案`, `constructed example`, `proposed`, `hypothetical`, `self-reported`).
   - Epistemic hedging (`may`, `suggests`, `初步表明`, `提示`) and directional polarity (`上升`/`下降`, `increase`/`decrease`).
   - Negations, scope boundaries, and exceptions (`except`, `only when`, `除…外`, `仅在`, `不`, `未`).
4. **No-Op / Light-Touch Gate**: If `no_op_candidate` is `true` or the passage is already clear and concise (notably fixed `C01` `E01`, or any target where author instructions permit keeping clear text verbatim), set `action: "preserved_verbatim"`, keep `replacement_text == original_text`, and explain why in `edit_rationale`.

### Step 3: Rewrite with Structural Clarity and Zero Fatal Errors

Consult [references/fidelity-redlines-and-tactics.md](references/fidelity-redlines-and-tactics.md). Before finalizing each `replacement_text`, verify none of the **Six Fatal Fidelity Errors** occurred:
1. Do NOT add, delete, or alter key data, baselines, methods, or citations.
2. Do NOT promote planned work, conceptual designs, constructed examples, or explanations into completed empirical studies.
3. Do NOT reverse a comparison direction or drop an exception clause (e.g., seed mass exception).
4. Do NOT turn correlation or description into a causal claim.
5. Do NOT move a citation to a different claim/proposition.
6. Do NOT generalize bounded findings into universal claims.

Write concrete, fluent, register-appropriate prose by:
- Stripping empty openers and promoting the concrete proposition.
- Splitting overloaded sentences or reordering clauses to clarify condition -> action -> outcome.
- Compressing duplicate trend narration while preserving every distinct variable, direction, and exception.
- Delivering clean drop-in text (no `[Revised]`, no `TODO`, no markdown fences, no commentary inside `replacement_text`).

### Step 4: Deterministic Fidelity Diff Audit and Output Validation

Save your per-passage rewrites in JSON (`{"case_id": "...", "rewrites": {"E01": {"replacement_text": "...", "action": "...", "edit_rationale": "...", "ai_features_addressed": [...]}}}`), then run:

```bash
python -B -X utf8 scripts/run_pipeline.py audit \
  --extracted /tmp/extracted_case.json \
  --rewrites /tmp/rewrites.json \
  --expected-targets E01,E02,E03,E04,E05,E06,E07,E08 \
  --out /app/output/result.json
```

Important principle: **deterministic checks report verifiable anchor facts; they do NOT replace reading comprehension.** Always manually re-read each `(original_text, replacement_text)` pair alongside `audit_flags` to verify semantic equivalence, nuance, and citation attribution. Fix any `critical` flag or unresolved `warning` before delivering, or disclose unresolved ambiguities honestly in `uncertainties` and keep `status: "partial"`.

Finally, verify contract compliance against [references/output-contract.md](references/output-contract.md):

```bash
python -B -X utf8 scripts/run_pipeline.py validate \
  --result /app/output/result.json \
  --case-id <CASE_ID> \
  --expected-targets E01,E02,E03,E04,E05,E06,E07,E08
```

## 4. Status Semantics and Failure Handling

- `success`: All expected targets present, zero `critical` audit flags, zero `needs_review` flags unresolved, zero placeholder tokens, all read-only/locked blocks intact.
- `partial`: Some targets missing/skipped, or non-blocking review flags / ambiguous source instructions remain (listed explicitly in `uncertainties`).
- `unable_to_determine`: Referenced `.docx` or targets missing/unparseable, or contradictory instructions prevent safe editing without fabrication.
- `failed`: Corrupted/non-UTF-8 input, read-only scope violation, or all targets failed fidelity checks.
