# Harbor Runtime Contract & Execution Pacing

This reference defines how the Agent operates inside the Harbor / DeepSeek Harness evaluation runtime when translating scientific literature.

## 1. Directory & File Boundaries

| Path | Role | Rule |
|---|---|---|
| `/skills/weekly-skill` | Installed Skill package (read-only) | Run scripts via `python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py ...` |
| `/input/case.json` | Case contract & metadata | Always read first; inspect every key including `case_id`, `output_contract`, and any embedded `glossary` |
| `/input/task.md` | Task prompt & constraints | Read verbatim; obey requested sections, target language, and formatting clauses |
| `/input/*` | Raw source materials (PDF, MD, TXT, TeX, JSON, CSV) | Ground truth is ALWAYS the actual file content, never domain tags or guessed labels |
| `/app/work/` | Intermediate checkpoints | Store `case_inspection.json`, `segments.json`, `glossary_draft.json`, `glossary_locked.json`, `translation_packets.json`, `translations.json` |
| `/app/output/` | Final graded deliverables | Must include `/app/output/result.json` plus `bilingual.md`, `alignment.json`, `glossary.json`, `qa_report.json`, `review_checklist.md`, and any extra files required by `output_contract` |

## 2. Budget & Early-Checkpoint Discipline

- **Hard limits**: 64 model requests, 900 seconds wall-clock, 16,384 tokens per response (including reasoning).
- **Save early, refine iteratively**:
  1. Requests 1–3: `inspect` `/input`, run `prepare` to segment & extract glossary candidates, lock `glossary_locked.json` and regenerate packets.
  2. Requests 4–N: Translate packets sequentially in batches (combining 1–2 small packets per turn if total chars <= 3,500) and append immediately to `/app/work/translations.json`.
  3. Immediately after the initial full translation pass, run `finalize` to write a complete valid `/app/output/result.json` and `/app/output/bilingual.md`.
  4. Use remaining budget (1–2 targeted repair passes) to fix every `CRITICAL` and `MAJOR` issue reported in `/app/output/qa_report.json`, logging every edit in `/app/work/change_records.json`, then re-run `finalize`.
  5. If approaching 75% of time or request budget before all packets are finished, immediately run `finalize` on completed segments with honest `status: "partial"` and explicit list of untranslated `seg_id`s in `uncertainty`.

## 3. Anti-Fabrication & Factuality Rules

1. **Actual file over metadata**: If `/input/case.json` or a folder label disagrees with the actual paper content (e.g., wrong discipline tag), trust the actual paper and record `[CONFLICTING_SOURCE]` in `uncertainty`.
2. **Never fabricate missing PDF layers**: If a PDF page is a scan and OCR is unavailable or illegible, preserve `[UNREADABLE_SCAN]` and report `status: "partial"` or `"cannot_determine"`.
3. **Honest status coupling**: Never emit `status: "success"` when `qa_report.counts.CRITICAL > 0` or when in-scope segments are missing or unreadable.
4. **Zero placeholders**: Never leave `TODO`, `TBD`, `PLACEHOLDER`, or unrestored `⟦EQ_001⟧` mask tokens in any output file.
