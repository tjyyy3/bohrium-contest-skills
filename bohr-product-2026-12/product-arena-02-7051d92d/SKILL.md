---
name: academic-language-editing
description: Verifiable, invariant-guarded academic language editing Skill for journal manuscripts, grant proposals, theses, abstracts, and reviewer rebuttals. Performs structural segmentation, protected math/citation/cross-ref span masking, glossary-conflict detection, register-aware polishing, sentence-level edit provenance (original, revised, edit_type, rationale), 7-axis invariant auditing (numbers, units, citations, hedges/qualifiers, causality vs correlation, negation/conditional scope, terminology), and Harbor output_contract validation. Trigger whenever editing, polishing, proofreading, unifying terminology, or refining EN/ZH/bilingual academic writing ("学术语言润色", "论文润色", "中译英润色", "术语统一", "最小编辑"). Do not unsolicitedly rewrite manuscripts when the user only asks a content Q&A question.
---

# Academic Language Editing (Verifiable & Invariant-Guarded)

This Skill enforces the four pillars of scholarly editing—**改得对** (grammar/syntax/collocation), **说得像** (register & cross-section terminology), **没改坏** (zero drift in claims, hedges, causality, negation, numbers, units, citations, or cross-references), and **讲得清** (complete polished manuscript + sentence-level edit log with rationale and human-confirmation flags).

## Runtime Contract & Paths

- Installed Skill root: `/skills/weekly-skill`
- Case inputs: `/input/case.json`, `/input/task.md`, and manuscript/glossary files under `/input/`
- Working directory: `/app/work` (`case_snapshot.json`, `edit_workspace.json`, `edits.json`)
- Output directory: `/app/output` (`result.json`, `polished_manuscript.<ext>`, `edit_log.md`, `edit_log.json`, `glossary.json`, `edit_diff.txt`, `audit_report.json`)
- Always invoke bundled Python scripts with `python3 -B` (pure Python 3 stdlib-first; zero external runtime dependencies required).

## Mandatory 2-Command Execution Workflow

Always read `/input/case.json` and `/input/task.md` first, then execute the exact two-command loop below. Never deliver only generic writing advice or unanchored paragraph rewrites.

### Command 1 (Phase A) — Inspect Inputs, Mask Protected Spans & Build Edit Workspace

Run the pipeline immediately to snapshot actual input files, detect register/language/glossary conflicts, mask formulas/citations/cross-refs, and extract per-sentence invariants and deterministic lint hints:

```bash
python3 -B /skills/weekly-skill/scripts/run_edit_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output
```

Optional overrides (only if needed when `/input/` contains multiple manuscripts or ambiguous metadata):
- `--manuscript /input/<filename>`
- `--register journal_article|grant_proposal|rebuttal|thesis|abstract`
- `--lang en|zh|bilingual`

Inspect `/app/work/edit_workspace.json` and `/input/task.md`:
1. Check `total_sentences`, `detected_language`, `register_info`, `unresolved_glossary_conflicts`, `acronym_issues`, and `missing_custom_contract_fields`.
2. If `total_sentences == 0` (empty or unreadable input), **do not fabricate prose**—proceed directly to Command 2 so the honest `status: "blocked"` deliverable is verified.

### Semantic Editing Step — Write `/app/work/edits.json`

Edit sentences systematically (minimal-edit principle unless `/input/task.md` asks for deep restructuring) and write `/app/work/edits.json`:

```json
{
  "register_choice": "journal_article",
  "glossary_resolutions": [
    {"term": "example term", "chosen": "preferred term", "reason": "Matches methods section convention"}
  ],
  "sentence_edits": [
    {
      "sent_id": "S0001",
      "revised": "Edited sentence preserving ⟦MATH_001⟧, ⟦CIT_001⟧, numbers, units, and hedges.",
      "edit_type": "grammar|syntax|terminology|register|clarity|bilingual_expression|punctuation|conciseness|no_change",
      "rationale": "Specific explanation of what changed and why.",
      "human_confirm": false,
      "notes": ""
    }
  ],
  "extra_output_fields": {}
}
```

Rules while drafting `edits.json`:
1. **Only include modified sentences** (unchanged sentences automatically default to `original` with `edit_type: "no_change"`), saving token budget on long manuscripts.
2. **Preserve protected tokens or exact raw spans**: Keep `⟦MATH_xxx⟧`, `⟦CIT_xxx⟧`, `⟦REF_xxx⟧`, `⟦CODE_xxx⟧`, `⟦URL_xxx⟧` verbatim from `masked_text` (or preserve raw LaTeX/numbers/units/citations exactly).
3. **Protect claim strength & logic**:
   - Never drop epistemic hedges (`may`, `might`, `suggests`, `approximately`, `in part`, `可能`, `提示`, `在一定程度上`) or inflate them into absolutes (`proves`, `always`, `证明了`, `必然`).
   - Never turn correlation (`associated with`, `correlated with`, `相关`) into causation (`causes`, `drives`, `导致`).
   - Preserve every negation (`not`, `without`, `failed to`, `未能`, `未见`) and conditional/quantifier (`only if`, `unless`, `at least`, `respectively`, `仅当`, `至少`, `分别`).
   - Never alter numbers, `p`-values, `±` bounds, SI units (`mg/mL` vs `mg/L`), citations, or `Fig./Table/Eq.` indices.
