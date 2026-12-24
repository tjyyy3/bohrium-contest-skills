# challenge-1e85736f · 最新文献发现与追踪（最小可验证 Skill 包）

离线、确定性的文献增量追踪 Skill：读取订阅/时间窗/记录/上一期快照，输出本期
新增发现、版本更新、更正、撤稿与提醒（带字段级证据）、被抑制项原因及下一期快照；
支持 `output_contract` 的 dict/list/文本三种形状并原样保留字段；缺材料/受限来源/
日期精度不足等如实标 `partial` 或更弱状态，不编造。

## 文件清单

| 文件 | 作用 |
|---|---|
| `SKILL.md` | Skill 本体（frontmatter + 使用/契约/红线/自检） |
| `README.md` | 本文件：输入→输出→命令、字段、状态与限制 |
| `SUBMISSION.md` | 提交说明（好任务 / 好作品 / 好效果 三节） |
| `scripts/lit_track.py` | 主程序（纯标准库）：inspect / track / validate 三个子命令 |
| `scripts/validate_output.py` | 独立结果校验器（结构、契约字段、计数一致性、证据与状态） |
| `examples/case-example.json` | 自造公开示例输入（EXAMPLE ONLY） |
| `examples/example-result.json` | 自造示例输出（首字段 `note` 标明 EXAMPLE ONLY，非平台结果） |
| `tests/run_self_tests.py` | 本地自测：25 组（公开示例 + 24 组对抗夹具） |

## 输入（`/input/case.json`）

最小形态：

```json
{
  "case_id": "weekly-001",
  "subscription": {"topic": "sulfide solid electrolyte", "keywords": ["interface"],
                   "alerts": {"max_per_window": 5, "include_retractions": true,
                              "include_corrections": true, "include_version_updates": true}},
  "window": {"since": "2026-01-01T00:00:00+08:00", "until": "2026-02-01T00:00:00+08:00",
             "timezone": "+08:00", "inclusive_end": false},
  "previous_snapshot": {"entries": [{"key": "doi:10.1000/a.2025.001",
                                      "version": "preprint", "date": "2025-12-01"}]},
  "records": [
    {"record_id": "rec-1", "title": "…", "doi": "10.1000/x.1",
     "publication_date": "2026-01-12", "type": "journal-article", "source": "crossref"}
  ],
  "output_contract": {"notifications": "提醒", "new_findings": "新增", "next_snapshot": "快照"}
}
```

要点：
- `case_id` 必填（也接受 `task_id`/`id` 等）；缺字段/非法 JSON/顶层列表 → `input_error`，
  退出码 2，写清晰 `errors`，不抛 traceback。
- 记录可位于 `records` / `items` / `results` / `candidates` 等键下，也可来自
  `materials`（相对 `input` 目录）：JSON/JSONL/CSV 记录、快照、订阅均可读取；
  缺失/不可解析材料写入 `gaps` 并降级状态。
- 订阅也可位于 `subscriptions`/`tracking`/`profile` 等键；查询词来自 `topic`/`query`/
  `queries`/`keywords`。
- 契约键仅支持 `output_contract` / `output_fields` / `output_schema` / `result_contract`；
  dict/list/文本三种形状都支持字段提取。

## 输出（`result.json`）

- 顶层保留全部 `output_contract` 字段（绑定值或 `null`；未绑定记入
  `output_contract_unbound` 并置 `partial`）、`case_id`、`status`
  （`answered|partial|insufficient_evidence|input_error`）、`result`、`claims`、
  `uncertainties`、`sources`、`change_records`、`summary`、`gaps`、`warnings`、
  `errors`、`window`、`subscription`、`counts`。
- `result` 内：`new_findings`、`version_updates`、`retractions`、`corrections`、
  `notifications`、`suppressed`（含 reason）、`duplicates`、`late_indexed_old`、
  `missing_date`、`chains`、`next_snapshot`、`coverage`、`limitations`、`evidence` 等。
- 每条提醒/发现都带 `record_ids`、`evidence`（record_id/field/quote）、
  `matched_terms`、`matched_queries`；`delivery.sent` 恒为 `false`（离线，仅写结果）。
