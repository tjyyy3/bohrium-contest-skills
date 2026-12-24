# Methodology & Quantitative Metrics Reference

This document specifies the exact mathematical definitions and decision boundaries implemented in `scripts/ingest_corpus.py` and `scripts/analyze_trends.py`.

## 1. Publication Year & Date-Basis Normalization

Every record resolves a primary integer year `year` (bounded to `[1900, 2035]`) alongside an explicit provenance label `year_basis`:
1. `published_year` (explicit `published_year`, `publication_year`, `pub_year`, or `year`/`date` for non-preprint venues)
2. `online_year` (`online_year`, `epub_year`, `online_date`)
3. `preprint_year` (`preprint_year`, `arxiv_year`, `arxiv_id` `YYMM.NNNNN`, or preprint venues such as arXiv/bioRxiv/medRxiv/chemRxiv/SSRN)
4. `metadata_year` (`created_year`, `updated_year`)
5. `inferred_from_text` (arXiv ID or 4-digit year parsed from raw text header when metadata fields are absent)
6. `missing` (excluded from annual curves, retained in `evidence_matrix` and `sources`)

Whenever multiple date candidates disagree (e.g., `preprint_year=2022` and `published_year=2024`), `date_conflict_note` records the spread so conclusions explain date-basis sensitivity.

## 2. Temporal Bibliometrics & Adequacy Gates

- **`temporal_adequacy`**:
  - `empty`: 0 included records.
  - `no_valid_years`: `>=1` records, 0 with valid years.
  - `single_year`: all dated records fall in 1 distinct year. YoY growth, CAGR, burst z-scores, and multi-phase trajectories are suppressed.
  - `sparse`: `< 3` distinct years or `< 4` dated records. Annual counts and shares are reported with low-power warnings.
  - `adequate`: `>= 3` distinct years and `>= 4` dated records.

- **Annual Series Metrics** (over continuous integer years `min_year .. max_year`):
  - `share_of_dated_corpus`: $c_t / N_{\text{dated}}$ (prevents raw corpus expansion from masquerading as topic share growth).
  - `yoy_growth_rate`: $(c_t - c_{t-1}) / c_{t-1}$, defined only when $c_{t-1} > 0$ (`yoy_status="defined"`); otherwise `yoy_status` explicitly reports `"undefined_first_year"` or `"undefined_zero_baseline"` (never `null` or `inf`).
  - `burst_z_score`: $(c_t - \mu) / \sigma$ across the annual series when $\sigma > 0$ and span $\ge 3$. Years with $z \ge 1.25$ and $c_t \ge 2$ are flagged and classified as `sustained_surge` (adjacent year also $\ge \mu$) vs `isolated_spike_or_boundary`.
  - **Turning Points**: Local slope transitions $\Delta_1 = c_t - c_{t-1}$ and $\Delta_2 = c_{t+1} - c_t$ identify `takeoff_inflection` ($\Delta_1 \le 0, \Delta_2 > 0$) and `local_peak_turn` / `peak_or_cutoff` ($\Delta_1 > 0, \Delta_2 < 0$).
  - **Partial Final-Year Truncation Guard**: If the final year drops below $0.6 \times$ the average of the preceding two years (when that average $\ge 2.0$), `partial_final_year_flagged=true` and CAGR uses the penultimate year as its endpoint.

## 3. Chronological Phase Segmentation & Topic Evolution

- **Phases**:
  - 1 year: single phase `P1`.
  - 2–4 year span: 2 phases (`Early`, `Recent`).
  - $\ge 5$ year span: 3 contiguous phases (`Emergence`, `Expansion`, `Frontier`).
- **Topic Lifecycle Classification** (based on phase share $s_{k}$ in phase $P_k$):
  - `emerging`: $s_{\text{first}} = 0$ and $s_{\text{last}} > 0$.
  - `growing`: $s_{\text{last}} \ge s_{\text{first}} + 0.15$ or ($s_{\text{first}} > 0$ and $s_{\text{last}} \ge 1.5 \, s_{\text{first}}$).
  - `declining`: $s_{\text{first}} > 0$ and ($s_{\text{last}} = 0$ or $s_{\text{last}} \le 0.6 \, s_{\text{first}}$).
  - `plateauing`: 3 phases where $s_{\text{mid}} > s_{\text{first}}$ and $s_{\text{first}} \le s_{\text{last}} \le s_{\text{mid}}$.
  - `stable`: otherwise.
- **Terminology Drift & Homonymy**:
  - *Alias consolidation*: Maps known synonyms (`references/default-taxonomy-aliases.json` + case-specific `topic_aliases`) to canonical concepts.
  - *Unlabeled rebranding candidate*: Pairs an early-only topic and a late-only topic whose contextual token Jaccard similarity $\ge 0.25$ with $\ge 3$ shared context tokens.
  - *Homonym/polysemy warning*: Flags any topic occurring in $\ge 4$ records where $\ge 2$ records exhibit context Jaccard $< 0.05$ relative to the baseline context cluster.
- **Merge / Split Detection**:
  - *Merge/convergence*: Two distinct `P_k` topics with zero co-occurrence in `P_k` co-occur in $\ge 2$ records in `P_{k+1}`.
  - *Split/branching*: One `P_k` topic co-occurs in `P_{k+1}` with $\ge 2$ newly appearing subtopics absent in `P_k`.

## 4. Multi-Criteria Representative Work Selection

Instead of sorting by raw total citations:
1. `foundational_pioneer`: Marked `is_pioneer`/`seminal` in source metadata.
2. `topic_originator`: Earliest dated record anchoring a top canonical topic (protects long-tail method creators).
3. `high_velocity_impact`: Highest age-normalized citation velocity $\text{citations} / \max(1, y_{\text{max}} - y_i + 1)$ per phase.
4. `cross_topic_bridge`: Highest count of distinct canonical topics + methods integrated in one paper per phase.

## 5. Evidence-Anchored Research Gaps & Conflicts

Every gap requires both `search_scope_checked` and `evidence_record_ids` / `evidence_refs`:
- `recurring_unsolved_problem`: Explicit limitation/open problem appearing in $\ge 2$ records.
- `documented_method_or_regime_limitation`: Single-source documented failure/bottleneck on a specific regime or scale.
- `unresolved_empirical_conflict`: Opposing `stance` labels or contradictory findings within the same canonical topic.
- `bounded_matrix_unexplored_cell`: Zero-count `(topic × scale_or_object)` cells within the declared corpus scope, explicitly labeled as a candidate requiring external query verification rather than global proof of absence.
