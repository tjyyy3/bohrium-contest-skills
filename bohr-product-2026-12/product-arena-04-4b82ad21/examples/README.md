# Minimal Illustrative Example (`examples/`)

> **Note / 说明**: The files in `examples/` constitute a **minimal illustrative example** demonstrating the input format, CLI commands, and expected output structure of this Skill. They are **not** official evaluation cases or platform results.

## Contents
- `sample_case/case.json`: Minimal Harbor-style `case.json` with `output_contract`.
- `sample_case/task.md`: Task prompt requesting a Chinese Introduction & Related Work section in IEEE citation style.
- `sample_case/references.bib`: Illustrative 4-paper BibTeX bibliography covering two competing method routes with applicability conditions and limitations.
- `sample_case/manuscript_notes.md`: Illustrative method components, experimental metrics, figures/tables (`Fig. 1`, `Table 1`), and contribution notes.
- `sample_output_preview.md`: **Illustrative sample output (示意输出)** showing the generated comparative matrix, citation-anchored prose, audit report, and `result.json` structure.

## Quick Offline Run
```bash
python -B -X utf8 scripts/pipeline.py inspect --input-dir examples/sample_case --work-dir /tmp/intro_demo/work
python -B -X utf8 scripts/pipeline.py ingest  --input-dir examples/sample_case --work-dir /tmp/intro_demo/work
python -B -X utf8 scripts/pipeline.py blueprint --work-dir /tmp/intro_demo/work
```
Then supply a `draft_sections.json` (with `[CITE:...]` and `[EVID:...]` anchors) and run `finalize`:
```bash
python -B -X utf8 scripts/pipeline.py finalize \
  --work-dir /tmp/intro_demo/work \
  --output-dir /tmp/intro_demo/output \
  --case-json examples/sample_case/case.json \
  --draft /tmp/intro_demo/work/draft_sections.json
```
