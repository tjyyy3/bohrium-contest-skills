# Minimal Illustrative Example (`[ILLUSTRATIVE EXAMPLE]`)

> Note: This example uses a synthetic mini-paper purely to illustrate CLI invocation, `/app/work/deck_plan.json`, and expected `/app/output/` artifacts. It is NOT a real competition case or result.

## 1. Illustrative Input (`/input/`)

- `case.json`:
```json
{
  "case_id": "demo-paper-ppt-001",
  "audience": "Research group seminar",
  "duration_minutes": 10,
  "max_slides": 6,
  "output_contract": {
    "required_fields": ["case_id", "status", "output_pptx", "evidence_map", "render_report"],
    "required_files": ["presentation.pptx", "evidence_map.json"]
  }
}
```
- `paper.md`: A short 2-page paper with `Abstract`, `Method (Fig. 1 schematic)`, `Results (Table 1: 91.4% vs 86.2% baseline, p < 0.01)`, and `Limitations`.

## 2. Command 1 — Intake

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/intake_paper_and_template.py \
  --input-dir /input --work-dir /app/work
```

Produces `/app/work/source_index.md`, `/app/work/contract_plan.json`, `/app/work/paper_structure.json`, `/app/work/template_inspection.json`, `/app/work/extracted_sources/paper.txt`, and `/app/work/result_skeleton.json`.

## 3. Author `/app/work/deck_plan.json` (Excerpt)

```json
{
  "deck_meta": {
    "title": "Adaptive Calibration for Low-Resource Diagnostics",
    "audience": "Research group seminar",
    "duration_min": 10,
    "max_slides": 6,
    "language": "en",
    "template_mode": "clean_master",
    "output_pptx_name": "presentation.pptx"
  },
  "slides": [
    {
      "slide_number": 1,
      "role": "title",
      "claim_title": "Adaptive Calibration Improves Low-Resource Diagnostic Accuracy",
      "bullets": ["Synthetic Demo Authors", "Group Seminar — 10 min (6 slides)"],
      "speaker_notes": "Introduce the clinical calibration bottleneck in small-sample cohorts.",
      "evidence_anchors": [
        {
          "source_file": "paper.md",
          "page": 1,
          "section": "Title & Abstract",
          "verbatim_quote": "Adaptive calibration raises diagnostic accuracy to 91.4%",
          "claim_type": "authors_result"
        }
      ]
    },
    {
      "slide_number": 2,
      "role": "experiments_results",
      "claim_title": "Proposed Method Outperforms Baseline by +5.2 Points (Table 1)",
      "bullets": [
        "Achieves 91.4% accuracy vs. 86.2% for static baseline (p < 0.01).",
        "Evaluated across 3 held-out clinics with N = 420 samples."
      ],
      "table": {
        "headers": ["Method", "Accuracy", "Sample Size"],
        "rows": [["Static Baseline", "86.2%", "N = 420"], ["Adaptive Calibration (Ours)", "91.4%", "N = 420"]]
      },
      "speaker_notes": "Transition from architecture to Table 1 results. Emphasize that all three clinics used identical preprocessing; if asked about failure cases, note performance drops on heavily motion-blurred scans (Section 4).",
      "evidence_anchors": [
        {
          "source_file": "paper.md",
          "page": 2,
          "figure_or_table_id": "Table 1",
          "verbatim_quote": "91.4% accuracy compared with 86.2% baseline (p < 0.01, N = 420)",
          "claim_type": "authors_result"
        }
      ]
    }
  ]
}
```

## 4. Command 2 — Build & Audit

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/build_and_audit_deck.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output --strict
```

Illustrative JSON stdout:
```json
{"passed": true, "counts": {"CRITICAL": 0, "MAJOR": 0, "INFO": 0}, "slide_count": 2, "pptx_valid": true}
```
