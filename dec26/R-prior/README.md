# 科研选题评估工具 · 使用手册

用 Python 3.10+ 标准库检查原文引证、对照研究及资源约束。研究者负责定义什么算等价，并回到原文核准。工具离线复核输入，标明最能改变判断的研究和比较维度。

## 从虚构照明案例开始

在工具目录执行下列命令。演示目录和表格须使用尚未占用的新名称。

```bash
python3 -B demo.py lighting-demo
python3 -B matrix.py lighting-demo lighting-evidence.tsv
python3 -B verify_release.py lighting-check
```

示例文献、数值、文字全部虚构，仅供演示。脚本独占创建目录，依次写入 `protocol.json`，调用 `prior.py freeze`，再写入 `records.json`、`review.json`，运行记录检查、引文核对和审计，最后把审计标准输出写入 `audit.json`。

## 虚构照明数据的真实结果摘要

协议主张：图书馆阅览区同时采用存在感应控制与日光联动调光，可使照明能耗降低至少30%。三条轴：存在感应控制、日光联动调光、照明节能≥30%。

运行结果（摘要）：

- 记录 5 条；筛选计数 `include 3`、`exclude 1`、`pending 0`、`duplicate 1`；引文 8/8 逐字匹配。
- `check`：`ok=true`，`exact_duplicate_groups=[["R1","R3"]]`。
- 轴覆盖：存在感应控制 → R1、R4；日光联动调光 → R2、R4；照明节能≥30% → R1、R2。
- 朴素规则“每轴都有人覆盖即算同一前人覆盖”为真；逐条判断 `single=[]`、`verdict="distributed"`：没有单篇全覆盖，各轴等价判读分散在多篇记录中。
- 可行性 `blocked`：现场测量周期 `short`（需6周，可用4周）；照度计 `ok`（需2台，可用2台）；分项电表数据 `unknown`（需求单位“天”与协议“月”不一致，不做换算）。
- 无未知格、无待核记录；`warnings` 为空。

## 先完成研究问题拆解，再写协议

冻结前把模糊设想改写为研究对象、关键变量、比较基线、预期结论和可证伪条件，并落进 `claim`、`scope`、`axes`、`include`、`exclude`。不能用省略号占位示例当模板。`scope` 限定适用材料范围，`stop` 写明停止条件；`axes` 是把主张拆成可逐条判定的维度；`include`/`exclude` 写场景与数据条件；`queries` 登记检索式。

## 文件格式、受支持字段与约束

在真实的本地工作目录操作，使用普通 UTF-8 文件。协议可有 UTF-8 BOM。请保留原始 ID 的字符串或整数类型，禁用布尔值、重复键、NaN 和 Infinity。优先使用不经过链接的绝对路径。

**`protocol.json`**（对象）：必填非空文本 `claim`、`scope`、`stop`；必填非空字符串数组 `axes`、`queries`、`include`、`exclude`，各自去首尾空白并忽略大小写后不得重复；可选 `resources` 数组，每项对象 `{name, unit, available}`，`name`、`unit` 为非空文本且 `name` 不重复，`available` 为非负数或 `null`。`freeze` 与 `audit` 均按此校验。

**`records.json`**：顶层 `{"records":[...]}`。每条对象含 `id`、`source`、`locator`、`text`，可选 `study`。`id` 为非空字符串或整数（布尔不算整数）；`source`、`locator` 为非空字符串；`text` 为字符串（允许空，`check` 报出）；`study` 若出现须为字符串，`judge` 只用非空字符串作为研究分组，空字符串或缺省时留一敏感性分析按单条记录归组。

**`review.json`**（对象）：`quotes`、`screen`、可选 `needs`。

- `quotes`：每项 `{id, record, quote, start?}`。`id` 为不重复的非空字符串；`record` 须匹配已有记录且类型一致；`quote` 为非空字符串。未给 `start` 时必须在目标记录 `text` 中**唯一**逐字命中（不唯一或不存在均失败）；给了 `start` 时只要求该非负整数位置满足 `text.startswith(quote, start)`，**脚本不检查全文是否还有其他出现**。`start` 是字符位置，不能用来掩盖引文不在原文的事实。校验通过产生 `start`、`end`、`ok`。
- `screen`：每条记录恰好一次，`id` 类型须与记录一致，`status` 取 `include`、`exclude`、`pending`、`duplicate`，`reason` 为非空文本。仅 `duplicate` 可带 `of`：必须指向另一条已存在记录，不能指向自身；禁止形成重复链或环（目标本身不得是 `duplicate`）；目标文本不同的版本冲突记入 `warnings` 并按影响处理。只有 `include` 可带 `cells`，其他状态不得带非空 `cells`。
- `cells`：必须覆盖协议全部 `axes` 且无多余轴。每轴 `{value, why, refs}`；`value` 为 `=`、`-`、`?`；`why` 非空；`refs` 为已校验且属于本记录的引文 ID 列表，`=`、`-` 至少一条，`?` 可空。
- `needs`：可选数组，每项 `{name, unit, required, basis}`；`name` 不重复，`unit`、`basis` 非空，`required` 为非负数或 `null`。

