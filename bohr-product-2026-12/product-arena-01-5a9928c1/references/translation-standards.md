# Scientific Paper Translation & Alignment Standards

This guide specifies the translation, alignment, and fidelity rules enforced by the Skill and verified by `scripts/qa_audit.py`.

## 1. Four Core Quality Pillars

1. **术语稳 (Terminology Stability)**:
   - Lock every domain term, acronym expansion, and symbol meaning in `glossary_locked.json` **before** translating Segment 1.
   - First mention of an acronym in prose uses the form `锁定中文译名（English Full Name, ACRONYM）` or `锁定中文译名（ACRONYM）`; subsequent occurrences use either the exact locked Chinese term or the exact acronym consistently across Title, Abstract, Body, Captions, Tables, and Conclusion.
   - Never substitute casual synonyms for a locked term (e.g., switching between `注意力机制` and `关注机制`, or `置信区间` and `可信区间`).

2. **段落全 (Structural & Segment Completeness)**:
   - Every in-scope `seg_id` (`title`, `abstract`, `heading`, `paragraph`, `figure_caption`, `table_caption`, `table`, `equation_block`) must map 1-to-1 to a non-empty translation.
   - Never collapse multiple sentences into a gist or summary; preserve clause-level information density.
   - Cross-page continuations stitched by `ingest_segment.py` carry `pages: [p1, p2]` and `cross_page_merged: true` so readers can verify both source pages.
   - Table headers, units in column headers, and figure subpanel labels `(a)`, `(b)`, `(c)` must all be translated/preserved faithfully.

3. **关系准 (Logical, Numeric, Formula & Reference Fidelity)**:
   - **Negation & Polarity**: Never invert or drop negation (`not`, `no significant`, `without`, `failed to`, `neither ... nor`, `unlikely`).
   - **Qualifiers & Boundary Conditions**: Preserve `only if` (`仅当`), `unless` (`除非`), `at least` (`至少`), `at most` (`至多`), `respectively` (`分别`), and scope restrictions.
   - **Epistemic Calibration (Hedging)**: Match source certainty—translate `may / might / suggests / appears to` as `可能 / 提示 / 表明 / 似乎`, never inflating to `证明了 / 必然 / 绝对`.
   - **Coreference / Anaphora**: Use the packet's `prev_context_tail` to resolve `this`, `these`, `the former`, `its`, `such approaches` accurately instead of literal ambiguous pronouns.
   - **Numbers, Units & Signs**: Preserve every digit, decimal, sign (`+`/`-`), `±` error bar, scientific notation (`1.5×10^-3`), `p`-value threshold (`p < 0.001`), and SI/domain unit verbatim.
   - **Formulas & Citations**: Keep LaTeX math (`$...$`, `$$...$$`, `\begin{equation}`), inline code, URLs/DOIs, and citation markers (`[1-3]`, `\cite{...}`, `(Smith et al., 2020)`) exact. When translating from `masked_text`, keep every `⟦EQ_xxx⟧`, `⟦MATH_xxx⟧`, `⟦CIT_xxx⟧`, `⟦CODE_xxx⟧`, `⟦URL_xxx⟧` token intact so `align_render.py` restores them losslessly.

4. **可核验 (Provenance & Honest Uncertainty)**:
   - Every translated segment in `bilingual.md` and `result.json` retains `seg_id`, `pages`, `section`, `block_type`, `source_text`, `applied_terms`, and `rationale`.
   - Sentence-level alignment pairs (`sentence_pairs`) record `1-to-1` matches when sentence boundaries correspond cleanly and honestly fall back to `paragraph_grouped` when English-Chinese clause restructuring merges or splits sentences.
   - Any ambiguous, corrupted, or visually unreadable span is tagged explicitly using the canonical tags in `references/uncertainty-and-exceptions.md`.
