---
name: intro-related-work-writer
description: Evidence-locked, comparative-matrix scientific Introduction and Related Work writing workflow with route-based grouping, literature-derived research gap chains, contribution-to-figure/table alignment, multi-format citation verification, deterministic 4-pillar auditing, and Harbor output_contract validation. Use whenever drafting, revising, structuring, auditing citations, or aligning contributions for academic Introduction and Related Work sections ("写引言", "整理相关工作", "补引用", "核对贡献", "修改引言与综述").
---

# Scientific Introduction & Related Work Writer (Evidence-Locked & Verifiable)

This Skill provides a deterministic, script-backed workflow for producing publication-ready **Introduction and Related Work** sections while preserving strict source traceability. Instead of letting an Agent write generic prose directly from raw prompts, it enforces **writer-verifier separation** across four rubric pillars grounded in `task.md`:

1. **立得住 (Grounded Background)**: Replaces cliché openings (*"近年来受到广泛关注"*, *"With the rapid development of..."*) with concrete research lineage, specific bottlenecks, and cited constraints.
2. **分得清 (Grouped & Comparative Related Work)**: Organizes cited works by problem setting, method route, and data/evaluation protocol into a structured comparative matrix (`related_work_matrix.csv`), comparing trade-offs, applicability conditions, and limitations side-by-side rather than listing papers chronologically.
3. **说得实 (Evidence-Derived Research Gap)**: Derives each research gap explicitly from cited common limitations, uncovered regimes, or reconciled conflicting conclusions, tagging any interpretive framing as `[AUTHOR_JUDGMENT]` and flagging unsupported gaps as `[GAP_LACKS_EVIDENCE]`.
4. **对得上 (Aligned Contributions & Verified Citations)**: Maps every contribution bullet 1-to-1 to actual method modules, figures/tables, and quantitative results in the paper materials, while verifying 100% of inline citations and bibliography metadata against ingested sources.

## When to Trigger

Trigger this Skill for requests involving:
- Writing or revising a scientific paper's Introduction, Related Work, Research Gap, or Contribution bullets (`write_intro_and_related_work`, `write_intro`, `write_related_work`, `revise_draft`).
- Organizing unstructured literature notes, `.bib`/`.ris`/JSON/CSV bibliographies, or PDF/DOCX manuscripts into comparative method routes.
- Auditing citation coverage, verifying metadata completeness, reconciling conflicting literature conclusions, or checking contribution-to-evidence alignment (`audit_citations`, `align_contributions`).
- Executing under the Harbor runtime contract (`/input/case.json`, `/input/task.md`, `/app/work`, `/app/output/result.json`).

## Package Structure

All scripts run offline with Python 3.10+ standard library only (`python -B -X utf8`):
- `scripts/pipeline.py` — Unified CLI (`inspect`, `ingest`, `blueprint`, `render`, `audit`, `finalize`, `validate`).
- `scripts/inspect_case.py` — Parses `/input/case.json`, `/input/task.md`, dynamic `output_contract`, language/style/venue preferences, and source file inventory.
- `scripts/ingest_literature.py` — Parses `.bib`, `.ris`, `.json`, `.csv`, `.tex` (`\bibitem`), `.md`, `.txt`, `.docx`, and `.pdf` (via `fitz`/`pypdf`/`pdftotext` fallback); builds `literature_catalog.json` and `manuscript_facts.json`.
- `scripts/scaffold_blueprint.py` — Builds `writing_blueprint.json` and `related_work_matrix.csv` (route groups, gap derivation chains, contribution alignment, coverage plan).
- `scripts/draft_renderer.py` — Resolves `[CITE:ref_id]` and `[EVID:ev_id]` anchors into `ieee`, `author_year`, `nature`, `latex`, or `gb7714` styles; emits `intro_and_related_work.md`/`.tex` and `citation_claim_map.json`.
- `scripts/audit_writing.py` — Runs the deterministic 4-pillar academic audit; outputs `audit_report.json` and `review_checklist.md`.
- `scripts/validate_contract.py` — Assembles `/app/output/result.json`, enforces the honest-status guard, finiteness, zero placeholder/internal-tag leakage, and validates dynamic `output_contract` compliance.
- `config/writing_rules.json` & `config/result_schema.json` — Configurable regex rules, citation patterns, uncertainty tags, and JSON schema.
- `references/` — Detailed rubrics (`four-pillar-rubric.md`, `citation-and-provenance-protocol.md`, `uncertainty-and-exceptions.md`, `runtime-contract.md`).
- `templates/` — Reusable CSV/JSON blueprint and result templates.

## 6-Step Execution Workflow

Always run bundled Python scripts with `python -B -X utf8` from the Skill root (`/skills/weekly-skill` in Harbor).

