---
name: lit-track-weekly
description: 最新文献发现与追踪。按订阅主题与时间窗筛查新增文献、版本更新、更正与撤稿，合并跨来源记录、衔接上一期快照、给出可核验的提醒与缺口；离线可运行，不编造全文、引用或已发送状态。适用于「找到本周新发表的相关论文」「追踪某主题新版本/撤稿」「对已有清单增量去重并续接快照」等任务。
---

# 最新文献发现与追踪（Lit Track Weekly）

本 Skill 面向「最新文献发现与追踪」型任务：给定订阅/主题、时间窗、带标识符的记录
（可能来自多个索引）以及上一期快照，输出本期**新增发现、版本更新、更正、撤稿**与
**可直接查看的证据**，并写出下一期可复用的快照。

## 何时使用

- 需要从一批检索结果中判断「哪些是本期新发现、哪些只是重复记录、哪些是旧文新入库」；
- 需要识别预印本→正式发表等版本更新、更正与撤稿，并避免重复提醒；
- 需要把结果写入下一期快照，使下一轮只提醒真正的新变化；
- 需要一份**可核验**的提醒列表（每条带 record_id / 字段证据），而不是模糊摘要。

## 运行环境与入口

- 离线、确定性，仅用 Python 标准库（Python ≥ 3.8）；不联网、不调用外部 API。
- 平台的典型约定：Skill 安装到 `/skills/weekly-skill`，输入在 `/input/case.json`
  （同目录可能还有 task.md），输出写到 `/app/output/result.json`。
- 脚本目录：`scripts/lit_track.py`。三条常用命令（输出目录按平台约定替换）：

```bash
# 1) 先看输入结构与覆盖缺口（不写业务结果）
python3 scripts/lit_track.py inspect --input /input/case.json

# 2) 正式处理（默认同时做全部契约字段绑定与自检；可加 --quiet 减少标准输出）
python3 scripts/lit_track.py track --input /input/case.json --outdir /app/output

# 3) 独立校验结果（strict 把 warning 当 error；可与输入交叉核对）
python3 scripts/validate_output.py --result /app/output/result.json --input /input/case.json --strict
```

- 若平台要求结果放在 `/app/output/result.json` 且只允许一个 JSON 文件：直接使用
  `track --input /input/case.json --outdir /app/output` 生成的 `result.json`。
- 生成的 `result.json` 若含 `note`，请不要删除；**最终提交给用户时以 result.json 为准**。

## 必须遵守的输出契约

1. **保留全部 `output_contract` 字段**。输入可能在 `output_contract`（或
   `output_fields` / `output_schema` / `result_contract` 键）中给出
   契约，形状可能是：
   - dict：`{"field": "说明", ...}`；
   - list：`["field1", "field2", ...]`；
   - 文本：在自然语言中列出字段名（含下划线或驼峰）。
   脚本会提取字段并**原样输出**在 `result.json` 顶层：
   - 能由本工具语义绑定的字段，填入真实计算结果（见下表）；
   - 无法绑定的字段，输出 `null`，并写入 `output_contract_unbound` / `uncertainties`，
     状态降为 `partial`。**绝不**编造字段值，也**绝不**静默省略字段。
2. **保留 `case_id`**（与输入一致；输入缺失或非法时 `case_id` 为 `null` 并在 `errors` 说明）。
3. **诚实状态** `status` ∈ {`answered`, `partial`, `insufficient_evidence`, `input_error`}：
   - `input_error`：输入无法解析/缺少 case_id 等（退出码 2，写 `errors`）；
   - `answered`：处理完成、无重要缺口（仍可能带 low 级不确定性与限制）；
   - `partial`：有中/高等级不确定性、存在未绑定契约字段、材料缺失/受限、窗口不完整等；
   - `insufficient_evidence`：没有可用记录/无有效窗口/查询词为空等，无法给出实质结论。
4. **证据与出处**：每条 `new_findings` / `version_updates` / `retractions` / `corrections`
   都要带 `record_ids`、`evidence`（至少包含 `record_id`、`field`、`quote` 的字段级证据）、
   `matched_terms`/`matched_queries`；`sources` 记录材料路径/来源与字段来源。
5. **不编造**：没有全文就说没有全文；无法判定年份/日期精度就标精度不足；不写「已发送邮件/
   已推送到频道」——离线演练一律 `delivery.sent = false`。
6. **续接快照**：把 `result.next_snapshot` 作为下一期 `previous_snapshot` 传入即可做到
   「已提醒过的不重复提醒」；下一次运行同一批记录应得到 `new_findings=0`
   且 `notifications=0`（幂等）。
7. **时间窗语义**：`since <= t < until`（`until` 右开；若输入显式 `inclusive_end=true`
   则右闭，且 date-only 的 `until` 按当天结束判定）。带时区的日期先换算到窗口时区；支持常见英文月份日期（如 `15 Jan 2026`、`Jan 2026`）；仅有 `YYYY-MM` 的记录按当月首日判定并写明
   不确定性；仅有 `YYYY` 的记录不作为可判定日期，进入 `date_precision_insufficient`；
   `publication_date` 早于窗口但 `indexed_date`/首次上线在窗口内的旧文归为
   `late_indexed_old`，不当作新发现。
   `txt/md/markdown` 自由文本若只能抽到 `YYYY`，会保守记为 `date_precision_insufficient`
   并不纳入窗口；需要可靠入窗时，必须先在 JSON/JSONL/CSV 或输入记录中提供
   `YYYY-MM-DD`、完整时间戳，或可用的 `indexed_date`。
