# 好任务

在多数据库科研文献检索中，不同学术库（Crossref、EuropePMC、PubMed、arXiv、OpenAlex、出版商等）在检索语法、返回结构、标识符规范、作者与日期表示以及字段覆盖范围上存在系统性差异。若基础 Agent 仅把同一条检索式机械复制到各库并简单拼接返回列表，会导致同一篇论文跨库重复、字段覆盖关系与原始来源断裂、分页截断与接口失败被静默忽略，交付一份无法复核的文献清单。

因此，围绕“多源检索规划与审计—跨库字段标准化—确定性去重与冲突消解—逐字段来源回溯—覆盖缺口与失败降级”构建一个离线可复核、行为确定、不编造文献的 Skill，具有明确的科研工程价值。

# 好作品

本作品 `multi-db-search-merge`（对应 `challenge-5c918ff0`）由以下文本组件构成：
- `SKILL.md`：定义 Harbor 运行时 2 步强制执行流程（先读 `/input/` 真实材料再运行 `scripts/search_merge.py` 与 `validate_output.py`）、输入输出契约与边界限制。
- `scripts/db_profiles.py`：提供分库语法规划（`plan` 子命令，适配 PubMed `[tiab]`/`[dp]`、EuropePMC `TITLE:`/`PUB_YEAR:`、arXiv `ti:`/`abs:`、Crossref `query.bibliographic`、OpenAlex `default.search`）与检索式审计（机械复制、跨库语法错配、目标库缺失、分页截断）。
- `scripts/normalizers.py`：原生解析 Crossref（`message.items`、`title[]`、`author[{given,family}]`、`issued.date-parts`、`update-to` 撤稿信号、`reference`）、EuropePMC（`resultList.result`、`authorString`/`authorList`、`pubYear`、`abstractText`）、OpenAlex（`abstract_inverted_index` 还原、`authorships`、`referenced_works`）、arXiv、PubMed、Semantic Scholar 及外部 JSON/CSV 文件；执行分类型标识符归一、日期正则提取（含 `12/05/2022`、`May 2022`）、编码异常（`\ufffd`）与撤稿检测。
- `scripts/dedupe_merge.py`：两阶段并查集去重（Pass 1 精确标识符；Pass 2 英文 token Dice 与中文/短标题字符二元文法+序列混合相似度 + 年份/姓氏首字母匹配），对极短/泛化标题及“同题异 DOI”设置保护并输出 `arbitration_queue`；支持按库与按字段优先级合并、`库—查询—原始字段映射—原始片段—去重证据—字段来源`完整链路、单库独有文献与系统性缺失字段分析、保留引用图及增量导入状态比对。
- `validate_output.py`：校验 `result.json` 与 `merged.json` 一致性、`provenance` 归属、`stats` 计数一致性及 `--case` 声明的动态 `output_contract`（含 JSON Schema `properties`/`required`）。

适用条件：输入为已采集的检索响应 JSON/CSV 或任务清单；不执行在线远程抓取，也不猜测或补造缺失文献/字段。

# 好效果

已在本地通过 `python -B -X utf8 tests/run_self_tests.py`（含 5 组离线功能与对抗测试夹具，本机无平台正式隐藏测试集与白板，以下均为实际运行实测结果）：
1. **标准多库合并（`example`）**：4 条记录经 DOI 与模糊标题归并为 2 条唯一文献（1 组 3 合 1、1 条单库独有），`pubmed` `rate_limited` 记入 `gaps` 与 `uncertainties`，保留年份与文献类型冲突及逐字段 `provenance`，`status=partial`，校验通过。
2. **异构原始 API 响应与引用图（`raw_api_formats_and_ref_graph`）**：Crossref、EuropePMC、OpenAlex、arXiv 4 种原始响应共 6 条记录合并为 3 篇唯一文献，其中同一篇跨 4 库记录成功归并并汇集 DOI/PMID/PMCID/arXiv/OpenAlex 5 类标识符，按字段优先级选取 EuropePMC 摘要，识别 1 条 `update-to` 撤稿记录，并构建内部引用边（1 条）与滚雪球候选集。
3. **检索式审计、分页截断与中文/短标题对抗（`query_audit_pagination_and_cjk_guards`）**：检出跨库语法错配（`syntax_mismatch`）、机械复制检索式（`verbatim_cross_db_query`）、分页截断（`pagination_truncated`）与目标库缺失；中文标题变体（“影响”vs“影响研究”）正确合并，而短泛化标题（`Editorial`）与同姓不同人/同名不同姓（`David Kim` vs `David Smith`）被保护不误合并并进入 `arbitration_queue`，同时检出 `\ufffd` 编码异常。
4. **外部文件加载、增量导入与动态契约（`external_files_incremental_and_contract`）**：从外部 `crossref_resp.json` 加载并比对增量检查点（产出 1 条新增、1 条未变），正确解析 JSON Schema 形态 `output_contract`，对未绑定字段 `unmapped_custom_metric` 诚实置 `null` 并降级为 `partial`。
5. **全库失败与规划命令（`all_failed_and_plan_cmd`）**：`plan` 子命令为 4 个目标库生成各自语法适配的检索式；全库超时/报错/含非对象记录时，跳过非法项记入 `errors`，不虚构任何记录，输出 `status=insufficient_evidence`。

结果：`RESULT 5/5 passed`，全部测试均通过 `validate_output.py`（含 `--case` 契约校验）。
