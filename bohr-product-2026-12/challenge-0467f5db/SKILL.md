---
name: search-coverage-omission
description: 以可核对的参考集为分母，核对检索结果命中、计算覆盖率与遗漏率、逐条归因漏检（查询式/字段/时间窗/来源/标识异常），并记录补充检索的新增命中与停止条件。适用于科研检索覆盖率与遗漏分析、系统综述检索核对、补检边际收益复核；不适用于替代数据库接入、全文阅读或正式纳排。
---

# 检索覆盖率与遗漏分析

## 先读（不假设）
1. 读 `/input/case.json` 与 `/input/task.md`。确认：研究问题、**参考集（reference set）**、检索记录/查询（含查询式、字段、时间窗、来源库）、**输出契约**、预算与可用来源。
2. 读材料中每个参考条目：id、DOI/PMID/标题/作者/年份、纳入理由、是否撤稿/无法获取全文/重复、来源与版本日期。
3. 若参考集缺失或不可读：不要自行编造参考集；把缺口写入 `status`/`uncertainties`，交付已能完成的部分（如只有检索结果的候选集）。

## 不可违背的口径
- **分母来自冻结参考集**，不由检索结果自身反推；不得"以结果定义分母"。
- 未命中≠不相关：未命中条目进入遗漏清单，不直接划掉；"参考集中不可用"（撤稿、无法获取全文）单独列出并说明是否计入分母。
- 每个漏检必须能指认到具体查询式、字段、时间窗或来源；不能只写"数据库覆盖不足"。
- 补检必须给出**新增查询式与新增命中**；同义词换皮、命中集合无新增不能报"遗漏下降"。
- 不联网追新、不编造全文/引用/撤稿状态；平台给定资料之外的事实标注为待复核。

## 流程
### 1. 冻结参考集
- 去重（DOI/PMID/PMCID/arXiv 任一标识符相同，或归一化标题+年份相同且无冲突 DOI/PMID）；保留首个，重复项记入 `duplicates`。
- 记录 `frozen_version`、来源（综述/指南/专家清单/检索导出）、纳入理由；不可用条目（`eligible=false`、`retracted`/`is_retracted`、撤稿/withdrawn/无法获取全文/权限不足）记入 `reference_set.excluded`，在 `hit_matrix` 标 `unavailable`，并注明是否计入分母（默认不计入，分母=eligible；`not_available_metadata_only` 保留在分母）。
- 分母 `denominator` 只由 eligible 条目构成。

### 2. 命中判定
- 规则顺序：① DOI 精确（去 `doi:`/`https://doi.org/` 与 `%2F`）；② PMID 精确；③ PMCID 精确（`PMC\d+`）；④ arXiv ID 精确（含 `10.48550/arXiv.*` 与版本号归一）；⑤ 归一化标题精确匹配（去除 HTML/JATS 标签与实体、NFKD 去变音、小写、压缩空白）；⑥ 标题 token Jaccard ≥ 0.85（英文词元 + 中文 2-gram）且年份相差 ≤1 且有作者姓氏/机构名重叠 → 命中；若短标题或近似标题但**作者或年份明显冲突**→ 记为 `ambiguous` 待人工裁决，不得静默判命中或未命中。
- 支持 Crossref（`DOI`/`title[]`/`author[].family`/`issued.date-parts`/`<jats:p>`）、EuropePMC（`pmid`/`pmcid`/`authorString`/`authorList.author[].lastName`/`collectiveName`/`pubYear`/`abstractText`/`keywordList`）与常见中文/英文题录格式。
- 每条命中写 `hit_matrix`：reference_id、status（matched/unmatched/unavailable/ambiguous）、matched_record_id、match_method、query_id、round、all_matches（该条目的全部命中记录）与 evidence（记录 id/查询/轮次/来源定位）。
- 阈值为默认值；可在配置/输出中写明改动。

### 3. 指标
- `coverage = numerator / denominator`（numerator=命中的 eligible 条目数）；`omission_rate = 1 - coverage`。分母为 0 时明确写"不可计算"，不得报 100%。
- 按查询/来源给出覆盖（同一参考条目可能被多个查询命中：归因到轮次最早的查询，同轮按 DOI/PMID、标题精确、标题近似的顺序取强证据，并在 `all_matches` 保留全部命中记录）。

