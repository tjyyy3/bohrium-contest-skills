---
name: scientific-paper-translation
description: Verifiable, glossary-locked scientific paper translation workflow with provenance-indexed segmentation, cross-page stitching, protected formula/citation masking, bilingual alignment, deterministic multi-axis QA auditing, and Harbor output_contract validation. Use whenever translating research papers, PDFs, preprints, LaTeX/Markdown manuscripts, captions, tables, or excerpts where terminology consistency, structural completeness, numeric/formula/citation accuracy, logical/negation fidelity, and source traceability are required.
---

# Scientific Paper Translation (Verifiable & Glossary-Locked)

This Skill equips an Agent with a deterministic, script-backed workflow for translating real scientific papers (PDF, Markdown, TXT, LaTeX) into verifiable, paragraph- and sentence-aligned bilingual outputs. Instead of relying on fragile prompt-only instructions, every critical invariant—**术语稳 (terminology stability)**, **段落全 (structural completeness)**, **关系准 (numeric/formula/citation/logic fidelity)**, and **可核验 (provenance & honest uncertainty)**—is enforced and audited by pure-Python scripts bundled in `scripts/`.

## When to Trigger

Use this Skill whenever the task requires:
- Translating a full scientific paper, specified section/page range, abstract, methods, results, figure/table captions, or equations (primarily EN→ZH, also supporting mixed-language inputs).
- Enforcing strict terminology consistency across Title, Abstract, Body, Captions, Tables, and Conclusion via a locked glossary.
- Producing paragraph-level and sentence-level bilingual alignments with exact source anchors (`seg_id`, page number, section, block type, translation rationale).
- Auditing an existing translation or running a self-verified translation under the Harbor runtime contract (`/input/case.json`, `/input/task.md`, `/app/work`, `/app/output/result.json`).

## Package Layout

All paths below are relative to the Skill root (installed at `/skills/weekly-skill` in Harbor):
- `scripts/pipeline.py` — Unified CLI (`inspect`, `prepare`, `finalize`).
- `scripts/ingest_segment.py` — Case inspection, multi-tier PDF/text ingestion (PyMuPDF two-column sort → pypdf → `pdftotext` → `pdftoppm`+`tesseract` OCR fallback), running header/footer stripping, cross-page continuation stitching, semantic segmentation, and reversible token masking.
- `scripts/glossary_engine.py` — Candidate term mining (acronyms, symbol definitions, hyphenated compounds, repeated domain n-grams), priority glossary merging (`case > user > extracted > starter`), context-carrying packetization, and full-document consistency auditing.
- `scripts/align_render.py` — Protected-token restoration, paragraph/sentence alignment, bilingual Markdown rendering (`bilingual.md`), and Harbor `result.json` assembly.
- `scripts/qa_audit.py` — Multi-axis deterministic fidelity auditor (completeness, glossary adherence, numbers/units, formulas/symbols, citations/cross-references, negation/qualifier/concessive/hedging cues) and Human Review Checklist generator (`review_checklist.md`).
- `scripts/validate_contract.py` — Dynamic `/input/case.json` `output_contract` validator, finiteness check, placeholder/mask-leak detector, and honest-status guard.
- `references/runtime-contract.md` — Harbor paths, budget pacing (64 requests / 900 s), and anti-fabrication rules.
- `references/translation-standards.md` — Alignment, terminology, and logic-fidelity rules.
- `references/uncertainty-and-exceptions.md` — Canonical uncertainty tags and exception decision matrix.
- `references/glossary-schema.md` — Glossary JSON format and domain adaptation guide.
- `templates/starter_glossary.json` & `templates/result_template.json` — Reusable templates.

Always invoke bundled Python scripts with `python -B -X utf8` to guarantee UTF-8 I/O and avoid bytecode clutter.

## End-to-End Execution Workflow

### Step 1: Inspect Input Contract & Actual Source Files
Never assume source content from folder names or domain labels. Inspect `/input/case.json`, `/input/task.md`, and actual files first:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py inspect \
  --input-dir /input \
  --out /app/work/case_inspection.json
