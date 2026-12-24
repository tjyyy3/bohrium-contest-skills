# Minimal Illustrative Example (`example_only: true`)

> Illustrative minimal example of the 2-command CLI interface and output schema — **not** a formal test case or official benchmark output.

## 1. Illustrative Input (`/tmp/demo_input/` + `/tmp/demo_case.json`)

- `download_final_v2.md`: Published VoR (`Nature Materials`, 2024, `DOI: 10.1038/s41563-024-09999-1`, *"Graph Neural Network Interatomic Potentials for Solid-State Electrolytes"*).
- `download_final_v2_copy.md`: Byte-identical copy of `download_final_v2.md` (exact SHA-256 duplicate).
- `arxiv_2403_09123v1.md`: Earlier arXiv preprint (`arXiv:2403.09123v1`, no DOI) of the same paper.
- `SI_tables.csv`: Supplementary table citing *"Table S1 Supplementary Data for Graph Neural Network Interatomic Potentials for Solid-State Electrolytes"*.

```json
{"case_id": "illustrative-demo-001", "input_dir": "/tmp/demo_input", "output_contract": {"required_fields": ["case_id", "status", "catalog", "work_groups"]}}
```

## 2. Exact 2-Command Invocation

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --case-json /tmp/demo_case.json --work-dir /tmp/demo_work --out-dir /tmp/demo_out --mode copy

python3 -B -X utf8 /skills/weekly-skill/scripts/audit_validate.py \
  --result /tmp/demo_out/result.json --case-json /tmp/demo_case.json \
  --organized-dir /tmp/demo_out/organized_library --write-final /tmp/demo_out/result.json
```

## 3. Illustrative Output Tree & Result Snippet (`example_only: true`)

```text
organized_library/
├── 02_Materials_And_Chemistry/Journal_Articles/Lin_2024_Graph_Neural_Network_Interatomic_Potentials_Solid_State.md
├── 02_Materials_And_Chemistry/Supplementary_Materials/UnknownAuthor_Undated_Untitled_SI_tables_SI.csv
├── 90_Archive_Duplicates_And_Old_Versions/Exact_Duplicates/Lin_2024_Graph_Neural_Network_Interatomic_Potentials_Solid_State.md
└── 90_Archive_Duplicates_And_Old_Versions/Superseded_Versions/Lin_2024_Graph_Neural_Network_Interatomic_Potentials_Solid_State_Preprint_v1.md
```

```json
{
  "example_only": true, "case_id": "illustrative-demo-001", "status": "completed",
  "summary": {"total_input_files": 4, "processed_clean": 4, "needs_review_or_quarantined": 0, "exact_duplicate_files": 1, "superseded_version_files": 1, "linked_companion_files": 1, "work_group_count": 1},
  "operation_evidence": {"mode": "copy", "zero_overwrite_verified": true, "rollback_manifest": "rollback_manifest.json", "validation_audit": {"valid": true, "error_count": 0}},
  "failures_and_recovery": []
}
```
