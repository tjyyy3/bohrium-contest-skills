# Harbor Runtime Contract (`challenge-da62e8d4`)

## Directory Layout at Evaluation Time

- Skill installation root: `/skills/weekly-skill`
- Case input directory: `/input`
  - `/input/case.json`: Machine-readable case contract, claims, parameters, candidate method specs, tolerances, and `output_contract`.
  - `/input/task.md`: Natural-language task instructions and boundaries.
  - Additional artifacts under `/input` (e.g., `.py` candidate scripts, `.pdf` papers, `.csv`/`.json` trial data, `.yaml` configs).
- Scratch workspace: `/app/work`
- Final deliverable directory: `/app/output`
  - `/app/output/result.json` (mandatory; must preserve `case_id` and satisfy `output_contract`)
  - `/app/output/reproducibility_report.md` (human-auditable report)
  - Any additional files named by `output_contract` in `/input/case.json`

## Strict Truthfulness & Scope Rules

1. **Read actual files**: Never infer PDF text, script behavior, or data values from filenames or domain labels.
2. **Preserve `output_contract` without corruption**: When `case.json` includes `output_contract`, emit every declared deliverable file and keep structured `result.json` fields (`uncertainty`, `sources`, `change_records`) intact.
3. **Synthetic trial boundary**: Organizer synthetic trials compare and verify candidate numerical methods within a controlled test bed; never claim they constitute original author runs, physical experiments, or full-scale external benchmark reproductions (e.g., full PMLB).
4. **Honest missing-artifact reporting**: Missing datasets, missing upstream repositories, unavailable PDF parsers, or failed script runs must be explicitly recorded in `missing_artifacts`, `discrepancy_attributions`, and `uncertainty.cannot_determine_items`. Never fabricate numbers or hidden reasoning.
5. **Resource & packaging bounds**:
   - Runtime budget: 64 model requests, 900 s wall-clock, 16,384 tokens/response.
   - Skill package: UTF-8 text files only, no symlinks, no binaries/`__pycache__`/`.pyc`, no secrets.
