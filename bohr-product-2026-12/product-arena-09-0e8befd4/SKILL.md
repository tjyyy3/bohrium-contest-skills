---
name: nanopub-evidence-grounder
description: Evidence-grounded Nanopublication extraction, assertion decomposition, attribution separation, quality auditing, and machine-readable export Skill for scientific reading tasks. Splits compound paper conclusions into atomic, independently verifiable assertions with controlled relations and preserved conditions, binds each assertion to a verbatim minimal sufficient evidence snippet and exact source locator (source_id, page, paragraph_id, section, table_or_figure), isolates per-source bibliographic metadata, flags unverified quotes, polarity/attribution errors, and cross-claim conflicts, and validates /app/output/result.json against dynamic Harbor output_contract schemas.
---

# Nanopublication Evidence-Grounding Skill (`nanopub-evidence-grounder`)

## 1. Core Guarantees

Use this Skill whenever a task asks to read scientific papers or structured research materials and produce **evidence-backed answers, atomic scientific assertions, verified claim-evidence links, or machine-readable Nanopublications**:

1. **拆得细 (Atomic Assertions)**: Split compound, causal, and multi-outcome sentences into single, independently truth-verifiable claims (`subject` + controlled `predicate` + `object` + `conditions` + `scope`). Never stuff an entire paragraph or abstract into one assertion.
2. **对得上 (Minimal Sufficient Evidence Binding)**: Bind every assertion to a verbatim minimal sufficient `evidence_quote` and exact `locator` (`source_id`, physical `page`, `paragraph_id`, `section`, `table_or_figure`). Distinguish `direct_finding`, `cited_prior_work`, `indirect_inference`, `table_or_figure_data`, and `unreported_or_unverifiable`.
3. **追得回 (Unbroken Source Provenance)**: Isolate `title`, `authors`, `year`, `doi`, and `version` per `source_id`; never copy primary-paper metadata onto secondary sources or fabricate missing fields (use `"not_reported"`).
4. **读得懂 & 核得严 (Audited Machine-Readable Output)**: Normalize predicates against `references/relation_vocabulary.json`, run deterministic grounding/atomicity/polarity/attribution/conflict audits, and validate `/app/output/result.json` against every key in `/input/case.json`'s `output_contract`.

> **Ground-Truth Rule**: Only `/input/case.json`, `/input/task.md`, and files inside `/input/` are factual authority. Never fabricate missing numbers, DOIs, page numbers, or text from scanned/encrypted/inaccessible inputs.

---

## 2. Harbor Runtime Contract (DeepSeek Harness)

- **Skill root**: `SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"` (path-independent; works from `/app/work` or locally).
- **Inputs**: `/input/case.json`, `/input/task.md`, and attached `.pdf`/`.json`/`.md`/`.txt`/`.csv`/`.html` materials.
- **Workspace & Deliverables**: Write intermediate files under `/app/work/` and final deliverables under `/app/output/` (`/app/output/result.json`, `nanopublications.json`, `audit_report.md`, `validation_report.json`).
- **Budget Discipline**: 64 requests / 900 s max. Execute the 2-command deterministic pipeline below without rewriting custom PDF/JSON parsers.

---

## 3. Mandatory 2-Command Execution Workflow

Set up directories once from `/app/work`:

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work /app/output
```

### Command 1: Inspect Contract & Index All Input Materials

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/prepare_case.py" \
  --case /input/case.json \
  --task /input/task.md \
  --out-dir /app/work
```

This creates:
- `/app/work/prepared_case.json` — isolated `sources`, indexed `units` (`source_id`, `page`, `paragraph_id`, `section`, `table_or_figure`, `text`), `output_contract_fields`, `task_focus`, and `candidate_cues` (flagging compound sentences to split, citation markers, hedging cues, and numeric claims).
- `/app/work/prepared_text.md` — clean reading-order text with `[source_id | p.N | unit_id | section]` anchors.

Read `/input/task.md`, `/app/work/prepared_case.json`, and `/app/work/prepared_text.md` carefully. If `status` is `"failed"` or `"refused"` with zero readable units, skip directly to **Command 2** without `--draft` to emit an honest failure/refusal `result.json`.

### Agent Semantic Step: Author `/app/work/draft_nanopubs.json`

Read `references/relation_vocabulary.json` and `references/nanopub_schema.json` if needed, then write `/app/work/draft_nanopubs.json` answering all questions in `task.md`/`case.json` and decomposing conclusions into atomic nanopublications:

