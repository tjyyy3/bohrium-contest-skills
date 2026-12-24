---
name: academic-ppt-template-adaptation
description: >
  Template-faithful academic presentation authoring and layout adaptation Skill. Enforces real
  slide-master, layout, placeholder, theme-font, and color-contrast inheritance; proportional
  aspect-ratio figure scaling; overflow-safe typography ladders; whole-deck batch consistency;
  slide-level source evidence anchoring; speaker-note alignment; LibreOffice PDF/PNG export
  verification; and Harbor output_contract validation. Use whenever creating or migrating
  academic/scientific PPTX decks from papers, starting decks, figures, and target templates.
---

# Academic PPT Template & Format Adaptation (`academic-ppt-template-adaptation`)

This Skill turns scientific papers, research materials, figures, and an optional starting deck into an editable `.pptx` strictly inheriting a target template's slide masters, layouts, placeholders, theme colors, and CJK/Latin font pairing—backed by deterministic OOXML auditing, per-slide source provenance, and export rendering checks.

## Non-Negotiable Grounding & Layout Rules

1. **Real Template Inheritance Only**: Never paste raw prose into blank slides or leave old-template slides behind. Every slide must instantiate a layout from the target template's master and populate real placeholders (`ctrTitle`, `title`, `subTitle`, `body`, `pic`, `ftr`, `sldNum`) whenever present.
2. **Never Distort Figures or Shrink Body Text Unreadably**: Scale figures strictly proportionally (`min(box_w/img_w, box_h/img_h)`). Never shrink body text below `11 pt` to cram overflow—split bullets across slides (`allow_auto_split: true` when slide count permits) or tighten phrasing while preserving scientific claims.
3. **Actual Files Override Domain Labels**: Base all claims, metrics, units, and figure citations (`Fig. X`, `Table Y`) strictly on `/input/case.json`, `/input/task.md`, and extracted files under `/app/work/extracted_sources/`.
4. **Honest Status & Render Verification**: Verify exported PDF/PNG previews when `soffice`/`pdftoppm` exist. If the template, starting deck, paper, or renderer is missing/unreadable, record the gap in `uncertainty` and emit `status: "partial"` or `"failed"`—never fabricate missing previews or scientific data.

## Harbor Runtime Contract

- **Skill root**: `/skills/weekly-skill` (all commands below are path-independent from `/app/work`).
- **Inputs**: `/input/case.json`, `/input/task.md`, target template `.pptx`, optional starting deck `.pptx`, paper sources (`.pdf`/`.md`/`.txt`/`.tex`), and figure assets (`.png`/`.jpg`/`.svg`/`.pdf`).
- **Working & Output**: Intermediate files under `/app/work/`; final deliverables (`result.json`, `.pptx`, rendered `.pdf`/`.png` previews, `evidence_mapping.md`, `audit_report.json`) under `/app/output/`.
- **Budget Discipline**: 64 model requests / 900 s max. Follow the mandatory 2-command workflow below without writing ad-hoc XML/PDF parsers.

## Mandatory 2-Command Execution Workflow

### Command 1: Inspect Contract, Template, Starting Deck & Paper Sources

Run from `/app/work` (create `/app/work` and `/app/output` if missing):

```bash
mkdir -p /app/work /app/output
python3 -B -X utf8 /skills/weekly-skill/scripts/inspect_and_plan.py \
  --input-dir /input \
  --work-dir /app/work
```

What Command 1 produces in `/app/work/`:
- `intake_report.json` & `intake_brief.md`: Dynamic `output_contract` fields and expected filenames, audience/duration/slide-count constraints, target template layout & placeholder inventory, starting-deck defect audit (mixed masters, overflow, distorted images, missing notes), extracted paper sources, figure inventory, and `fc-list` font availability.
- `extracted_sources/*.txt`: Line-numbered text (`[pN:Lk]`) for exact slide evidence anchors.
- `extracted_media/*`: Images extracted from any starting deck `.pptx` for clean migration.
- `deck_plan_skeleton.json` & `result_skeleton.json`: Starter slide plan and valid finite checkpoint (`status: "partial"`).

Read `/input/task.md` and `/app/work/intake_brief.md` completely. Copy `/app/work/result_skeleton.json` to `/app/output/result.json` early if input materials are large. If zero readable sources and zero starting-deck slides exist, skip to **Command 2** without a plan to emit an honest `status: "failed"` `result.json`.

### Agent Authoring Step: Build `/app/work/deck_plan.json`

Read the relevant sections in `/app/work/extracted_sources/*.txt` and `references/template_adaptation_rules.md`, then author `/app/work/deck_plan.json` respecting the target audience, time limit, slide count, and template layout list:

