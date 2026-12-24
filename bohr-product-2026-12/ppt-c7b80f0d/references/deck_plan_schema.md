# `deck_plan.json` Schema & Authoring Guide

## 1. Top-Level Structure

```json
{
  "deck_meta": {
    "title": "Short Presentation Title",
    "audience": "research group / conference / committee",
    "duration_min": 10,
    "max_slides": 8,
    "language": "zh",
    "template_mode": "from_template",
    "template_path": "template.pptx",
    "output_pptx_name": "presentation.pptx"
  },
  "change_records": [
    "Structured 8-slide narrative from paper sections 1-5."
  ],
  "slides": [
    {
      "slide_number": 1,
      "role": "title",
      "layout_index": 0,
      "claim_title": "Paper Title: Core Contribution",
      "bullets": ["Authors & Affiliation", "Venue / Talk Context (10 min)"],
      "speaker_notes": "Opening framing: state the core problem and one-sentence takeaway.",
      "evidence_anchors": [
        {
          "source_file": "paper.pdf",
          "page": 1,
          "section": "Title & Abstract",
          "verbatim_quote": "Exact short phrase from page 1",
          "claim_type": "authors_result"
        }
      ]
    }
  ]
}
```

## 2. Slide Object Fields

- `slide_number` (`int`, 1-based)
- `role` (`str`): `"title"`, `"motivation_gap"`, `"method"`, `"experiments_results"`, `"ablation_analysis"`, `"limitations_conclusion"`, `"backup"`.
- `layout_index` (`int`, optional) / `layout_name` (`str`, optional): Match entries in `template_inspection.json`.
- `claim_title` (`str`): Concise slide takeaway claim (recommended `<= 14` English words or `<= 28` Chinese characters).
- `bullets` (`list[str]`): `<= 6` speakable bullet phrases; keep total slide text concise (`<= 115` English words or `<= 220` CJK characters) so text stays inside placeholder bounds at `>= 12pt`.
- `visual` (`dict`, optional):
  - `ref_id`: e.g. `"Fig. 2"` or `"Table 1"` (must match an indexed figure/table in `paper_structure.json`).
  - `kind`: `"experimental_data"` | `"schematic"` | `"table"` | `"equation"`.
  - `image_path`: path to extracted PNG/JPG in `/app/work/extracted_figures/` or `/input/`.
  - `caption_note`: short grounded condition/unit note (e.g., `"Fig. 2: Accuracy vs. latency on CIFAR-100 (n=5 seeds)."`).
- `table` (`dict`, optional): `{ "headers": [...], "rows": [[...], ...] }` for native editable PowerPoint tables.
- `speaker_notes` (`str`): Transition from previous slide + emphasized takeaway + experimental boundary/caveat + Q&A backup. Must NOT merely copy `bullets`.
- `evidence_anchors` (`list[dict]`, >= 1 per slide):
  - `source_file`, `page` (1-indexed integer), `section` or `figure_or_table_id`, `verbatim_quote` (>= 12 chars copied accurately from that page), `claim_type` (`"authors_result"` | `"baseline_prior"` | `"schematic"` | `"limitation"` | `"background"`).
- `uncertainty` (`list[str]`, optional): e.g. `["[UNEXTRACTABLE_FIGURE: Fig. 3 vector-only]"]`, `["[IMAGE_ONLY_EQUATION: Eq. 2]"]`.