**`protocol.lock.json`**（由 `freeze` 写入）：`sha256`、`bytes`、`protocol`（协议解析副本）、`utc`。它是就地保存的哈希与复本，不是时序证明：`utc` 只是当时时钟记录。锁已存在则失败，不覆盖；`protocol.lock.json` 路径若为符号链接或非普通文件亦失败。`audit` 比对 `sha256`、`bytes` 与协议内容，任一变化即报错，此时应保留原审核、记录变更并在新目录重开，不修改旧目录。

## 完整 CLI 与状态

```text
python demo.py NEW
python prior.py freeze WORK
python prior.py audit WORK
python records.py check INPUT.json
python records.py find INPUT.json QUERY
python records.py quote INPUT.json QUOTES.json
```

`demo.py` 要求 `NEW` 为非空、无首尾空白、不含 NUL 的新目录名，失败即非零退出。

`prior.py` 参数或目录不合法、路径含链接、协议/字段不合法、锁缺失或不一致、记录与筛选不符、引文失败时，向标准错误打印 `prior.py: 原因` 并以非零退出。`freeze` 打印不含 `protocol` 的锁信息；`audit` **只向标准输出打印** `{"protocol_sha256","evaluation"}`，不自动写 `audit.json`；要保存须显式重定向，如 `python prior.py audit WORK > audit.json`。

`records.py`：用法错误返回 2；`check` 在存在重复 ID 或空文本时返回 1，否则 0；`find` 在查询串去空白后为空时返回 2，其余返回 0；`quote` 在任一引文失败、重复引文 ID 或记录重复 ID 时返回 1，否则 0。契约错误（JSON 非法、字段缺失、命令参数不符）返回 2，错误写标准错误。三个子命令均只读，不写入文件。

- `check`：输出 `record_count`、`duplicate_ids`、`empty_text_ids`、`exact_duplicate_groups`、`study_groups`、`ok`。
- `find` 针对每条记录只报首个逐字子串。某条没有逐字命中时才在该条中忽略大小写和空白查找，标为 `approx`。`start/end` 指向录入正文按 Unicode 字符计算的半开区间。显示的原句仍须通过 quote 核实。
- `quote`：对 `QUOTES.json` 的 `quotes` 数组调用校验，输出含 `duplicate_ids`、`empty_text_ids`、`exact_duplicate_groups`、`study_groups`、`quotes`、`duplicate_quotes`。

## 审计结果字段

`evaluation` 含：

- `claim`、`axes`、`scope`、`global_novelty_claimed: false`；`counts` 为四种筛选状态计数。
- `screening`：每条筛选的 `id`、`status`、`reason`，重复项含 `of`；`cells` 不在此处。
- `evidence`：每条引文的 `id`、`record`、`source`、`locator`、`start`、`end`、`quote`。
- `readings`：逐记录逐轴的 `value`、`why`、`refs`、`record`、`axis`；判读不是证据。
- `comparison`：纳入记录的 `cells`、等价/不同/未知轴、来源、定位、`study`。`study` 是研究分组标识，多条记录可同组。
- `closest`；`axis_coverage`、`uncovered_axes`；`single`、`distributed`、`verdict`、`verdict_note`。
- `verdict` 可能为 `single`（至少一条全轴等价）、`distributed`（所有轴分别有等价证据但无单条全覆盖）、`bounded_gap`（至少一轴在当前界限内仍未覆盖）或 `unresolved`（无可比较记录，或待核及未知信息仍可能补齐缺口）。将未知格假设为等价后仍有空白且没有待核时，才报告有界空白。
- `uncertainty`：`unknown_cells`、`pending_records`、`single_coverage_possible`。
- `sensitivity`：`leave_one_study_out` 按研究分组（缺 `study` 按单条记录）逐组移除后重算并标出是否改变结论；`single_cell_to_unknown` 将每个非 `?` 格改为 `?` 后检查结论是否翻转。
- `feasibility`：`status`、`items`、`unused_resources`、`rule`。逐项比较，仅同单位用 `available - required`；资源未声明、单位不一致或两侧任一为 `null` 均为 `unknown`，不换算、不平均、不补偿；任一 `short` 为 `blocked`；否则有 `unknown` 或 `needs` 为空为 `unknown`；全部满足为 `feasible`。
- `warnings` 包含版本冲突、完全相同文本仍多次计数或空文本。不同文本被编码为重复时，冲突会作为待核因素。其他警告也都需人工复核。

## 失败、材料缺失与不确定性的处理

脚本层面的退出码和错误原样保留；面向案例汇总时，应保留输入标识、来源定位、已完成与未完成部分：

- `material_missing`：所需输入文件或字段缺失。保留 `case_id`、状态、缺失项、已完成部分；`prior.py` 会在标准错误给出具体原因，原样记录。
- `cannot_determine`：材料存在但不足以判断，如未知格、待核记录、`unknown` 的可行性、无法解析的本地文件。保留 `case_id`、状态、对应 `uncertainty` 与 `warnings`，说明缺什么才能判定。
- `run_failed`：脚本以非零退出。保留 `case_id`、状态、命令、退出码与标准错误原文、已完成部分；不补写审计结论，不把运行失败当作“无人研究”或“空白”。

