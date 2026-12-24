# Illustrative Minimal Calling Example (Synthetic Only)

> Note: This is a synthetic interface illustration matching `SYN-SLIDES`. It is **not** a formal test case or answer.

## 1. Synthetic Input Layout (`/input/`)

- `/input/case.json`:
```json
{
  "case_id": "SYN-SLIDES",
  "mode": "generate",
  "target_slide_count": 3,
  "audience": "research group",
  "duration_minutes": 5,
  "output_contract": [
    "case_id",
    "status",
    "editable_source",
    "export_artifact",
    "content_map",
    "compliance_checks",
    "exceptions"
  ]
}
```
- `/input/paper_notes.md`: Research problem, method summary, and Table 1 values (`Acc=94.2%`, `n=120`).
- `/input/fig1_curve.png`: Provided figure asset.

## 2. Mandatory 2-Command Runtime Invocation (from `/app/work`)

```bash
python -B -X utf8 /skills/weekly-skill/scripts/ppt_workflow.py prepare \
  --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work
```

Inspect `/app/work/material_brief.md`, then populate `/app/work/slide_plan.json` (starting from `/app/work/slide_plan_template.json`):

```json
{
  "case_id": "SYN-SLIDES",
  "mode": "generate",
  "target_slide_count": 3,
  "slides": [
    {
      "slide_no": 1,
      "role": "title",
      "layout": "title",
      "title": "Synthetic Method Overview",
      "subtitle": "Research Group Seminar (5 min)",
      "notes": "Introduce scope and core objective.",
      "evidence_sources": ["paper_notes.md#L1-L5"]
    },
    {
      "slide_no": 2,
      "role": "method",
      "layout": "title_and_content",
      "title": "Pipeline Design",
      "bullets": ["Two-stage deterministic extractor", "Evaluated on n=120 samples"],
      "images": [{"path": "fig1_curve.png", "caption": "Fig. 1: Validation curve (paper_notes.md)"}],
      "notes": "Walk through Fig. 1 and sample size n=120.",
      "evidence_sources": ["paper_notes.md#L6-L15", "fig1_curve.png"]
    },
    {
      "slide_no": 3,
      "role": "results",
      "layout": "title_and_content",
      "title": "Main Result & Limitations",
      "tables": [{"headers": ["Method", "Acc"], "rows": [["Baseline", "89.1%"], ["Ours", "94.2%"]]}],
      "notes": "Summarize 94.2% accuracy and note pending dataset checks.",
      "evidence_sources": ["paper_notes.md#Table1"]
    }
  ]
}
```

Run `finalize`:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/ppt_workflow.py finalize \
  --case /input/case.json --work-dir /app/work --out-dir /app/output \
  --plan /app/work/slide_plan.json
```

## 3. Expected Outputs (`/app/output/`)

- `/app/output/presentation.pptx` (native editable OOXML deck)
- `/app/output/presentation.pdf` and `/app/output/previews/slide-*.png` (when LibreOffice + PDF renderer are present; otherwise honestly marked in `export_artifact` and `exceptions`)
- `/app/output/result.json` (containing `case_id`, `status`, `editable_source`, `export_artifact`, `content_map`, `compliance_checks`, `exceptions`, `sources`, `uncertainties`, `change_records`)
