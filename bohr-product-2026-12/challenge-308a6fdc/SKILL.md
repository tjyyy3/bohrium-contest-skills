---
name: scientific-paper-writing-grounded
description: Grounded scientific paper writing, revision, results/caption transcription, citation alignment, structure/declaration checking, and pre-delivery consistency auditing from research materials. Use whenever asked to draft, revise, format, or align scientific manuscripts, sections, captions, evidence maps, and change logs from provided files while preserving provenance, editability, and honest uncertainty/gap markers.
---

# Scientific Paper Writing from Research Materials (写得实 · 引得对 · 全得起来 · 改得动)

Draft or revise an editable scientific manuscript/section directly from `/input/` research materials while preserving every factual number, unit, sample size, citation binding, structural requirement, and unresolved gap.

## Scope & Rules

- **Ground truth first**: Read actual files under `/input/` (`case.json`, `task.md`, and all materials). Never assume content from filenames or domain labels.
- **Zero fabrication**: Never invent numbers, units, sample sizes (`n`/`N`), `p`-values, confidence intervals, DOIs, author lists, or repository accession numbers. Mark missing required items explicitly as `[MISSING: <item>]` and record them in `uncertainties`.
- **Conflict transparency**: If two materials disagree (e.g., lab notes vs. table), preserve both values with `material_id` citations and flag the conflict in `change_log` and `uncertainties`.
- **Epistemic boundary**: Do not upgrade observational/correlational trends into causal claims (`causes`/`proves`/`导致`/`证明因果`) unless randomized or interventional evidence exists in the materials.
- **Editability**: Keep clean Markdown (`#`, `##`) or LaTeX (`\section{}`) hierarchy, sequential `Figure N` / `Table N` labels, and consistent citation markers (`[1]`, `[@key]`, `\cite{key}`).

## Mandatory 2-Command Runtime Workflow

Execute from `/app/work` (all script paths are absolute under `/skills/weekly-skill`):

### Step 1: Prepare & Index Materials (`prepare`)

```bash
python -B -X utf8 /skills/weekly-skill/scripts/paper_workflow.py prepare \
  --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work
```

`prepare` inspects `case.json`, `task.md`, and every file in `/input/` (`.md`, `.txt`, `.json`, `.csv`, `.tsv`, `.bib`, `.ris`, `.tex`, `.docx`, `.pdf`, `.svg`, raster images), extracts `output_contract` fields (dict/list/str), indexes numeric facts/units/sample sizes/references/conflicts, and generates:
- `/app/work/material_brief.md` (human/LLM summary of contract, sources, facts, references, conflicts, gaps)
- `/app/work/material_brief.json` (full structured index)
- `/app/work/draft_payload_template.json` (pre-populated skeleton matching exact `output_contract` keys)

Read `/app/work/material_brief.md` (and inspect raw files or raster images directly when needed, e.g., if a PDF lacked a text layer or an image needs visual reading).

### Step 2: Draft Editable Deliverable & Payload

Following `references/writing_rules.md`:
1. Write the editable manuscript/section into `/app/work/deliverable.md` (or `.tex` if the task specifies LaTeX).
2. Populate `/app/work/draft_payload.json` (starting from `/app/work/draft_payload_template.json`), ensuring:
   - `case_id` is preserved verbatim.
   - Every key in `output_contract` is filled truthfully (or set to `null` with an explanation in `uncertainties` if materials cannot support it).
   - `deliverable` contains the full editable draft (not an outline or meta-advice).
   - `preserved_facts` lists key numbers, units, sample sizes, conditions, and terminology anchored to `(source_id, location)`.
   - `evidence_map` maps each substantive claim to `source_id`, `location`, and optional `ref_id`.
   - `change_log` records concrete actions, rationale, human confirmation items, and unresolved issues.

### Step 3: Audit, Package & Validate (`finalize`)

```bash
python -B -X utf8 /skills/weekly-skill/scripts/paper_workflow.py finalize \
  --case /input/case.json --work-dir /app/work --out-dir /app/output \
  --payload /app/work/draft_payload.json
```

`finalize` performs deterministic consistency auditing (`consistency_audit.py`), writes `/app/output/result.json` (strictly finite JSON with `case_id`, all `output_contract` fields, `status`, `sources`, `uncertainties`, `change_records`) and editable `/app/output/deliverable.md` (or `.tex`/`.json`), and automatically runs `/skills/weekly-skill/scripts/validate_output.py`.

If `validate_output.py` reports errors (exit code 1), inspect the JSON error report, fix `/app/work/draft_payload.json`, and re-run `finalize` until `ok: true` (exit code 0).

## Status & Edge-Case Handling

- **`input_error`**: `case.json` is missing, invalid JSON, or non-object. `prepare` + `finalize` still emit a valid `result.json` with `status: "input_error"`.
- **`insufficient_evidence`**: Zero readable materials and no usable inline content. Never fabricate facts to force `completed`.
- **`partial`**: One or more materials are unreadable (e.g., scanned PDF without OCR), an `output_contract` field cannot be grounded (`null`), or critical audit errors remain.
- **`completed`** (or **`answered`**): All `output_contract` fields bound, materials parsed, editable deliverable produced, and validation passed.

## Bundled Resources

- `scripts/paper_workflow.py` — `prepare` and `finalize` CLI orchestrator
- `scripts/material_parser.py` — Schema-agnostic multi-format material parser & conflict indexer
- `scripts/consistency_audit.py` — Numeric, citation, causality, and structure auditor
- `scripts/validate_output.py` — Standalone output contract & provenance validator
- `references/writing_rules.md` — Grounded drafting, citation, and epistemic rules
- `references/example_io.md` — Illustrative minimal calling example (synthetic only)
- `tests/run_self_tests.py` — Offline self-test and package hygiene suite
