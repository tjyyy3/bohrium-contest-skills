# Minimal Illustrative Call Example

> **Note**: This is a synthetic, illustrative example showing the exact interface and workflow. It is NOT a formal competition case or pre-baked answer.

## 1. Illustrative Input (`/input/case.json` & `/input/paper_excerpt.md`)

`case.json`:
```json
{
  "case_id": "demo-reading-001",
  "question": "What accuracy did CatalystNet achieve, and under what temperature constraint?",
  "output_contract": {
    "case_id": "string",
    "status": "string",
    "answer": "string",
    "paper_card": "object",
    "section_summaries": "array",
    "knowledge_units": "array",
    "sources": "array",
    "uncertainty": "object"
  }
}
```

`paper_excerpt.md`:
```markdown
# 1. Introduction
CatalystNet predicts adsorption energy on alloy surfaces.

# 2. Methods
All DFT reference labels were computed at T = 300 K using PBE functional (n = 1,200 slabs).

# 3. Results and Limitations
On the held-out test split (20%), CatalystNet achieved MAE = 0.041 eV (Table 1).
Prediction error degrades when T > 800 K due to anharmonic effects not modeled in static slabs.
```

## 2. Two-Command Execution

```bash
# Command 1: Intake & Index
python3 -B /skills/weekly-skill/scripts/intake_and_index.py \
  --input-dir /input \
  --work-dir /app/work

# Command 2: Validate Deliverables & Anchors
python3 -B /skills/weekly-skill/scripts/validate_notes.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --strict
```

## 3. Illustrative Output (`/app/output/result.json` excerpt)

```json
{
  "case_id": "demo-reading-001",
  "status": "completed",
  "answer": "CatalystNet achieved MAE = 0.041 eV on the 20% held-out test split [src: paper_excerpt.md:L7], trained on static DFT PBE labels computed at T = 300 K [src: paper_excerpt.md:L5]; accuracy degrades for T > 800 K due to unmodeled anharmonicity [src: paper_excerpt.md:L8].",
  "paper_card": {
    "research_question": "Predict adsorption energy on alloy surfaces [src: paper_excerpt.md:L2]",
    "data_and_scope": "1,200 DFT PBE slabs at 300 K; 20% held-out test split [src: paper_excerpt.md:L5-L7]",
    "method_and_conditions": "CatalystNet under static 300 K PBE assumption [src: paper_excerpt.md:L5]",
    "main_findings": "MAE = 0.041 eV on test split (Table 1) [src: paper_excerpt.md:L7]",
    "limitations_and_boundaries": "Degrades above T > 800 K due to anharmonic effects [src: paper_excerpt.md:L8]",
    "unreported_items": ["random_seed", "training_epochs", "raw_table_1_breakdown"]
  },
  "section_summaries": [
    {"section_order": 1, "section_title": "1. Introduction", "summary": "Defines adsorption energy prediction target.", "provenance": [{"file": "paper_excerpt.md", "line_start": 1, "line_end": 2}]},
    {"section_order": 2, "section_title": "2. Methods", "summary": "Uses 1,200 PBE DFT slabs at 300 K.", "provenance": [{"file": "paper_excerpt.md", "line_start": 4, "line_end": 5}]},
    {"section_order": 3, "section_title": "3. Results and Limitations", "summary": "Reports 0.041 eV MAE (Table 1) and T > 800 K anharmonic failure boundary.", "provenance": [{"file": "paper_excerpt.md", "line_start": 7, "line_end": 8}]}
  ],
  "knowledge_units": [
    {
      "unit_id": "KU-001",
      "category": "finding",
      "canonical_term": "CatalystNet Test MAE",
      "aliases": ["MAE"],
      "definition_or_claim": "CatalystNet achieves MAE = 0.041 eV on 20% test split (Table 1).",
      "preconditions": "Static PBE DFT slabs computed at T = 300 K",
      "provenance": [{"file": "paper_excerpt.md", "line_start": 7, "line_end": 7, "quote": "CatalystNet achieved MAE = 0.041 eV"}],
      "verification_level": "machine_verified"
    }
  ],
  "sources": [
    {"file": "paper_excerpt.md", "line_start": 5, "line_end": 8}
  ],
  "uncertainty": {
    "needs_human_review": ["Table 1 breakdown is referenced in text but full table rows are not included in excerpt."],
    "extraction_warnings": [],
    "missing_visual_elements": ["Table 1"]
  },
  "deliverables": [
    "/app/output/structured_notes.md",
    "/app/output/paper_card.json",
    "/app/output/knowledge_units.csv"
  ]
}
```
