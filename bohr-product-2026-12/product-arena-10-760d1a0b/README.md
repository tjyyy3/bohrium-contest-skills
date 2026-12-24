# LitKG-Trace (`product-arena-10-760d1a0b`)

**Evidence-Grounded Scientific Literature Knowledge Graph Construction Skill**

LitKG-Trace is a self-contained, zero-dependency Python 3.10+ Skill package that turns single- or multi-paper scientific corpora into verifiable, incrementally updatable, queryable knowledge graphs where every entity, relation, alignment decision, conflict, and query answer traces back to exact verbatim source spans.

## Key Capabilities

1. **Multi-Format Provenance-Safe Corpus Ingestion (`scripts/ingest_corpus.py`)**
   - Supports Harbor multi-paper bundles (`case.json`, `corpus-manifest.json`, `primary-material.json`, `secondary-material.json`, `material.json`, `secondary-publisher.xml` / `.jats.txt`), general JSON, JATS XML (`.xml` / `.jats.txt`), Markdown/TXT, and optional PDF extraction.
   - Prevents root primary-paper metadata (`doi`, `title`, `authors`) from leaking onto secondary papers.
   - Deduplicates alternate formats of the same paper (e.g., `primary-material.md` vs `primary-material.json`) so single-paper files are never counted as cross-paper evidence.
   - Preserves true JATS `paragraph_id` locators (`pdf_page_available: false`) and extracts XML `<sub>`/`<sup>`/`formula` cross-check tables for linearized text.
2. **Deterministic Candidate & Homonym Mining (`scripts/extract_candidates.py`)**
   - Extracts `Full Term (ABBR)` definitions, raises cross-paper homonym alerts, flags generic-term merge guards, mines quantitative mentions, and surfaces citation vs speculation attribution cues.
3. **Two-Tier Grounded Graph Construction & Incremental Update (`scripts/build_graph.py`)**
   - Strictly verifies every quote verbatim in `(source_id, paragraph_id)` and rejects/quarantines ungrounded claims or fabricated PDF pages.
   - Separates abstract `canonical_concept` nodes from paper-scoped `study_instance` nodes so shared terminology never merges distinct physical samples, model checkpoints, datasets, or conditions.
   - Supports `--base-graph` incremental updates with deterministic `node_id` preservation and full `change_records`.
   - Auto-detects opposing superiority/polarity conflicts and exports `knowledge_graph.json`, `graph.graphml`, `graph.mmd`, and `graph_report.md`.
4. **Executable Subgraph Query Engine (`scripts/query_graph.py`)**
   - Runs 6 reusable query types (`entity_neighborhood`, `path_search`, `cross_paper_comparison`, `evidence_attribution_audit`, `conflict_and_boundary_query`, `condition_filtered_claims`), returning subgraphs, verbatim evidence, and explicit `undetermined_or_missing` items.
5. **14-Invariant Independent Auditor & Contract Exporter (`scripts/validate_kg.py`, `scripts/export_result.py`)**
   - Verifies 14 hard invariants and dynamically populates case-specific `output_contract` fields in `/app/output/result.json`.

## Directory Structure

```text
.
├── SKILL.md                          # Agent-callable Skill specification & 6-step workflow
├── SUBMISSION.md                     # Competition submission summary (好任务 / 好作品 / 好效果)
├── README.md                         # Human-readable quickstart & reusability guide
├── config/
│   ├── ontology.json                 # Entity/relation/attribution ontology & generic-term guards
│   └── result_schema.json            # Formal JSON Schema for result.json
├── scripts/
│   ├── __init__.py
│   ├── common.py                     # Deterministic IDs, UTF-8 I/O, quote matching, finiteness checks
│   ├── ingest_corpus.py              # Step 1: Corpus ingestion, format dedup, XML formula check
│   ├── extract_candidates.py         # Step 2: Abbreviations, homonyms, quant & attribution signals
│   ├── build_graph.py                # Step 3-4: Grounded KG builder, incremental updater & exporters
│   ├── query_graph.py                # Step 5: 6-mode graph query engine with undetermined reporting
│   ├── validate_kg.py                # Independent 14-invariant KG & contract validator
│   └── export_result.py              # Step 6: Dynamic output_contract exporter & validation gate
├── references/
│   ├── extraction_protocol.md        # Detailed annotation, alignment & attribution rubric
│   └── query_templates.json          # Reusable query library
├── examples/
│   ├── sample_corpus/                # Synthetic two-paper offline fixture (with XML + MD dup)
│   ├── sample_extraction_paper1.json # Base extraction fixture
│   ├── sample_extraction_paper2.json # Incremental update extraction fixture
│   ├── sample_queries.json           # 5 realistic queries including an undetermined path query
│   └── example_output_summary.md     # Clearly labeled illustrative example (示意输出)
└── tests/
    └── run_self_tests.py             # Offline end-to-end, adversarial, ablation & hygiene test suite
```

## Quick Verification (Offline, Zero External Dependencies)

```bash
python -B -X utf8 tests/run_self_tests.py
```

## Reusability & Applicability

- **Best suited for**: Scientific literature review, multi-paper comparison, contradiction auditing, evidence-traced reading QA, and incremental corpus expansion across chemistry, materials science, biomedicine, and AI/ML papers.
- **Known limits**: Semantic relation extraction from arbitrary prose is still guided by the calling Agent (assisted by `extract_candidates.py` and strictly verified by `build_graph.py` / `validate_kg.py`); scanned image-only PDFs require OCR before text ingestion; figure pixels and absent supplementary tables are intentionally excluded rather than guessed.
