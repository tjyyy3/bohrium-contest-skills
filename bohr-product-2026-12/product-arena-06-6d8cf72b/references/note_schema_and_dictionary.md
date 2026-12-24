# Structured Note Schema, Field Dictionary & Anchor Specification

## 1. Provenance Anchor Standard (`找得回`)

Every factual claim, numeric result, condition, answer, and knowledge unit must carry at least one source anchor pointing to an ingested file under `/input/` (or its extracted coordinates under `/app/work/extracted_sources/`).

### Inline Markdown Anchor Syntax
- Paged documents (PDF): `[src: paper.pdf#p3:L12-L18]` or `[src: paper.pdf#p3:L12-L18 | sec:3.2 | Fig.2]`
- Line-based documents (MD/TXT/TEX/CSV): `[src: draft.md:L45-L52]` or `[src: metrics.csv:L14]`
- Key-based documents (JSON/YAML): `[src: metadata.json#results.accuracy]` (optionally with `:L12` if known)

### Structured JSON Anchor Object
```json
{
  "file": "paper.pdf",
  "page": 3,
  "line_start": 12,
  "line_end": 18,
  "section": "3.2 Experimental Setup",
  "element": "Table 1",
  "quote": "Short verbatim excerpt (<= 25 words) for automated verification"
}
```

## 2. Four Core Deliverables & Field Dictionary

### A. Section-Aligned Summary (`section_summaries`) — `对得上`
Mirrors the paper's actual section sequence (`section_order = 1..N`) and preserves cross-section argumentation links:
- `section_order` (int): 1-based sequence matching the source paper.
- `section_title` (str): Exact heading from the source paper.
- `role_in_argument` (str): How this section connects to the prior/next section (e.g., motivates gap -> defines method -> validates hypothesis -> bounds scope).
- `purpose` / `method` / `evidence_and_findings` / `conditions_and_limits` (str or list).
- `provenance` (list[Anchor]): Exact page/line range covering the section.

### B. Comparable Paper Card (`paper_card`) — `留得住`
Fixed fields enabling side-by-side comparison across papers:
- `citation_metadata`: Title, authors, year, venue, DOI/arXiv ID (strictly from source; mark `"unreported"` if absent).
- `research_question`: Core problem, hypothesis, or target phenomenon.
- `data_and_scope`: Dataset names/versions, sample sizes, domains, inclusion/exclusion criteria, split protocol.
- `method_and_conditions`: Core model/protocol AND **critical preconditions** (assumptions, hyperparameters, physical/chemical conditions, controls).
- `main_findings`: Quantified results with units, baselines, and statistical tests.
- `limitations_and_boundaries`: Author-stated limitations + observed applicability regimes (no generic clichés).
- `unreported_items`: Explicitly absent details (`["random_seed", "hardware_specs"]`).

### C. Searchable Knowledge Units (`knowledge_units`) — `用得上`
Atomic, deduplicated entries (`concept`, `variable`, `method`, `claim`, `condition`, `limitation`):
- `unit_id` (str): Stable ID (`KU-001`, ...).
- `category` (str): `concept | variable | method | finding | condition | limitation`.
- `canonical_term` (str): Normalized term (e.g., `Graph Neural Network`).
- `aliases` (list[str]): Abbreviations and synonyms found in text (e.g., `["GNN", "图神经网络"]`).
- `definition_or_claim` (str): Concise self-contained statement.
- `preconditions` (str): Conditions required for the statement to hold.
- `provenance` (list[Anchor]): Exact source anchor(s).
- `verification_level` (str):
  - `machine_verified`: Directly grounded via verbatim/numeric/anchor match in source text.
  - `needs_human_review`: Requires domain interpretation, cross-table synthesis, OCR/visual inspection, or conflict adjudication.

### D. Conflicts, Uncertainty & Runtime Status
- `conflicts`: Array of `{topic, source_a, anchor_a, source_b, anchor_b, resolution_note}` whenever two sections/files disagree.
- `uncertainty`: `{ocr_warnings, layout_warnings, missing_visual_elements, needs_human_review, notes}`.
- `status`: `"completed" | "partial" | "failed"` — must be `"partial"` or `"failed"` if core source files are unreadable, encrypted, or un-OCR'd scans.

## 3. Machine-Verified vs. Human-Confirmation Boundary
| Item Type | Classification | Reason |
|-|-|-|
| File existence, page/line bounds, verbatim quote match | `machine_verified` | Deterministically checked by `validate_notes.py` |
| Acronym expansion match within source text | `machine_verified` | Extracted from explicit `Full (ABBR)` pairs |
| Cross-section causal synthesis / relevance judgment | `needs_human_review` | Semantic interpretation beyond exact lookup |
| Scanned figures, curves, or low-confidence OCR glyphs | `needs_human_review` | Visual/OCR verification required |
| Contradictory metrics between main text and table/appendix | `needs_human_review` | Author/reviewer adjudication required |
