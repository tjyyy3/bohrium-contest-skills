# Minimal Illustrative Example (`is_example: true`)

> **Note**: This example is purely illustrative to demonstrate the 2-command CLI interface and plan schema. It does not represent any formal evaluation case or benchmark score.

## 1. Sample Input Layout (`/input/`)
- `/input/case.json`: `{"case_id": "demo-ppt-01", "output_contract": {"required_fields": ["case_id", "status", "pptx_path", "slide_map"], "expected_files": ["/app/output/adapted_deck.pptx", "/app/output/preview.pdf"]}}`
- `/input/task.md`: 5-minute group seminar presentation (4 slides, 16:9) adapting `paper.md` + `fig1.png` into `template.pptx`.
- `/input/template.pptx`, `/input/paper.md`, `/input/fig1.png`.

## 2. Step-by-Step Invocation

```bash
# Command 1: Inspect contract, template layouts, sources, and figures
python3 -B -X utf8 /skills/weekly-skill/scripts/inspect_and_plan.py \
  --input-dir /input \
  --work-dir /app/work

# Write /app/work/deck_plan.json (4 slides citing paper.md#p1:L1-L20 and fig1.png)

# Command 2: Build adapted PPTX, audit layout/aspect/evidence, render PDF/PNG previews
python3 -B -X utf8 /skills/weekly-skill/scripts/build_and_audit_ppt.py \
  --case /input/case.json \
  --intake /app/work/intake_report.json \
  --plan /app/work/deck_plan.json \
  --out-dir /app/output \
  --work-dir /app/work

# Standalone strict contract check
python3 -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
  --case /input/case.json \
  --task /input/task.md \
  --result /app/output/result.json \
  --strict
```

## 3. Illustrative `result.json` Output (`is_example: true`)

```json
{
  "is_example": true,
  "case_id": "demo-ppt-01",
  "status": "completed",
  "pptx_path": "/app/output/adapted_deck.pptx",
  "pdf_path": "/app/output/preview.pdf",
  "slide_count": 4,
  "template_audit": {
    "all_slides_inherit_template_master": true,
    "placeholder_adoption_rate": 1.0,
    "broken_relationships": []
  },
  "figure_audit": {
    "embedded_image_count": 1,
    "max_aspect_distortion_pct": 0.0
  },
  "uncertainty": [],
  "change_records": [
    {"scope": "typography", "action": "font_remap", "detail": "Calibri -> DejaVu Sans"}
  ]
}
```