### 4. 漏检分类（逐条）
对每条 unmatched/ambiguous eligible 条目给出**一个主分类 + 证据**，可选 `secondary_classifications`：
- `query_term_gap`：查询式未覆盖同义/缩写/拼写变体（清除 `[ti]`/`TI:` 等字段语法、忽略布尔运算符 `AND/OR/NOT` 与常见虚词后，比较查询式词元与标题词元交集，中文按 2-gram）；
- `field_restriction`：字段限制过窄（全部查询仅检索 `title`/`ti`，而条目标记 `venue_field` 为 `abstract`/`keywords` 或查询词元实际命中条目 `abstract`/`abstractText`/`keywords`/`keywordList` 而未出现在 `title`）；
- `time_window_cut`：时间窗截断（证据：条目年份 vs 全部查询时间窗）；
- `source_not_indexed`：来源库未收录/未查询（大小写与空格/别名归一化比较 `indexed_by`/`sources` 与已查来源，如 `Europe PMC` = `EuropePMC`）；
- `identifier_anomaly`：参考条目标识异常（DOI 缺失/格式非法/冲突）；
- `inconclusive`：信息不足或存在待裁决 `ambiguous` 候选冲突，需复核（写明缺什么或冲突记录）。
证据必须落到该条目的查询 id、查询式、字段、时间窗、来源、年份或冲突记录，不得只写泛泛原因。
- 判定顺序：候选歧义冲突（直接入 `inconclusive`） → 来源未索引 → 时间窗截断 → 字段限制 → 查询词项缺口 → 标识异常 → `inconclusive`；只要任一查询的内容词项与条目标题相交，就不判 `query_term_gap`。

### 5. 补充检索（可选，按预算）
- 针对主要漏检类别设计新查询/新来源；记录新增查询式、新增记录数、新覆盖的参考条目、`marginal_gain = newly_covered / denominator`。
- `newly_covered` 只统计此前各轮查询（首轮及更早的补检）都没有返回的参考条目；同一文献既被首轮又被补检索回时计入基线，不算补检新增。按轮次顺序依次计算，与记录列表的排列顺序无关。
- 停止条件：达到预算、连续一轮无新增覆盖、或主要漏检类别均有查询覆盖。每次补检后重算覆盖率，与补检前比较（真实下降才写下降）。
- 残余遗漏：列出补检后仍 unmatched 的条目与解释；`inconclusive` 不得报成"已消除"。

### 6. 候选集与来源
- `candidates`：检索到的候选文献（含未命中的新记录），带来源、查询 id、元数据缺失项与相关性依据；排序规则写明（如先参考集命中，再题录相关性）。
- 所有记录保留来源定位；冲突/权限/超时/空结果明确记入 `limits`。

## 输出（按 `output_contract` 交付）
- 写 `/app/output/result.json`，保留 `output_contract` 全部字段（含 JSON Schema `properties`/`required` 要求的顶层字段）并加 `case_id`；所有数值必须有限（禁止 `NaN`/`Infinity`）。默认结构：
  `{"case_id","result":{"research_question","reference_set":{...},"matching_rule":{...},"coverage":{...},"per_query":[...],"hit_matrix":[...],"missed_classification":[...],"supplementary":[...],"coverage_after_supplementary":{...},"residual_omissions":[...],"candidates":[...],"limits":[...]},"evidence":[...],"status":{"code":"success|partial|unable_to_determine|refused|failed","reason":""},"uncertainties":[...]}`。
- `status`：完成闭环=success；缺查询元数据/来源超时或报错/零命中/存在未裁决歧义或 `inconclusive`=partial；缺参考集或完全缺少检索记录=unable_to_determine。
- 不得编造未读取的记录、查询命中或补检结果；缺失字段写空并说明，不填假值。

## 执行步骤（必跑确定性脚本，与工作目录无关）
在 Harbor 运行时（Skill 挂载于 `/skills/weekly-skill`，工作目录 `/app/work`，输入 `/input/`，输出 `/app/output/result.json`）：
1. 读取 `/input/case.json`、`/input/task.md` 及 `/input/` 下所有真实材料文件（如 Crossref/EuropePMC/出版商响应、参考图谱、查询日志、增量导入状态），整理为 `/app/work/config.json`（保留真实 `reference_set`/`queries`/`records`/`limits` 及查询级 `status`/`error`，不得编造）。
2. 依次运行计算、组装与校验（全绝对路径，CWD 无关；本地调试时将 `/skills/weekly-skill` 换为 Skill 根目录）：
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/coverage.py /app/work/config.json --out /app/work/analysis.json
   python3 -B -X utf8 /skills/weekly-skill/scripts/assemble_result.py --case /input/case.json --analysis /app/work/analysis.json --out /app/output/result.json
   python3 -B -X utf8 /skills/weekly-skill/validate_output.py /app/output/result.json --case /input/case.json
   ```
3. 若 `/input/case.json` 的 `output_contract` 要求额外非默认顶层字段，基于已核验输入整理 `/app/work/extra.json` 后重跑 `assemble_result.py ... --extra /app/work/extra.json` 并再次通过 `validate_output.py` 校验（0 errors）。

## 失败与限制
- 查询记录缺少字段/时间窗/来源：标 `partial`，漏检分类最多到 `inconclusive` 并说明需要什么元数据。
- 参考集与检索结果 ID 体系不一致（如只有标题）：按近似匹配并标 ambiguous，人工裁决。
- 没有检索记录但只有参考集（`records` 缺失或无查询无记录）：可算参考集统计，但覆盖率标为 `null`（缺失），不得填 0 或 100；若已提供查询但返回 0 条记录（`queries` 非空且 `records=[]`），记 `coverage=0.0` 并在 `limits` 标明零命中与导出缺失待区分（`status=partial`）。
- 不替代数据库接入、全文阅读或正式纳排；不输出不存在的新文献。
