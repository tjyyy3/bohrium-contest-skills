# 研究前沿与趋势分析 Skill 提交说明（`challenge-073af7d3`）

## 好任务

在真实科研选题与文献综述中，研究人员判断一个方向“现在做到哪、往哪走、哪里还空着”，往往不是靠单次关键词检索，而是需要跨年份、跨子领域综合检验：产出在哪些年份抬升或回落、增长是否受发表口径（`published_year` / `online_year` / `preprint_year`）或末年截断影响、主题何时出现/合并/分裂/衰退、术语更换是否掩盖了同一问题、同名异义词是否混淆了不同领域、各阶段有哪些代表性工作（避免仅按总被引排序遗漏近期突破和长尾方法首创）、以及哪些研究空白与方法瓶颈有原文正证据支撑而非检索遗漏。

基础通用 Agent 在此类任务中常出现五类失真：把检索前几条当成“前沿”、把关键词绝对频次当成“趋势”、把术语漂移当成“新主题”、把高总被引当成“代表作”、把“未检索到”当成“研究空白”，且缺少可复算的统计口径与源码级证据回链。本课题围绕时间趋势、主题演化、代表性工作选取、研究空白识别与结论边界五项核心要求，构建可离线复跑、可独立核验、可对接任意 `output_contract` 的科研趋势分析 Skill，具有明确的真实科研价值与可度量检验标准。

## 好作品

本作品交付一套仅依赖 Python 3.12+ 标准库的紧凑纯文本 Skill 包（15 个 UTF-8 文本文件，全量启用 `sys.dont_write_bytecode = True`，零二进制文件、零符号链接、零第三方强依赖），目录结构与职责完全对齐：

- `SKILL.md`：包含规范 YAML frontmatter（`name` / `description`）与 Harbor 运行协议（绝对路径 `/skills/weekly-skill/...` + `python3 -B -X utf8`），定义清晰的**强制双命令工作流**（Command 1 `run_pipeline.py` -> 原文核验与定性增强 -> Command 2 `validate_contract.py`），无冗余或未接入脚本。
- **双命令 CLI 入口**：
  - `scripts/run_pipeline.py`（Command 1）：一键编排摄取、量化分析、任意嵌套 `output_contract`（JSON Schema / 嵌套模板字典 / 字段列表）对齐组装、Markdown 报告生成与初检，输出 `result.json`、`normalized_corpus.json`、`analysis.json`、`evidence_matrix.json`、`trend_report.md` 与 `validation_report.json`。
  - `scripts/validate_contract.py`（Command 2）：严格契约与溯源门禁，校验 `case_id` 一致性、嵌套 Schema/枚举/类型约束、零 `NaN`/`Inf`/`null`、诚实 `status` 标定（禁止空语料标记 `completed`）、引用 `record_id` 全部落盘在 `sources`/`evidence_matrix` 中，以及每条空白主张必须同时附带 `search_scope_checked` 与证据引用。
- **内部核心管线模块**（由 `run_pipeline.py` 直接调度）：
  - `scripts/common.py`：UTF-8 读写、有限浮点强校验（`allow_nan=False`）、JATS/HTML 标记清洗、OpenAlex `abstract_inverted_index` 摘要重建、多口径年份与月份解析、原文匹配句精确抽取及可选 PDF 文本抽取（无工具或扫描件诚实标记 `pdf_empty_or_scanned_needs_ocr`）。
  - `scripts/ingest_corpus.py`：支持扁平/嵌套 `case.json`、原始 Crossref（`message.items` + `date-parts`）、OpenAlex（`results`）、EuropePMC（`resultList.result`）、JSON/JSONL/NDJSON、CSV/TSV、BibTeX（`.bib`）、RIS（`.ris`）、Markdown/TXT 与 PDF 联合摄取；防止 `case.json` 引用文件在目录扫描中重复计数；DOI/标题去重时合并多口径日期候选与互补字段。
  - `scripts/analyze_trends.py`：
    1. **时间趋势、末年截断守卫与口径敏感性**：生成连续年份序列、语料占比、同比增速、基于完整年份基线的爆发 z-score（`burst_z_score`）、拐点识别、多信号末年截断守卫（显式标志、`date_window`/截止日期、末年观测月份及 >40% 跌幅，自动排除出 CAGR 与爆发基线），并计算 `date_basis_sensitivity` 量化预印本/在线与正式见刊时滞对峰值年份的影响。
    2. **主题演化、动量与双簇同形异义检验**：划分时间阶段，输出六类生命周期标签（`emerging` / `growing` / `mature_stable` / `plateauing` / `declining` / `transient_mid_phase`）与动量指标（`phase_share_delta`、`momentum_score`）；区分跨领域概念（如 `foundation model` 不再误归入 `large language model`）；采用双内部凝聚-跨簇割裂检验识别真实同形异义词（`homonym_warnings`）；追踪阶段合并、分裂与方法范式迁移。
    3. **引文时滞归一化代表作选取**：按发表年龄归一化计算 `citations_per_year`，结合 `foundational_pioneer`、`topic_originator`、`high_velocity_impact`、`cross_topic_bridge` 与 `recent_phase_exemplar` 覆盖各阶段，避免单一总被引偏倚。
    4. **跨文献冲突、方法瓶颈与正证据空白**：同时支持显式 `stance` 与基于文本极性的隐式跨论文矛盾检测、子语料趋势背离、原文矛盾句抽取，并将瓶颈类局限归类为 `methodological_bottleneck`（附精确原文句子与定位器），与 `recurring_unsolved_problem`、`unresolved_empirical_conflict` 及范围受限的 `bounded_matrix_unexplored_cell` 清晰分层。
    5. **三元结论边界与诚实状态标定**：显式拆分 `observed_facts`、`bounded_inferences`、`indeterminate_and_uncertain` 与 `forecasting_boundaries`，并按数据完整性诚实输出 `completed` / `partial_with_warnings` / `insufficient_data`。
