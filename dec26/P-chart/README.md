# P-chart · 科研图表读数与原表核对

**拿到一张论文图和几张表，怎样回答某个条件下是多少、差异能否成立，并让同事找到同一格或同一点？** P-chart 让 Agent 负责理解问题、核对图注和解释边界。本地脚本处理逐格保真、像素标定、定位和引用检查。照片和结构示意图也能使用，按实际内容给定性结果。

## 一分钟演示

用 Python 3.10+，在本目录执行。`run` 选新的本地目录，重复使用会重写其中的示例文件。

```sh
python -B demo.py run
```

打开 `run/input/artifacts/bench.png` 对照 `run/output/result.json`。图、表和题目均由 `demo.py` 独立合成。图 A 是一次升温试验，左轴对数信号，右轴线性浴温。图 B 的蓝色探头与 A 的蓝线同色。原表来自另一组恒温测量。可先只生成输入，自行作答后再运行完整演示。

```sh
python -B demo.py practice --input-only
```

**示例输入**为 `run/input/case.json`、`task.md`、`material.json` 和一张 PNG。问题是 2 h 时两项读数各多少，哪些为作者标注，B 中蓝色指什么，表中干湿差异能否判显著。原表包括跨行批次号、两级表头、`&lt;0.20`、未定义的 ± 和星号。`run/marks.json` 给出本图的人工标定。

**示例输出节选**。下列为演示结果的人读形式，完整结构在生成的 JSON 中。

| 结论 | 类型与位置 | 依据与边界 |
|---|---|---|
| 2 h 约 3.2 mV、55 °C | 图 A 像素估计，中心 (360,300)、(360,270) | 左右轴分别换算。读图范围约 2.87–3.48 mV、54.17–55.83 °C |
| 3 h 为 10.0 mV | 图 A 原标注，(496,265) 附近 | 标注保留原小数位。蓝点的像素估读另存 |
| B 蓝色为探头 | 图 B 右侧，图注 F2 | 示意不按比例，无法量长度 |
| Dry 的 End 高于 Wet | T7 第 3、4 行第 4 列，25 °C | 3.20 ± 0.10 与 2.40 ± 0.15* mV。N8 仅说明技术重复，显著性未知 |

`case_id` 为 `synthetic-ramp`，状态为 `answered`。F3 只有图注，仍在 `result.caption_gaps` 中标出。演示中的笔记专为这张自制图编写。新案例需要重新读图和编写笔记。

## 换成自己的材料

1. 将任务卡、正文和原图置于输入目录。先读问题，再看真实材料。既有案例保持原样。常见目录布局如下。

```text
input/
  case.json
  task.md
  material.json
  organizer-supplied-scope.json   （如有单独清单）
  artifacts/                     （原图路径以清单为准）
```

2. 运行索引及检索。下面的相对路径同样可在 PowerShell 使用，`run/input` 换成自己的输入目录。`--width 0` 打印命中段落全文。不要把图注、表格引用或作者单位列表自动当成数据表。

```sh
python -B read.py scan run/input review
python -B read.py find review "Fig|Table|图|表|±|error|replicate"
python -B read.py find review T7 --width 0
python -B read.py table review T7 --rows 3 4
python -B view.py run/input/artifacts/bench.png review/whole
```

3. `table` 按表 ref 显示网格。`--rows 3 4` 按第 3 至第 4 行取数，同时显示已声明表头。示例第 4 行的 `C1<-R3C1="03"` 指向实际跨行单元格，可直接据此检查分组。无可靠网格时回查原串。

4. 读 `review/index.json` 中的清单、尺寸与哈希、候选项、`alerts` 和契约。每张表的摘要依次给出引用键、格式、各网格的行数与最大列数、复核提醒。`segments.jsonl` 按 `ref` 保存材料正文和 JSON 指针。`draft.json` 保留原表和文件身份，状态为 `partial`。打开原图与原文逐项确认。校准与取色详见 [测量指南](MEASURE.md)。

5. 用下节的小笔记合并，或直接按案例约定写最终结果。正式环境下从 `/input` 读取，草稿放 `/app/work`，最终写 `/app/output/result.json`。每例使用独立目录，避免覆盖其他材料。

### 表格与范围

`intake.py` 优先读独立清单，同时检查内嵌 `organizer_supplied_scope`。用 `required_actual_image_files`、`required_literal_source_table_ids` 定位图和表。两份清单矛盾时核实任务说明并保留差异。索引支持段落列表、多层字典、以 ID 为键的文本、`paragraph_id` / `pid` / `id` 等常见字段。缺少 ID 时保留 JSON 指针，不编段落号。清单未列但确认是原表的对象，可用 `read.py scan run/input review --add-table REF` 重新索引，选项可重复。无清单的候选须人工核实。

