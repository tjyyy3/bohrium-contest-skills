# Deep Research & Evidence Synthesis Protocol

This reference defines the operational standard for executing deep research tasks under bounded Harbor budgets (64 model requests, 900 s wall-clock, 16,384 output tokens per response).

## 1. Question Decomposition Discipline

Never flatten a multi-step scientific inquiry into generic keyword variants. Every sub-question (`sq_id`) MUST specify:
- `parent_rq`: Which top-level research question (`RQ1`, `RQ2`, ...) it serves.
- `object`: Target material, biological system, model family, population, or policy domain.
- `mechanism_or_variable`: Specific mechanism, parameter, or independent variable under study.
- `method_or_intervention`: Experimental protocol, computational method, or clinical/analytical intervention.
- `time_range`: Publication or experimental window (or `"unbounded_in_corpus"` if fixed by input corpus).
- `comparison_axis`: What is being compared against what (baseline vs treatment, condition A vs condition B).
- `evidence_requirement`: What empirical/methodological evidence settles this sub-question.
- `depends_on`: Explicit prerequisite `sq_id`s (must form an acyclic DAG).
- `perspective`: One of `mainstream`, `critic_or_counter`, `methodology_or_confounder`, `application_or_boundary`, `primary_synthesis`.

## 2. Search & Screening Planning

Arrange retrieval into **execution waves** derived from the `depends_on` DAG:
- **Wave 1 (Independent / Foundational)**: Run independent perspectives in parallel (mainstream evidence, counter-evidence/critics, methodological confounders, boundary constraints).
- **Wave 2+ (Dependent / Targeted)**: Narrow follow-up checks using method names, failure modes, or boundary conditions uncovered in Wave 1.
- **Deduplication**: Never re-query the same sub-question scope or count multiple file formats of one paper (`paper.json` + `paper.md`) as separate studies.
- **Explicit Stop Rules**: Every sub-question must declare when searching stops (e.g., all corpus files screened and targeted follow-up yields no new mechanisms or conflicting regimes).

## 3. Source-Credibility & Verification Ladder

Every evidence record enters the synthesis only after passing the 2-step verification gate:
1. **Existence & Locator Integrity**:
   - `source_id` must exist in `corpus_index.json`.
   - `locator_type` must match the source's true format (`paragraph_id`, `pdf_page`, `row_id`, `section_line`). Never fabricate `pdf_page` when `pdf_page_available` is `false`.
2. **Verbatim Quote & Fidelity Check**:
   - `quote` must match verbatim (or whitespace-normalized) within the exact `(source_id, locator_value)` text.
   - Numeric values, units, and negation polarity in `claim_text` / `value_or_outcome` must agree with the cited quote.
   - Unverifiable or mismatched records are quarantined and excluded from verified claims.

Source tiers (ordered by directness, not blind authority):
- `primary_empirical`: Direct experimental, clinical, observational, or computational measurement in the primary source.
- `systematic_review`: Structured synthesis or meta-analysis with explicit inclusion/exclusion rules.
- `preprint_or_working`: Non-peer-reviewed manuscript or technical report (must carry caveat in bias/uncertainty).
- `secondary_citation`: Claim reported second-hand (`"X et al. found..."`); mark clearly as indirect and lower confidence unless primary text is inspected.
- `unverified`: Fails existence or quote check — **never usable as verified evidence**.

## 4. Epistemic Calibration (Fact vs Inference vs Undetermined)

Classify every substantive statement explicitly:
- `material_fact`: Directly stated in verified verbatim evidence from one or more sources (with exact locator).
- `reasonable_inference`: Bounded cross-source synthesis, condition-controlled comparison, or arithmetic derivation explicitly grounded in multiple `material_fact` entries; never exceeds the scope/conditions of the underlying studies.
- `cannot_determine`: Any question, mechanism, or parameter where retrieval is empty, sources are unreadable/truncated, or studies contradict under unmeasured confounders.

### Hedge Calibration
- Single study -> `"suggests"` / `"observed under [condition]"` (never `"proves"` or `"universally establishes"`).
- Multiple independent studies converging under varied conditions -> `"convergent evidence indicates"`.
- Conflicting studies -> `"divergent outcomes depend on [condition]; unresolved under [untested regime]"`.

## 5. MECE Synthesis & In-Sentence Cross-Comparison

Organize synthesis by **analytical theme / mechanism / decision axis** (MECE: Mutually Exclusive, Collectively Exhaustive), NEVER by listing papers sequentially (`Paper A did X. Paper B did Y.`).
- Every thematic branch must contain **in-sentence cross-comparisons** comparing `>= 2` distinct `source_id`s along shared comparison fields (e.g., `[SRC1]` vs `[SRC2]` under differing temperature, stack pressure, sample size, or protocol).
- Conclusions must emerge from the compiled evidence matrix and answer every top-level `RQ` one by one.
