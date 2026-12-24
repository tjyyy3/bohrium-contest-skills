# 多文档比较与整合 Skill

## 好任务

科研人员需要把同一研究问题的多篇论文对齐到共同字段（研究对象、数据来源、
方法、条件、指标、单位、结论、局限），并判断哪些论文在任务、指标、单位、
材料、污染物和预算上真正可比。本题把逐格对照、来源可核查和冲突归因变成
可复用的 Skill，避免把不可比的数据直接汇总。

## 好作品

调用 `python -B scripts/run_compare.py --input <输入目录> --output <输出目录>`。
输入包括 `comparison-workorder.json`、`case.json` 和 `materials/` 下的论文材料。
输出 `result.json` 含共同字段对比矩阵、每个取值的 `source_document_id` 与页码/段落/引文
定位、逐对可比性判断、结论一致性与冲突归因（`conclusion_comparisons`）、冲突列表、
未报告条件（含矩阵字段与可比性维度）、证据和显式不确定性；同时生成
`comparison.md`、`comparison_matrix.csv`、`evidence.json`。没有任务对齐、缺少
`metric`/`units` 或只有少量维度匹配时判为 `insufficient_information`，出现冲突则判为
`noncomparable`，且不做跨组定量汇总。缺字段与 `NA`/`未报告` 等缺失标记保持 null/unreported，
不按领域标签补造数据。解析器支持 JSON（含显式 `paragraphs`）/Markdown/文本/XML/HTML，
PDF 保留页码并用 pypdf/PyMuPDF 兜底（无文本层扫描件显式警告），支持重复/多版本论文提醒；
坏输入返回 `input_error`。

## 好效果

已完成本地合成夹具验证（26/26 通过）：两份论文在污染物维度冲突时判为
`noncomparable` 并把结论差异归因于已观测条件/方法差异，同条件但结论相悖时标记为
`unattributed_contradiction`，仅任务对齐而缺核心指标时保持 `insufficient_information`，
缺字段与缺失标记保持 unreported，重复/多版本文档触发告警，空输入/坏 JSON 不产生假结果；
所有字段与可比性维度均带来源定位。尚未获得正式评分，也未用隐藏案例或白板做对照，
上述结果仅来自合成示例，不代表正式案例表现。提交包不含预先写好的正式答案。