```json
{
  "answers": [
    {
      "question_id": "q1",
      "answer": "Concise evidence-grounded answer.",
      "supporting_nanopubs": ["claim_1"],
      "confidence": "high"
    }
  ],
  "nanopublications": [
    {
      "assertion": {
        "statement": "Single atomic claim preserving conditions and scope.",
        "subject": "Entity A",
        "predicate": "increases",
        "object": "Metric B",
        "conditions": "0.1 M KHCO3, -1.05 V vs. RHE",
        "scope": "in_vitro_electrochemical_cell",
        "quantitative_value": "74.2%"
      },
      "provenance": {
        "evidence_type": "direct_finding",
        "evidence_quote": "Exact verbatim substring copied from prepared_text.md.",
        "locator": {
          "source_id": "paper_main",
          "page": 2,
          "paragraph_id": "p2_u04",
          "section": "Results",
          "table_or_figure": null
        },
        "confidence": "high",
        "confidence_basis": "Direct experimental measurement in Results with verbatim match."
      }
    }
  ],
  "uncertainty": [],
  "summary": "Brief synthesis of findings and boundaries."
}
```

**Authoring Rules**:
- Copy `evidence_quote` **verbatim** from `/app/work/prepared_text.md` (do not paraphrase quotes).
- Split any sentence flagged `compound_split_recommended` into separate atomic items sharing or narrowing the minimal quote.
- Mark prior literature citations (`"X et al. reported..."`) as `evidence_type: "cited_prior_work"`; mark speculative explanations (`"may"`, `"speculate"`) as `indirect_inference` with `confidence: "low"` or `"medium"`.
- For missing/unreported facts asked by the case, emit `evidence_type: "unreported_or_unverifiable"` and `evidence_quote: "not_reported"` rather than guessing.
- If `case.json` requires custom `output_contract` fields (beyond standard envelope keys), include them at the top level of `/app/work/draft_nanopubs.json`.

### Command 2: Verify Quotes, Audit Quality, Build & Validate `/app/output/result.json`

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/build_nanopubs.py" \
  --case /input/case.json \
  --prepared /app/work/prepared_case.json \
  --draft /app/work/draft_nanopubs.json \
  --out-dir /app/output
```

Inspect the printed JSON validation report and `/app/output/audit_report.md`:
- Every `evidence_quote` is checked verbatim against `/app/work/prepared_case.json` (`exact_match`, `normalized_match`, `anchor_recovered`, or `not_found`).
- If any item fails (`evidence_not_found`, `polarity_conflict_*`) or triggers atomicity/attribution warnings, fix `/app/work/draft_nanopubs.json` and re-run Command 2.
- To run standalone validation after any final adjustment:

```bash
python3 -B -X utf8 "$SKILL_DIR/scripts/validate_output.py" \
  --case /input/case.json \
  --result /app/output/result.json
```

---

## 4. Exception & Boundary Handling

| Condition | Automated Signal | Required Handling |
|---|---|---|
| **Scanned PDF (no text layer)** | `source_status == "scanned_no_text_layer"` | Uses `tesseract` OCR if available; otherwise records `scanned_no_text_layer` in `uncertainty`, sets `status: "partial"`, never fabricates text. |
| **Encrypted PDF** | `source_status == "encrypted_pdf"` | Emits `status: "refused"`, never guesses or bypasses protection. |
| **Empty / malformed / missing input** | `error_code == "invalid_or_empty_input"` or `"malformed_*"` | Emits `status: "failed"` with exact file location and takeover instructions. |
| **Unsupported assertion / unverified quote** | `quote_verification == "not_found"` | Flags `evidence_not_found`, sets confidence `"undetermined"`, downgrades `"completed"` to `"partial"`. |
| **Assertion vs. evidence polarity conflict** | `polarity_conflict_negated_quote_with_positive_assertion` | Blocks `audit.passed`, logs error in `uncertainty` for immediate repair. |
| **Cross-claim conflict** | Opposing predicates on matched `(subject, object)` | Preserves both claims in `nanopublications` and logs `conflicts[]` without collapsing. |
| **Cross-figure / table evidence** | `table_or_figure` set or image-only float | Preserves exact caption/table locator; if figure pixels lack text values, records `uncertainty` instead of guessing numbers. |

---

## 5. Bundled Resources

- `scripts/prepare_case.py` — Schema-agnostic `/input/` discovery, PDF/JSON/MD/TXT/CSV/HTML parsing, isolated metadata, and cue mining.
- `scripts/build_nanopubs.py` — Predicate normalization, verbatim quote verification, atomicity/sufficiency/polarity/attribution/conflict audit, and `result.json` assembly.
- `scripts/validate_output.py` — Standalone Harbor `output_contract`, finiteness, placeholder, and provenance validator.
- `scripts/common.py` — Shared UTF-8 JSON, `output_contract`, normalization, and tokenization helpers.
- `references/relation_vocabulary.json` — Controlled scientific predicate vocabulary and atomicity rules.
- `references/nanopub_schema.json` — Complete field dictionary for Nanopublication units and envelopes.
- `references/benchmark_assertions_sample.json` — Reusable 20-assertion synthetic pattern set (`is_example: true`).
- `tests/run_self_tests.py` — Offline self-test suite (`python -B -X utf8 tests/run_self_tests.py`).
