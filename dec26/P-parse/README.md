# P-parse · 科研 PDF 阅读顺序与原页核对

一份原 PDF 可以同时得到按栏的阅读稿、带坐标的逐页证据和按案例要求组织的 `result.json`。重点是数字论文中正文与跨栏对象的顺序、表格归属及可回查性。脚本离线运行，无需模型或服务账户。

## 三步看效果

在本目录运行，使用一个新的演示目录。只需 Python 和 PyMuPDF。

```sh
python -B demo.py sample
python -B parse.py --input sample --out sample-result
python -B measure.py sample/paper.pdf sample-result
```

`demo.py` 用开放字体 Droid Sans Fallback 从内存生成原创两页教学论文、`case.json` 和 `task.md`。正文的右栏先写入 PDF，页上还绘制了两级表头、跨页续表、位移脚标、中英文和向量图。脚本从 PyMuPDF 的内置 CJK 字体读取字形，无需系统字体路径。没有预置 PDF 或识别结果。

打开 `sample-result/d1/reading.md`，对照 `sample/paper.pdf`。第一张表上下都应先读完左栏，第二页按三栏读，页边文字在独立区。再看 `sample-result/d1/p1.json` 中的 `grid.cells` 与 `math_runs`。

以下是本地示例的输出节选，只展示接口。不同版本的分段和 ID 可能不同。

```json
{
  "case_id": "estuary-demo",
  "status": "success",
  "title": "Sampling a tidal pool",
  "audit": {"pages": 2, "fragments": 75, "blocks": 53, "errors": []}
}
```

```sh
python -B review.py sample-result --pdf sample/paper.pdf --case sample/case.json --find "Paired depth"
python -B review.py sample-result --pdf sample/paper.pdf --id d1p1-b16 --crop table.png
```

第二条用第一条返回的实际区块 ID。示例中的 `d1p1-b16` 是本次第一页表格。裁片从原件重新渲染，便于检查列、值和合并区间。

## 使用自己的材料

```sh
python -B parse.py article.pdf --out reading
python -B parse.py main.pdf supplement.pdf --case case.json --out combined
python -B review.py combined --case case.json --pdf main.pdf --pdf supplement.pdf
```

- 直接给原文件，或用 `--input 目录` 递归选取其中全部 PDF 和根目录的 `case.json`。显式文件按参数顺序编号，目录内按路径排序。多份材料先核实范围。每次使用独立输出目录，避免混入旧文件。无案例时可用 `--id`，默认取文件名主干。
- `--pages 1,3-5` 针对每份文件的物理页，省略则处理全篇。`--seconds 600` 控制读页的软时限，在每页前检查。已读取页先落盘，再生成结构和阅读稿。`--previews 5` 限制回看图数量，传 0 可关闭。有原件时可按页、区块或行 ID 另取裁片。
- `--backend auto|pymupdf|poppler` 选择读取器。`--ocr auto|off|force` 控制文字识别。仅在原生层不足、图像占主体或出现异常字符时自动尝试。`force` 适合指定坏页重读，成功时原生内容另存 `alternate_native`。用 `--lang eng` 或已安装的语言组合。OCR 分数是工具输出，不能替代校对。
- 在平台上使用 `/skills/weekly-skill/parse.py`，默认输入 `/input`、输出 `/app/output`。阅读题目、核实范围、审核内容的步骤见 [SKILL.md](SKILL.md)。脚本不会把案例描述当成材料。

## 读取与核验

