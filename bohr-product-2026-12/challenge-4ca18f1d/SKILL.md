---
name: bilingual-terminology-library
description: 为专业领域建立并维护可核验的中英双语术语库：读取 /input/ 任务清单、来源卡片与既有词库，摘录逐字原文引文与定位，处理同义归并与同形异义消歧，检测交叉文献冲突，输出七个可追溯文件与动态适配 output_contract 的 /app/output/result.json。
---

# 专业领域中英术语库建设（Bilingual Terminology Library）

本 Skill 用于在离线或受控材料条件下建立、评审与维护专业领域中英双语术语库。脚本负责清单盘点、逐字引文核验、双语对齐检查、同义/多义消歧、冲突检测与契约校验；**所有定义、中文译名、使用边界与变更判断必须来自你实际读过的 `/input/` 材料**，严禁凭常识补写并充当原文证据。

> **Harbor 运行路径约定**：本 Skill 挂载于 `/skills/weekly-skill`，工作目录为 `/app/work`，输入位于 `/input/`，交付落盘至 `/app/output/`。所有命令均使用 `/skills/weekly-skill/scripts/...` 绝对路径，与当前 CWD 无关（本地独立测试时将 `/skills/weekly-skill` 替换为包根目录）。执行预算：64 轮 / 900 秒。

## 必须遵守的硬规则

1. **只依据实际读过的材料**：缺失（`missing`）、本轮未读（`unread`）或打不开（`access_failed`）的材料，绝不虚构引文、页码、DOI 或定义。
2. **逐字引文与定位**：`evidence.json` 的 `quote` 必须是来源文件中的逐字短摘录（建议 ≤300 字符），编者转述只写 `concept_note`。若本地可读来源文件中找不到对应逐字引文，脚本会拒绝该条证据。
3. **不凑数、不夸大收录状态**：低于 `target_term_count` 允许如实说明原因；未核实条目放入 `pending.json` 并给出 `status_reason`；`collected` 仅表示整理者收录，不等于学术终审通过。
4. **同义归并 vs 同形异义**：同义词/单复数/缩写归并须写入 `changes.json` 并转发 `aliases` 与 `evidence_ids`；不同子方向或不同义项的同形词（填写 `sense` / `disambiguation` / `allow_homonym`）分条保留，不强行合并。
5. **诚实状态校准**：本地可读材料全部处理完毕且审计通过时，即便存在合理的 `pending` 条目或低于 `target_term_count`，`/app/output/result.json` 的 `status` 也应为 `answered`；仅在本地材料确实 `unread`/`missing` 或预算截断未完成时记为 `partial`，全无可读材料记为 `insufficient_evidence`，输入损坏记为 `input_error`。

## 强制两步核心工作流（Mandatory 2-Command Workflow）

### 命令 1 — 输入盘点、契约解析与工作区骨架生成（第一步必跑）

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py intake \
  --input-dir /input --work /app/work --out /app/output
