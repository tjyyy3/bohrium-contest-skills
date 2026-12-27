# UnitPlot · 可回查的科研图件

给一个研究问题、一张表和一份小型 JSON 计划，生成可编辑的 SVG、带字形的 PDF、PNG 预览、独立图注以及从标记回到原始记录的表。适合仪器读数、环境观测和按样本整理的研究数据。Skill 入口见 [SKILL.md](SKILL.md)，方法与验证见 [SUBMISSION.md](SUBMISSION.md)。

## 三步看效果

在本目录打开终端。使用 Python 3.11+，运行时需要 Matplotlib、NumPy 和 Pillow，只有 `ci95` 另需 SciPy。下列命令在已有依赖的环境直接运行，不联网。选择新的可写目录存结果，已有内容不会被覆盖。

```sh
python scripts/chart.py inspect examples/sensors.csv
python scripts/chart.py build examples/plan.json --out demo
python scripts/chart.py verify demo
```

打开 `demo/signal/figure.png` 看两组随时间的变化。Mist 在第 2 小时断线。打开 `demo/change/figure.svg` 编辑文本和图元，正式排版可用同尺寸 `figure.pdf`。修改数据或图形参数后重新 build 到另一目录，手改 SVG 会破坏校验。原样复跑可以进入 `demo` 后执行 `python reproduce/chart.py build reproduce/plan.json --out rerun`，再执行 `python reproduce/chart.py verify rerun`。

**示意输出，仅为原创合成示例。** 结果状态为 `ok`，两图均通过预检。`signal/marks.csv` 的 Air 第 2 小时有 2 个探头，均值 1.085 V；Mist 同一时点 n=0，估计和误差端点空缺。`change/marks.csv` 给出的平均个体百分比变化约为 Air 15.01%、Mist 32.26%。这些值只描述模拟数据，不代表实验结论。

### 示例字典与复核

[传感器表](examples/sensors.csv) 有 60 条合成仪器读数。[绘图计划](examples/plan.json) 同时定义了转换和画幅。

|字段|语义|
|---|---|
|probe|探头编码，同一探头跨时点匹配，6 个独立标识|
|chamber|实验条件 Air 或 Mist，每组 3 个探头|
|hour|从起点算起的小时数，0 到 4|
|read|技术读取序号 1、2，与 probe、hour 构成唯一键|
|signal_mV|信号，mV，NA 是缺测，乘 0.001 后以 V 报告|
|temp_C|温度，摄氏度，作为可选协变量保留|

以 `change/units.csv` 第一条为例，A1 的 `baseline_records` 是 1、2，`end_records` 是 25、26。按 CSV 表头后的数据记录序号定位，起点平均 1.00 V，终点 1.16 V，变化 16%。先按探头配对算变化，再对各探头等权汇总。探头内重复不能直接充当独立样本。每个时点用可用探头，个体构成可能变化，图中未进行纵向推断。

## 换成自己的数据

复制计划并改 `source`（相对计划文件或绝对路径）、`source_note`（来源与版本）、`analysis_unit`、`case_id`、`fields`、`figures`。不要继承示例的列、单位、范围或缺失码。正式案例指定 `--case` 时用原 case_id，可以省略计划中的 case_id。文件名和列名要精确匹配。

- 输入支持有表头的 CSV、TSV 或静态 SQLite 单表。文本默认 UTF-8，可设 `encoding` 和单字符 `delimiter`。先 inspect，SQLite 多表用 `--table` 选表，计划中设 `table`。SQLite 只读，保留实际排序 SQL。含未合并 WAL、二进制列、重复列名、残缺行或冲突键时先解决输入问题。工作簿、嵌套表、多个数据库或复杂查询需先有据地转为规范表，保留转换代码与稳定的原行键。
- `key` 是唯一记录键列表，`id` 是独立分析单位的单列标识，省略 id 视为每条记录独立。复合单位先构建无歧义键。`duplicates` 取 keep（默认，记录事件）、error 或 drop_exact。`replicates` 默认 error，确认属于技术重复才设 mean。按系列、横坐标、单位和端点分桶后平均。share 按系列内单位去重，跨类别冲突会报错。
- 空白或 SQL NULL 按缺失处理。`missing` 为全表或字段级额外缺失码列表。字段可设 `label`、`unit`、`factor`、`offset`、`range`、`map`。先解析数值，再乘 factor、加 offset，range 是转换后闭区间。越界保留并标记，非数值和非有限值记入异常后排除，默认不插补。map 用于显示分类名称，避免把不同类别意外合并。缺失码、筛选和日期的解释须与字典一致。
- 多来源示例命令为 `python scripts/chart.py mirror readings.csv archive.sqlite --right-table samples --fields id value --numeric value`。比较多重集，保留重复次数，文本去首尾空格，空值与空字符串合并，只有指定列按浮点数比，标识符保留前导零。先统一缺失表示和单位。不得用此命令证明字段语义相同。
- 每个图对象给出 `id`（字母开头的简短英文标识）、`question`、`kind`，推荐 `title` 和明确单位。`where` 以字段到单值的映射做原始文本相等筛选。`group` 分系列，`series` 与 `order` 分别指定全部系列名和分类顺序，使用映射后的文本。`xlabel`、`ylabel` 可覆盖轴名。`panel` 添加面板号。多于五个系列请分图并保持尺度可比。

