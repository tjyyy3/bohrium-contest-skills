# Harbor Runtime & Output Contract Reference

This reference summarizes the exact execution contract for `product-arena-07-865de7e4` under the official DeepSeek Harness.

## 1. Directory & I/O Layout

| Path | Role | Rules |
|---|---|---|
| `/skills/weekly-skill` | Installed Skill root | Read-only Skill instructions, references, and Python scripts. |
| `/input/case.json` | Machine-readable case spec | Contains `case_id`, input material pointers, task constraints, and **`output_contract`**. Read first! |
| `/input/task.md` | Human-readable case prompt | Contains domain instructions, formatting/template rules, audience, and acceptance criteria. Read in full! |
| `/input/...` | Original source materials | Actual `.tex`, `.bib`, `.cls`, `.sty`, `.pdf`, `.md`, `.csv`, figures. NEVER mutate `/input`. Read actual files rather than assuming content from filenames or labels. |
| `/app/work` | Scratch & build workspace | Copy project sources here, run multi-pass builds, store logs/intermediate artifacts. |
| `/app/output` | Final deliverable directory | Place all final editable source files (`.tex`, `.bib`, etc.), compiled `.pdf`, PNG page previews (when renderer available), `build_manifest.json`, and **`result.json`**. |

## 2. Dynamic `output_contract` Compliance

`/input/case.json` defines the exact `output_contract` for each hidden case. NEVER assume a hardcoded set of keys!

1. Parse `/input/case.json` at the start of the run and list every required key in `output_contract`.
2. Ensure `/app/output/result.json` includes:
   - `case_id` matching `/input/case.json`.
   - Every single key required by `output_contract` with the expected JSON type and non-null, non-placeholder values.
   - Honest `status` (`completed`, `partial`, `blocked`, `failed`).
   - `sources` (or contract-equivalent field): item-by-item mapping from numbers, citations, equations, tables, and key claims to exact `/input` file paths + line/page anchors.
   - `change_records`: structured file-level and semantic change log produced by `scripts/source_diff_tracker.py`.
   - `uncertainty`: explicit separation of:
     - `missing_materials` (facts/files absent from `/input`),
     - `needs_human_review` (ambiguities, conflicts, or editorial choices requiring author sign-off),
     - `environment_gaps` (missing TeX packages, classes, fonts, or PDF preview renderers).
   - `reproducibility`: engine, version, package/font probe summary, pass count, convergence status, and exact shell command from `build_manifest.json`.
3. Validate before finishing:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/validate_result.py \
     --case /input/case.json \
     --result /app/output/result.json \
     --output-dir /app/output
   ```

## 3. Budget & Early-Checkpoint Discipline

- **Hard Runtime Limits**: `64` model requests, `900` seconds wall time, `16,384` tokens per response (including reasoning).
- **Save early, improve incrementally**:
  - By turn 15–20 (or after first clean static lint), write an honest working checkpoint of editable `.tex` + draft `result.json` under `/app/output`.
  - Batch independent file reads and chain shell checks (`preflight`, `build`, `audit`, `validate`) via `scripts/latex_workflow.py` to minimize LLM turns.
  - Never enter an unbounded compile-retry loop: if the same root-cause error persists after 2 targeted fix attempts (e.g., missing proprietary `.cls` or missing system font), stop retrying, document the root cause and reproducible fix path honestly, and preserve the best compilable/editable artifact.

## 4. Honesty & Non-Fabrication Guardrails

- Never invent scientific numbers, experimental results, citations, DOIs, or author affiliations not found in `/input`.
- Never fabricate compiler logs, PDF page counts, preview images, or package versions.
- If a PDF is provided in `/input`, extract its real text/structure (`pdftotext` or Python PDF library) rather than guessing from filenames.
- Runtime outputs under `/app/output` MAY contain compiled `.pdf` and rendered `.png` previews (binary runtime artifacts are permitted during evaluation); however, the **Skill submission package itself** must remain 100% UTF-8 text.
