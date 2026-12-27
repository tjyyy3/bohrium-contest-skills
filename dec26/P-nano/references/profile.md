# 字段字典与核验规则　1.0.0

这是面向论文阅读的本地 JSON 约定。每条记录分开表达主张、该主张的证据和这次知识记录的生成信息。未生成 RDF 图、签名、可信 URI 或对外发布记录。案例指定其他字段名或形态时，以该案例约定为准。

## 从一个问题回到原文

以 [练习草稿](../examples/draft.json) 的 Q7 为例。`answers[].claims` 包含 `c18`。在 `nanopublications` 中按 `id` 找到它，读 `assertion.quantities[0]`。值是 `−3.0`，单位是 `mV`。`provenance.bindings["quantities.0.value"].evidence` 指向证据数组的下标 0，即 S3.7。单位指向下标 1，即 S3.3。查 S3 对应的 `table.csv`，核对第 2 行第 3 列、同列表头和同行 A、dry 两格。只看数值无法确定样品或单位。

### 标识与三个层次

|字段|含义和复核方式|
|---|---|
|`case_id`、`id`|原输入标识、草稿内唯一断言 ID。草稿 ID 由字母、数字、下划线、点或短横线组成，答案只引用本案例 ID。|
|`nanopub_id`|以 `local-np-` 开头的本地内容标识。根据案例、草稿 ID、主张、来源及证据、工具版本的规范 JSON 计算 SHA-256，取前 24 个十六进制字符。不能当作 DOI 或永久引用。|
|`assertion.id`|本地标识后接 `#assertion`。描述这一条有条件的命题。|
|`provenance.id`、`about`|后缀 `#provenance`，`about` 指回断言 ID。包括证据数组、逐项绑定、来源 ID、证据方式、置信依据和映射说明。|
|`publication_info.id`、`about`|后缀 `#pubinfo`，`about` 指回整条记录。`generator`、`case_id` 和 `snapshot` 说明构建工具、案例与输入快照。`publication_status` 为 `unpublished`。原论文的作者和日期只归入文献来源。|
|`state`、`review_notes`|`anchored` 表示通过本工具的引文与局部检查。`contested` 表示出现反证或候选冲突。提示同时进入全局不确定项，须回读原文。|

### 文献与证据

- 每个选定文件或 JSON 子树对应 `sources[]` 中一个 `source_id`，按选择顺序标为 S1、S2 等。`file` 为输入目录内相对路径，`root` 为所选 JSON 指针，`sha256` 来自原始文件字节。顺序改变可能导致重新编号。回查须结合文件、版本、指针和散列。`snapshot` 还覆盖控制文件、选择及解出的单元，重新索引后逐一核对再换快照。
- `metadata` 的每项是带出处的数组。自动读取选中对象顶层及其 `metadata` 或 `bibliography` 下的 `title, authors, year, version, doi, journal, publisher, url, pmid, arxiv, dataset, source_id, license, date`。结构化原字段附 `pointer`。同名字段多个值并存并提出复核。外层 S 编号与论文自身的 `metadata.source_id` 用途不同。
- 其他字段名、PDF 或文本页首，使用草稿 `metadata.S1.字段名=[单元ID,逐字内容]` 手动映射到上述键，结果附 `locator`。原作者串可整段保留。不能跨来源借用。`not_located` 列出未定位的标题、作者、年份、版本、DOI。题目专门要求而未提供时，还要在 `uncertainty` 指明查过何处。DOI 仅做外形筛查，`syntax_only` 不保证存在或对应此文。标识符与原文不符时保留差异，不从题名推造记录。
- 写入 `evidence` 的最短形式是 `["S1.8","精确片段"]`。可追加角色和从 0 开始的起点。`supports` 是直接支持当前表述的片段，至少一条。`context` 恢复条件、主语和指代。`header/caption` 说明数据列、图例或单位。`opposes` 是反证，不能补足正面证据。反证能独立成句时另建一条。跨来源支持需 `join` 说明材料间的实际关联，例如表号与正文明确互指。
- 输出 `evidence_id`、`quote`、`role`、`source_id` 和 `locator`。`bindings` 以字段名为键，例如 `conditions.temperature`，`term` 是命中的原词，`evidence` 是本条证据数组的零基下标。关系线索可为词根。表格读数可由表头和数据格联合支持，`method` 说明读取方式。逐字位置核对和科学支持度必须分别判断。

|输入|如何回查 `locator`|
|---|---|
|通用|`unit` 对应 `index.json` 的单元。`span=[a,b]` 表示该单元文本中的 Unicode 字符左闭右开区间，`text[a:b]` 必须等于 `quote`。同一单元重复时指定起点。禁止跨段自动修复和近似匹配。|
|文本、Markdown|按 UTF-8 解码，换行统一为 LF。`line` 是单元首行，`offset` 是单元首字符位置。原文区间为 `[offset+a,offset+b)`。长段可能拆开，分别引用。|
|JSON|`pointer` 定位解码后的标量，键中的 `~` 和 `/` 分别转为 `~0` 和 `~1`。`offset` 相对该标量。`labels` 仅保留随附的原始页、节、表或段号线索。布尔和空值不会建成引文。需保留数值书写精度时用字符串。|
|CSV / TSV|`row,column` 是从 1 开始的逻辑记录与列，包含表头，`line_end` 为物理结束行。切片针对解码后的单元格。每个读数独立绑定，数据格的表头应在同列上方，行键在同行。跨行比较先分别读数，再说明计算。|
|PDF|`page` 是从 1 开始的物理页，`offset` 相对该页提取文本，`reader` 在来源记录中。断行、双栏、上下标、负号、图像和印刷页码需在页面上复核。提取层的字符位置不代表像素坐标。|

## 写草稿

