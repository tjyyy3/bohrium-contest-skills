# Illustrative Examples (`examples/sample_case`)

> **Note**: Everything under `examples/sample_case/` is synthetic illustrative data used solely to demonstrate the Skill CLI, schema, and boundary handling. It does NOT represent formal competition test cases or reference answers.

## Run the Demo End-to-End

```bash
python -B -X utf8 scripts/run_pipeline.py \
  --input examples/sample_case \
  --output _tmp_demo_out
```

## Query the Generated Index

```bash
python -B -X utf8 scripts/search_engine.py \
  --index _tmp_demo_out/search_index.json \
  --query "GraphRAG" \
  --tag limitation
```

## Validate Outputs

```bash
python -B -X utf8 scripts/contract_validator.py \
  --output _tmp_demo_out \
  --case examples/sample_case/case.json
```

## Expected Illustrative Output Highlights

- `status`: `"partial"` (because `materials/corrupt_appendix_stub.pdf` lacks a valid `%PDF-` header and is honestly reported in `unread_boundaries`, `error_handling`, and `recovery_actions`).
- `duplicates`: detects `paper_alpha_v2_copy.md` as an exact SHA-256 duplicate of `paper_alpha_v2.md`, retaining both anchors without duplicating knowledge cards.
- `version_relations`: orders `paper_alpha_v1.md` -> `paper_alpha_v2.md`, detects `preserved_exact` for the Method quote and `version_drift_conflict` for the changed Results latency figure (`18%` vs `27%`).
- `conflicts`: flags metadata conflict (`title` difference between `library_manifest.json` and `paper_alpha_v2.md` header), version drift, and claim/limitation tension on `GraphRAG multi-hop precision`.
- `answers`: `Q1` and `Q2` return provenance-anchored hits; `Q3` (`private Zotero password publisher paywall revision`) honestly returns `status: "unsupported"` with zero-recall diagnostics.