```

Read `/input/task.md` and `/app/work/case_inspection.json` in full. Record:
1. Exact `case_id` and every required key/file in `output_contract`.
2. Target language, scope restrictions (full paper vs. specific sections/pages), and any embedded glossary in `case.json` or `task.md`.
3. Actual source file path(s) and format (`.pdf`, `.md`, `.txt`, `.tex`).

### Step 2: Ingest, Segment & Mine Candidate Glossary
Run `prepare` on the primary source document (passing `--sections` or `--pages` if the task specifies a restricted range, and `--glossary` if a separate glossary file is provided):

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py prepare \
  --input /input/<source_file> \
  --work-dir /app/work \
  --case-json /input/case.json \
  --max-chars 2200
```

Inspect `/app/work/segments.json` warnings and `/app/work/glossary_draft.json`:
- Check `ocr_pages`, `unreadable_pages`, `filtered_artifacts`, and any `[SOURCE_TRUNCATED]` flags.
- If the input is empty or unreadable (`segments_in_scope == 0`), **do not fabricate text**—jump directly to Step 5 to emit an honest `status: "cannot_determine"` deliverable.

### Step 3: Lock the Paper Glossary & Packetize
Open `/app/work/glossary_draft.json` and save `/app/work/glossary_locked.json`:
1. Respect strict precedence: `case` > `user` > `extracted` > `starter`.
2. For every important `candidate` entry (`acronym_definition`, `symbol_definition`, or `occurrence_count >= 2`), assign an authoritative, domain-standard `target_term`, add common mistranslations to `forbidden_variants`, write a concise `rationale`, and set `"status": "locked"`.
3. If a term is genuinely ambiguous or lacks an established translation, keep the original in parentheses and document `[UNRESOLVED_TERM]`.
4. Re-packetize with the locked glossary so every chunk receives its exact active glossary slice:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/glossary_engine.py packetize \
  --segments /app/work/segments.json \
  --glossary /app/work/glossary_locked.json \
  --out /app/work/translation_packets.json \
  --max-chars 2200
```

### Step 4: Translate Chunk-by-Chunk with Provenance & Protected Tokens
Process `/app/work/translation_packets.json` sequentially (1–2 small packets per turn to stay well within the 64-request / 900s budget) and checkpoint after each batch to `/app/work/translations.json` (`{ "<seg_id>": { "target_text": "...", "rationale": "...", "uncertainty": [] } }`):

For **every** in-scope segment in each packet:
1. **Use `prev_context_tail`** to resolve cross-paragraph pronouns (`this`, `these`, `the former`, `its`) accurately.
2. **Enforce every entry in `active_glossary`** verbatim across Title, Abstract, Body, Figure/Table Captions, Tables, and Conclusion.
3. **Preserve protected syntax**: Translate using `masked_text` (keeping `⟦EQ_xxx⟧`, `⟦MATH_xxx⟧`, `⟦CIT_xxx⟧`, `⟦CODE_xxx⟧`, `⟦URL_xxx⟧` completely verbatim so `align_render.py` restores them losslessly), OR keep exact raw LaTeX/citations/URLs unchanged.
4. **Preserve scientific logic & precision**:
   - Keep every number, decimal, sign, `±`, scientific notation, `p`-value, SI unit, and figure/table/equation index (`Fig. 2a` → `图 2a`, `Eq. (3)` → `式 (3)`).
   - Never drop or invert negation (`not`, `no significant`, `without`, `failed to`, `neither...nor`).
   - Preserve restrictive/ordering qualifiers (`only if`, `unless`, `at least`, `at most`, `respectively`).
   - Preserve epistemic hedging (`may`, `might`, `suggests`, `appears to`) without inflating into absolute claims.
   - Never summarize or omit sentences; preserve full information density.
5. **Tag degraded/uncertain spans honestly** using the canonical tags in `references/uncertainty-and-exceptions.md` (`[UNRESOLVED_TERM]`, `[OCR_LOW_CONF]`, `[VISUAL_ONLY_FORMULA]`, `[VISUAL_ONLY_TABLE]`, `[AMBIGUOUS_REF]`, `[SOURCE_TRUNCATED]`, `[UNREADABLE_SCAN]`, `[CONFLICTING_SOURCE]`, `[MIXED_LANGUAGE_KEEP]`).

### Step 5: Assemble, Audit, Render & Validate (Early Checkpoint)
As soon as the first full pass is ready (or if approaching 75% of budget), run `finalize`:

```bash
python -B -X utf8 /skills/weekly-skill/scripts/pipeline.py finalize \
  --segments /app/work/segments.json \
  --translations /app/work/translations.json \
  --glossary /app/work/glossary_locked.json \
  --output-dir /app/output \
  --case-json /input/case.json \
  --target-lang zh
