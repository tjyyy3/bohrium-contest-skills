# LitKG-Trace Extraction & Alignment Protocol

This protocol governs how an Agent extracts structured entities, relations, alignment decisions, and boundaries from `corpus_index.json` and `candidates.json` before invoking `scripts/build_graph.py`.

## 1. Source Isolation & Locator Integrity
- Read `corpus_index.json` first. Confirm `distinct_source_count` and every paper's independent `source_id`, `doi`, `title`, and `authors`.
- **Never copy primary paper root metadata (`doi`, `title`, `authors`) onto secondary papers.**
- **Never count alternate formats of the same paper** (listed in `deduplicated_alternate_formats`) as independent cross-paper evidence.
- **Never fabricate PDF page numbers.** If `pdf_page_available` is `false`, cite exact `paragraph_id` (e.g., JATS paragraph IDs) and keep `locator_type` aligned with `corpus_index.json`.
- If `formula_cross_checks` is non-empty, inspect `xml_annotated_text` from `secondary-publisher.xml` (or `.jats.txt` / other JATS XML) to verify subscripts, superscripts, charges, and units before writing canonical entity names or quantitative values.

## 2. Entity Extraction Rules ("抽得准")
- Extract ONLY entities explicitly mentioned in source paragraphs. Never invent background entities from model memory.
- Every entity MUST include at least one `evidence` entry containing:
  - `source_id`
  - `paragraph_id`
  - `quote`: **exact verbatim substring** copied directly from `corpus_index.json` (10–240 chars)
  - `surface_form`: exact entity mention as written in that quote
  - `attribution`: one of `author_direct_finding`, `author_method_description`, `cited_prior_work`, `background_review`, `speculation_or_hypothesis`
- Choose `entity_scope` strictly:
  - `canonical_concept`: abstract task, method family, material class, metric name, or chemical species (e.g., `CO2 reduction reaction`, `Faradaic efficiency`, `Density Functional Theory`).
  - `study_instance`: paper-specific physical sample, synthesis batch, electrode/catalyst preparation, model checkpoint, patient cohort, or dataset split (e.g., `OD-Cu electrode (paper_1, 0.1 M KHCO3 H-cell)`). Set `study_source_id` to its exact `source_id`, and connect it to its parent concept using an `instantiates` edge!

## 3. Entity Alignment Decision Tree ("对得齐")
When two mentions appear across papers (or within a paper):
1. **Different physical sample / model instance / experimental setup / dataset split?**
   - **DO NOT MERGE.** Create separate `study_instance` nodes (with `study_source_id`), link both via `instantiates` to a shared `canonical_concept` if appropriate, and record a `not_merged_different_study_instance` entry.
2. **Same abbreviation, different full expansion (homonym)?**
   - **DO NOT MERGE.** Create separate nodes, add `do_not_merge_with`, and record `not_merged_homonym_conflict` with verbatim definitions from both papers.
3. **Generic guard term (`DFT`, `ResNet`, `graphene`, `baseline`, `annealing`, `catalyst`, `control`, etc.)?**
   - Merge ONLY at the abstract `canonical_concept` level; NEVER merge experimental conditions, hyperparameters, samples, or numerical results across papers.
4. **Verified identical abstract concept (exact normalized match or explicit abbreviation definition `Full Name (ABBR)`)?**
   - **MERGE** into one `canonical_concept` node and record the merge rationale + evidence from each source.

## 4. Relation Extraction Rules ("连得对")
- Never turn mere co-occurrence into a relation. The verbatim `quote` MUST explicitly state the relationship.
- Always record:
  - `relation_type` (from `config/ontology.json`)
  - `conditions` (electrolyte, potential, temperature, dataset, sample size, baseline, etc. — leave `[]` only if truly unreported, and note the gap in `unreported_or_unverifiable`!)
  - `quantitative_value` (when reported; keep original units verified against XML if linearized)
  - `attribution` & `evidence_strength`:
    - Author's own measured result -> `author_direct_finding` + `direct_quantitative` / `direct_qualitative`
    - Literature review / "X et al. reported..." -> `cited_prior_work` + `cited_indirect` (NEVER `direct_*`!)
    - "We hypothesize / may / could / remains to be verified" -> `speculation_or_hypothesis` + `tentative_hypothesis`

## 5. Conflicts & Honest Uncertainty
- Preserve intra-paper and cross-paper contradictions explicitly (via `contradicts` edges or opposite polarity edges + `conflicts[]` entries). Never silently drop one paper's finding to force consensus.
- Record unavailable figures/pixels, missing supplementary data, unmeasured metrics, and unverified hypotheses in `unreported_or_unverifiable`.
