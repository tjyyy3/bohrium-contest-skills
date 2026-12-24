---
name: methods-experiments-provenance-writer
description: >
  Draft, revise, align, and verify scientific Methods and Experiments sections from scattered
  configs, logs, code, data notes, drafts, and PDFs. Enforces six-pillar completeness
  (steps, setup, parameters, datasets/splits, baselines/controls, reproducibility/limitations),
  strict source-to-table-to-prose provenance, cross-source conflict detection, and explicit
  author confirmation checklists without fabricating missing values.
---

# Methods & Experiments Provenance Writer

## Purpose & Applicability
Use this Skill when producing, revising, structuring, proofreading, or translating **Methods and Experiments** academic writing deliverables from real research materials (configurations, training/evaluation logs, scripts, dataset documentation, draft manuscripts, or raw PDFs).

- **Core Guarantees**: Complete (`写得全`), Accurate (`写得准`), Reproducible (`做得着`), and Defensible (`说得住`).
- **Inputs**: `/input/case.json`, `/input/task.md`, and all actual material files under `/input`.
- **Workspace & Outputs**: Intermediate artifacts under `/app/work`; final editable deliverables and `/app/output/result.json` under `/app/output`.
- **Dependencies**: Bundled scripts use **Python 3 standard library only** (zero external packages required). When a case provides scanned PDFs or requests compiled LaTeX/Office outputs, optionally invoke preinstalled Harbor tools (`pdftotext`, `pdftoppm`, `tesseract`, `pdflatex`, `libreoffice`).

## Non-Negotiable Grounding Rules
1. **Actual Files Override Labels**: Read real files under `/input` (and extracted PDF text under `/app/work/extracted_pdfs/`). Never fabricate data or methods based on a domain/topic tag in metadata.
2. **Zero Smooth-Prose Fabrication**: Never invent plausible defaults (e.g., learning rate, batch size, split ratio, seed, hardware, dataset version, repeat count) just to make prose flow. Mark any missing required detail as `[TO_CONFIRM: <item>]` (or `待作者确认`) and log it in `author_confirmations`.
3. **Never Silently Resolve Conflicts**: When two sources disagree (e.g., `config.yaml` vs. `train.log` vs. `draft.md`), report every observed value with its exact `file:line` anchor, distinguish intended configuration from executed runtime log where observable, and add a confirmation item for the author.
4. **Prevent Phase Conflation (`条件串台`)**: Explicitly separate Training/Fitting, Validation/Selection, and Testing/Evaluation (or domain-equivalent phases). State baseline versions and budget/data parity explicitly.
5. **Concrete Limitations Only**: Anchor every limitation to a specific failure mode, observed anomaly, or applicability boundary—never generic "future work will improve performance" clichés.

## Mandatory Two-Command Workflow

### Phase 1 — Schema-Agnostic Intake, Extraction & Conflict Pre-Audit (Command 1)
Run this command first from any working directory (e.g., `/app/work`):

```bash
python3 -B /skills/weekly-skill/scripts/intake_extract.py \
  --input-dir /input \
  --work-dir /app/work
```

What this produces in `/app/work/`:
- `intake_manifest.json`: Full file inventory, SHA-256 hashes, extracted parameters, cross-source conflicts, six-pillar pre-audit, anomalies (`missing_material`, `ocr_required`, `empty_file`, `permission_or_read_error`), and per-file numeric index.
- `contract_plan.json`: Parsed `case_id`, all dynamic `output_contract` required fields, and expected artifact paths.
- `evidence_brief.md`: Concise high-signal summary of all discovered files, conflicts, parameters, environment/dataset/baseline evidence, and missing items.
- `result_skeleton.json`: Valid starter `result.json` with `status: "partial"` and all detected `output_contract` keys.

Immediately inspect `/app/work/evidence_brief.md` and `/input/task.md`. Copy `result_skeleton.json` to `/app/output/result.json` early if the task is large so an honest partial checkpoint exists.

