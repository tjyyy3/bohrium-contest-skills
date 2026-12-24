# challenge-c050aaed: Literature Annotations & Reading Notes Management

Offline-verifiable, stdlib-first Skill package for Bohrium Playground challenge `challenge-c050aaed` (**阅读批注与知识沉淀**).

## Architecture (5 Core Scripts)

1. `scripts/doc_inventory.py`: Deterministic recursive inventory (`followlinks=False`), SHA-256 hashing, format/encryption/XML integrity probes, nested administrative metadata/alias/color-legend ingestion (preserving conflicts), exact duplicate detection, and Union-Find + topological `supersedes` version-lineage resolution.
2. `scripts/annotation_parser.py`: Multi-carrier extraction across Markdown/TXT, JSON/JSONL, CSV/TSV, HTML web clips, DOCX (stdlib ZIP/XML with heading paths), and PDF (`fitz` two-column + QuadPoint alignment -> `pypdf` -> stdlib probe) with strict separation of `verbatim_quote`, `reader_commentary`, and `tags`.
3. `scripts/knowledge_synthesis.py`: Canonical-first Knowledge Card synthesis, cross-version reconciliation, cross-file quote/page verification, explainable cross-note linking (with single-generic-term over-linking guard and intra-file conflict preservation), thematic synthesis, recovery planning, and alias-aware IDF faceted search.
4. `scripts/contract_validator.py`: Dynamic `output_contract` validation (flat lists, JSON Schema `properties`/`required`/types, nested dotted paths), strict finite JSON (`allow_nan=False`), quote-vs-commentary separation checks, source provenance verification, and honest status calibration.
5. `scripts/run_pipeline.py`: Single-entry CLI for full pipeline execution and `--search-index` ad-hoc faceted search.

## Quick Start & Minimal Illustrative Example

`examples/sample_case/` contains synthetic illustrative data only (not formal test cases or answers):

```bash
python3 -B -X utf8 scripts/run_pipeline.py --input examples/sample_case --output _tmp_demo_out
python3 -B -X utf8 scripts/contract_validator.py --output _tmp_demo_out --case examples/sample_case/case.json
python3 -B -X utf8 scripts/run_pipeline.py --search-index _tmp_demo_out/search_index.json --query "GraphRAG" --tag limitation
python3 -B -X utf8 tests/run_self_tests.py
```

Illustrative output highlights on `examples/sample_case`:
- Detects version lineage `paper_alpha_v1.md` -> `paper_alpha_v2.md`, metadata title conflict, version drift (`18%` vs `27%`), low-confidence OCR note (`ocr_confidence: 0.52`), and cross-document `claim_conflict` on `GraphRAG multi-hop precision`.
- Answers `Q1` and `Q2` with provenance anchors; honestly marks out-of-scope `Q3` as `status: "unsupported"` with zero fabricated citations.

## Dependencies

- Required: Python `>= 3.10` standard library only.
- Optional: `PyMuPDF` (`fitz`) or `pypdf` for full PDF text/coordinate/annotation extraction (auto-detected with honest stdlib fallback when absent).
