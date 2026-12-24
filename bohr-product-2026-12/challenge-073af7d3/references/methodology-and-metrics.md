# Methodology & Quantitative Metrics Reference

This document specifies the exact mathematical definitions and decision boundaries implemented in `scripts/common.py`, `scripts/ingest_corpus.py`, and `scripts/analyze_trends.py`.

## 1. Publication Year, Date-Basis Normalization & Sensitivity

Every record resolves a primary integer year `year` (bounded to `[1900, 2035]`), an optional `observed_month`, and a provenance label `year_basis`:
1. `published_year` (`published_year`, `publication_year`, `pub_year`, `pubYear`, Crossref `published-print`/`published`/`issued`, `publication_date`, `firstPublicationDate`, or `year`/`date` for non-preprint venues)
2. `online_year` (`online_year`, `epub_year`, `online_date`, Crossref `published-online`, `electronicPublicationDate`)
3. `preprint_year` (`preprint_year`, `arxiv_year`, `arxiv_id` `YYMM.NNNNN`, Crossref `posted-content`, EuropePMC `Preprint`, or preprint servers arXiv/bioRxiv/medRxiv/chemRxiv/SSRN)
4. `metadata_year` (`created_year`, `created_date`, `created`)
5. `inferred_from_text` (arXiv ID or 4-digit year parsed from raw text header when metadata fields are absent)
6. `missing` (excluded from annual curves, retained in `evidence_matrix` and `sources`)

Whenever multiple date candidates disagree (or when preprint and journal duplicates are merged), `date_conflict_note` records the spread and `date_basis_sensitivity` compares the primary-year distribution against the earliest-observed-date distribution (`shifted_records_count`, `mean_lag_years`, `max_lag_years`, `primary_peak_year`, `earliest_basis_peak_year`, `peak_year_shifted`).

## 2. Temporal Bibliometrics, Adequacy Gates & Partial-Year Guard

- **`temporal_adequacy`**:
  - `empty`: 0 included records (`status="insufficient_data"`).
  - `no_valid_years`: `>=1` records, 0 with valid years (`status="partial_with_warnings"`).
  - `single_year`: all dated records fall in 1 distinct year (`status="partial_with_warnings"`; YoY, CAGR, burst z-scores, and multi-phase trajectories suppressed).
  - `sparse`: `< 3` distinct years or `< 4` dated records (`status="partial_with_warnings"`).
  - `adequate`: `>= 3` distinct years and `>= 4` dated records.

- **Partial Final-Year Truncation Guard** (`partial_final_year_flagged`):
  Triggered deterministically by any of:
  1. Explicit `partial_final_year: true` in `case.json`.
  2. Declared `date_window` / `cutoff_date` / `as_of` ending in `max_year` before month 11 (e.g., `2018-01 to 2025-03`).
  3. Observed publication months in `max_year` (`>=2` records with known month and `max_month <= 9`).
  4. Empirical drop: final-year count $< 0.6 \times$ prior 2-year average (when prior average $\ge 2.0$).
  When flagged, the final row carries `is_partial_year=true`, is excluded from the burst baseline mean/std (when $\ge 3$ complete years exist) and from the CAGR endpoint, and triggers `status="partial_with_warnings"`.

- **Annual Series Metrics** (continuous integer years `min_year .. max_year`):
  - `share_of_dated_corpus`: $c_t / N_{\text{dated}}$.
  - `yoy_growth_rate`: $(c_t - c_{t-1}) / c_{t-1}$ when $c_{t-1} > 0$ (`yoy_status="defined"`); otherwise `"undefined_first_year"` or `"undefined_zero_baseline"` (never `null` or `inf`).
  - `burst_z_score`: $(c_t - \mu_{\text{base}}) / \sigma_{\text{base}}$ computed against complete years when $\sigma_{\text{base}} > 0$ and span $\ge 3$. Non-partial years with $z \ge 1.25$ and $c_t \ge 2$ are classified as `sustained_surge` vs `isolated_spike_or_boundary`.
  - **Turning Points**: Local slope transitions $\Delta_1 = c_t - c_{t-1}$ and $\Delta_2 = c_{t+1} - c_t$ identify `takeoff_inflection` ($\Delta_1 \le 0, \Delta_2 > 0$) and `local_peak_turn` / `peak_or_cutoff` ($\Delta_1 > 0, \Delta_2 < 0$).

