# challenge-c050aaed: 阅读批注与知识沉淀 (Literature Annotation & Knowledge Synthesis)

Offline-verifiable, stdlib-first Skill package for Bohrium Playground challenge `challenge-c050aaed`.

## Capabilities

1. **File Inventory & Version Governance (`scripts/doc_inventory.py`)**: Deterministic recursive inventory, SHA-256 hashing, permission/format health checks, metadata/alias/color-legend ingestion, exact byte-duplicate deduplication, and version-lineage ordering.
2. **Multi-Carrier Annotation Extraction (`scripts/annotation_parser.py`)**: Extracts highlights, underlines, margin notes, sticky notes, ink markers, callouts, and web clips across Markdown, TXT, JSON/JSONL, HTML, DOCX (stdlib ZIP/XML), and PDF (PyMuPDF / pypdf / stdlib fallback) while preserving page, bounding box, line span, section path, color, type, verbatim quote, surrounding context, and unread boundaries.
3. **Knowledge Card Synthesis (`scripts/knowledge_card_builder.py`)**: Produces provenance-anchored knowledge cards tagged into `claim`, `evidence`, `method`, `conclusion`, `reusable_point`, `limitation`, and `open_question`, propagating unread/OCR boundaries honestly.
4. **Cross-Note Linking & Conflict Tracking (`scripts/link_and_conflict.py`)**: Reconciles legacy annotations against canonical versions, detects metadata/version-drift/claim conflicts, suppresses single-generic-term over-linking, and emits actionable recovery records.
5. **Faceted Retrieval & Diagnostics (`scripts/search_engine.py`)**: Offline search across topic, tag, entity, source/version, color, annotation type, and date range with zero-recall and false-recall diagnostics.
6. **Strict Contract Validation (`scripts/contract_validator.py`)**: Audits top-level keys, `case.json` `output_contract` binding, JSON hygiene (no nulls/NaN/Inf/placeholders), verbatim quote verification against source text, and honest status/boundary reporting.

## Quick Start

```bash
python -B -X utf8 scripts/run_pipeline.py --input examples/sample_case --output _tmp_demo_out
python -B -X utf8 scripts/search_engine.py --index _tmp_demo_out/search_index.json --query "GraphRAG" --tag limitation
python -B -X utf8 tests/run_self_tests.py
```
