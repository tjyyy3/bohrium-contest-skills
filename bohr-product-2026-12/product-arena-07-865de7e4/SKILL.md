---
name: latex-authoring-and-compilation
description: End-to-end scientific LaTeX authoring, template adaptation, BibTeX/cross-reference integrity, static linting, deterministic compiler log diagnosis, multi-pass reproducible compilation, fact-preservation auditing, and Harbor output_contract validation. Use whenever drafting, repairing, migrating, or compiling academic LaTeX manuscripts with strict source provenance.
---

# LaTeX Authoring & Compilation Skill

A structured, evidence-first Skill for academic LaTeX authoring, repair, template adaptation, and reproducible multi-pass compilation. Built for deterministic execution under the Harbor DeepSeek Harness (`/skills/weekly-skill`, `/input`, `/app/work`, `/app/output`) as well as standalone scientific repositories.

## Core Engineering Guarantees

Every run MUST uphold four verifiable standards:

1. **Compiles Cleanly (编译得通)**: Detect TeX engine (`pdflatex`/`xelatex`/`lualatex`) and bibliography processor (`bibtex`/`biber`), separate root-cause errors from downstream cascades, run multi-pass builds until `.aux`/`.bbl`/`.toc` hashes converge, and eliminate `??` references and fatal errors.
2. **Edits Accurately (改得对)**: Preserve every scientific number, symbol meaning, unit, equation identity, table value, and verified citation from `/input`. Never fabricate facts, numbers, DOIs, or BibTeX entries.
3. **Delivers Maintainable Source (交得可用)**: Deliver clean, well-structured, editable `.tex`/`.bib` source under `/app/output` (not uncompilable snippets or PDF-only outputs), alongside compiled `.pdf` and rendered PNG page previews when tools are available.
4. **Reproducible Builds (复现得了)**: Emit `build_manifest.json` capturing engine & tool versions, package/font probe results, pass-by-pass exit codes, convergence status, SHA-256 digests, and the exact shell command to reproduce the build.

---

## Bundled Toolkit & References

All scripts are Python 3 stdlib-first (no external dependencies required, offline-safe). Set `SKILL_DIR=/skills/weekly-skill` inside Harbor (or the local Skill directory outside Harbor):

- `scripts/latex_workflow.py` — Unified CLI (`preflight`, `build`, `audit`, `validate`) to chain checks in minimal turns.
- `scripts/env_probe.py` — Probes TeX engines, `kpsewhich` classes/packages, `fc-list` fonts, and PDF/PNG inspection tools.
- `scripts/latex_lint.py` — Multi-file static linter (`\input`/`\include`, brace/math/env balance, `\label`/`\ref`/`\cite`, `.bib` integrity, package order/conflicts, unescaped specials, table/float/math anti-patterns, template fields).
- `scripts/log_diagnoser.py` — TeX `.log` and `.blg` parser separating root-cause errors from cascades, summarizing `Overfull \hbox` overflows, unresolved refs/cites, missing deps, and repair recipes.
- `scripts/build_runner.py` — Isolated multi-pass build runner with convergence tracking, optional PNG preview rendering, reproducible `build_manifest.json`, and honest offline fallback when TeX engines are absent.
- `scripts/source_diff_tracker.py` — Unified diff + scientific fact-preservation auditor (tracks every added/removed/changed number, label, citation, section, and environment).
- `scripts/validate_result.py` — Dynamic Harbor `output_contract` validator for `/app/output/result.json` + Skill package hygiene checker.
- `references/latex_error_taxonomy.md` — Tiered error/cascade taxonomy, engine compatibility matrix, safe preamble load order.
- `references/template_adaptation_guide.md` — Template checklists (`IEEEtran`, `elsarticle`, `acmart`, `revtex4-2`, `llncs`, `ctexart`), math, booktabs tables, and bibliography checklists.
- `references/harbor_output_contract.md` — Exact Harbor `/input` -> `/app/work` -> `/app/output` contract and budget rules.

---

## Step-by-Step Execution Workflow

Operate within the Harbor runtime budget (**64 requests, 900s, 16,384 tokens/response**). Never mutate `/input`. Copy editable project files into `/app/work` first, and save honest partial checkpoints to `/app/output` early.

### Phase 1: Contract & Source Inspection (Turns 1–3)