8. **去重与版本链**：
   - 强标识符（DOI/arXiv/PMID/PMCID，忽略大小写、前缀、版本后缀）优先合并；
   - 仅标题+年份相同但强标识符不同的记录**不合并**，保留为疑似重复并写入
     `gaps`/`uncertainties` 待人工核对；
   - 快照中已有的链再次出现不提醒；但预印本→正式发表等**角色进展**，或显式版本号递增
     （如 arXiv `v1 -> v2`）可作为 `version_update` 提醒（受 `alerts.include_version_updates` 和上限约束）；
   - 撤稿/更正记录在其目标已知时优先提醒，并抑制同链正文的普通提醒。
9. **提醒规则**：支持 `max_per_window`（按优先级 `retraction > correction >
   new_finding > version_update`，同级按日期新→旧、链标识排序）、
   `include_retractions` / `include_corrections` / `include_version_updates`；
   被关闭或超限的候选写入 `result.suppressed`，并写明原因
   （`alert_limit`、`retraction_disabled`、`correction_disabled`、`version_update_disabled` 等）。
   `alerts.dedupe=false`（或 `rules.dedupe=false`）时，关闭跨记录去重与版本链合并
   （每条可用记录独立成链并在 `uncertainties` 记 `dedupe_disabled`）；默认 `dedupe=true`。
10. **无法完成的输入**：不要猜测。输入 JSON 非法/顶层不是对象/缺少 `case_id` 时，
    按 `input_error` 输出清晰错误（退出码 2，不抛 traceback）；读取失败的材料写入
    `gaps` 的 `material_missing` / `material_unreadable` / `material_unparsed` 等，
    并在 `status` 中体现。

## 字段绑定速查（契约字段名 → 实际来源）

| 契约字段名 / 别名 | 绑定到 | 说明 |
|---|---|---|
| `notifications` / `reminders` / `alerts` | `result.notifications` | 本期提醒列表（已按规则过滤与排序） |
| `new_findings` / `new_items` / `added` / `new_records` | `result.new_findings` | 本期新发现 |
| `version_updates` / `updates` / `updated` | `result.version_updates` | 版本更新（预印本→正式发表等） |
| `retractions` | `result.retractions` | 撤稿提醒 |
| `corrections` | `result.corrections` | 更正/勘误提醒 |
| `duplicates` | `result.duplicates` | 重复记录 |
| `suppressed` | `result.suppressed` | 被抑制项与原因 |
| `late_indexed_old` | `result.late_indexed_old` | 延迟入库旧文 |
| `missing_date` | `result.missing_date` | 缺日期记录 |
| `next_snapshot` / `snapshot` | `result.next_snapshot` | 下一期快照 |
| `chains` | `result.chains` | 版本链 |
| `coverage` | `result.coverage` | 覆盖/受限来源摘要 |
| `window` / `subscription` / `counts` / `queries` / `evidence` / `limitations` | `result` 中对应键 | 结构与统计信息 |

- 若契约字段名本身就是 `result` 中的键（含大小写匹配），直接绑定对应值。
- 契约里出现**上表之外**的字段名时，该字段输出 `null`（不删字段），
  把名字记入 `output_contract_unbound`，状态置为 `partial`，并在
  `result.limitations` 中说明；**绝不**用假数值填充。

## 输出结构（`result.json` 顶层）

```json
{
  "case_id": "...",
  "status": "answered | partial | insufficient_evidence | input_error",
  "result": {
    "subscription": {}, "window": {}, "queries": [], "coverage": {},
    "new_findings": [], "version_updates": [], "retractions": [],
    "corrections": [], "notifications": [], "suppressed": [],
    "duplicates": [], "late_indexed_old": [], "missing_date": [],
    "chains": [], "next_snapshot": {}, "counts": {},
    "limitations": [], "evidence": []
  },
  "claims": [...], "uncertainties": [...], "sources": [...],
  "change_records": [...], "summary": {...}, "gaps": [...],
  "warnings": [...], "errors": [...], "window": {...},
  "subscription": {...}, "counts": {...},
  "output_contract_shape": "dict|list|text|none",
  "output_contract_fields": [...],
  "output_contract_unbound": [...],
  "generated_by": "...",
  "<每个契约字段>": ...
}
```

- 顶层同时平铺每个契约字段（值如上表绑定或 `null`）；`validate_output.py` 会检查
  平铺值、`result.*` 与 `counts` 三者一致。
- `delivery.sent` 恒为 `false`（离线只写本地结果）。

## 自检与示例

```bash
python -B tests/run_self_tests.py
```

- 25 组用例：公开自造示例 + 24 组对抗夹具（时区边界、右开/右闭区间、英文月份日期、
  缺失日期/年精度、延迟入库旧文、重复/冲突标识符、dedupe=false 开关、版本号 v1→v2 递增与
  同链抑制、撤稿目标未知、上限与类型开关、快照幂等、契约三种形状与 camelCase/大小写绑定、
  非法 JSON/列表/缺 case_id、受限来源、材料 JSONL/JSON/CSV/文本快照、record_id 重复、
  校验器篡改与重复 chain_id）。
- `examples/case-example.json` 与 `examples/example-result.json` 是**自造示例**
  （输出含 `note: EXAMPLE ONLY`），不是平台正式案例，也不代表真实数据库覆盖。
- 没有公开正式案例材料时，不要声称在平台案例上取得了真实效果；如实说明缺口。

## 红线

- 不编造论文标题、DOI、发表时间、全文内容、引用或检索结果；
- 不声称联网检索/已发送提醒/已写入数据库（本 Skill 离线、只写结果文件）；
- 不解读未提供的任务附件；材料缺失时输出缺口与 `partial`，不猜测；
- 不把同名不同 DOI 记录强行合并；不把旧文新入库当成本期新发表；
- 时间窗、去重、版本与撤稿判断均以输入字段为证据，并在输出中留痕。