```

该命令自动完成：
- 发现 `/input/case.json`、`/input/input.json`、`/input/task.md` 及嵌套 `cases/C0X/input.json`，计算 `/input/` 下全部文件 SHA-256。
- 解析 `case_id`、`mode`（`build` / `audit` / `maintain`）、`domain`、`subfield`、`scope`、`target_term_count` 与动态 `output_contract`。
- 输出 `/app/work/intake_manifest.json`、`/app/work/plan.json` 与预填好已读来源/旧库引用的 `/app/work/worksheet_skeleton.json`。
- 若 `/app/output/result.json` 尚不存在，写入诚实的初始 `partial`（或 `insufficient_evidence`/`input_error`）脚手架。

### 中间步骤 — 逐份精读材料并编写 `/app/work/worksheet.json`

对照 `/app/work/intake_manifest.json` 打开每一份实际存在的来源卡片、文献片段、旧表或变更请求，基于 `/app/work/worksheet_skeleton.json` 生成 `/app/work/worksheet.json`（完整字段契约见 `/skills/weekly-skill/references/contract-and-rules.md`）：

- **`sources`**：`id`/`source_id`、`work_id`、`citation`、`type`、`year`、`doi`/`url`、`card`（相对 `/input/` 的本地路径，供逐字核验）、`read_scope`（如 `全文`/`摘要`/`第2节`）、`status`（`read`/`partial`/`missing`/`unread`/`access_failed`）。同 `citation + card` 自动去重不重复计数。
- **`evidence`**：`id`/`evidence_id`、`source_id`、`quote`（**逐字原文**）、`locator`（页码/章节/图表行号）、`read_scope`、`support_type`（`term_usage`/`definition`/`bilingual_mapping`）、`concept_note`（编者转述）。
- **`terms`**（`build`/`audit` 模式）：`id`/`term_id`、`en`、`zh`、`subfield`、`definition`、`usage_boundary`、`aliases`、`evidence_ids`；若为同形异义词，填写 `sense` 与 `disambiguation`；若待补证，填写 `status_hint: "pending"` 与 `status_reason`。
- **`operations`**（`maintain` 模式 / C03 变更请求）：

| `op` | 关键参数 | 行为 |
|---|---|---|
| `merge` | `id`, `into`, `reason` | 将被并词条并入 `into`，追加 `aliases` 与 `evidence_ids`，旧 ID 留痕至 `changes.json` |
| `update` | `id`, `field`, `new`, `reason` | 更新 `en`/`zh`/`subfield`/`definition`/`usage_boundary`/`aliases`/`evidence_ids`/`note` 并记前后值 |
| `pend` | `id`, `reason` | 从 `collected` 转入 `pending`，计算真实缺失字段并保留证据回链 |
| `promote` | `id`, `reason`, 可选 `updates` | 补齐字段与证据后将 `pending` 词条晋升为 `collected` |
| `add` | `term`, `reason` | 按收录与去重规则新增词条（自动分配不冲突 ID） |
| `verify` / `no_change` / `note` / `review` | `id`, `reason`, `result` | 记录“已核对无需改动”或复核结论，不静默跳过请求 |

- **`run_log`**：如实记录 `model`、`mode`、`actor`、`network_used`、`steps`、`tools`、`limitations`、`incomplete` 与 `condition`。

### 常见案例模式与待补证原因码

| 模式 | 典型输入 | `harbor_runner.py` 处理方式 |
|---|---|---|
| `build`（如 C02） | 领域范围、`target_term_count`、来源卡片 | 从原文抽取中英术语与逐字引文，运行 `assemble` |
| `audit`（如 C01） | 旧术语表、旧证据、来源卡片 | 逐条核查旧表可回查性与中英边界，修订并分流 `pending` |
| `maintain`（如 C03） | 旧表、原证据、`change-requests.json` | 通过 `operations` 执行 `merge`/`update`/`pend`/`promote`/`add`/`verify`/`no_change`，留痕至 `changes.json` |

`pending` 原因码（推荐标准化前缀，亦支持中文说明）：

| 原因码 | 含义 |
|---|---|
| `missing_evidence` | 无任何可核验逐字引文与定位 |
| `incomplete_fields` | 缺 `en`/`zh`/`subfield`/`definition`/`usage_boundary` 或含占位词 |
| `duplicate_expression` | 与已收录词条（含单复数/别名）重复且未声明异义 |
| `bilingual_swapped` / `bilingual_unaligned` | 中英字段互换或未给出有效中文译名 |
| `concept_mismatch` / `shorthand_unconfirmed` / `structure_unconfirmed` | 原文概念不一致、缩写或词形未确认 |
| `unread` / `access_failed` / `no_source` | 材料未读、无法访问或找不到对应来源 |

### 命令 2 — 组装/维护七件套、写入 `/app/output/result.json` 与契约终验（交付前必跑）

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py finalize \
  --input-dir /input --worksheet /app/work/worksheet.json --out /app/output
```