- 判定：窗口右开 `since <= t < until`（`inclusive_end=true` 时为右闭，date-only `until` 按当天结束判定）；带时区换算；支持常见英文月份日期；
  `YYYY-MM` 按当月首日判定并记不确定性；仅 `YYYY` 不入窗口（`date_precision_insufficient`）；
  出版日期早于窗口但 `indexed_date` 在窗口内 → `late_indexed_old`。
- 去重：默认 `dedupe=true`，DOI/arXiv/PMID/PMCID 强标识符（忽略大小写、前缀、版本后缀）优先合并；
  标题+年份相同但强标识符不同不合并，列疑似重复；预印本→正式发表及显式版本号递增（如 `v1 -> v2`）算版本更新；
  撤稿/更正目标已知时优先提醒并抑制同链正文普通提醒；传入 `alerts.dedupe=false` 可关闭跨记录合并（每条记录独立成链并记 `dedupe_disabled`）。
- 提醒规则：`max_per_window` 按 `retraction > correction > new_finding > version_update`
  排序截断，超限写入 `suppressed`（`alert_limit`）；类型可关闭（`*_disabled`）。
- `next_snapshot` 作为下一期 `previous_snapshot` 传入后，同一批记录应产生
  `new_findings=0`、`notifications=0`（幂等）。

## 命令

```bash
# 查看输入摘要（记录数、窗口、契约字段、订阅、快照条目）
python3 scripts/lit_track.py inspect --input /input/case.json

# 主流程：写 result.json（退出码 0；input_error 退出码 2）
python3 scripts/lit_track.py track --input /input/case.json --outdir /app/output

# 独立校验（--strict 把 warning 当 error；--input 用于契约字段交叉核对）
python3 scripts/validate_output.py --result /app/output/result.json --input /input/case.json --strict

# 本地自测（25 组，python -B）
python -B tests/run_self_tests.py
```

平台约定示例（Skill 安装到 `/skills/weekly-skill`，输入 `/input/case.json`）：
最终把 `track` 命令的 `--outdir` 设为 `/app/output`，确保 `/app/output/result.json`
存在且为 UTF-8 无 BOM JSON。

## 状态与诚实性

- `answered`：处理完成、契约字段全部绑定、无中/高不确定性、窗口完整、有可用记录；
- `partial`：契约字段未绑定/材料缺失或不可解析/来源受限（`access=restricted`）/
  撤稿或更正目标未知/时区缺失回退/疑似重复未合并/窗口不完整（如 `until` 缺失）/
  有中高等级不确定性；
- `insufficient_evidence`：无可用记录、无有效窗口、查询未解析出词项等；
- `input_error`：输入非法（非法 JSON、顶层非对象、缺 case_id 等），退出码 2。

## 已知限制（如实声明）

- **无平台公开案例资源**：本地只获取到 task.md/challenge.json/config.json，未取得
  官方案例与真实数据库快照；本包未在平台正式案例上运行，效果无法宣称。
  本仓库的 `examples/` 与自测全部为**自造夹具**（`EXAMPLE ONLY`）。
- 不联网检索：只能处理输入中给出的记录/材料；不主动抓取数据库；不解析 PDF 全文；
  `sources`/`coverage` 只反映输入与材料，不表示真实数据库覆盖完整性。
- 相关性匹配为离线词项/引号短语/OR 组匹配（英文词 + 中文二元组），不支持 `NOT`
  语义（会记 `query_not_unsupported` 不确定性）；不做语义向量检索。
- 版本判定基于角色/version/venue/type 字段的规则（预印本→正式发表等）；输入缺版本
  信息时不会臆造版本差异。
- 不发送邮件/消息/不写外部数据库；`delivery.sent=false`。
- `alerts.dedupe=false`（或 `rules.dedupe=false`）可关闭跨记录去重与版本链合并（每条记录独立成链并记录 `dedupe_disabled`）；仍会与 `previous_snapshot` 比对以保持增量幂等。
- `txt/md/markdown` 自由文本材料只抽取有限标识符与日期字段；若仅能取得 `YYYY`，
  记录会按 `date_precision_insufficient` 保守排除出窗。需要可靠入窗时，必须先在
  JSON/JSONL/CSV（或输入记录）中提供 `YYYY-MM-DD`、完整时间戳，或可用的 `indexed_date`。
- `validate_output.py` 是自洽校验：校验结构、契约字段与计数一致性，不替代平台评分。
