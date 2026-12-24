---
name: citation-and-fact-verification
description: 对科研文本做引用与事实核验，逐条给出位置、原文、判定、严重度、修改建议与支持/反对证据；覆盖事实、引用支持、方法、统计、论证与学术规范，引用支持区分完整支持、部分支持、不支持与无法判定，无法确认的标记待复核，不编造证据。
---

# 引用与事实核验 Skill

## 工作流程

1. **定范围**：确认文本版本/段落、参考文献表、可读来源材料（原文/补充表/统计脚本/方法说明）。缺材料时在覆盖范围与状态里写明，不能核验的条目标"待复核"。
2. **逐条抽问题**：每条记录包含：位置（段落/句/字符偏移）、原文摘录、判定、严重度、类型、修改建议、证据（来源 ID + 引用片段或比对值）。
3. **判定口径**：
   - `factual_error`：有来源与原文/数值直接冲突（必须附冲突来源引用）。
   - `partial_support`：引用存在且部分支持结论，但结论超出了引文支持的范围（必须附来源片段）。
   - `insufficient_evidence`：引用存在但不支持结论、或结论无引用/无来源支撑。
   - `compliance_issue`：引用不存在、已撤稿、编号/格式/署名等规范问题。
   - `suggestion`：改进性建议（不宣称原文错误）。
   - `unverifiable`：缺少可核验材料，标记待复核。
4. **支持关系四分**：对每条结论及其引文，判定并记录为 `full`（完整支持）、`partial`（部分支持）、`none`（不支持）、`undeterminable`（无法判定），写入该结论相关 finding 的 `support_level` 与 `coverage.support_assessments`。完整支持的结论不产生问题条目，但仍计入 `coverage.support_summary`。"结论超出引文范围"的过度推断属于 `partial`，不能并入"不支持"。有带原文摘录的来源完整支持时记 `full`，额外的部分支持来源不降级；支持/部分支持与矛盾的来源并存，或来源缺少原文摘录（`quote`）时，记 `undeterminable` 并标 `unverifiable`，不直接判 `factual_error`。
5. **六类覆盖**：事实核验（`factual`）、引用支持（`citation_support`）、方法设计（`method`）、统计报告（`statistics`）、论证链（`argument`）、学术规范（`ethics`）；不能只查引用存在，必须检查"引用是否支持结论""事实是否被来源支持"，并检查摘要/正文/表格/图注数值一致性与预印本/更正/撤稿状态。通读文本审过的方法/统计/论证等维度，在输入的 `dimension_reviews` 里逐类写明依据（`dimension` + `note`），才计入 `dimensions_checked`；claim 的 `claim_type` 标签本身不算检查过该类；`n_reviewed=0` 时不得声称脚本已检查上述维度。
6. **引用与事实分界**：引用存在 ≠ 引用支持结论；无数值或来源摘录时不做数值/事实错误判定；相关不等于因果、未报告不等于未做。
7. **输出与运行时约定**：读取 `/input/case.json`、`task.md` 及实际论文材料（PDF 需用 `pdftotext`/Python 提取或 OCR，禁止凭标题/标签脑补），将最终 `result.json` 写入 `/app/output/result.json` 并保留 `output_contract` 全部字段与 `case_id`，含 `findings`、`coverage`、`summary`、`evidence`、`status`、`uncertainties`。题面输出表中的"审查报告"对应 `findings`，"依据与边界"对应 `evidence`、`coverage.scope_note` 与 `uncertainties`，"结果状态"对应 `status` 与 `coverage`（未检查的类别不出现在 `dimensions_checked` 中，并连同原因列入 `dimensions_not_checked`）。辅助脚本 `scripts/check_citations.py`，输出校验器 `validate_output.py`。

## 输出结构（result.json 默认）

```json
{
  "case_id": "...",
  "result": {
    "findings": [{
      "id": "F1", "claim_id": "C1",
      "location": {"paragraph": 1, "sentence": 2, "char_offset": 120},
      "quote": "原文句子或片段",
      "judgement": "factual_error|partial_support|insufficient_evidence|compliance_issue|suggestion|unverifiable",
      "severity": "high|medium|low",
      "type": "factual|citation_support|method|statistics|argument|ethics",
      "revision_suggestion": "...",
      "evidence": {"source_id": "S1", "quote": "来源原文片段", "detail": "比对值/规则"},
      "support_level": "full|partial|none|undeterminable"
    }],
    "coverage": {"n_claims": 0, "n_reviewed": 0, "n_findings": 0, "dimensions_checked": [], "dimensions_not_checked": [{"dimension": "method", "reason": "未提供可核验的方法描述"}], "checks_performed": [], "scope_note": "", "support_summary": {"full": 0, "partial": 0, "none": 0, "undeterminable": 0}, "support_assessments": [{"claim_id": "C1", "support_level": "none"}]},
    "summary": "..."
  },
  "evidence": [{"material_id": "...", "supports": "..."}],
  "status": {"code": "success|partial|unable_to_determine|failed", "reason": ""},
  "uncertainties": []
}
```

## 诚实边界与异常处理

- 不编造原文、引用或来源片段；`finding.quote` 必须原样出现在输入原文中且 `char_offset` 精确对应。
- 无来源证实或来源缺少原文摘录（`quote`）时不得标 `factual_error`/`partial_support`；标 `unverifiable` 并写入 `uncertainties`。
- 不把"引用存在"当作"引用支持"；检查支持关系，并区分完整支持、部分支持、不支持与无法判定。
- 覆盖范围与未覆盖部分写清楚；不声称核验了未提供的材料。`dimensions_checked` 只列实际检查过的类别；某条 claim 的类型标签不等于检查过该类问题。
- 遇到仅摘要、扫描 PDF 无法解析、原文取不到、引文严重歧义或预印本/正式版/更正冲突时，明确标为 `unverifiable` 并在 `uncertainties` 说明原因；缺少来源材料时 `status` 为 `partial`，`n_reviewed=0` 时 `status` 为 `unable_to_determine`，不写 `success`。

## 自测

```bash
python -B -X utf8 tests/run_self_tests.py
python -B -X utf8 validate_output.py /app/output/result.json --case /input/case.json
```
