# 术语库输出契约与核验规则

本文件汇总题面 `output-requirements.md` 与 Harbor 运行时契约，取代早期碎片化旧 schema。

## 1. 七个标准交付文件（UTF-8 无 BOM，禁止 NaN/Inf）

| 文件 | 顶层键 | 核心字段与规则 |
|---|---|---|
| `terms.json` | `library_version`, `case_id`, `domain`, `updated_at`, `terms` | `term_id`, `zh`, `en`, `subfield`, `definition`, `usage_boundary`, `aliases`, `evidence_ids`, `status="collected"`, `status_reason`；可选 `sense`, `disambiguation`, `allow_homonym` |
| `pending.json` | `case_id`, `domain`, `updated_at`, `terms` | 字段同 `terms.json`，`status="pending"`，`status_reason` 须说明缺何证据/冲突；重复词可附 `duplicate_of` |
| `sources.json` | `case_id`, `sources` | `source_id`, `work_id`, `citation`, `type`, `year`, `doi`, `url`, `link`, `language`, `read_scope`, `status`, `note`, `excerpts` (`excerpt_id`, `quote`, `locator`)；同 `citation+card` 自动去重 |
| `evidence.json` | `case_id`, `evidence` | `evidence_id`, `term_id`, `term_ids`, `source_id`, `excerpt_id`, `quote`（仅逐字原文，禁放编者转述）, `locator`, `read_scope`, `support_type` (`term_usage`/`definition`/`bilingual_mapping`), `concept_note`, `grounding_status` |
| `changes.json` | `case_id`, `changes` | `change_id`, `request_id`, `term_id`, `op` (`merge`/`update`/`pend`/`add`/`promote`/`verify`/`no_change`/`note`/`review`), `field`, `before`, `after`, `reason`, `evidence_ids` |
| `run-log.json` | `case_id`, `steps`, `steps_count`, ... | `model`, `mode`, `actor`, `network_used`, `target_term_count`, `collected_count`, `pending_count`, `target_shortfall_reason`, `polysemy_homonym_pairs`, `conflicts`, `limitations`, `incomplete` |
| `summary.md` | Markdown | 汇总收录/待补证数、待补证原因分布、来源、交叉文献冲突与一词多义记录、未完成项与变更 |

## 2. Harbor `/app/output/result.json` 与动态 `output_contract`

- `/app/output/result.json` 必须包含精确匹配的 `case_id`、`status`（`answered` / `partial` / `insufficient_evidence` / `input_error`）与 `status_reason`。
- 支持动态 `output_contract`：JSON Schema（含递归 `properties` / `required` / `items` / `enum` / `additionalProperties`）、嵌套模板对象、点分路径（`metrics.collected_count`）及字段列表。
- **状态诚实校准**：所有本地可读材料均已处理且七文件审计通过时，即便存在合理 `pending` 条目、离线未抓外链或 `collected < target_term_count`（不编造凑数），状态仍应为 `answered`，不得误降级为 `partial`。仅当存在 `unread`/`access_failed`/`missing` 必读本地材料或预算截断未完成时记为 `partial`；全无可读材料时记为 `insufficient_evidence`；输入损坏时记为 `input_error`。

## 3. 术语判定、逐字核验与冲突检测

- **待补证原因码**：`missing_evidence`、`incomplete_fields`、`duplicate_expression`、`concept_mismatch`、`shorthand_unconfirmed`、`structure_unconfirmed`、`bilingual_swapped`、`bilingual_unaligned`、`unread`、`access_failed`、`no_source`。
- **同义/多义/同形词**：同义词/单复数/缩写归并在 `changes.json` 留痕并转发 `aliases` 与 `evidence_ids`；同形异义词（不同 `sense`/`disambiguation` 或不同 `subfield` 且显式消歧）在 `collected` 中分条保留并记录在 `polysemy_homonym_pairs`，不强行合并。
- **逐字引文核验**：存在本地可读来源文件时，工具校验 `quote` 在规范化空白后是否为原文逐字子串，未命中则拒绝收录并记录异常。
- **交叉文献冲突检测**：自动检测同英多译/同中多译映射冲突、多来源定量边界差异、`concept_note` 争议标注，以及 `collected` 引用 `missing`/`unread` 来源的状态冲突。