该命令自动完成：
- 按 `mode`/输入自动调用 `terminology_tool.py` 的 `assemble` 或 `maintain`（带 `--source-root` 逐字核验）。
- 执行双语 ZH/EN 对齐检查、同义/多义消歧、逐字来源核验、交叉文献一致性冲突检测与双向索引回填。
- 输出七个 UTF-8 无 BOM 文件（`terms.json`、`pending.json`、`sources.json`、`evidence.json`、`changes.json`、`run-log.json`、`summary.md`），若输入声明了相对 `output_directory` 则同步镜像至对应子目录。
- 诚实校准 `status` 与 `status_reason`，生成满足动态 `output_contract`（支持 JSON Schema `properties`/`required` 与嵌套键，零 `NaN`/`Inf`）的 `/app/output/result.json`。
- 运行完整校验并在退出码为 `0` 时确认交付就绪；若对 `/app/output/result.json` 做过手工补充，须再执行 `verify` 复检：

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py verify \
  --input-dir /input --out /app/output
```

## 交叉文献冲突与异常应对

| 情形 | 工具/Agent 处理方式 |
|---|---|
| 同一英文对应不同中文译名，或同中文对应不同英文 | `conflicts` 检出 `bilingual_mapping_conflict`，在 `summary.md` 与 `uncertainties` 并列呈现来源差异，不强行覆盖 |
| 多篇文献对同一术语的定量阈值或适用边界不一致 | `conflicts` 检出 `cross_source_boundary_conflict`，保留各方出处与逐字引文，在 `usage_boundary` 注明分歧 |
| 中英文段互换（`en` 含中文、`zh` 无中文）或未翻译 | 自动转入 `pending`（`bilingual_swapped` / `bilingual_unaligned`），阻止错位词条污染 `terms.json` |
| 逐字引文与本地来源卡片原文不一致 | `validate_evidence` 丢弃未核实引文并写入 `issues`，阻止编造或改写引文进入正式表 |
| `collected` 词条引用了 `missing`/`unread` 来源 | `audit` 报错并记为 `source_status_conflict`，确保可信度边界不被破坏 |
| 数量不足 `target_term_count` 但材料已全读完 | 诚实记录 `target_shortfall_reason`，保持 `status="answered"`，绝不凑数 |

## 交付前核对清单

- [ ] `harbor_runner.py finalize`（或 `verify`）退出码为 `0`，`verification.valid=true`。
- [ ] `/app/output/result.json` 含精确 `case_id`、诚实校准的 `status`/`status_reason`，满足全部动态 `output_contract` 顶层及嵌套字段，且无 `NaN`/`Inf`/`null` 违规。
- [ ] `/app/output/` 下七个文件齐备且 UTF-8 无 BOM；`evidence.json` 无悬空 `source_id` 或单向断裂的 `term_ids` 回链。
- [ ] `terms.json` 每条均具备 `term_id`/`zh`/`en`/`subfield`/`definition`/`usage_boundary`/`aliases`/`evidence_ids`/`status="collected"`/`status_reason`。
- [ ] `pending.json` 每条均给出明确 `status_reason`；`changes.json` 覆盖所有改动与 `verify`/`no_change` 结论。
- [ ] `run-log.json` 如实记录 `steps`、`limitations`、`incomplete` 与 `conflicts`，不将整理者收录夸大为学术终审通过。

## 独立 CLI 与配套文件

- 本地独立批处理或导出 CSV 可直接调用 `/skills/weekly-skill/scripts/terminology_tool.py`（子命令：`plan` / `assemble` / `maintain` / `audit` / `export-csv`）。
- `/skills/weekly-skill/references/contract-and-rules.md`：七文件字段契约、Harbor `result.json`、原因码与冲突检测细则。
- `/skills/weekly-skill/examples/`：`demo_worksheet.json`（合成示例）与 `public_task_input.json`（公开种子任务入口）。
- `/skills/weekly-skill/library/`：离线种子术语库交付物（7 个标准文件，无编造引文）。
- `/skills/weekly-skill/tests/run_selftest.py`：离线单元测试与对抗回归测试套件。
