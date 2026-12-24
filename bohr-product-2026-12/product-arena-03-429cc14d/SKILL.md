---
name: reference-citation-management
description: Deterministic offline reference and citation management for academic manuscripts. Performs claim-level citation insertion, cascading sequential/author-year/footnote renumbering and bidirectional text-list cross-reference sync, explainable bibliography deduplication (CN/EN bilingual, preprint vs published, multi-database exports) with anti-false-merge guards, multi-format conversion (BibTeX, RIS, EndNote, CNKI, CSV/JSON to GB/T 7714-2015, APA 7, IEEE, Nature, Vancouver, Chicago), source verification, and sentence-level claim-to-source consistency auditing while preserving full provenance and honest uncertainty reporting.
---

# Reference & Citation Management Skill

Use this Skill whenever an academic writing or editing task requires grounding in-text citations to a real manuscript and bibliography snapshot across six core actions:
1. **Claim-level placement & insertion (挂得对)** — place citations on the exact claim sentence/clause (never dumped at paragraph ends or onto unrelated figure captions), handling single-sentence multi-citation (`一句多引`) and multi-sentence single-citation (`多句一引`).
2. **Cascading renumbering & cross-reference sync (编得顺)** — renumber citations contiguously after insertions, deletions, or reordering, synchronizing main body, figure/table captions, appendices, and the end-of-text reference list in lockstep (`顺序编码制`, `著者—出版年制`, `脚注`, superscript or bracket style).
3. **Explainable deduplication & merging (收得净)** — merge duplicate records across Chinese/English titles, arXiv/bioRxiv preprints vs formal publications, conference vs journal versions, and multi-database exports (`BibTeX`, `RIS`, `EndNote`, `CNKI`, `JSON`, `CSV/TSV`) with explicit merge criteria and field provenance, while enforcing anti-false-merge guards for distinct papers by the same authors.
4. **Format conversion & field completeness audit** — convert and format references into `GB/T 7714-2015`, `APA 7`, `IEEE`, `Nature`, `Vancouver`, `Chicago`, plus canonical `BibTeX` and `RIS`, preserving DOI, volume/issue/pages, document type codes (`[J]`/`[C]`/`[M]`/`[D]`/`[EB/OL]`), and CN/EN punctuation without fabricating missing fields.
5. **Source verification & authenticity check (对得上)** — check DOI syntax and placeholder patterns, detect ghost/dangling citations and orphan references, cross-verify metadata against attached local PDFs/source files, and report offline verification boundaries honestly.
6. **Sentence-level claim-to-source audit & edit traceability** — verify whether each cited sentence matches the cited source's title/abstract/text, flag unsupported or contradictory claims, and emit an auditable change log and unified diff.

## Runtime Contract & Paths

- Skill installation root: `/skills/weekly-skill`
- Case inputs: `/input/case.json`, `/input/task.md`, plus manuscript/bibliography/PDF files under `/input/`
- Working directory: `/app/work` (stores `input_snapshot.json`, `review_queue.json`, and optional `overrides.json`)
- Final outputs: `/app/output` (must contain `result.json` with `case_id`, all dynamic `output_contract` fields, honest `status`, `sources`, `uncertainty`, `change_records`, and editable manuscript/bibliography artifacts)

## Mandatory 2-Command Execution Workflow

Always read `/input/case.json` and `/input/task.md` first, then run the exact two-step workflow below. Do not skip either command.

### Command 1 — Ingest, Process, Synchronize & Emit Deliverables

Run the deterministic pipeline immediately to snapshot all actual input files and produce a complete, synchronized initial deliverables bundle:

```bash
python3 -B /skills/weekly-skill/scripts/run_citation_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output
```

Optional flags (only when explicitly required by `/input/task.md` and not already auto-detected from `/input/case.json`):
- `--style "GB/T 7714-2015" | "APA 7" | "IEEE" | "Nature" | "Vancouver" | "Chicago"`
- `--mode numeric | author_year | footnote`
- `--no-auto-insert` (when the task explicitly forbids adding new citations to uncited sentences)

What Command 1 produces:
- `/app/work/input_snapshot.json` — immutable snapshot of every parsed raw bibliography record with source file and line numbers.
- `/app/work/review_queue.json` — concise list of items requiring semantic review: ambiguous duplicate pairs, medium-confidence citation insertion candidates, weak/conflicting claim-to-source alignments, unresolved ghost citations, metadata conflicts, or custom `output_contract` fields.
- `/app/output/result.json` — structured JSON satisfying `/input/case.json`'s dynamic `output_contract`, plus `case_id`, `status`, `sources`, `uncertainty`, `change_records`, `audit_summary`, and `deliverables`.
- `/app/output/revised_manuscript.<md|tex|txt>` (and `.docx`/PDF/PNG preview if input is `.docx` and local renderers exist) — directly editable manuscript with synchronized in-text markers and updated reference section.
- `/app/output/references_formatted.md`, `/app/output/references_canonical.bib`, `/app/output/references_canonical.ris`, `/app/output/citation_audit_report.md`, `/app/output/change_log.json`, `/app/output/edit_diff.txt`.

### Semantic Review & Atomic Re-Sync (When `review_queue.json` Is Non-Empty or Task Requires Prose Edits)