| 位置 | 看什么 |
|---|---|
| `result.json` | 案例原 ID、原合约字段、文档 SHA-256、状态、结构索引、来源、待核项、变更和审计。`main_result.structure` 可直接定位题名、章节、图表和公式。 |
| `documents[].pages[]` | `page` 是从 1 开始的物理页。`label` 是读取器提供的 PDF 页标签，`printed_labels` 来自页边文字。页码跳变只提示，不重排文件。`file` 和 `preview` 相对于结果目录。 |
| `d1/reading.md` | 阅读稿含列号、页码、表格 HTML 与公式上下标。合并格在 HTML 中只出现一次。可以用区块 ID 跳回页文件。 |
| `d1/p1.json` | `reading_order` 与 `margins` 分别索引正文和页边。`bands` 给出分区和栏缝。`blocks` 保留原页、框、内容和 `source_ids`，同页 `lines` 记录读入次序、字形片段和基线。 |
| `grid.cells` | 行列均从 1 开始，`rowspan/colspan` 为覆盖格数。`source_ids`、`text`、`bbox` 确定归属。无框表的框是文字范围，空格没有观测值。`text_state=unreadable` 表示只恢复了候选格线。 |
| `math_runs` / `region` | 前者区分主线与上下标，`geometry_notation` 仅表示相对位移。后者是图像或向量范围，题注另有来源 ID。只有题注时不给图像虚构边界。 |

框为显示页左上角起算的 `[x0,y0,x1,y1]`，单位为 PDF 点，向右、向下递增。`column=0` 表示未分栏或跨栏区。保留原始换行与连字符，阅读稿中的空白可与原件不同。`possible_continuation_of` 是待核的续句关系。只有明确续表标记、相同表号、列数和首部结构相符时才用 `continues`，保留两页各自的单元格。`series` 指向首段。

`review.py` 重查页文件校验值、片段唯一归属、阅读索引、单元格跨度与引用、跨页链接。加 `--pdf` 比对原文件摘要，加 `--case` 对照字段并重算未修改的自动投影。`--find` 只查已索引区块，最多显示前 16 条命中。审计通过意味着内部结构一致，不保证读取器识别了所有可见字形。应看原页裁片，尤其是脚注、表头和数学符号。

## 自定义字段，只补差额

支持字段名列表、`required_fields`、`fields`、直接映射和基础 JSON Schema 的 `properties/required`，可嵌套。典型字段有 `title`、`abstract`、`keywords`、`sections`、`tables`、`figures`、`equations`、`references`、`footnotes`、`reading_order`、`pages`、`blocks`、`locations`、`full_text`。也接受部分常见中文名。`full_text` 是阅读顺序下的区块串，逐字核对用页文件。复杂约束和自然语言要求由使用者按题意复核。

例如，若另外要求字符串字段 `packet.note`，实际案例的合约要在 `packet` 的 `properties` 下声明 `note`。先按内容查证，以下是把演示论文中的限制原句填入这一额外字段的**示例**，原演示合约没有该项。替换为查询到的实际 ID。

```json
{
  "packet.note": {
    "value": "潮水漫过标记，午间再次读取水深。图中的折线仅为示意，未提供风速。",
    "refs": ["d1p2-b18"],
    "reason": "逐字引用观测记录中对风速资料的说明。",
    "state": "checked"
  }
}
```

```sh
python -B review.py combined --case case.json --apply edit.json
```

只改已声明字段。修改会保留来源和理由，`case_id`、页文件和运行状态由程序维护。可用状态包括已核对 `checked`、检查范围内未报告 `not_reported`、无法判断 `undetermined`、冲突 `conflict`、缺材料 `missing_material`、运行失败 `run_failed`。有冲突时列出双方引用。若无证据，不伪造值以通过类型检查，保留 `needs_review`。工具能检查引用存在性，引用与论断的关系需要人工或 Agent 核实。

## 方法、边界与故障处理