```

If `/input/case.json` defines extra `output_contract` fields beyond the standard schema (for example, a case-specific summary key or answer key), write them to `/app/work/extra_fields.json` and pass `--extra-fields /app/work/extra_fields.json`.

This generates under `/app/output/`:
- `result.json` (structured Harbor deliverable validated against `output_contract`)
- `bilingual.md` (human-verifiable paragraph-level bilingual alignment with glossary table & provenance)
- `alignment.json` (machine-readable paragraph + sentence alignment)
- `glossary.json` (locked full-paper terminology table)
- `qa_report.json` (quantitative 7-axis fidelity audit)
- `review_checklist.md` (prioritized `CRITICAL` / `MAJOR` / `MINOR` human review items)

### Step 6: Targeted QA Repair Loop & Final Verification
Inspect `/app/output/review_checklist.md` and `/app/output/qa_report.json`:
1. Fix every `CRITICAL` issue (missing segment, unrestored mask token, formula mismatch, citation/cross-reference mismatch, numeric mismatch, missing negation cue) and every `MAJOR` issue (glossary drift, forbidden variant, unit mismatch, missing qualifier, suspected truncation, epistemic overclaim).
2. Record every edit in `/app/work/change_records.json` (`[{"seg_id": "...", "issue_code": "...", "before": "...", "after": "...", "reason": "..."}]`).
3. Re-run `pipeline.py finalize` with `--change-records /app/work/change_records.json` and confirm `contract_valid: true`.
4. Never override an honest `"partial"` or `"needs_review"` status to `"success"` if unresolved `CRITICAL` errors or unreadable pages remain.

## Exception Handling Summary

See `references/uncertainty-and-exceptions.md` for full rules:
- **Scanned / image-only PDF**: `ingest_segment.py` automatically detects low text-layer quality and invokes `pdftoppm` + `tesseract` if present (`[OCR_LOW_CONF]`). If OCR fails or is unavailable, emits `[UNREADABLE_SCAN]` and downgrades `status` to `"partial"` or `"cannot_determine"`.
- **Image-only formulas or tables**: Translate surrounding prose/captions and insert `[VISUAL_ONLY_FORMULA]` or `[VISUAL_ONLY_TABLE]` with exact page & caption anchor. Never guess hidden equations or numbers.
- **Mixed-language input**: Preserves embedded target-language clauses, code identifiers, and proper nouns cleanly (`[MIXED_LANGUAGE_KEEP]`).
- **Corrupted / truncated source or conflicting metadata**: Flags `[SOURCE_TRUNCATED]` or `[CONFLICTING_SOURCE]`, trusts the actual source text over metadata labels, and never fabricates missing passages.

## Minimal Runnable Example

An illustrative synthetic example is provided in `examples/sample_input.md`, `examples/sample_glossary.json`, and `examples/sample_expected_output.md` (explicitly marked as illustrative examples, not formal case outputs). Run the offline verification suite anytime with:

```bash
python -B -X utf8 tests/run_self_tests.py
```