### Step 1: Inspect Input Contract & Real Materials
Never assume paper content from folder names or domain labels. Inspect `/input/case.json`, `/input/task.md`, and real files first:
```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py inspect \
  --input-dir /input \
  --work-dir /app/work
```
Read `/app/work/case_inspection.json` and `/input/task.md`. Confirm `case_id`, `output_contract.required_fields`, `output_contract.required_files`, `target_language`, `citation_style`, and `task_mode`.

### Step 2: Ingest Literature & Manuscript Facts
Extract normalized reference records (with metadata completeness checks) and manuscript method/figure/table/metric anchors:
```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py ingest \
  --input-dir /input \
  --work-dir /app/work
```
Inspect `/app/work/literature_catalog.json` and `/app/work/manuscript_facts.json`:
- Note any `[EMPTY_LITERATURE_BASE]`, `[MISSING_METADATA]`, `[UNREADABLE_SOURCE]`, or `[SOURCE_TRUNCATED]` warnings.
- Never fabricate missing references, DOIs, venues, years, or figure results.

### Step 3: Build & Curate the Comparative Writing Blueprint
Generate the initial blueprint and comparative matrix CSV:
```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py blueprint \
  --work-dir /app/work
```
Inspect `/app/work/writing_blueprint.json` and `/app/work/related_work_matrix.csv`. Before writing prose, ensure `/app/work/blueprint_overrides.json` (if needed) refines:
1. `background_lineage`: concrete research evolution, bottleneck, and why now (`ref_ids` attached).
2. `related_work_groups`: at least 2 thematic/method routes (when `reference_count >= 3`) with explicit `tradeoff_synthesis` and `shared_limitations`.
3. `gap_derivation_chains`: every `gap_id` linked to `derived_from_ref_ids` (or tagged `[AUTHOR_JUDGMENT]` / `[GAP_LACKS_EVIDENCE]`) plus `addressed_by_our_work`. Reconcile any `conflicts` with `condition_analysis`.
4. `contribution_alignment`: every contribution item mapped to real `mapped_method_modules`, `mapped_figures_tables`, `mapped_metrics`, and explicit `scope_boundary`.

Re-run `blueprint --overrides /app/work/blueprint_overrides.json` to lock the audited blueprint.

### Step 4: Draft Prose Using Provenance Anchors
Write `/app/work/draft_sections.json` with keys `sections` (`research_background`, `related_work`, `research_gap`, `contributions`) and optional `change_records` (for `revise_draft` mode):
- Anchor every literature claim with `[CITE:REF_001]` or `[CITE:cite_key]` (multiple: `[CITE:REF_001,REF_002]`).
- Anchor every method/figure/table/metric claim with `[EVID:EVID_FIG_1]` or `[EVID:METH_001]`.
- Follow the 4-pillar standard in `references/four-pillar-rubric.md`: no empty cliché openings, no chronological paper lists, no ungrounded gap leaps, no superlative overclaiming.
- If materials are insufficient or empty, write honest, bounded prose with canonical uncertainty tags from `references/uncertainty-and-exceptions.md`.

### Step 5: Render, Audit, Assemble & Validate (Early Checkpoint)
Run `finalize` to render citations in the target style, strip internal `[EVID:...]` tags from readable prose while preserving `citation_claim_map.json`, run the 4-pillar audit, assemble `/app/output/result.json`, and validate `output_contract`:
```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py finalize \
  --work-dir /app/work \
  --output-dir /app/output \
  --case-json /input/case.json \
  --draft /app/work/draft_sections.json
```
If `/input/case.json` defines extra `output_contract` fields beyond the standard mappings, write them to `/app/work/extra_fields.json` and pass `--extra-fields /app/work/extra_fields.json`. If `output_contract.required_files` names additional custom files, emit them under `/app/output/` and verify with `validate`.

### Step 6: Targeted Audit Repair & Final Verification
Inspect `/app/output/review_checklist.md` and `/app/output/audit_report.json`:
- Fix any `CRITICAL` or `MAJOR` findings (e.g., `CLICHE_OPENING`, `CHRONOLOGICAL_LISTING`, `UNGROUNDED_GAP`, `UNALIGNED_CONTRIBUTION`, `UNVERIFIED_CITATION`, `MIXED_CITATION_STYLE`).
- Re-run `finalize` and `validate`.
- **Honest Status Rule**: Never force `status: "ok"` when `CRITICAL`/`MAJOR` issues, `[EMPTY_LITERATURE_BASE]`, `[UNVERIFIED_CITATION]`, or unreadable core sources remain; `validate_contract.py` rejects dishonest status inflation.

## Exception Handling & Budget Pacing
- Budget: 64 model requests / 900 seconds. Complete Steps 1–3 in the first 1–2 turns, save an early valid checkpoint at Step 5, and reserve remaining turns for targeted `review_checklist.md` fixes.
- See `references/uncertainty-and-exceptions.md` for handling empty literature bases, missing metadata, conflicting findings, unknown citation styles, language switching, and corrupted/truncated inputs.
