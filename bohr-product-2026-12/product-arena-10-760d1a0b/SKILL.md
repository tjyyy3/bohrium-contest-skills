---
name: litkg-trace
description: Build, incrementally update, query, and audit evidence-grounded multi-paper scientific literature knowledge graphs (文献知识图谱构建). Enforces exact verbatim provenance (source_id + JATS paragraph_id/locator + quote), root-metadata isolation, same-paper multi-format deduplication, two-tier canonical_concept vs study_instance entity alignment (merge vs do-not-merge/homonym guards), author-vs-cited attribution separation, conflict preservation, executable subgraph queries with honest undetermined reporting, and /app/output/result.json contract validation.
---

# LitKG-Trace: Evidence-Grounded Scientific Literature Knowledge Graph Skill

## 1. Purpose & When to Use

Use this Skill whenever a task requires reading one or more scientific papers (JSON corpus bundles, JATS/publisher XML, Markdown/TXT, or PDFs) and producing a **verifiable, queryable, incrementally updatable scientific literature knowledge graph** with strict source traceability.

Specifically designed for multi-paper scientific reading tasks covering all four quality pillars:
- **抽得准 (Accurate Grounded Extraction)**: Extract only entities explicitly present in the actual input files, preserving verbatim quotes, exact locators (`source_id`, `paragraph_id`), and attribution (`author_direct_finding` vs `cited_prior_work` vs `speculation_or_hypothesis`).
- **连得对 (Condition-Bound Relations)**: Never convert mere co-occurrence, literature-review paraphrase, or speculation into direct evidence; retain relation direction, experimental conditions, quantitative values, and evidence strength.
- **对得齐 (Two-Tier Entity Alignment — Merge vs Do-Not-Merge)**: Align true cross-paper abstract concepts (`canonical_concept`) while keeping paper-specific physical samples, model instances, datasets, and experimental setups strictly isolated as `study_instance` nodes; detect and block homonym collisions and generic-term over-merging.
- **查得到、回得去 (Executable Graph Queries & Incremental Updates)**: Run real graph queries returning subgraphs, verbatim provenance chains, and explicit `undetermined_or_missing` boundaries; preserve existing `node_id`s across incremental paper additions.

## 2. Hard Scientific & Runtime Guardrails (NEVER Violate)

1. **Read Actual Files First**: Inspect `/input/case.json`, `task.md`, `corpus-manifest.json`, `primary-material.json`, `secondary-material.json`, `material.json`, and any `.xml`/`.jats.txt`/`.md`/`.pdf` files before extracting anything. Never fabricate facts from domain labels or model prior memory.
2. **Root Metadata Isolation**: Root `doi`, `title`, and `authors` in `/input/case.json` belong **only to the primary paper**. Never copy them onto `secondary-material.json` or any additional paper.
3. **No Same-Paper Format Inflation**: Multiple file formats of the same paper (e.g., `primary-material.json` and `primary-material.md`) represent **one** source (`source_id`), never cross-paper evidence.
4. **No Fabricated PDF Page Numbers**: When materials use JATS `paragraph_id`s (`pdf_page_available: false`), never invent `"page 1"` or `"pdf_page"` locators. Always cite the exact `paragraph_id` and true `locator_type`.
5. **Verify Linearized Formulas Against XML**: When `secondary-publisher.xml` (or `.jats.txt` / other JATS XML) is provided, inspect `formula_cross_checks` in `corpus_index.json` so subscripts, superscripts, charges, and units (e.g., `Cu_{2}O`, `mA cm^{-2}`) are interpreted accurately.
6. **Do Not Infer Unavailable Data**: If image pixels, supplementary files, or raw experimental/clinical tables are absent, record them in `uncertainty` / `unreported_or_unverifiable` rather than guessing values.
7. **Separate Author Findings, Citations, and Hypotheses**: Any claim from `"X et al. reported..."` MUST be labeled `cited_prior_work` + `cited_indirect` (never `direct_*`). Speculative mechanisms MUST be labeled `speculation_or_hypothesis` + `tentative_hypothesis`.
8. **Preserve Conflicts & Do-Not-Merge Decisions**: Never collapse conflicting cross-paper numerical outcomes or opposing polarities into one averaged conclusion. Record both `alignment_decisions.merged` and `alignment_decisions.not_merged`.
9. **Budget Discipline**: On bounded harnesses (e.g., 64 model requests / 900 s), complete the deterministic 6-step pipeline cleanly in ~6–10 turns, saving verified partial deliverables under `/app/work` and final validated outputs under `/app/output` early.