必需 `case_id`。建议从索引的 `start.json` 开始保留 `pick`、`snapshot`。示例省去快照，方便直接复跑。每一条 `claims` 使用下表字段。

|字段|填法|
|---|---|
|`id, statement, subject, predicate, object`|均为非空字符串。主张写完整单句，主体和对象要明确。原句出现被动、缩写、翻译或共指时用 `mapping` 说明恢复依据。比较类记录约定对象为终点，比较对象放 `conditions.comparator`。词表见 [relations.json](relations.json)。|
|`conditions`|字符串到字符串，如 `{"sample":"film A","temperature":"25 °C","comparator":"bare glass"}`。按实际情况加范围、窗口、模型、方法、阈值等。缺省会提示检查范围。换终点或条件即拆条。|
|`quantities`|每个量写 `kind`、`value` 和 `unit`，均为原精度字符串。无量纲如 r、p 用 `unitless:true`，原文明示读数却未给单位用 `unit_unknown:true` 并复核。三种单位表示只选一种。`has_value` 必填此数组。保留 `< 0.01`、`−1.20`、`2.6 ± 0.3` 等原样写法。单位可来自紧邻文字、同列标题或明确 from X to Y 的末尾单位，后者标 `shared_endpoint_unit`。|
|`evidence, mode`|证据数组见上。`direct` 为作者直接发现，`table` 为表格或图注，`cited` 为当前文献转述，`hypothesis` 为假说，`inference` 为明示有限推断。支撑假说的是原文提出假说这一事实。|
|`confidence, basis`|`high` 用于清楚直接的原文支持，`medium` 用于需结合上下文的解释或有出处的转述，`low` 用于证据有限的推论。写清支持、可比性和限制。它衡量这次提取的依据，不衡量论文结论为真的概率。|
|`anchors, mapping, join`|`anchors` 把 `subject`、`object`、`predicate` 或 `conditions.键名` 映射到可逐字回查的原词。例如 `{"predicate":"高出"}`。提供锚点须解释映射，`other` 还须给原谓词。`mapping` 不能替代缺失证据。跨来源连接用 `join`。|

原文只给关联时保留 `associated_with` 等关系。显著性、方向和因果强度分别核对。正文结论若有两项测量与一项推断，先分开测量再独立标注推断。仅当除草稿 ID 外的候选内容完全一致才合并并保留别名。比较按同名主体与对象分组。条件字典相同且方向相反，或同谓词数量列表不同，进入 `conflicts`，条件不同进入 `different_scopes`。两者均需检查别名、单位、抽样与版本。词序、同义词、单位换算和研究设计无法靠这一步裁决。

## 结果、投影与失败

`result.json` 默认含 `case_id, status, status_reason, answers, nanopublications, sources, uncertainty, conflicts, different_scopes, review, change_records`。`evidence.json` 始终保留完整本地结构。`review` 包括未通过的候选和具体原因，不可作为证实清单。自动变更记录包含实际的索引、保留与合并情况，草稿 `changes` 可追加真实修订说明。

- `answers` 使用 `question_id, answer, claims`，可指定 `state` 为 `answered/conflict/partial/unknown`。正面回答必须引用可查的断言。原 `questions` 数组内的 `id` 或 `question_id` 会查漏，其他任务和子问由作者逐项核对。新增计算值须给 `derivation` 写明公式、输入、单位与舍入，结果进入复核。工具会对照引用的数字和部分常见单位。仅引用转述或假说时，回答也要说明归属与语气。脚本不替你验证计算。
- `uncertainty` 每项有 `kind, location, reason, action`。部分回答或无法判断时用对应的问题 ID 字符串作 `location`。可区分 `not_reported`、`insufficient`、`missing`、`no_text`、`parse_error`、`possible_conflict`。无证据的待核断言可按原编号给出未知回答和缺口，避免写成肯定事实。
- `success` 表示留有断言且未触发已知问题，`partial` 表示保留可用部分，`undetermined` 表示无法支持断言，`failed` 表示无可用结果的执行故障。确有拒答依据时可在无断言草稿加 `"stop":{"status":"refused","reason":"具体原因","location":"文件或问题","action":"下一步"}`。相同结构可明确标记 `undetermined` 或 `failed`。
- 支持 `output_contract` 为字段列表、字段字典、`fields`、`required_fields`、`properties/required` 或 `schema`、`result.json` 包装。默认按要求提供 `claims`（完整记录）或 `assertions`（带 ID 的断言）。`fields` 可放自定义答案，或通过仅含 `$use` 的对象引用已生成的数据。`by_id` 是投影时可用的断言索引。用 `status_map` 对应案例的状态拼写，保持语义一致。`case_id` 始终取自输入。
- 下面演示如何把练习中的一条结论映射到另一种案例指定的嵌套形状。仅在该案例要求这些字段时使用，替换成实际字段和断言 ID。

```json
{
  "fields": {
    "items": [{
      "fact": {"$use":"/by_id/c18/assertion/statement"},
      "evidence": {"$use":"/by_id/c18/provenance/evidence"},
      "ref": {"$use":"/by_id/c18/nanopub_id"}
    }]
  },
  "status_map": {"success":"完成","partial":"部分完成"}
}
```

封闭对象 `additionalProperties:false` 仅输出所需键和案例 ID。已知未核实的投影如空白必填值、清空已有核心内容、同一字符串读数的单位与全部已绑定单位相异，会报错并跳过该映射。有真实换算时同时给出来源和 derivation。每项投影均须人工核对。程序检查基础类型、嵌套必需字段、枚举、常量、数组元素、最小和最大长度及封闭对象。自然语言约束、任意 JSON Schema 组合、远端引用、字段间逻辑、附件和科学语义仍需按原题检查。未满足要求时保留真实缺失及诊断，先修草稿再交付。