`tables.py` 支持 HTML 表、管道表、TSV、部分规则 CSV、二维数组、列名与记录对象。保留 `literal` 源串或源对象。读取独立材料时将 JSON 数字原记号保留为字符串，防止 1.00 变成 1。`grids[].rows` 为便于查读的展开行，行列均从 1 起，`spans` 给出左上角与跨度。重复显示的跨行值不增加样本。`header_rows` 为声明的表头或分隔行上方区域，`all_th_rows` 只是全为 th 的候选。对照 `review` 与原串检查脚注、上下标和不齐行。显式空白和未提供的值分别解释。

扁平正文、复杂公式或不规则布局可人工处理。对于原始字符串，在该表的解释中给 `manual` 二维字符串数组，包括标题和脚注，按原顺序排。合并时忽略空白核对所有字符，生成 `manual_row_offsets`，按源串字符计从 0 起、右端不含。该检查无法证明分列正确。例如 `1 23` 和 `12 3` 去空白后相同。歧义无法消除时，`manual` 可写一段说明，保留原串、可读字段和无法重建的边界。没有读完的实际对象必须标为部分完成。

<a id="assemble"></a>
## 从读图笔记合并结果

`run/work/notes.json` 是可打开的完整示例。用演示笔记和刚生成的索引复跑下行，结果与演示一致。

```sh
python -B read.py build review run/work/notes.json review/result.json
```

| 笔记键 | 写什么 |
|---|---|
| `status`、`reason` | 依据实际完成情况选择任务卡枚举。非完整状态说明原因、影响及如何接手 |
| `result` | 首先给逐问答案、条件及图注缺口，保留任务卡专有字段 |
| `figures`、`tables` | 两个映射。以清单文件名和表 `ref` 为键，值是该对象的解读。脚本与原表合并到 `result.figures[]`、`result.tables[]` 的 `reading` |
| `claims` | 每条关键结论单列。`kind` 可区分原文/图中直接可读、估计、计算、推断。引文用材料中的连续原字串 |
| `uncertainties` | 列出未报告、不可读、冲突、人工复查项及影响 |
| `changes`、`sources` | 按需追加确实发生的转换和额外来源。其余契约顶层字段在笔记顶层原名补齐 |

**一条示例笔记**。`ref` 对应 `segments.jsonl` 的引用键。引文必须出现在单一原始字段内。合并时补入来源和段落号，优先保留对象自己的来源 ID。表题和脚注等独立字段保存在 `source_context`。只存在像素、没有可引用段落时，写 `no_text_reason`、图像证据及位置。多来源结论在 `evidence` 中并列定位，必要时分拆为多条带短引文的事实，再写比较。

```json
{
  "kind": "direct",
  "finding": "3 h 蓝点旁标注 10.0 mV",
  "ref": "F2",
  "quote": "blue circles, left",
  "evidence": "10.0 mV",
  "conditions": "升温，3 h",
  "location": "bench.png A (496,265)"
}
```

`build` 检查对象键、完成状态、必需字段和引文是否出现。失败时先看具体 ID、行列或偏移，再回原材料修正。输出后的 `Review` 只提醒可能漏引的对象。引文存在不能证明支持结论，仍需逐条对回原文。新契约、异构文件或缺失的索引字段可绕开合并器，按实物和本例要求直接成文，不用虚填字段来通过检查。

## 环境、来源与维护

- 版本 1.0。保留本目录层次即可使用。Agent 入口 [SKILL.md](SKILL.md)。本地运行实测 Python 3.12.2、Pillow 12.1.1。无模型、账号、GPU 或网络依赖。
- `read.py`、`intake.py`、`tables.py` 的核心只需 Python 标准库。图像预览、标定、演示和 [合成对照](TESTS.md) 使用 Pillow 10.1+。已有环境优先。另行准备时可在自己的虚拟环境中用 `python -m pip install "Pillow>=10.1"` 安装官方 PyPI 包。离线可用本地 wheel。可选的系统 Tesseract 仅用于文字候选。
- 代码、图形生成器、表和测量示例均为本项目原创。图形调用 Pillow 内置字体，包中不含第三方图片、字体和研究数据。`trials.py` 只在复现实验时运行。
- 更新字段适配先在 `intake.py` 和 `tables.py` 上做新样本回归。修改标定后检查 [对照与失败](TESTS.md)，同时看误读与拒读。反馈请附脱敏最小输入、版本、调用方式、位置及可核查的差异。