|kind|主要字段|读图和约束|
|---|---|---|
|compare / bar|x 分类，y 测量|前者显示独立单位点和中心点，横向偏移仅防遮挡。后者从零计量，禁用对数轴和截断零点|
|paired|x 条件，y 测量，id，order|仅保留两条件均有效的同一单位，用线连接。区间是各条件的区间，不能当成变化的区间|
|trend|x 数值或 ISO 时间，y 测量|时间用 `date: true`，带时区统一转 UTC，内部为自 1970 年起的日数。`max_gap` 以天或 x 单位指定最大连线距离，建议按采样方案显式设置|
|scatter|x、y 数值|每个系列每个单位一个横坐标。重合数见 series。r 为描述性 Pearson 相关，不自动拟合或检验|
|share|x 类别，可选 group|每个系列内有效单位总数作分母，0–100%。不支持直接输入已汇总频数|
|hist|y 测量，bins 为数量或等宽边界数组|一个系列，左闭右开，最后一箱含右端点，不能丢弃范围外观测|
|correlation|cols 为 2–12 个定量列|一行一个独立单位，两两完整观测，固定色域 −1 至 +1，显示相关值和 n。常数或不足两对记 NA。密集时减少变量或加大画幅|

宽表可用 `"wide":{"pre":"Before","post":"After"}` 替代 y 和 group，必须给共同的 ylabel 与相同单位。paired 此时省略 x，order 为两个显示名。compare 或 bar 可用 `relative` 指定 `by`、`at`、`end` 以及 `mode`。delta 是终点减起点，ratio 是终点除起点，percent 是差值除起点乘 100。后两者排除非正分母并要求复核。百分比变量相减的单位是百分点，应明确标注。

`stat` 默认 mean，可用 `error` 指定 none（默认）、sd（样本标准差）、se（SD 除以 √n）或 ci95（双侧 Student t，n−1 自由度）。独立单位、近似正态和适用的分析设计由使用者核查。偏态数据可用 median 配 iqr（线性插值四分位区间）或 none。n 小于 2 时不画区间。`reference` 需要 value、label、source。`annotations` 中每项给出从 1 开始的 mark、text 和 source，只标有依据的结果。`note` 补充方法或限制。

## 出版和复现

`style` 可全局指定或每图覆盖。默认宽 112 mm、高 78 mm、字体 9 pt、320 dpi。示例高 77 mm。单栏可试 `"style":{"width_mm":85,"height_mm":65,"font_pt":8,"dpi":600,"rotate":30}`。宽 65–320 mm，高 50–320 mm，8–18 pt，300–1200 dpi，位图上限 3000 万像素。轴字段 `xlim`、`ylim` 需递增，`xscale`、`yscale` 取 linear 或 log，对数要求正值和正区间。改变轴限不能遮蔽图元。点图和趋势允许局部尺度，需说明缩放。不得用未校准的双轴推断相关。

SVG 文字保留可编辑，阅读端需对应字体。PDF 使用嵌入的 TrueType 子集。默认按标签找本机字体，含中文可在 style 的 font 填已安装且覆盖全部标签的 TrueType 字体族。未提供字体文件。找不到字形时明确报错，可用有据的双语字段映射并保留原名。检查打印缩放、图例、色觉与灰度可辨性、线条、重叠和印刷规范。点形、虚实线及纹理冗余编码有助辨别，布局检查不覆盖所有遮挡。

|位置|复核方法|
|---|---|
|result.json、run.json、issues.csv|查看状态、主结果、字段缺口、逐图执行结果、异常行和处置|
|reproduce/、versions.json|包含原始表快照、规范化计划和实际源码，依赖版本在根目录。只在授权范围保管，公开前排除真实数据与私密材料|
|各图下 caption.txt、marks.csv、units.csv|查看图注、统计量和有效单位。records 是快照数据记录号，空区间表示无法估计或未请求|
|elements.csv、axes.json|SVG 的 gid 对应图元组，source 的 m1、u1 分别对应 marks、units 第 1 条。M 移到新段，L 连线。日期和分类使用绘图坐标|
|preflight.json、checksums.json|核对矢量坐标、文本、PNG 尺寸、PDF 字体流与文件摘要。verify 从快照重算表并回读导出文件，不替代独立统计复核|

`build` 可加 `--case case.json --answers answers.json`，后者只能合并独立且已核对的额外字段。`case_fields` 可在计划中列明文本合同所要求的顶层字段。复杂 schema 仍须逐一核对。状态 ok 表示当前计划已运行并通过内置检查，partial 保留已完成的图并列出缺口或待查异常，missing_materials 表示缺文件，failed 表示执行失败。错误、未完成或来源不一致返回 2。检查权限、输入、字形、画幅和首个错误，修正后换空目录重跑。输出目录无法写入时查看终端错误。禁止把未通过预检的残余文件当作已验收图件。

### 环境与维护

UnitPlot 1.0.0，脚本、示例与说明均为本作品自制。依赖来自 Python 标准库及 PyPI 对应开源包。实测 CPython 3.12.2、Matplotlib 3.10.8、NumPy 2.5.1、Pillow 12.1.1、SciPy 1.17.0、fonttools 4.61.1。需要安装时在获准的独立环境中执行 `python -m pip install matplotlib numpy Pillow scipy`，精确复现请按上述实测版本固定。Agg 无需图形界面，建议将 MPLCONFIGDIR 指向工作目录下可写的缓存目录。小中型表在内存中处理，重复渲染大量点时请分批。更换 Matplotlib 版本可能改变 SVG 结构，应先跑示例和 verify。维护入口为本目录的 scripts，更新时同步 VERSION、文档及样例核对值。