- `references/`：`default-taxonomy-aliases.json`、`methodology-and-metrics.md`、`harbor-execution-guide.md`。
- `examples/`：`sample_case.json`、`sample_output_result.json` 与 `README.md`（明确标注为合成示意示例，不冒充正式案例）。
- `tests/run_self_tests.py`：12 项离线功能与对抗性自测套件。

### 强制双命令运行与校验方式

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py \
  --case /input/case.json --input-dir /input --out-dir /app/output

python3 -B -X utf8 /skills/weekly-skill/scripts/validate_contract.py \
  --result /app/output/result.json --case /input/case.json \
  --corpus /app/output/normalized_corpus.json --out /app/output/validation_report.json
```

本地离线自测：

```bash
python -B -X utf8 tests/run_self_tests.py
```

适用条件：适用于有明确检索范围与本地文献集合（API 导出 JSON、表格、引文格式或全文 Markdown/PDF）的研究前沿/趋势/综述/空白审计；不适用于无本地材料支撑的全局新颖性声明，亦不替代缺少原始数值表时的定量效应量 Meta 分析。

## 好效果

由于官方平台三个固定案例及基础 Agent / 加载 Skill Agent 的线上盲测对照由评测环境执行，当前本地环境未运行正式线上案例，亦不虚构任何平台对比分数。已完成的可核验离线实测与对抗性审计证据如下：

1. **离线 12 项全量自动化与对抗性自测（`python -B -X utf8 tests/run_self_tests.py`）**：
   - 12 项单元测试全部通过（`Ran 12 tests ... OK`，无跳过或放宽断言）：
     - `test_01_normal_multiformat_and_sample_case`：验证 JSON + CSV + BibTeX + RIS + Markdown 联合摄取、DOI 去重合并、`mpnn/gcn/gnn -> graph neural network` 术语归一与 `examples/sample_case.json` 全流程契约通过。
     - `test_02_sparse_and_single_year_honesty`：验证单年份语料诚实输出 `status="partial_with_warnings"` 与 `temporal_adequacy="single_year"`，抑制虚假多年度增速与爆发指标。
     - `test_03_conflicting_trends_and_opposing_evidence`：验证主题内正反立场冲突、子语料库趋势背离与文本矛盾线索均被保留并上升为 `unresolved_empirical_conflict`。
     - `test_04_malformed_inputs_graceful_handling`：验证损坏 JSONL 行、异常列数 CSV 行与非法年份降级诊断而不中断流水线。
     - `test_05_empty_input_honest_insufficient`：验证 0 条输入诚实输出 `status="insufficient_data"` 与空趋势/空空白列表。
     - `test_06_arbitrary_output_contract_validator`：验证校验器兼容 JSON Schema、模板字典与字段列表，拦截 `NaN`、`null` 与孤立未溯源 `record_id`。
     - `test_07_cli_two_command_workflow`：验证强制双命令 CLI（`run_pipeline.py` + `validate_contract.py`）在 `-B -X utf8` 下退出码均为 0 且输出全有限 JSON。
     - `test_08_raw_crossref_openalex_europepmc_and_nested_case`：验证真实原始 Crossref（`message.items`、JATS XML 清洗、`date-parts`）、OpenAlex（`results` + `abstract_inverted_index` 重建）、EuropePMC（`resultList.result` + 预印本识别）与嵌套 `case.json` 引用文件零重复计数摄取，并排除 `task.md` 误摄取。
     - `test_09_partial_year_cutoff_date_basis_sensitivity_and_citation_lag`：验证 `date_window` 末年截断自动识别与 CAGR 排除、`date_basis_sensitivity` 时滞量化及 `citations_per_year` 年龄归一化代表作选取。
     - `test_10_homonym_precision_and_no_false_llm_alias`：验证 MLIP `foundation model` 不再误归类为 `large language model`、中心主题零误报同形异义、`transient_mid_phase` 准确识别，且真实多义词（电力变压器 vs NLP Transformer）被双簇算法准确告警。
     - `test_11_implicit_contradiction_bottlenecks_and_nested_contracts`：验证无 `stance` 字段的隐式跨文献矛盾检测、带原文精确句子的 `methodological_bottleneck`、嵌套 JSON Schema/模板字典自动对齐与空语料伪 `completed` 状态拦截。
     - `test_12_package_hygiene_whitelist_and_skill_contract`：验证全包 `<= 16` 个 UTF-8 文件、严格扩展名白名单、零符号链接、零 `__pycache__`/二进制/密钥、全 `.py` 启用 `sys.dont_write_bytecode = True`、`SKILL.md` 长度与 `/skills/weekly-skill/` 路径规范及 `GITHUB_URL.txt` 精确一致。
2. **与基础 Agent 原始做法的机制差异**：本 Skill 将多源原始 API 解析、时间口径敏感性检验、末年截断守卫、术语漂移与双簇同形异义检验、年龄归一化代表作选择、隐式冲突/瓶颈原文回链及嵌套契约门禁全部固化为可独立复算的标准库管线，在交付前即可系统性拦截常见趋势失真与越界推断。
