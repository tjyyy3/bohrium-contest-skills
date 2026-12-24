# Scientific Paper Writing Rules (写得实 · 引得对 · 全得起来 · 改得动)

Use these rules while drafting from `/app/work/material_brief.md` into `/app/work/draft_payload.json` and `/app/work/deliverable.md`.

## 1. 写得实 (Factually Grounded)
- Every numeric value, unit, sample size (`n`/`N`), error bar (`SD`/`SEM`/`IQR`/`CI`), `p`-value, and experimental condition must come directly from `/app/work/material_brief.json` or actual files in `/input/`.
- Never round away uncertainty ranges or drop sample sizes/conditions when transcribing results or captions.
- When two materials conflict (e.g., lab notes say `n=24` vs. summary table says `n=22`), **do not silently pick one**: report both values, cite each `material_id`, and flag the conflict in `change_log` and `uncertainties`.
- If a number, unit, or condition is missing from all materials, write `[MISSING: <item>]` (or `[待补证: <item>]`) in the draft and record it in `uncertainties`—never guess from memory.

## 2. 引得对 (Accurate Citation & Evidence Alignment)
- Cite ONLY references present in `references_inventory` (or explicitly in `/input/` materials).
- Match citation format to the task/manuscript style (`[1]`, `[@key]`, `\cite{key}`, or `(Author, Year)`).
- Never invent DOIs, journal names, volume/page numbers, or author lists. If a reference entry lacks a DOI or year, keep it as `null`/missing and mark `needs_review=true`.
- Every factual claim in `evidence_map` must link `claim` -> `source_id` + `location` (line/section/table row) + optional `ref_id`.
- Avoid decorative citations or placing a citation on a sentence whose mechanism/scope exceeds what the cited material supports.

## 3. 全得起来 (Complete Structure & Honest Declarations)
- Include all sections requested by `task.md` / `case.json` (e.g., Title, Abstract, Introduction, Methods, Results, Discussion, Conclusion, References, Data Availability / Ethics / Funding).
- If the task asks for a specific section only (e.g., Results + Figure Captions, or Methods revision), deliver that exact scope cleanly without padding unrelated sections.
- For required declarations (Data Availability, Ethics, Funding, Competing Interests) not supported by input materials, emit an explicit placeholder section marked `[MISSING: Data Availability / accession not provided in input materials]` rather than inventing repository URLs or accession IDs.

## 4. 改得动 (Editable & Traceable Output)
- Preserve clean Markdown headings (`#`, `##`, `###`) or LaTeX `\section{}` structure, sequential `Figure N` / `Table N` labels, and consistent citation keys so authors can edit directly.
- Record concrete edits, rationale, human-confirmation items, and unresolved issues in `change_log` (never emit vague remarks like `"improved clarity"` without naming what changed and why).

## 5. Epistemic Calibration (Trend vs. Causality)
- Observational / correlational / retrospective data supports **association or trend**, never causal proof (`导致`/`证明因果`/`causes`/`proves`), unless randomized/interventional/mechanistic perturbation evidence is explicitly present in the materials.
- Unverified questions or follow-up hypotheses stay framed as open questions, never rewritten as completed results or fabricated defects.
