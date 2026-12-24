# 多文档比较与整合 Skill

## 好任务

科研人员需要把同一研究问题的多篇论文对齐到共同字段（研究对象、数据来源、
方法、条件、指标、单位、结论、局限），并判断哪些论文在任务、指标、单位、
材料、污染物和预算上真正可比。本题把逐格对照、来源可核查和冲突归因变成
可复用的 Skill，避免把不可比的数据直接汇总。

## 好作品

调用 `python -B scripts/run_compare.py --input <输入目录> --output <输出目录>`。
输入包括 `comparison-workorder.json`、`case.json` 和 `materials/` 下的论文材料。
输出 `result.json` 含共同字段对比矩阵、每个取值的 document_id 与段落/引文
定位、逐对可比性判断、冲突列表、未报告条件、证据和显式不确定性；同时生成
`comparison.md`、`comparison_matrix.csv`、`evidence.json`。没有任务对齐或
只有少量维度匹配时判为 `insufficient_information`，出现冲突则判为
`noncomparable`，且不做跨组定量汇总。缺字段保持 null/unreported，不按领域
标签补造数据。解析器支持 JSON/Markdown/文本/XML/HTML，PDF 用 pypdf，
PyMuPDF 兜底；坏输入返回 `input_error`。

## 好效果

已完成本地合成夹具验证（15/15 通过）：两份论文在污染物维度冲突时判为
`noncomparable`，缺字段保持 unreported，空输入/坏 JSON 不产生假结果；
所有字段均带来源定位。尚未获得正式评分，也未用隐藏案例或白板做对照，
上述结果仅来自合成示例，不代表正式案例表现。提交包不含预先写好的正式答案。