无法读取记录或 PDF 不等于无人研究；`bounded_gap` 也只是本次冻结协议下已筛选记录中的有界空白，不是全局结论。

## 工作目录结构

```text
WORK/
  protocol.json        冻结前的协议原文
  protocol.lock.json   sha256、字节数、协议副本、UTC
  records.json         输入记录
  review.json          引文、筛选、可选需求
  audit.json           仅在显式保存时存在；audit 本身只打印
```

## 方法与局限

每个工作目录对应一条待评估主张。该工具无法自动检索外部数据库、解析 PDF 或判断一段原文在语义上是否足以支撑主张。核验范围限于录入材料，不能推断全球研究空白。保留原始单位和分母，只有来源清楚、量纲一致的量才可直接比较。
## 导出与复查

`python3 -B matrix.py WORK NEW.tsv` 会重新核对已冻结的协议和判读，然后独占创建 UTF-8 表格。程序读回表格确认每一列都相符。`record_json` 将 ID 的原始类型编码在单元格中。纳入资料按比较轴和引用展开，排除、待核、重复项仍保留筛选理由。每条引文的起止位置仅针对该条记录的原文。对于以疑似公式前缀开始的值，表格增加前导单引号，核验时以原始 JSON 为准。

`python3 -B verify_release.py NEW` 在新目录内运行 34 项本地自检，涵盖协议变更、同一主张的覆盖与未知、错绑引文、重叠字符串、ID 类型、资源短缺和矩阵只读回放。

### 可复用的最小输入

下列三段来自虚构演示。只选一个纳入项演示结构，在用于实际研究时要给全部输入记录作出筛选决定。先保存第一段到新工作目录的 `protocol.json` 并冻结，再分别保存第二、三段为 `records.json` 和 `review.json`。完整五项请运行 `demo.py`。

protocol.json

```json
{
  "claim": "（虚构示例）图书馆阅览区照明同时采用存在感应控制与日光联动调光，可使照明能耗降低至少30%。",
  "scope": "仅限本目录 records.json 中虚构的图书馆阅览区 LED 照明改造记录。",
  "stop": "检索式全部执行、全部记录筛选完毕即停止，不追加检索。",
  "axes": [
    "存在感应控制",
    "日光联动调光",
    "照明节能≥30%"
  ],
  "queries": [
    "图书馆 照明 存在感应",
    "图书馆 照明 日光 调光",
    "阅览区 照明 能耗"
  ],
  "include": [
    "场景为图书馆阅览区",
    "报告照明控制方式与能耗变化"
  ],
  "exclude": [
    "非图书馆场景",
    "无能耗数据"
  ],
  "resources": [
    {
      "name": "现场测量周期",
      "unit": "周",
      "available": 4
    },
    {
      "name": "照度计",
      "unit": "台",
      "available": 2
    },
    {
      "name": "分项电表数据",
      "unit": "月",
      "available": 3
    }
  ]
}
```

records.json

```json
{
  "records": [
    {
      "id": "R1",
      "source": "虚构文献A：某市图书馆照明改造报告",
      "locator": "第3节 表2",
      "text": "阅览区改为人体存在感应控制，无人15分钟后关灯。夜间开放时段照明用电下降34%。本项目未接入日光传感器。",
      "study": "S1"
    }
  ]
}
```

review.json

```json
{
  "quotes": [
    {
      "id": "q1",
      "record": "R1",
      "quote": "人体存在感应控制"
    },
    {
      "id": "q2",
      "record": "R1",
      "quote": "未接入日光传感器"
    },
    {
      "id": "q3",
      "record": "R1",
      "quote": "照明用电下降34%"
    }
  ],
  "screen": [
    {
      "id": "R1",
      "status": "include",
      "reason": "图书馆阅览区，有能耗数据",
      "cells": {
        "存在感应控制": {
          "value": "=",
          "why": "明确使用存在感应控制",
          "refs": [
            "q1"
          ]
        },
        "日光联动调光": {
          "value": "-",
          "why": "原文写明未接日光传感器",
          "refs": [
            "q2"
          ]
        },
        "照明节能≥30%": {
          "value": "=",
          "why": "下降34%，达到30%",
          "refs": [
            "q3"
          ]
        }
      }
    }
  ],
  "needs": [
    {
      "name": "现场测量周期",
      "unit": "周",
      "required": 6,
      "basis": "开学期与假期各测3周"
    },
    {
      "name": "照度计",
      "unit": "台",
      "required": 2,
      "basis": "两个阅览区各1台"
    },
    {
      "name": "分项电表数据",
      "unit": "天",
      "required": 60,
      "basis": "改造前后各30天"
    }
  ]
}
```

此单条演示核对得到 `bounded_gap` 和 `blocked`。它与完整五项演示的材料范围不同。