4. **Resolve uncertainties honestly**: Set `register_choice` if `register_status == "unspecified"`; resolve any `unresolved_glossary_conflicts`; populate `missing_custom_contract_fields` under `extra_output_fields`; mark any ambiguity or substantive rephrasing with `"human_confirm": true` and a concise `notes` explanation.

### Command 1 (Phase B) — Apply Edits, Audit 7 Invariants & Emit Deliverables

Re-run Command 1 with `--edits /app/work/edits.json` to restore masks, reconstruct the full editable manuscript, run the 7-axis invariant auditor, compute diffs, and populate `result.json`:

```bash
python3 -B /skills/weekly-skill/scripts/run_edit_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --edits /app/work/edits.json
```

Inspect `/app/output/audit_report.json` and `/app/output/edit_log.md`. If any `CRITICAL` or `MAJOR` issue appears (e.g., `QUALIFIER_DROPPED`, `CAUSAL_INFLATION`, `NUMERIC_MISMATCH`, `UNIT_MISMATCH`, `CITATION_MISMATCH`, `NEGATION_DRIFT`, `FORBIDDEN_VARIANT`, `UNRESTORED_MASK`), fix the affected entry in `/app/work/edits.json` and re-run Phase B.

### Command 2 — Mandatory Validation Gate

Before finishing, always execute `validate_output.py` and confirm `"passed": true` (exit code `0`):

```bash
python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --input-dir /input \
  --output-dir /app/output
```

If validation fails, fix every reported error (missing rationale, leaked mask, unfilled custom `output_contract` field, or dishonest status), re-run Phase B, and re-run Command 2 until `"passed": true`.

## Guardrails, Budget Pacing & Exception Handling

- **Budget Pacing (64 requests / 900s)**: Run Phase A on turn 1, write `/app/work/edits.json` (only modified sentences needed; untouched sentences stay intact) in 1–2 passes, run Phase B early to save valid deliverables, then reserve remaining turns to fix any `CRITICAL`/`MAJOR` items in `/app/output/audit_report.json`.
- **Supported Registers**: `journal_article` (objective, restrained), `grant_proposal` (rigorous, no guaranteed claims), `rebuttal` (respectful, location-anchored), `thesis` (self-contained, cross-chapter uniform), `abstract` (dense, zero cliché filler).
- **Multi-Format Ingestion**: Supports `.md`, `.txt`, `.tex` (preserving `\begin{equation}` and commands), `.docx` (stdlib XML), `.pdf` (`fitz`/`pypdf`/`pdftotext` fallback), `.json`, and `.csv`, plus embedded `case.json` manuscript fields and external/inline glossaries.
- **Zero Fabrication**: Never invent missing data, references, sample sizes, or missing manuscript sections.
- **Corrupted / Truncated / Mixed-Language Inputs**: Encoding fallbacks, `(cid:...)` PDF artifacts, `[truncated]` markers, and mixed CJK/EN/JP segments are logged in `uncertainty` while preserving non-target embedded terms.
- **Honest Status**: `status` is `"blocked"` for empty/unreadable inputs, `"partial"` if unresolved `CRITICAL` issues, unresolved `GLOSSARY_CONFLICT`, or `SOURCE_TRUNCATED` remain, and `"completed"` only when all core checks pass cleanly.
- **Illustrative Example & Rules**: See `examples/minimal_case_example.md` (illustrative synthetic example only) and `references/editing_rules.json`.

## Output Deliverables (`/app/output/`)

- `result.json` — Structured Harbor output containing `case_id`, `status`, `sources`, `polished_text`, `sentence_edits`, `change_records`, `glossary`, `human_review_items`, `uncertainty`, `audit_summary`, `deliverables`, and all dynamic `output_contract` fields.
- `polished_manuscript.<ext>` — Complete, directly editable manuscript preserving headings, LaTeX environments, tables, and captions.
- `edit_log.md` & `edit_log.json` — Sentence-by-sentence edit table (`sent_id`, `original`, `revised`, `edit_type`, `rationale`, `risk_level`) plus human confirmation checklist.
- `glossary.json`, `edit_diff.txt`, `audit_report.json`, and `validation_report.json` — Terminology resolutions, unified diff, 7-axis audit metrics, and contract validation report.