### Phase 2 — Direct Source Reading & Six-Pillar Deliverable Drafting
1. **Read Key Raw Sources Directly**: Do not rely solely on regex summaries—read `/input/task.md`, full draft sections, dataset notes, code entry points, and `/app/work/extracted_pdfs/*.txt` (if PDFs were present) to capture exact procedural logic, audience, language (Chinese/English/bilingual), genre, and formatting rules.
2. **Consult Reusable References** as needed:
   - Six-pillar requirements & 8 failure modes: `/skills/weekly-skill/references/six_pillar_checklist.md`
   - Markdown/LaTeX/Confirmation/Change-log templates: `/skills/weekly-skill/references/templates.md`
3. **Draft Editable Deliverables under `/app/output/`**:
   - Honor any exact filenames or formats requested by `/input/task.md` or `contract_plan.json` (e.g., `.md`, `.tex`, `.csv`, `.docx`). Default when unspecified: `/app/output/methods_and_experiments.md`, `/app/output/parameter_table.csv`, and `/app/output/author_confirmation_checklist.md`.
   - Cover all **Six Pillars** (unless `task.md` explicitly scopes to a subset, in which case state the scope clearly):
     1. **Method Steps**: Ordered executable steps with Input, Operation, Output, and Decision/Stop Criterion.
     2. **Experimental Setup**: Separated Train / Val / Test workflows, hardware/instruments, software versions, random seeds, repeats.
     3. **Parameters & Provenance**: Complete table (`Parameter`, `Value`, `Unit`, `Scope`, `Source`, `Status`) aligned 1-to-1 with prose and source files.
     4. **Datasets & Splits**: Name, version/release/DOI/commit, scale, preprocessing/QC, split ratio & strategy, subset roles.
     5. **Baselines & Controlled Comparisons**: Baseline versions, fairness/budget parity check, exact metrics and statistical tests.
     6. **Reproducibility & Limitations**: Code commit, environment, exact commands, data access, plus concrete failure-mode limitations.
   - Attach inline provenance `[src: filename:line]` (or `[src: filename#key]`) to every factual claim, step, and number.
   - If an editable Office/LaTeX/diagram deliverable (`.docx`, `.pptx`, `.xlsx`, `.drawio`, `.tex`) is produced, also render a real `.pdf` or `.png` preview under `/app/output/` using preinstalled `libreoffice` / `pdflatex` / `pdftoppm` when available, or record the tool limitation honestly in `uncertainty`.
4. **Assemble `/app/output/result.json`**:
   - Must contain exact `case_id` and **every required field** from `contract_plan.json`.
   - Must include honest `status` (`"completed"`, `"partial"`, or `"failed"`), `deliverables`, `fact_source_map`, `parameter_table`, `six_pillar_coverage`, `conflicts`, `missing_items`, `author_confirmations`, `change_records`, and `uncertainty`.
   - Use `"partial"` (never `"completed"`) if critical inputs are unreadable/missing or required artifacts could not be generated.

### Phase 3 — Tri-Party Alignment Audit & Contract Gate (Command 2)
Run the deterministic validator before concluding:

```bash
python3 -B /skills/weekly-skill/scripts/audit_and_validate.py \
  --work-dir /app/work \
  --output-dir /app/output \
  --strict
```

This checks:
- Strict finite UTF-8 JSON (`allow_nan=False`), `case_id` match, and 100% presence of dynamic `output_contract` fields & expected artifacts.
- **Provenance verification**: Every cited source file and `:line` in prose `[src: ...]`, `fact_source_map`, and `parameter_table` exists in `/input` and is within line bounds.
- **Tri-party numeric alignment**: Source Material <-> Parameter Table <-> Prose Draft, flagging mis-copied parameter table entries, ungrounded prose numbers, and prose-vs-table mismatches.
- **Conflict & confirmation completeness**: Every high-severity cross-source conflict must be explicitly addressed.

Writes `/app/output/verification_report.json`. If exit code is non-zero or warnings reveal an ungrounded number or missed conflict, repair the deliverable and `result.json`, then re-run Command 2 until clean.