Inspect `/app/work/review_queue.json` and `/input/task.md`. Do **not** manually renumber citations in text by hand (manual renumbering breaks cross-references and diffs). Instead, write verified semantic decisions to `/app/work/overrides.json` and re-run Command 1 so numbering, captions, appendices, formatted references, diff, and provenance stay 100% synchronized:

```json
{
  "dedup_decisions": [
    {"record_ids": ["src_0002", "src_0007"], "action": "merge", "reason": "Confirmed CN/EN bilingual versions of same study"}
  ],
  "citation_insertions": [
    {"line": 14, "sentence_contains": "prior benchmark reported", "canonical_ids": ["smith2023"], "rationale": "Exact match to abstract findings"}
  ],
  "claim_verdicts": [
    {"occurrence_id": "occ_0003", "verdict": "supported", "rationale": "Abstract confirms 18.4% reduction under identical conditions"}
  ],
  "metadata_patches": [
    {"canonical_id": "smith2023", "fields": {"pages": "112-125"}}
  ],
  "extra_output_fields": {}
}
```

Re-run Command 1 after saving `/app/work/overrides.json`:

```bash
python3 -B /skills/weekly-skill/scripts/run_citation_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --overrides /app/work/overrides.json
```

Only patch metadata (`metadata_patches`) with values directly verified from actual files in `/input/` (such as an attached PDF or second bibliography export). Never invent missing DOIs, page numbers, volumes, or authors.

### Command 2 — Mandatory Validation Gate

Before finishing, always execute the validator and confirm `"passed": true`:

```bash
python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --input-dir /input \
  --output-dir /app/output
```

If validation exits non-zero, resolve every reported error (for example, populate missing custom `output_contract` fields via `overrides.json -> extra_output_fields`, or fix malformed override entries), re-run Command 1, and re-run Command 2 until exit code is `0`.

## Guardrails & Honesty Rules

1. **Zero Fabrication**: Missing fields (DOI, volume, issue, pages, abstract) are preserved as missing, logged under `MISSING_REQUIRED_FIELD`, and listed in `uncertainty`. Never synthesize plausible values from model memory.
2. **Offline Verification Honesty**: Never claim live online CrossRef/PubMed/CNKI lookup succeeded in an offline environment. Syntactically valid DOIs are labeled `syntax_valid_offline_unverified`; malformed/placeholder DOIs (`10.0000/...`, `10.1234/...`) are flagged `MALFORMED_DOI`.
3. **Anti-False-Merge Protection**: Same-author papers with distinct titles or distinct formal DOIs are kept separate and explicitly logged under `anti_false_merge_preserved`. Borderline pairs go to `AMBIGUOUS_DEDUP` for review.
4. **Honest Status**: Set `status` to `"blocked"` if no processable manuscript or bibliography exists; `"partial"` when unresolved ghost citations, high-severity metadata conflicts, or claim contradictions remain; `"completed"` only when all core actions succeed cleanly with no unresolved high-severity conflicts.
5. **Traceability**: Every citation update, merge, insertion, and issue must remain traceable back to `/app/work/input_snapshot.json`, `/app/output/change_log.json`, and `/app/output/edit_diff.txt`.

## Supported Inputs & Edge-Case Handling

- **Manuscripts**: Markdown (`.md`), plain text (`.txt`), LaTeX (`.tex` with `\cite{}` / `\bibitem`), Word (`.docx` parsed via stdlib XML including tables and footnotes), or inline text inside `/input/case.json`.
- **Bibliographies**: BibTeX (`.bib`), RIS (`.ris`), EndNote tagged (`.enw`), CNKI/RefWorks text exports, CSV/TSV, JSON/JSONL, and plain numbered/author-year reference lists (including inline reference sections inside the manuscript).
- **Local source documents**: PDFs (`.pdf` extracted via `pdftotext`/`pypdf` when available) and auxiliary text/abstract files under `/input/` are matched to canonical records by DOI, arXiv ID, or title overlap for authenticity and claim cross-checking.
- **Corrupted or incomplete inputs**: Unbalanced `.bib` entries, fallback encodings (`GB18030`/`UTF-8-SIG`), unreadable PDFs, unsupported extensions, or empty directories never crash the pipeline; each anomaly is recorded under `INPUT_PARSE_WARNING` or `NO_PROCESSABLE_INPUT` in `uncertainty`, with `status` set honestly to `"partial"` or `"blocked"`.
- **Style & mode selection**: Automatically inferred from `/input/case.json` and `/input/task.md` (`GB/T 7714-2015`, `APA 7`, `IEEE`, `Nature`, `Vancouver`, `Chicago`; `numeric`, `author_year`, or `footnote`; bracket or superscript). Override via `--style` / `--mode` only when `/input/task.md` specifies a style not captured automatically.

## Reusable Reference Configs

- `references/citation_styles.json` — declarative style rules for `GB/T 7714-2015`, `APA 7`, `IEEE`, `Nature`, `Vancouver`, and `Chicago`.
- `references/dedup_and_audit_rules.json` — deduplication precedence, similarity thresholds, anti-false-merge rules, and audit issue taxonomy.
- `examples/minimal_case_example.md` — synthetic minimal example demonstrating end-to-end invocation and illustrative outputs.