1. Read `/input/case.json` and `/input/task.md` completely.
2. Extract:
   - `case_id` and every required field & type in `output_contract`.
   - Target venue/template class, target TeX engine, language/CJK constraints, and explicit edit goals.
   - Exact list of all input files under `/input/` (`.tex`, `.bib`, `.cls`, `.sty`, `.pdf`, `.md`, `.csv`, figures).
3. Read the **actual source files** (if `/input` includes a `.pdf`, extract real text via `pdftotext` or Python PDF library; never guess facts from filenames or domain labels).
4. Copy the input project tree into `/app/work/orig` (immutable baseline for diff auditing) and `/app/work/edit` (working copy).

### Phase 2: One-Shot Preflight Probe & Static Lint (Turn 4)

Run environment probing and multi-file static linting in a single command:

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/latex_workflow.py" preflight \
  --tex /app/work/edit/main.tex \
  --out /app/work/preflight.json
```

Inspect `/app/work/preflight.json`:
- Check `environment.engines`, `class_checks`, `package_checks`, `font_checks`, and `environment_gaps`.
- Note `lint.recommended_engine` (`pdflatex` vs `xelatex`/`lualatex`) and `lint.bib_backend` (`bibtex` vs `biber` vs `none`).
- Review every static `error` and `warning` across all `\input`/`\include` files and `.bib` files BEFORE invoking TeX.

### Phase 3: Source-Faithful Authoring, Repair & Template Adaptation

Consult `references/template_adaptation_guide.md` and `references/latex_error_taxonomy.md` as needed, then apply targeted edits to `/app/work/edit`:

1. **Preamble & Packages**:
   - Follow safe load order (encoding/fonts -> math -> graphics/tables -> bibliography -> `hyperref` -> `cleveref`).
   - Eliminate conflicting packages (`subfig` vs `subcaption`, `cite` vs `natbib` vs `biblatex`) and option clashes (`\PassOptionsToPackage` when the class preloads a package).
   - Match engine to packages (`fontspec`/`xeCJK`/`ctex` -> `xelatex`/`lualatex`, without `inputenc`/`fontenc`).
2. **Mathematics**:
   - Use `amsmath` (`align`, `gather`, `multline`, `split`, `cases`) instead of `eqnarray` or `$$...$$`.
   - Keep operators and descriptive subscripts upright (`\sin`, `\log`, `\mathrm{d}x`, `T_{\mathrm{max}}`), variables italic, units upright (`siunitx` or `\,\mathrm{unit}`).
   - Remove trailing `\\` before `\end{align}`; ensure every referenced equation has `\label{eq:...}` matching prose symbols.
3. **Tables & Floats**:
   - Use `booktabs` (`\toprule`, `\midrule`, `\bottomrule`) with zero vertical rules `|`.
   - Fix wide tables with `tabularx`, `p{...}`, concise headers + `threeparttable` notes, `\tabcolsep`, `\small`, `table*`, or `longtable` — NEVER mask overflow with blind `\resizebox`/`\scalebox` shrinking.
   - Place table captions above tables, figure captions below figures, and `\label{...}` strictly AFTER `\caption{...}`.
4. **Citations & Cross-References**:
   - Resolve every `\ref`/`\eqref`/`\autoref`/`\cref` to a unique `\label{...}`.
   - Deduplicate `.bib` keys, escape `&`/`%` in `.bib` fields, verify mandatory BibTeX fields, and keep a single citation pipeline (BibTeX OR `biblatex`+Biber).
   - **Never fabricate missing citations**: if a draft cites a key whose metadata does not exist in `/input`, leave it honestly flagged in `uncertainty.missing_materials` / `uncertainty.needs_human_review`.
5. **Template Migration**:
   - Preserve all mandatory template metadata (`\title`, `\author`, `\affiliation`/`\institute`, `abstract`, `IEEEkeywords`/`keyword`/`\keywords`, `\maketitle`) and column layout conventions (`table*`/`figure*` for wide floats in 2-column classes).

### Phase 4: Iterative Compile -> Diagnose -> Repair Loop (Bounded)

Run the multi-pass build orchestrator in `/app/work/build`:

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/latex_workflow.py" build \
  --tex /app/work/edit/main.tex \
  --work /app/work/build \
  --render-previews /app/work/previews \
  --manifest /app/work/build_manifest.json \
  --out /app/work/build_report.json
```

