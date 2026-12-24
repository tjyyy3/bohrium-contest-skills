# SUBMISSION

## 好任务

检索覆盖率题的核心风险是"以结果定义分母"：用检索到的结果当分母，覆盖率永远好看，却无法回答"该覆盖的文献是否被覆盖"。本 Skill 强制以冻结的参考集合为分母，把不可用/撤稿条目从分母剔除并写明原因；未命中条目不等于不相关，只代表当前查询式未覆盖。补检部分要求给出"新增查询式—新增覆盖—边际收益—残余遗漏"的闭环，空转查询如实记 0。

## 好作品

- `SKILL.md`：Harbor 运行契约与诚实边界（全绝对路径 `/skills/weekly-skill/...`，CWD 无关）；`scripts/coverage.py`：可复现的确定性计算；`scripts/assemble_result.py`：按 `output_contract`（含 JSON Schema `properties`/`required`）组装有限 JSON 结果；`validate_output.py`：结构、算术、有限性与诚实状态校验。
- 口径写在 `references/method.md`：DOI / PMID / PMCID / arXiv 精确匹配优先，其次去 HTML/JATS 标签与变音后的标题精确归一化，再其次标题 Jaccard≥0.85（英文词元 + 中文 2-gram）且年份差≤1、作者姓氏/机构名有交集（支持 Crossref `family/given`、EuropePMC `authorString`/`authorList`、连字符姓氏、带点缩写与机构作者）；标题匹配但有效 DOI/PMID 或作者/年份冲突的进入 `ambiguous` 需人工裁决，不自动计入命中。
- 漏检分类五类：`source_not_indexed`（大小写与空格/别名归一化，如 `Europe PMC` = `EuropePMC`）、`time_window_cut`、`field_restriction`（支持题录 `abstract`/`abstractText`/`keywords`/`keywordList` 与 JATS 摘要诊断）、`query_term_gap`（清除 `[ti]`/`TI:` 语法并过滤布尔词与虚词，支持中文 2-gram）、`identifier_anomaly`（含异常 DOI 格式），无法判定或待裁决歧义归 `inconclusive`；每条都带证据（查询式、字段、时间窗、来源或冲突记录）。
- 输出保留 `output_contract` 全部字段并带 `case_id`；缺参考集或仅有参考集而缺检索记录时输出 `coverage=null` 与 `unable_to_determine`，已执行查询但零命中或来源超时/报错时报 `status=partial` 与 `limits` 警告，Crossref 记录缺自编 `id` 不误降级为 `partial`，不编造结果。

## 好效果

- 自测：`python -B -X utf8 tests/run_self_tests.py` → **54/54 通过**，覆盖公开合成示例、零检索 vs 缺检索记录分离、Crossref/EuropePMC 作者与 JATS 题录、PMCID/arXiv 匹配、中文 2-gram 与漏检归因、DOI 冲突歧义、来源超时、动态 JSON Schema `output_contract`、CWD 无关调用与严格对抗校验（含 `NaN`/布尔伪造拦截）。
- 示例：`coverage=3/3`，基线（仅首轮查询）`2/3`，补检 Q3 新增 1 条、边际收益 `1/3`；校验器 `RESULT: VALID (0 errors, 0 warnings)`。
- 补检新增覆盖按轮次计算：同一文献同时被首轮与补检索回、且补检记录排在记录列表最前时，基线仍为 `2/3`、补检新增 1 条，首个命中归到首轮查询（去掉 DOI 只按标题匹配时结果相同），且 `candidates` 同步标记所有匹配参考集的记录并按命中优先排序。
- 输入不可读、含非有限数值或类型错误时给清晰 ERROR 与退出码，不崩溃、不产出伪造结果。
