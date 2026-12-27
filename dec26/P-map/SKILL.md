---
name: paper-evidence-map
description: 从两篇或一组给定论文构建可查询的证据图谱。适合文献实体关系抽取、缩写与指标消歧、跨篇对齐、矛盾核验以及按原文段落反查。用本地 Python 绑定证据并执行查询。
---

# 从论文到可回查的图

你负责阅读与判断，脚本负责取原句、合并已确认的概念、执行查询和回查。聚焦用户的研究问题，在一张图中保留独立论文的观察。每个案例单独处理。

## 1　确定材料和交付

读 `/input/case.json` 全部字段、实际 `task.md`、`output_contract` 和问题。列出指定主题、实体/关系类型、数量、查询、字段名、嵌套类型和状态枚举。核对 `corpus-manifest.json` 逐篇的 ID、DOI、标题、作者、许可与文件。读 `material.json` 及各篇原文件。根元数据只属于首篇。汇总、单篇、副本和不同格式不能多算论文。领域标签若与原文冲突，以原文为准。

~~~sh
K=/skills/weekly-skill/kg.py
mkdir -p /app/work /app/output
cd /app/work
python -B "$K" scan /input
python -B "$K" scan /input --pairs
~~~

用 `scan /input 关键词1 关键词2 --full` 查并集，用真实的 `来源ID:段落ID` 取整段，`--skip 40 --limit 40` 分批读。先定位定义、方法与结果，再查例外、否定、综述和讨论。`!` 只是复核提示。覆盖两篇且逐项对照问题，必要时直接读完整段落数组。核对线性化表达式可查 `secondary-publisher.xml` 上下标，仍引用原 JATS 段号。不造 PDF 页码，不从缺失图像、附件或原始数据推数。

## 2　只记语义决定和原文锚点

在 `/app/work/notes.json` 直接写短 JSON。参见 Skill 目录的 `demo/notes.json` **格式**。不用重抄段落、手填偏移或把示例内容带入实际案例。下面各值均取自当前材料。

- `case_id` 照录。`scope` 写研究问题与证据范围。`nodes` 用局部 ID 作键，值为 `[类型, 段落, 原名, 可选同段别名...]`。段落用 `"来源ID:段落ID"` 或 `[source_id,paragraph_id]`。同名重复时末尾加 `{"anchor":"本段唯一短语"}`。多段定义可分立局部 ID 再对齐。
- `align` 是 `[左ID, 右ID, 动作, 理由]` 的列表。`merge` 留左侧概念，依据双方定义或可核验标识。`distinct` 记同名异物，`uncertain` 记相似但证据不足。比较全称、缩写、大小写与单位，核对指标的分母、时间窗、统计量、优劣方向。通用名称相同不等于同一试样、模型实例、人群或数据集。记录真实跨篇候选，别凑合并或冲突。
- `edges` 用边 ID 作键，值为 `[段落, 本篇主语ID, 谓词, 本篇宾语ID, 唯一原文短语, 证据码, 可选限定对象]`。按语义定方向，尤其检查被动句、比较基线和谁优于谁。原句只共现就不连。直接方法或观测用 `direct`，作者解释 `author`，引述 `cited`，综述 `review`，推测 `hypothesis`。后缀 `+` 肯定、`-` 明确否定、`?` 未定。谓词保持正向，否定只编码一次。未测、无显著差异、证据不足分别表达。
- 限定对象如 `{"condition":["原文条件","样本"],"value":"含单位的原值","baseline":"对照原词"}`，普通值均须逐字出现。跨段背景用 `"also":[["来源:段号","唯一短语"]]`。代词可用 `subject_text` 或 `object_text` 加 `note` 解释同篇指代证据。保持各篇各实验独立。`compare` 列出 `[边1,边2,比较判定,理由]`。判定可选 `conflict/different_scope/uncertain/consistent` 之一。只有对象、条件和口径可比才判冲突。保留相反说法和证据，勿择一消掉。
- `limits` 是 `[类别, 具体边界与已查范围, 可选的[段落,短语]...]` 列表。分开记未报告、无法判断、材料缺失、解析失败和源内冲突。不为“找不到”编引句。`partial` 可写尚未完成的事项与接管位置。

## 3　真查、核对、交付

`queries` 写至少 3 个不同、确有科研用途的过滤对象，优先执行案例指定问题。每项含 `question` 和实际过滤条件，如 `{"question":"某概念在两篇的直接报告有哪些？","subject":"已合并概念ID","kind":"direct","cross":true}`。可用 `term` 查本地别名、`source` 限篇、`node` 查双向邻边、`predicate` 和 `object` 限方向。无匹配只说明当前图没有支持。逐题读命中边、反例、证据及空结果再写 `answer`，结论带边 ID 和原始双 ID。每条实质主张可回原句。

~~~sh
python -B "$K" build /input notes.json /app/output
python -B "$K" check /input /app/output
~~~

先保存有证据的部分图，边完善边重建。查看 `issues`、`graph.json` 和 `result.json`。用 `ask /app/output node=实际ID --brief` 复查，`trace /input /app/output 实际边ID` 回读原句。检查方向、数值单位、同名合并、不同条件和每篇覆盖。

按本题**原字段**输出。常用映射见 README。特殊字段在 notes 的 `fields` 中用实际键名、实际值或 `"$nodes"`、`"$edges"`、`"$queries"` 等引用，可嵌套。必要时按原约定转换内层字段和状态再逐项验证。`changes` 记录真实修订。缺字段、坏引用或材料不全先修，解决不了就留部分结果和原因。最终交付 `/app/output/result.json` 与可读可查询的 `graph.json`。交付前重读实际文件，脚本通过也须人工核对语义和完整合约。
