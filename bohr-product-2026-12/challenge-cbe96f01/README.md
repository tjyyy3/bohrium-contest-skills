# 引用与事实核验 Skill

对论文/报告文本逐条核验引用与事实，输出**可审计的问题清单**：位置、原文、判定、严重度、类型、修改建议、证据。检查引用是否存在、是否已撤稿、引用是否支持结论、结论是否有来源支撑；每条结论的引用支持关系分为完整支持、部分支持、不支持、无法判定四类；来源与结论冲突时给 `factual_error` 并附冲突片段；缺材料标 `unverifiable` 待复核。

## 文件

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | 入口、判定口径、支持关系四分、六类覆盖与诚实边界 |
| `scripts/check_citations.py` | 确定性核验：引用存在/撤稿/来源支持、部分支持与冲突/无引用，输出 result.json |
| `validate_output.py` | 校验结构、位置与原文、判定枚举、证据完整性、支持关系统计、case_id 与覆盖一致性 |
| `references/severity-rules.md` | 判定/严重度/支持关系/六类映射规则 |
| `examples/minimal_config.json` | 合成示例：4 条 claim、3 条引用（含撤稿、缺失）、1 条矛盾来源 |
| `examples/case.json`、`examples/expected_result.json` | 示例 case 与预期输出 |
| `tests/run_self_tests.py` | 49 项自测（示例 + 对抗夹具） |

## 快速开始

```bash
python -B -X utf8 scripts/check_citations.py examples/minimal_config.json --out result.json
python -B -X utf8 validate_output.py result.json --case examples/case.json
python -B -X utf8 tests/run_self_tests.py
```

## 输入

JSON：`case_id`、`version`、`text`、`claims[]`（`id/paragraph/sentence_index/sentence/cited_refs/claim_type`）、`references[]`（`id/title/authors/year/doi/pmid/retracted`）、`sources[]`（`id/quote/claim_ids/relation=supports|partial|contradicts|background`）、可选 `dimension_reviews[]`（`dimension/note`：Agent 通读审过的问题类及其依据）。

## 输出（result.json）

- `result.findings[]`：`id / claim_id / location{paragraph,sentence,char_offset} / quote / judgement / severity / type / revision_suggestion / evidence{} / support_level`
- `result.coverage`：`n_claims / n_reviewed / n_findings / dimensions_checked / dimensions_not_checked / dimension_basis / dimension_reviews / checks_performed / scope_note / support_summary / support_assessments / n_references / n_sources / text_characters / text_version`
- 顶层 `case_id / result / evidence / status / uncertainties`

判定：`factual_error / partial_support / insufficient_evidence / compliance_issue / suggestion / unverifiable`；严重度 `high / medium / low`；类型 `factual / citation_support / method / statistics / argument / ethics`；支持关系 `full / partial / none / undeterminable`。

## 诚实边界

- 原文摘录必须来自输入；校验器对提供 `text` 的 case 检查 quote 原样存在。
- 无来源证实的结论不标 `factual_error`；缺材料标 `unverifiable` 并写入 `uncertainties`。
- 引用存在 ≠ 引用支持结论；部分支持单独标 `partial_support`，不与"不支持"混同。有来源完整支持时保持 `full`；支持与矛盾的来源并存时记为无法判定并标 `unverifiable`。
- `dimensions_checked` 只列用现有材料实际检查过的类别，以及带审读记录（`dimension_reviews`）的类别；仅凭 claim 的类型标签不算检查过，未检查的类别连同原因列在 `dimensions_not_checked`。未提供来源材料时状态为 `partial`；空 claims 时 `status=unable_to_determine`。
- 示例为合成数据，非真实文献结论。