## 3. Runtime Directories & Dependencies

- **Skill root**: `/skills/weekly-skill` (or the local directory containing this `SKILL.md`).
- **Inputs**: `/input/case.json`, `/input/task.md`, and corpus files under `/input`.
- **Working directory**: `/app/work` (intermediate `corpus_index.json`, `candidates.json`, extraction JSONs, base/updated KGs).
- **Final deliverables**: `/app/output/result.json` plus readable exports (`knowledge_graph.json`, `graph.graphml`, `graph.mmd`, `graph_report.md`, `query_results.json`, `validation_report.json`).
- **Dependencies**: Pure **Python 3.10+ standard library** (`json`, `re`, `xml.etree.ElementTree`, `hashlib`, `pathlib`, `argparse`, `collections`). No network access or external packages required. Optional PDF parsing uses `pypdf`, `PyPDF2`, `fitz`, or `pdftotext` only when real `.pdf` files are present, with explicit graceful fallback if absent.
- **Invocation Hygiene**: Always invoke scripts with `python -B -X utf8` to guarantee UTF-8 I/O and avoid `__pycache__` clutter.

## 4. End-to-End 6-Step Execution Workflow

Let `SKILL_DIR` be the directory containing this `SKILL.md` (at evaluation time: `/skills/weekly-skill`).

### Step 1: Ingest Corpus & Audit Provenance Boundaries
```bash
python -B -X utf8 "$SKILL_DIR/scripts/ingest_corpus.py" \
  --input-dir /input \
  --output-dir /app/work
```
- Reads `/input/case.json`, `corpus-manifest.json`, `primary-material.json`, `secondary-material.json`, `material.json`, `secondary-publisher.xml` (and `.jats.txt`), `.md`/`.txt`, and optional `.pdf`.
- Outputs `/app/work/corpus_index.json` containing isolated per-paper metadata, deduplicated alternate formats, exact `paragraph_id`s, `pdf_page_available` flags, `formula_cross_checks`, and `output_contract`.
- **Check output immediately**: If `status == "failed"`, stop fabricating and export an honest failure/unverifiable `result.json` with `manual_takeover_points`.

### Step 2: Mine Deterministic Candidates, Abbreviations & Attribution Signals
```bash
python -B -X utf8 "$SKILL_DIR/scripts/extract_candidates.py" \
  --corpus-index /app/work/corpus_index.json \
  --output /app/work/candidates.json
```
- Surfaces explicit `Full Name (ABBR)` definitions, **homonym alerts** (same abbreviation with different full forms across papers), cross-paper term overlaps with generic-term guard flags, quantitative mentions, and paragraph-level citation/speculation cues.

### Step 3: Semantic Extraction (Agent-Authored, Grounded to `corpus_index.json`)
Read `references/extraction_protocol.md` and `config/ontology.json`, inspect `/app/work/corpus_index.json` (including `formula_cross_checks`) and `/app/work/candidates.json`, and write structured extraction JSON file(s):
- For two-paper or multi-paper corpora, prefer **incremental authoring**:
  1. Write `/app/work/extraction_paper1.json` for the primary paper.
  2. Write `/app/work/extraction_paper2.json` for the secondary paper (with explicit `merge_rationale`, `do_not_merge_with`, `not_merged`, `conflicts`, and `unreported_or_unverifiable`).
- Every entity and edge MUST include verbatim `quote` substrings copied directly from `/app/work/corpus_index.json` with exact `source_id` and `paragraph_id`.

