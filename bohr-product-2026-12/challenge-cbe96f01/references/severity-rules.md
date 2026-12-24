# 判定与严重度规则

## 判定枚举

| judgement | 适用 | 证据要求 |
| --- | --- | --- |
| `factual_error` | 来源与原文/数值直接冲突 | 必须给 `evidence.source_id` + `evidence.quote` |
| `partial_support` | 引用存在且部分支持结论，但结论超出引文支持的范围 | 必须给 `evidence.source_id` + `evidence.quote` |
| `insufficient_evidence` | 引用存在但不支持结论；结论无引用/无来源支撑 | 写明缺什么（支持片段/引用） |
| `compliance_issue` | 引用不存在、已撤稿、编号/署名/格式规范问题 | 引用 ID 或规则说明 |
| `suggestion` | 改进建议，不宣称原文错误 | 说明依据 |
| `unverifiable` | 缺可核验材料，待复核 | 写明缺什么材料 |

## 支持关系四分

每条结论及其引文归入一类，记录在 finding 的 `support_level` 与 `coverage.support_assessments`：

| support_level | 含义 | 对应判定 |
| --- | --- | --- |
| `full` | 引文完整支持结论 | 不产生问题条目，计入 `support_summary.full` |
| `partial` | 引文只支持结论的一部分，结论超出引文范围 | `partial_support`（medium） |
| `none` | 引文不支持结论；或来源与结论冲突且没有来源支持 | `insufficient_evidence`（medium）、`factual_error`（high） |
| `undeterminable` | 没有引文或来源原文、来源缺少原文摘录（`quote`），或支持/部分支持与矛盾的来源并存 | `unverifiable`（low；来源相互矛盾时 medium） |

## 严重度

- `high`：影响事实正确性、引用合法性或结论成立（来源矛盾、撤稿、引用不存在）。
- `medium`：证据链不完整但结论未必错（部分支持、引用不支撑、无引用支撑）。
- `low`：改进建议、待复核条目。

## 六类映射（type）

- `factual`：事实核验（数值、事件、对象属性）。
- `citation_support`：引用是否支持结论、引用完整性。
- `method`：方法设计与报告（样本量、对照、盲法等）。
- `statistics`：统计报告（显著性、区间、效应量、多重比较）。
- `argument`：论证链（前提、推断跳跃、相关/因果混用）。
- `ethics`：学术规范（撤稿、署名、重复发表、数据可用性）。
- 版本与更正：文献标记 `erratum`/`correction`/`corrected` 时记为 `compliance_issue`（medium，`factual`），提示核对正文数值与结论是否受更正影响；预印本与正式出版版本冲突时记为 `unverifiable` 或对照原文给出差异定位。

## 覆盖与诚实

- `coverage.dimensions_checked` 只列本次实际检查过的类别（六类名称）；`checks_performed` 列出做过的底层检查。未提供全文/来源的句子在 `scope_note` 说明未逐条核验。
- claim 的 `claim_type` 标签不算检查过该类问题：脚本不审方法/统计/论证，只有输入 `dimension_reviews`（`dimension` + `note`，即 Agent 通读后的审读记录）里记录的类别才计入 `dimensions_checked`。未检查的类别连同原因写入 `dimensions_not_checked`，二者合起来恰好是六类。
- 没有来源材料时不得输出 `factual_error`，也无法判断引用是否支持结论：相关条目标 `unverifiable`，`status` 为 `partial`。
- 未发现可由材料证实的问题时，findings 可为空并在 coverage/summary 说明；不编造问题。
- 引用存在仅说明条目可查，不说明支持结论。