## Format, Language & `output_contract` Adaptation
- **Language & Audience**: Match `/input/task.md` exactly (Chinese, English, or side-by-side bilingual; journal Methods style vs. structured technical protocol).
- **Dynamic `output_contract`**: Always inspect `/app/work/contract_plan.json` for required JSON keys and expected output filenames. Keep every required key at top level in `/app/output/result.json` alongside standard provenance keys (`status`, `deliverables`, `fact_source_map`, `parameter_table`, `conflicts`, `author_confirmations`, `change_records`, `uncertainty`).
- **LaTeX / Office / Bilingual Deliverables**:
  - When `.tex` is requested, write clean, compilable LaTeX fragments/documents (e.g., `methods_and_experiments.tex` using `\texttt{...}` for provenance anchors or companion provenance notes) and verify compilation with `pdflatex` if available.
  - When `.docx`, `.pptx`, `.xlsx`, or `.drawio` is requested, also generate a real rendered `.pdf` or `.png` preview under `/app/output/` for visual inspection.
  - When revising an existing draft, preserve valid author facts and log every substantive correction, conflict annotation, or gap insertion in `change_records` with `before`, `after`, and `source_anchors`.

## Pre-Finish Self-Check (60-Second Gate)
Before emitting your final response, confirm all six checks pass:
1. Command 1 (`intake_extract.py`) ran on `/input` and every readable raw source (plus any `/app/work/extracted_pdfs/*.txt`) was inspected directly—no decisions were guessed from domain tags.
2. All required `output_contract` fields and expected artifacts exist under `/app/output/`, and `result.json` passes strict finite JSON validation.
3. Every parameter in prose matches both the Parameter Provenance Table and its cited `file:line` source; zero smooth-prose fabricated defaults exist.
4. Every detected cross-source conflict is explicitly reported with all conflicting anchors and mirrored in `conflicts` and `author_confirmations`.
5. Every missing reproducibility detail (`random_seed`, `repeats`, `dataset_version`, `hardware`, `software_versions`, `baseline_parity`, `commands`) is explicitly marked `[TO_CONFIRM: ...]` and converted into an actionable author question.
6. Command 2 (`audit_and_validate.py --strict`) exited with code `0` and all remaining warnings in `/app/output/verification_report.json` were reviewed and either resolved or justified honestly in `uncertainty`.

## Exception Handling Matrix
| Condition | Detection | Required Action |
|---|---|---|
| `missing_material` | File absent or referenced in `case.json` not on disk | Mark `[TO_CONFIRM]`, list in `missing_items` & `uncertainty`, set `status: "partial"` if core material is missing. |
| `source_conflict` | Divergent values across config/log/code/draft | Present all values with exact `file:line`, explain config vs. runtime log if clear, add to `conflicts` & `author_confirmations`. |
| `ungrounded_value` | Number in draft/prose lacks source support | Verify against raw files; if truly absent, flag in `change_records` & `author_confirmations` rather than endorsing it. |
| `ambiguous_version` | Dataset/code/baseline lacks version/commit/date | State the ambiguity explicitly and request version/DOI/commit in `author_confirmations`. |
| `ocr_required` | Scanned PDF yields near-empty text | Run `pdftoppm` + `tesseract` if available; if still unreadable, report `ocr_required` honestly in `uncertainty` and set `status: "partial"`. |
| `permission_or_read_error` / `malformed_input` | Unreadable file, binary blob, broken JSON | Never guess contents; record exact anomaly code and filename in `uncertainty` and continue with readable materials. |

## Bundled Files
- `scripts/intake_extract.py`: Command 1 intake, extraction, conflict & six-pillar pre-audit.
- `scripts/audit_and_validate.py`: Command 2 contract validator & tri-party alignment gate.
- `scripts/common.py`: Shared stdlib parsers, numeric equivalence, and strict JSON utilities.
- `references/six_pillar_checklist.md`: Six-pillar drafting rubric & 8 common failure modes.
- `references/templates.md`: Reusable Markdown, LaTeX, confirmation checklist, and change-log templates.
- `examples/minimal_example.md`: Clearly labeled illustrative usage example (not a formal case answer).
- `tests/run_self_tests.py`: Offline regression, adversarial, and package-hygiene test suite.