```json
{
  "case_id": "<exact case_id from intake_report.json>",
  "target_template": "<relative template .pptx path or null>",
  "short_title": "Short running title for slide footer",
  "footer": "Group / Conference · Short Title",
  "allow_auto_split": false,
  "font_policy": {
    "title_latin": "Calibri",
    "title_ea": "Microsoft YaHei",
    "body_latin": "Calibri",
    "body_ea": "Microsoft YaHei"
  },
  "slides": [
    {
      "slide_number": 1,
      "layout_role": "cover",
      "layout_name": "Title Slide",
      "title": "Exact Paper / Talk Title",
      "subtitle": "Authors · Affiliation · Audience / Duration",
      "bullets": [],
      "figures": [],
      "speaker_notes": "Opening framing (30s): state core scientific question.",
      "evidence_anchors": ["paper.pdf#p1:L1-L12"]
    },
    {
      "slide_number": 2,
      "layout_role": "picture_with_caption",
      "title": "Method Overview & Key Mechanism",
      "claim": "One-sentence slide takeaway grounded in source results.",
      "bullets": [
        "Key mechanism step 1 with exact parameter",
        "Key mechanism step 2 preserving boundary conditions"
      ],
      "figures": [
        {
          "path": "/input/fig1.png",
          "caption": "Fig. 1: Architecture overview [src: paper.pdf#p3:L5-L9]",
          "source_anchor": "paper.pdf#p3:L5-L9"
        }
      ],
      "tables": [],
      "speaker_notes": "Explain Fig. 1 pipeline and why baseline fails without X.",
      "evidence_anchors": ["paper.pdf#p3:L1-L24"]
    }
  ],
  "change_records": [
    {
      "scope": "deck",
      "action": "migrate_to_template",
      "detail": "Mapped all slides onto target template layouts and normalized CJK+Latin fonts."
    }
  ]
}
```

**Authoring Checklist**:
- Cover the full paper storyline (`cover` → `motivation/question` → `method` → `results` → `limitations/conclusion`) within the requested slide count/time budget.
- Use `layout_name` or `layout_index` from `intake_brief.md` (or `layout_role`: `cover`, `section`, `title_and_content`, `two_column`, `picture_with_caption`, `closing`).
- Keep bullets crisp (`<= 5–6` bullets per slide, `<= 18–22` words/chars per bullet where possible) so body text fits comfortably at `>= 12–15 pt`.
- If `starting_deck` was provided in `/input/`, start from `/app/work/deck_plan_skeleton.json`, preserve all valid scientific content/figures/tables, fix overflow/aspect/consistency defects, and enrich missing speaker notes & evidence anchors across **every** slide (1..N).
- If `case.json` requires extra top-level `output_contract` keys not produced by default, write them into `/app/work/extra_fields.json`.

### Command 2: Build/Adapt PPTX, Audit Whole-Deck Consistency & Render Previews

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/build_and_audit_ppt.py \
  --case /input/case.json \
  --intake /app/work/intake_report.json \
  --plan /app/work/deck_plan.json \
  --out-dir /app/output \
  --work-dir /app/work
```

Pass `--extra-fields /app/work/extra_fields.json` if custom top-level contract keys were prepared. Command 2 generates the template-inheriting `.pptx`, runs `soffice` + `pdftoppm` preview rendering (when installed), audits master inheritance, overflow, aspect-ratio distortion, footer/note coverage, and evidence grounding, and writes `/app/output/result.json`, `/app/output/evidence_mapping.md`, and `/app/output/audit_report.json`.

Inspect `/app/output/audit_report.json` and `/app/output/previews/*.png` (if rendered). If any slide shows `overflow_shapes > 0`, `ungrounded_anchors`, `broken_relationships`, or `slide_count_ok: false`, edit `/app/work/deck_plan.json` (splitting bullets, shortening wording, fixing anchor/image paths) and re-run Command 2. Finally run standalone verification:

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/validate_output.py \
  --case /input/case.json \
  --task /input/task.md \
  --result /app/output/result.json \
  --strict
```

## Exception & Boundary Matrix

| Condition | Automated Signal / Behavior | Required Handling |
|---|---|---|
| **Encrypted or image-only PDF** | `encrypted_pdf` / `ocr_required` in `intake_report.json` | Do not guess hidden text; use readable materials only and keep `status: "partial"`. |
| **No `.pptx` template in `/input/`** | `no_template_pptx_in_input` | Command 2 generates clean 16:9/4:3 OOXML template and logs `synthetic_default_template_used` in `uncertainty`. |
| **Missing placeholder in target layout** | `*_placeholder_fallback` warning | Placed inside master safe box without overlapping title/footer; verify in `audit_report.json`. |
| **PDF/SVG figure without rasterizer** | `*_conversion_unavailable` warning | Recorded in `uncertainty`; never embed broken or stretched placeholders. |
| **`soffice` unavailable locally** | `render_audit.status == "skipped_tool_missing"` | Logs `office_renderer_unavailable` and keeps `status: "partial"` honestly. |

## Bundled References & Offline Tests

- `references/template_adaptation_rules.md` — Layout mapping, CJK+Latin font pairing, contrast, aspect-ratio math, and batch consistency standards.
- `references/runtime_and_contract.md` — Harbor paths, dynamic `output_contract`, and honest-status validation rules.
- `examples/minimal_example.md` — Illustrative minimal call and sample plan (`is_example: true`).
- `tests/run_self_tests.py` — Offline self-tests (`python -B -X utf8 tests/run_self_tests.py`).
