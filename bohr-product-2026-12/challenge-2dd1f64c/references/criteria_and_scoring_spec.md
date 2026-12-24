# Criteria, Scoring, Deduplication, and Triage Specification (`literature-screen-rank`)

This reference defines the exact deterministic contracts implemented by `scripts/screen.py` and audited by `validate_output.py`.

## 1. Dual-Layer Screening Taxonomy

Every canonical candidate receives an operational label, a 3-tier disposition, a relevance tier, and a triage bucket:

| `label` | `decision` | `relevance_tier` | `triage_bucket` | Determination Rule |
|---|---|---|---|---|
| `core_evidence` | `retain` | `direct` | `auto_retain` (or `borderline_review` on minor conflict) | Passes all hard exclusions, has title + informative abstract, satisfies all required inclusion clauses with abstract/body evidence, no unresolved annotator disagreement, and passes active `time_range`/`study_types`. |
| `method_reference` | `retain` | `indirect` | `auto_retain` or `borderline_review` | Passes hard exclusions, has title + informative abstract, satisfies at least one inclusion clause (partial match) OR satisfies inclusion clauses via title-only lexical match without abstract support (`title_only_match_risk`). |
| `pending` | `pending` | `uncertain` | `conflict_adjudication` / `insufficient_info` / `borderline_review` | Missing title, missing/stub abstract, incomplete/missing inclusion criteria, unresolved retain-vs-exclude annotator/export disagreement, or missing `year` under an active `time_range` filter on an otherwise matching record. Always `needs_human = true`. |
| `exclude` | `exclude` | `irrelevant` (or `direct`/`indirect` if excluded by design/year) | `auto_exclude` | Triggers a hard exclusion clause (`exclude` keyword without negation/rhetorical exemption, `out_of_time_range`, `study_type_mismatch`) with no unresolved retain-vs-exclude annotator disagreement; OR has complete title + informative abstract and matches `0` inclusion clauses (`no_inclusion_criteria_matched`). |

## 2. Explicit Clause Ledger (`clause_evaluations`)

Each candidate records a per-clause evaluation entry for every inclusion clause (`I1..Ik`) and exclusion clause (`E1..Em`, `E_TIME`, `E_STUDY_TYPE`):
- `clause_id`: stable identifier (`I1`, `I2`, ..., `E1`, `E_TIME`, `E_STUDY_TYPE`)
- `clause_type`: `"include"` | `"exclude"`
- `dimension`: e.g. `"topic"`, `"research_object"`, `"population"`, `"method"`, `"outcome"`, `"time_range"`, `"study_type"`
- `description`: human-readable clause statement
- `required` / `hard`: boolean
- `weight`: numeric clause weight
- `status`: `"matched"` | `"partial"` | `"unmatched"` | `"triggered"` | `"not_triggered"` | `"insufficient_info"` | `"exempted_negation"`
- `evidence`: list of verbatim quotes `{field, matched_phrase, matched_text, quote, char_start, char_end, verbatim_verified, source}`

Every verbatim quote MUST satisfy `raw_field_text[char_start:char_end] == quote` when `verbatim_verified` is `true`.

## 3. Multi-Criteria Weighted Scoring Formula (0–100)

Default weights sum to `100.0` (custom `criteria.weights` are proportionally normalized to `100.0` and disclosed in `ranking_policy`):

