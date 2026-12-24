# Minimal Usage Example (Synthetic Illustrative Data)

> **Notice**: All inputs and outputs below are **synthetic illustrative examples** constructed solely to demonstrate the interface and two-command workflow. They are **not** official competition cases or evaluation outputs.

## 1. Example Input Layout (`/input/`)

### `/input/case.json`
```json
{
  "case_id": "demo_synthetic_01",
  "target_style": "GB/T 7714-2015",
  "citation_mode": "numeric",
  "output_contract": {
    "required_fields": [
      "case_id",
      "status",
      "revised_manuscript_path",
      "reference_list",
      "dedup_merges",
      "claim_audit",
      "sources",
      "uncertainty",
      "change_records"
    ]
  }
}
```

### `/input/draft.md`
```markdown
# 引言

先前研究表明，图神经网络在分子性质预测中显著提高了收敛精度 [3]。
另一种多尺度框架在基准数据集上将误差降低了 18% [CITATION NEEDED]。

**Figure 1:** 不同模型在标准基准上的误差对比 [1, 3]。

## 参考文献

[1] ZHANG W, LI H. Graph neural networks for molecular property prediction[EB/OL]. arXiv:2305.01234, 2023.
[3] ZHANG W, LI H. Graph neural networks for molecular property prediction[J]. Journal of Chemical Information, 2024, 64(2): 100-112. DOI: 10.1021/acs.jcim.0001234.
```

### `/input/library.bib`
```bibtex
@article{wang2024multiscale,
  author = {Wang, Ming and Chen, Lin},
  title = {A multiscale framework for reducing benchmark prediction error},
  journal = {Nature Computational Science},
  year = {2024},
  volume = {4},
  pages = {45-56},
  doi = {10.1038/s43588-024-00001-0},
  abstract = {Our multiscale framework reduces prediction error by 18% across standard molecular benchmarks.}
}
```

## 2. Two-Command Execution

```bash
# Command 1: Run deterministic pipeline
python3 -B /skills/weekly-skill/scripts/run_citation_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output

# (Optional) Inspect /app/work/review_queue.json, write verified decisions to
# /app/work/overrides.json, and re-run Command 1 with --overrides /app/work/overrides.json.

# Command 2: Mandatory validation gate
python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --input-dir /input \
  --output-dir /app/output
```

## 3. Illustrative Output Excerpts (Synthetic Example)

- **`/app/output/revised_manuscript.md`**:
  - Preprint `[1]` and published journal record `[3]` are merged into canonical `[1]` (published journal version preserved, `arXiv:2305.01234` retained in provenance).
  - `[CITATION NEEDED]` is grounded to `wang2024multiscale` and assigned `[2]`.
  - Caption `[1, 3]` collapses cleanly to `[1]` because both referred to the merged canonical work.
  - End reference list is synchronized in contiguous `[1]`, `[2]` order formatted to `GB/T 7714-2015`.
- **`/app/output/result.json`**:
  - Contains `case_id: "demo_synthetic_01"`, `status: "completed"`, `dedup_merges` (rule `PREPRINT_TO_PUBLISHED`), `renumbering_map`, `insertion_actions`, `claim_audit`, `sources`, `change_records`, and `uncertainty` (disclosing `DOI_UNVERIFIED_OFFLINE`).
- **`/app/output/validation_report.json`**:
  - `"passed": true`, confirming finite JSON, dynamic `output_contract` compliance, contiguous numbering, and deliverable integrity.
