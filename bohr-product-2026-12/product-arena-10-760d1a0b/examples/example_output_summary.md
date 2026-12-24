# Illustrative Example Output Summary (示意输出 — 非正式评测案例结果)

> **Notice**: This file illustrates the exact CLI invocation and structured output produced on the synthetic offline fixture under `examples/sample_corpus/`. It is **NOT** a formal competition case answer or hidden benchmark output.

## Minimal Invocation Sequence

```bash
python -B -X utf8 scripts/ingest_corpus.py \
  --input-dir examples/sample_corpus \
  --output-dir /app/work

python -B -X utf8 scripts/extract_candidates.py \
  --corpus-index /app/work/corpus_index.json \
  --output /app/work/candidates.json

# Base graph from Paper 1
python -B -X utf8 scripts/build_graph.py \
  --corpus-index /app/work/corpus_index.json \
  --extractions examples/sample_extraction_paper1.json \
  --output-dir /app/work/base_kg

# Incremental update with Paper 2 (preserves Paper 1 node_ids!)
python -B -X utf8 scripts/build_graph.py \
  --corpus-index /app/work/corpus_index.json \
  --base-graph /app/work/base_kg/knowledge_graph.json \
  --extractions examples/sample_extraction_paper2.json \
  --output-dir /app/work/updated_kg

python -B -X utf8 scripts/query_graph.py \
  --graph /app/work/updated_kg/knowledge_graph.json \
  --queries examples/sample_queries.json \
  --output /app/work/query_results.json

python -B -X utf8 scripts/export_result.py \
  --corpus-index /app/work/corpus_index.json \
  --graph /app/work/updated_kg/knowledge_graph.json \
  --queries-output /app/work/query_results.json \
  --base-graph /app/work/base_kg/knowledge_graph.json \
  --case-json examples/sample_corpus/case.json \
  --output-dir /app/output
```

## Illustrative Output Structure (`/app/output/result.json`)

```json
{
  "case_id": "demo-co2rr-two-paper-fixture",
  "status": "success",
  "sources": [
    {
      "source_id": "paper_1_hcell",
      "doi": "10.9999/demo.co2rr.2025.001",
      "locator_system": "jats_paragraph_id",
      "pdf_page_available": false,
      "alternate_format_files": ["primary-material.md"]
    },
    {
      "source_id": "paper_2_flowcell",
      "doi": "10.9999/demo.co2rr.2025.002",
      "locator_system": "jats_paragraph_id",
      "pdf_page_available": false
    }
  ],
  "knowledge_graph": {
    "stats": {
      "node_count": 14,
      "canonical_concept_nodes": 10,
      "study_instance_nodes": 4,
      "cross_paper_verified_nodes": 5,
      "edge_count": 12,
      "conflict_count": 1,
      "rejected_ungrounded_count": 0
    }
  },
  "queries": [
    {"query_id": "Q1", "status": "answered", "answer_summary": "Shows opposing effects of Cu2O roughness in 0.1 M KHCO3 H-cell vs 1.0 M KOH flow-cell."},
    {"query_id": "Q5", "status": "undetermined", "answer_summary": "No evidence-supported path connects Microbial Electrolysis Cell (MEC) to *OCCO Coupling Intermediates."}
  ],
  "validation_report": {
    "passed": true,
    "error_count": 0,
    "total_checks": 14
  }
}
```
