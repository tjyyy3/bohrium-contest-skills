# Uncertainty Tags & Exception Handling Matrix

When input materials are incomplete, conflicting, corrupted, or ambiguous, **never fabricate facts or silently smooth over gaps**. Record structured items in `uncertainty` and `version_and_boundaries.exceptions`, apply the corresponding tag, and adjust `status` honestly.

| Condition | Canonical Tag | Required Action | Status Cap |
|---|---|---|---|
| Literature list / `.bib` / reference papers completely empty or absent | `[EMPTY_LITERATURE_BASE]` | Do not invent references; emit scaffolded problem framing from manuscript notes only, flag gap in `material_gaps` | `cannot_determine` (or `partial` if valid manuscript-only edit) |
| Inline citation cannot be matched to any ingested source record | `[UNVERIFIED_CITATION]` | Quarantine claim in `review_checklist.md` (`CRITICAL`); prohibit `status="ok"` | `partial` |
| Reference exists in corpus but lacks `authors`, `year`, or `venue` | `[MISSING_METADATA]` | Preserve available fields, set missing fields to `null`/`""`, add to `human_confirmation_items` | `partial` |
| Proposed research gap has no `derived_from_ref_ids` or supporting literature limitations | `[GAP_LACKS_EVIDENCE]` | Mark gap as `insufficient_evidence` or rewrite with `[AUTHOR_JUDGMENT]` if explicitly framed as hypothesis | `partial` |
| Two or more cited works report contradictory findings or metrics | `[CONFLICTING_EVIDENCE]` | Preserve both conclusions with their exact operating conditions/datasets; do not pick a winner without evidence | `ok` (if reconciled by conditions) or `partial` (if unresolved) |
| Contribution bullet lacks backing in `manuscript_facts` (no method/figure/table/metric) or uses unsupported superlative | `[UNALIGNED_CONTRIBUTION]` | Downgrade scope or flag `CRITICAL` in `audit_report.json` until mapped to real evidence | `partial` |
| Judgment, priority weighting, or framing added by author/agent rather than directly cited | `[AUTHOR_JUDGMENT]` | Explicitly mark in blueprint & `fact_and_source_mapping` so reviewers can verify | `ok` |
| Target journal/venue citation format not specified or unrecognized | `[UNKNOWN_CITATION_STYLE]` | Fall back cleanly to `ieee` numeric `[1]` and document assumption in `human_confirmation_items` | `ok` / `partial` |
| PDF/DOCX cannot be parsed (missing parser, image-only scan without OCR) | `[UNREADABLE_SOURCE]` | Log exact file path and parser failure; do not guess page content | `partial` / `cannot_determine` |
| Input file has UTF-8 replacement errors, truncated JSON/BibTeX, or partial extraction | `[SOURCE_TRUNCATED]` | Process verified prefix only, record byte/line offset warning | `partial` |
| Manuscript facts missing methods/results/figures needed for contributions or background | `[INSUFFICIENT_CONTEXT]` | Record exact missing inputs in `material_gaps` and keep unconfirmed claims gated | `partial` / `cannot_determine` |