## 3. Phase Segmentation, Topic Momentum & Evolution

- **Phases**: 1 year -> `P1`; 2–4 years -> 2 phases (`Early`, `Recent`); $\ge 5$ years -> 3 contiguous phases (`Emergence`, `Expansion`, `Frontier`).
- **Lifecycle & Momentum** (phase share $s_k$, `phase_share_delta` $= s_{\text{last}} - s_{\text{first}}$, `momentum_score` $= (s_{\text{last}} - s_{\text{first}}) / \max(1, K - 1)$):
  - `emerging`: $s_{\text{first}} = 0$ and $s_{\text{last}} > 0$.
  - `transient_mid_phase`: 3 phases with $s_{\text{first}} = 0$, $s_{\text{mid}} > 0$, $s_{\text{last}} = 0$.
  - `growing`: $s_{\text{last}} \ge s_{\text{first}} + 0.15$ or ($s_{\text{first}} > 0$ and $s_{\text{last}} \ge 1.5 \, s_{\text{first}}$).
  - `declining`: $s_{\text{first}} > 0$ and ($s_{\text{last}} = 0$ or $s_{\text{last}} \le 0.6 \, s_{\text{first}}$).
  - `plateauing`: 3 phases where $s_{\text{mid}} > s_{\text{first}}$ and $s_{\text{first}} < s_{\text{last}} \le s_{\text{mid}}$.
  - `mature_stable`: otherwise.
- **Terminology Drift & Two-Cluster Homonymy**:
  - *Alias consolidation*: Maps curated + case-specific synonyms without conflating cross-domain concepts (e.g., `foundation model` is distinct from `large language model`).
  - *Unlabeled rebranding candidate*: Pairs an early-only and late-only topic whose non-topic context Jaccard $\ge 0.25$ with $\ge 3$ shared tokens.
  - *Two-cluster homonym warning*: Flags a topic ($\ge 4$ records) only when it partitions into two internally cohesive clusters ($\ge 2$ records each, internal Jaccard $\ge 0.08$ or $\ge 2$ shared non-topic tokens) whose cross-cluster union Jaccard $< 0.03$.
- **Merge / Split Detection**:
  - *Merge*: Two `P_k` topics with 0 co-occurrence in `P_k` co-occur in $\ge 2$ records in `P_{k+1}`.
  - *Split*: One `P_k` topic co-occurs in `P_{k+1}` with $\ge 2$ newly appearing subtopics absent in `P_k`.

## 4. Citation-Lag Normalized Representative Selection

1. `foundational_pioneer`: Marked `is_pioneer`/`seminal` in source metadata.
2. `topic_originator`: Earliest dated record anchoring a top canonical topic (long-tail protection).
3. `high_velocity_impact`: Highest age-normalized velocity `citations_per_year` $= \text{citations} / \max(1, y_{\text{max}} - y_i + 1)$ per phase (`age_years` and `citations_per_year` reported on works and `evidence_matrix`).
4. `cross_topic_bridge`: Highest distinct canonical topic + method integration per phase.
5. `recent_phase_exemplar`: Newest frontier-phase work retained regardless of citation lag or missing citation counts.

## 5. Contradictions, Methodological Bottlenecks & Provenance-Bound Gaps

Every gap carries both `search_scope_checked` and `evidence_record_ids` / `evidence_refs` with verbatim sentence snippets:
- `methodological_bottleneck`: Documented scalability, compute/memory, OOD generalization, stability, or sample-efficiency bottlenecks.
- `recurring_unsolved_problem`: Explicit open problems across $\ge 2$ records.
- `documented_method_or_regime_limitation`: Single-source documented failure/limitation.
- `unresolved_empirical_conflict`: Opposing findings within one canonical topic (detected via explicit `stance` OR inferred positive-vs-negative text polarity).
- `bounded_matrix_unexplored_cell`: Zero-count `(topic x scale_or_object)` cells within declared scope, explicitly marked as candidate gaps requiring external retrieval verification.