### Step 4: Build Base Graph & Run Incremental Update (with 100% Quote Verification)
```bash
# 4a. Base graph from Paper 1
python -B -X utf8 "$SKILL_DIR/scripts/build_graph.py" \
  --corpus-index /app/work/corpus_index.json \
  --extractions /app/work/extraction_paper1.json \
  --output-dir /app/work/base_kg

# 4b. Incremental update with Paper 2 (preserves Paper 1 node_ids!)
python -B -X utf8 "$SKILL_DIR/scripts/build_graph.py" \
  --corpus-index /app/work/corpus_index.json \
  --base-graph /app/work/base_kg/knowledge_graph.json \
  --extractions /app/work/extraction_paper2.json \
  --output-dir /app/work/updated_kg
```
- **Strict Grounding Gate**: By default, any entity or edge whose `quote` is not verbatim in `(source_id, paragraph_id)` or that fabricates `locator_type="pdf_page"` on a non-PDF source is **rejected and quarantined** into `rejected_ungrounded_items`. If `rejected_ungrounded_count > 0`, inspect `/app/work/updated_kg/knowledge_graph.json`, fix the quote/locator against `corpus_index.json`, and re-run.
- Automatically detects homonym conflicts, protects `study_instance` isolation, detects opposing superiority/polarity conflicts, and exports `knowledge_graph.json`, `graph.graphml`, `graph.mmd`, and `graph_report.md`.
- For single-paper cases, run `build_graph.py` once without `--base-graph`.

### Step 5: Execute At Least 3 Real Graph Queries
Author `/app/work/queries.json` (see `references/query_templates.json`) with **at least 3 real domain-grounded queries** answering the case's questions—including at least one cross-paper/comparison or attribution query and one boundary/conflict/undetermined check—then execute:
```bash
python -B -X utf8 "$SKILL_DIR/scripts/query_graph.py" \
  --graph /app/work/updated_kg/knowledge_graph.json \
  --queries /app/work/queries.json \
  --output /app/work/query_results.json
```
- Omit `--queries` only as a fallback to run 4 automatic diagnostic queries.
- Supported `query_type`s: `entity_neighborhood`, `path_search`, `cross_paper_comparison`, `evidence_attribution_audit`, `conflict_and_boundary_query`, `condition_filtered_claims`.

### Step 6: Export `/app/output/result.json` & Pass Independent Validation Gate
```bash
python -B -X utf8 "$SKILL_DIR/scripts/export_result.py" \
  --corpus-index /app/work/corpus_index.json \
  --graph /app/work/updated_kg/knowledge_graph.json \
  --queries-output /app/work/query_results.json \
  --base-graph /app/work/base_kg/knowledge_graph.json \
  --case-json /input/case.json \
  --output-dir /app/output
```
- Assembles `/app/output/result.json` conforming to `config/result_schema.json` AND dynamically populating every key required by `/input/case.json`'s `output_contract`.
- Automatically runs `scripts/validate_kg.py` across 14 hard invariants and writes `/app/output/validation_report.json`.
- Verify `validation_report.passed == true` and `error_count == 0` before finishing!

## 5. Exception & Edge-Case Handling

| Failure / Edge Condition | Required Handling |
|---|---|
| Missing input files or empty corpus | `ingest_corpus.py` emits `status: "failed"` + `manual_takeover_points`; export honest failed `result.json` without fabricating nodes. |
| Corrupted secondary JSON/XML alongside valid primary | `ingest_corpus.py` isolates the error, preserves valid paper(s), sets `status: "partial"`, and documents the exact broken file. |
| Unparseable / scanned PDF | Records explicit `pdf_parse_limitation` in `uncertainty` + `manual_takeover_points`; never guesses text or page numbers. |
| Homonym abbreviation across papers (e.g., `MEC`) | `extract_candidates.py` raises `homonym_alerts`; `build_graph.py` blocks merging and logs `not_merged_homonym_conflict`. |
| Identical generic material/method term across papers | Share `canonical_concept` ONLY; keep paper-specific physical samples/models/conditions in separate `study_instance` nodes (`study_source_id` enforced). |
| Conflicting findings across/within papers | Retain both edges with distinct conditions & sources; document in `conflicts[]` without collapsing to one claim. |
| Query has no evidence-backed answer | `query_graph.py` returns `status: "undetermined"` with clear explanation in `undetermined_or_missing`. |

## 6. Resource Map & Self-Verification

- `config/ontology.json`: Controlled entity types, scopes, relation types, attribution/strength taxonomies, generic-term merge guards.
- `config/result_schema.json`: Formal JSON Schema for `result.json`.
- `references/extraction_protocol.md`: Step-by-step extraction & alignment decision rubric.
- `references/query_templates.json`: Reusable query specs for `query_graph.py`.
- `examples/sample_corpus/` & `examples/example_output_summary.md`: Offline synthetic two-paper fixture and clearly labeled illustrative example (not a formal competition case).
- `tests/run_self_tests.py`: Full offline verification suite (`python -B -X utf8 tests/run_self_tests.py`).