| Component | Default Weight | Sub-score `s_i` in `[0, 1]` | Purpose |
|---|---:|---|---|
| `inclusion_coverage` | `45.0` | Weighted mean of inclusion clause statuses (`matched=1.0`, `partial=0.5`, else `0.0`). | Measures structured satisfaction of research question & criteria. |
| `evidence_depth` | `20.0` | Weighted mean across inclusion clauses by evidence location (`title+abstract=1.0`, `abstract_only=0.85`, `structured_only=0.50`, `title_only=0.35`, `none=0.0`). | Defeats the title-keyword trap by rewarding abstract/body-grounded evidence. |
| `study_design_fit` | `15.0` | With `study_types`: `1.0` match, `0.4` missing, `0.0` mismatch. Without `study_types`: `1.0` primary/empirical, `0.7` unspecified, `0.3` review/commentary. | Separates primary empirical evidence from secondary reviews/commentaries. |
| `temporal_relevance` | `10.0` | In `time_range [lo, hi]`: `0.4 + 0.6 * (year - lo) / max(1, hi - lo)`. No `time_range`: pool-relative `[0.4, 1.0]`. Missing or out-of-range year: `0.0`. | Deterministic recency weighting without guessing missing years. |
| `metadata_integrity` | `10.0` | Completeness (`0.25` title + `0.35` informative abstract + `0.15` year + `0.15` authors/venue + `0.10` doi/url) minus conflict penalties (`-0.25` annotator disagreement, `-0.15` unresolved version conflict), floored at `0.0`. | Rewards auditable, complete, conflict-free records. |

- `pre_exclusion_score = round(sum(weight_i * s_i), 3)`
- For non-excluded items: `score = pre_exclusion_score`.
- For `exclude` items: `score = 0.0`, while `score_breakdown.pre_exclusion_score` preserves pre-exclusion relevance for auditability.

## 4. Seven-Level Deterministic Tie-Breaking Cascade & `top_k` Boundary Policy

Items are ordered strictly by:
1. `label_priority` ascending (`core_evidence=0 < method_reference=1 < pending=2 < exclude=3`)
2. `score` descending (4-decimal exact comparison)
3. `inclusion_matched_count` descending
4. `abstract_evidence_count` descending
5. `confidence_score` descending
6. `year` descending (`None` treated as `-1`)
7. `id` ascending (lexical)

Each ranked record exposes `rank` (1-based position), `competition_rank` (shared by identical `(label, score)` ties), `tie_group_id` (when sharing `(label, score)` with another record), and `tie_breaker_used`. When `--top K` is used, `cutoff_boundary_ties` explicitly discloses any excluded-by-truncation items tied on `(label, score)` with the `K`-th item.

## 5. Duplicate & Version Merging Policy

Records are clustered via:
1. `exact_doi` (normalized DOI match)
2. `exact_arxiv_id` (normalized arXiv ID match)
3. `exact_clean_title` (title stripped of version tags like `(preprint)`, `[v1]`, punctuation) with matching/missing year, OR year lag `<= 3` with preprint/author evidence (`preprint_published_match`)
4. `near_duplicate_title` (`SequenceMatcher >= 0.90` and token Jaccard `>= 0.82`, length `>= 20`) with overlapping author surnames or preprint indicator and `|year_diff| <= 2`

Canonical record promotion prefers: `published > unknown > preprint` → non-preprint DOI → informative abstract → metadata completeness → earlier input index. Missing fields are backfilled only from cluster members (never fabricated), and all version records and opinions are preserved.

## 6. Optional Agent-Assisted `screening_plan.json` Schema

For complex prose cases, the Agent may pass `--plan /app/work/screening_plan.json`:

```json
{
  "inclusion_clauses": [
    {"clause_id": "I1", "dimension": "research_object", "description": "Target object", "phrases": ["term A", "synonym B"], "required": true, "weight": 1.0}
  ],
  "exclusion_clauses": [
    {"clause_id": "E1", "dimension": "study_type", "description": "Exclude review articles", "phrases": ["review", "survey"], "hard": true}
  ],
  "time_range": [2018, 2025],
  "study_types": ["original_research"],
  "weights": {
    "inclusion_coverage": 45.0,
    "evidence_depth": 20.0,
    "study_design_fit": 15.0,
    "temporal_relevance": 10.0,
    "metadata_integrity": 10.0
  },
  "record_assessments": {
    "paper_id_1": {
      "study_type_assessed": "original_research",
      "clause_judgments": [
        {
          "clause_id": "I1",
          "status": "matched",
          "field": "abstract",
          "quote": "verbatim substring copied from raw abstract",
          "note": "why this evidence satisfies I1"
        }
      ]
    }
  }
}
```

Every `quote` in `record_assessments` is mechanically verified against the candidate's raw field text; unverified quotes are rejected and flagged as `unverified_plan_quote`.