Decision protocol after each build:
- **If `status == "compiled_converged"`**:
  - Inspect `diagnostics.overflow_summary` (`max_overfull_hbox_pt`, `severe_overfull_hbox_count_ge_10pt`), `undefined_references`, `undefined_citations`, `multiply_defined_labels`, and `missing_characters`.
  - If PNG previews were rendered (`preview.status == "rendered"`), inspect pages visually for clipping, broken equations, table overflow, or orphaned captions.
  - Fix severe layout warnings (`Overfull \hbox >= 10pt`, `Float too large`) and rebuild once to confirm convergence.
- **If `status == "compile_failed"`**:
  - Fix ONLY `diagnostics.root_cause_errors` first (ignore `cascade_errors` until root causes are resolved!).
  - Limit compile-repair cycles to **at most 4 iterations** (or 2 retries on the same root cause) to protect budget.
  - If blocked by an environment gap (missing proprietary `.cls`/`.sty`, missing system font, missing `biber`), stop retrying, document the exact missing dependency from `env_probe`/`log_diagnoser`, and deliver the cleanest editable source + honest partial status.
- **If `status == "engine_unavailable"`**:
  - Do NOT fabricate compilation success or fake logs. Verify 0 static lint errors, save the reproducible `planned_commands` / `reproduce_command` from `build_manifest.json`, and record the missing TeX engine under `uncertainty.environment_gaps` with `status: "partial"`.

### Phase 5: Fact-Preservation Audit & Deliverable Packaging

1. Run the source-diff and numeric/citation/label preservation audit comparing immutable `/app/work/orig` against `/app/work/edit`:

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/latex_workflow.py" audit \
  --orig /app/work/orig \
  --edited /app/work/edit \
  --tex /app/work/edit/main.tex \
  --out /app/work/audit_report.json
```

2. Verify `fact_preservation_audit`: every changed number, label, or citation must trace explicitly to `/input` materials or task instructions.
3. Copy final editable source tree (`.tex`, `.bib`, local assets), `build_manifest.json`, compiled `.pdf` (if built), and PNG previews (if rendered) into `/app/output/`.
4. Write `/app/output/result.json` containing:
   - `case_id` matching `/input/case.json`,
   - ALL dynamic `output_contract` fields from `/input/case.json`,
   - honest `status` (`completed` / `partial` / `blocked` / `failed`),
   - itemized `sources` mapping facts/numbers/equations/tables/citations back to `/input` files + line/page anchors,
   - `change_records` grounded in `/app/work/audit_report.json`,
   - `uncertainty` cleanly separating `missing_materials`, `needs_human_review`, and `environment_gaps`,
   - `reproducibility` summary referencing `build_manifest.json`.
5. Validate `/app/output/result.json` before completing the run:

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/latex_workflow.py" validate \
  --case /input/case.json \
  --result /app/output/result.json \
  --output-dir /app/output
```

---

## Exception & Boundary Handling Matrix

| Condition | Detection | Required Action |
|---|---|---|
| Missing `.cls` / `.sty` in runtime image | `env_probe` (`found: false`) / `log_diagnoser` (`missing_class`/`missing_package`) | Never fabricate the class file. Check if bundled in `/input`; otherwise use standard fallback ONLY if permitted by `task.md`, else deliver lint-clean source + `status: "partial"` + `environment_gaps`. |
| Missing CJK / OpenType font | `env_probe` (`fc-list`) / `log_diagnoser` (`font_error`/`missing_glyphs`) | Switch to an installed font detected by `fc-list` (record substitution in `change_records` & `needs_human_review`) or report `environment_gaps`. |
| Error cascades (50+ errors from 1 brace/package bug) | `log_diagnoser` (`root_cause_errors` vs `cascade_errors`) | Fix `root_cause_errors` only, re-lint, and recompile. |
| Missing BibTeX metadata / source data | `latex_lint` (`UNDEFINED_CITATION`) / manual reading | Never invent references or numbers. Mark clearly under `uncertainty.missing_materials`. |
| No TeX engine installed | `build_runner` (`status: "engine_unavailable"`) | Deliver 0-error static-linted source, `build_manifest.json` with exact `reproduce_command`, and honest `status: "partial"`. |
| No PDF->PNG renderer installed | `build_runner` (`preview.status: "renderer_unavailable"`) | Keep compiled `.pdf`, audit layout via `.log` overflow/float warnings, and note missing renderer in `uncertainty.environment_gaps`. |
