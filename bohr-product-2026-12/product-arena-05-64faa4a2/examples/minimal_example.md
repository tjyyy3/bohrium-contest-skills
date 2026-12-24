# Minimal Usage Example (`[ILLUSTRATIVE EXAMPLE / 示意样例]`)

> **Disclaimer**: This is a synthetic minimal example solely to demonstrate the input layout, CLI invocation, and expected output structure. It is **not** a formal test case or pre-baked answer.

## 1. Illustrative Input Directory (`/input`)

- `/input/case.json`
```json
{
  "case_id": "demo-methods-001",
  "language": "zh",
  "output_contract": {
    "required_fields": [
      "case_id",
      "status",
      "deliverables",
      "fact_source_map",
      "parameter_table",
      "conflicts",
      "author_confirmations",
      "change_records",
      "uncertainty"
    ]
  }
}
```
- `/input/task.md`: Requesting a reproducible Chinese Methods & Experiments section, parameter provenance table, and author confirmation checklist based on `config.yaml`, `train.log`, and `draft.md`.
- `/input/config.yaml`: `learning_rate: 3e-4`, `batch_size: 32`, `epochs: 50`, `optimizer: AdamW`.
- `/input/train.log`: `PyTorch 2.2.1 | CUDA 12.1 | GPU: 1x A100 80GB | args: lr=1e-4 batch_size=32 seed=42 | early stopped at epoch=37`.
- `/input/draft.md`: Rough draft claiming "We trained with lr=5e-4 for 50 epochs on Dataset-X."

## 2. Exact Two-Command Workflow

```bash
# Step 1: Discover all materials, extract parameters/environment/splits, detect conflicts & gaps
python3 -B /skills/weekly-skill/scripts/intake_extract.py \
  --input-dir /input \
  --work-dir /app/work

# (Agent inspects /app/work/evidence_brief.md + key raw files, drafts /app/output/methods_and_experiments.md,
#  /app/output/author_confirmation_checklist.md, and /app/output/result.json)

# Step 2: Validate output_contract, source anchors, tri-party numeric alignment, and conflict handling
python3 -B /skills/weekly-skill/scripts/audit_and_validate.py \
  --work-dir /app/work \
  --output-dir /app/output \
  --strict
```

## 3. Illustrative Output Excerpt (`[示意输出]`)

### `/app/output/methods_and_experiments.md` (Excerpt)
- **参数冲突标注**：配置文件声明 `learning_rate = 3e-4` `[src: config.yaml:1]`，实际训练日志记录 `lr = 1e-4` `[src: train.log:1]`，而初稿正文写作 `5e-4` `[src: draft.md:1]`；已在确认清单 `Q1` 中交作者核实最终报告指标对应的学习率与轮次（配置 `50` 轮 vs. 日志早停于第 `37` 轮 `[src: train.log:1]`）。
- **缺口标注**：`Dataset-X` 缺少版本号、总样本量与划分比例 `[TO_CONFIRM: Dataset-X version, size, and train/val/test split]`；重复实验次数未记录 `[TO_CONFIRM: number of repeated runs]`。

### `/app/output/result.json` (Excerpt)
```json
{
  "case_id": "demo-methods-001",
  "status": "partial",
  "deliverables": {
    "methods_markdown": "/app/output/methods_and_experiments.md",
    "confirmation_checklist": "/app/output/author_confirmation_checklist.md"
  },
  "fact_source_map": [
    {
      "fact_id": "F1",
      "claim": "Training ran on 1x A100 80GB with PyTorch 2.2.1 and CUDA 12.1, seed=42.",
      "source": "train.log",
      "line": 1,
      "status": "verified"
    }
  ],
  "parameter_table": [
    {
      "name": "learning_rate",
      "value": "1e-4 (train.log) / 3e-4 (config.yaml) / 5e-4 (draft.md)",
      "unit": "-",
      "scope": "optimizer",
      "source": "train.log:1; config.yaml:1; draft.md:1",
      "status": "conflict"
    }
  ],
  "conflicts": [
    {
      "parameter": "learning_rate",
      "values": {"config.yaml:1": "3e-4", "train.log:1": "1e-4", "draft.md:1": "5e-4"},
      "resolution": "Reported all three sources; flagged for author confirmation (Q1)."
    }
  ],
  "author_confirmations": [
    {
      "id": "Q1",
      "topic": "learning_rate and epochs conflict",
      "question": "Which run (lr=1e-4, early-stopped epoch 37 vs config lr=3e-4, 50 epochs) corresponds to the reported test metrics?"
    }
  ],
  "change_records": [
    {
      "change_id": "CHG-01",
      "action": "conflict_flagged",
      "before": "draft.md:1 stated lr=5e-4, 50 epochs without source.",
      "after": "Anchored config.yaml:1 and train.log:1 values and marked Q1 for confirmation."
    }
  ],
  "uncertainty": [
    "Dataset-X version, split ratios, baseline budget parity, and repeat count are absent from input materials."
  ]
}
```