1. 按物理页读文字层，保留不含图像二进制的逐字来源。先对重复页边做归类，单独保留脚注。源文字层本身可能有隐藏、重复或错误字符，特别注意私用区和替代符。
2. 先识别线网格、题注和独立公式。按交叉边分组，缺边只合并为矩形跨度。无框表要求相邻行对齐且有数字支持，仍标为候选。扫描表的灰度格线与格内文字分开处理。碎线、嵌套表、无规则多层表头以及多图共用题注要查原图。
3. 在跨栏区和整页留白处重新划分版面，用左边缘聚集、纵向共现与栏缝判定局部栏序。最多尝试四栏。极短栏、交叠浮动框、竖排、右到左脚本和任意角度旋转都需要复核。标题、作者、单位、层级与参考文献是版面启发式结果。上下标按相对字号和基线差标注，不求解公式或还原任意二维数学语法。
4. `success` 表示流程和声明字段已处理。`partial` 表示有可用片段及未解决项。`undetermined` 表示没有可读片段。加密时报告 `locked_pdf` 并请求可读副本。损坏页、缺附件、无工具分别记录原因，查 `uncertainty` 和对应页。完全不可读时可以保留局部几何与回看图。多页中断后先保留已有结果，在新目录按页重跑。文件打不开与文献未报告必须分开。

```sh
python -B demo.py edge --extra
python -B parse.py edge/mixed.pdf --ocr off --out partial
python -B parse.py edge/broken.pdf --out damaged
python -B review.py partial --pdf edge/mixed.pdf --id d1p3 --crop scan-page.png
```

`demo.py --extra` 生成的 `case.json` 仅对应 `paper.pdf`。请像上面的命令一样，直接指定其他示例原件。混合示例的第 3 页是图片。关闭 OCR 后它应保留定位与缺字提示，前两页可用。损坏示例应留下明确原因。

### 复现一个容易漏掉的错误

无框表所在列之外，另一列恰好有正文与每一行齐平。整页按行聚类曾把正文误当作第 4 列。现在先检查题注旁是否有连续的独立文字列，再限制候选单元格的范围。上面的 `--extra` 同时生成左右镜像测试。

```sh
python -B parse.py edge/narrow.pdf --out narrow-result
python -B measure.py edge/narrow.pdf narrow-result --narrow
```

检查每页 9 个候选格和相邻栏 16 行记录。无框表缺少实体边界，即使对照通过，输出仍标为 `partial` 并提示检查。原文未写温度单位，不能自行填入。

## 依赖与维护

- 本地实测环境为 CPython 3.12.2、[PyMuPDF](https://pypi.org/project/PyMuPDF/) 1.27.2。自有环境可在独立虚拟环境运行 `python -m pip install PyMuPDF==1.27.2`。默认解析、示例生成与回归只需这一外部 Python 包。没有网络请求或本机专属字体路径。
- 备用路径使用 [Poppler](https://poppler.freedesktop.org/) 的 `pdfinfo`、`pdftotext -bbox-layout` 和 `pdftoppm`。可通过操作系统的 Poppler 工具包提供。可选 [Tesseract](https://github.com/tesseract-ocr/tesseract) 使用 TSV 和已安装的语言包。可执行文件从运行环境的 PATH 查找。用 `pdfinfo -v`、`pdftotext -v`、`pdftoppm -v`、`tesseract --version` 和 `tesseract --list-langs` 核对版本和语言。平台只使用已有工具。
- 本次实际跑过 PyMuPDF 主路径和 Poppler 26.07.0 的页框读取与渲染降级。本机没有 `pdftotext` 和 Tesseract，词框 XML 和 TSV 仅做接口样例测试，不宣称实测其识别率。词框路径的空格、字号与基线是估计值。合在同一词框内的上下标不可恢复，另有标记。图注附近的封闭栅格框只是图形候选，图像与向量清单能力有限。
- 维护入口为 `source.py` 读页、`objects.py` 图表、`layout.py` 栏序与公式、`records.py` 证据与链接、`contract.py` 字段投影。改动后重跑 `measure.py` 和异常示例。对照数字及边界见 [SUBMISSION.md](SUBMISSION.md)。脚本和演示内容为本作品原创，不随包分发字体、第三方文献或运行文件。
