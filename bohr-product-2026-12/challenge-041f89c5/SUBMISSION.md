# 科研选题与创新性评估 Skill（`challenge-041f89c5`）

本作品面向 Bohrium Playground `challenge-041f89c5`（科研选题与创新性评估：文献综述：综合证据，也说明边界），提供可离线验证、CWD 无关、支持多格式文献接入与动态输出契约、带来源锚点与认识论边界控制的科研选题与创新性评估 Skill。

## 好任务

科研人员在立项、开题、投稿或基金申报前，必须同时回答四个紧耦合的问题：
1. 研究问题如何表述才具有可检验性与可证伪条件；
2. 已有相关工作究竟做到哪一步、哪些指标因数据集或条件不同而不可直接比较；
3. 拟提出的新点究竟属于问题/方法/数据/场景/理论创新中的哪一类，是否已被最近工作覆盖或仅为场景迁移；
4. 在当前数据、算力、实验条件、时间窗口、人员能力与伦理合规前提下是否真正可行，以及存在哪些具体可执行的转向（Pivot）与降风险路径。

现有通用 AI 在该场景下常出现四类失真：将“本地或有限检索未命中”直接宣称为“全球首次提出”；把常规场景迁移包装为方法或理论创新；只罗列支持性摘要而忽略反例与失败边界；以及脱离资源与伦理约束给出空泛的“技术可行”结论。因此，将问题拆解、多源有界文献对照、五维新颖性分解、可行性与风险缓解审计、冲突证据登记与可执行转向建议固化为可复跑、可独立校验的 Skill 工程流程具有明确的科研决策价值。

## 好作品

本 Skill（`research-topic-novelty-assessment`）采用纯 Python 标准库实现（零外部依赖，全部脚本启用 `sys.dont_write_bytecode = True`），完全遵循 Harbor 运行约定（挂载于 `/skills/weekly-skill`，工作目录 `/app/work`，输入 `/input/`，输出 `/app/output/result.json` 与所有动态 `output_contract` 产物），并收束为 **2 条确定性强制命令**（无冗余/未调用脚本，全部使用绝对路径 `/skills/weekly-skill/scripts/...` 与 `python3 -B -X utf8`）：

- **命令 1（`scripts/score_topic.py`）**：统一编排 `scripts/inspect_case.py`、`scripts/prior_art_analyzer.py` 与 `scripts/common.py`：
  - **多布局与多格式自动接入**：兼容未见 `/input/case.json` 嵌套布局（`proposal`/`scenario`/`research_proposal` 等）与 `/input/task.md`，自动解析 `.json`、`.jsonl`、`.csv`、`.tsv`、`.bib`、`.md`、`.txt`、`.pdf` 以及 Crossref（`message.items`）与 EuropePMC（`resultList.result`）文献记录；将真实提取文本写入 `/app/work/extracted/` 与 `/app/work/inspection.json`，绝不凭文件名臆造内容。
  - **五维新颖性分解与显式空白推导**：支持中英文双语与复合技术词元（如 `split-conformal`、`scaffold-split`）分词，分维度评估 `problem_novelty`、`method_novelty`、`data_novelty`、`scenario_novelty`、`theory_novelty` 与 `incremental_overlap_risk`；按声明类型精准匹配近邻工作，为每条近邻证据生成原句/记录摘录（`quote_snippet` + `quote_provenance`）、`comparability_caveat` 与 `explicit_gap_derivation`；识别方法高度重合但数据/领域切换的假性方法创新并降级为 `domain_or_scenario_transfer`。
  - **可行性、伦理、风险缓解与可执行 Pivot**：审计 5 项核心资源前提 + 条件触发式 `ethics_and_compliance`，生成绑定证据锚点的 `risk_mitigation_plan` 与可执行 `pivot_options`；执行五维评分与校准决策门（`GO` / `CONDITIONAL_GO` / `REFRAME_NEEDED` / `NO_GO` / `INSUFFICIENT_EVIDENCE`），严格要求 `GO` 必须满足完备语料、零阻塞项、零未解冲突、存在 `novel_gap` 且 `weighted_score_100 >= 75.0`；诚实校准 `status`（有效完整运行均输出 `complete`，仅在真实文件抽取失败时输出 `partial`）。
  - **动态 `output_contract` 与 Agent 精修通道**：支持 JSON Schema（`properties`/`required`/嵌套点路径与类型约束）、结构化契约与文件映射表（含 `.md`/`.json`/`.csv`/`.tsv` 与嵌套子目录）；支持 Agent 精读 `/app/work/extracted/` 后通过 `--overrides /app/work/agent_review.json` 注入经核验的语义精修与精确摘录并重新生成全部交付物。
- **命令 2（`scripts/validate_output.py`）**：严格校验 `case_id` 一致性、动态 `output_contract`（含顶层与嵌套必需字段及类型校验、非空且有限数值的交付文件）、严格有限 JSON（`allow_nan=False`）、零悬空/虚构引用（所有引用 `source_id` 必须在 `sources[]` 中存在）、零虚构在线联网检索声明、零占位符，以及反过度宣称与决策门一致性规则。
- **`references/`、`templates/`、`examples/`**：提供评分细则、Harbor 运行契约、报告模板及 1 组带冲突文献的离线示意案例（`EXAMPLE-NOVEL-001`，明确标注为离线示例，不冒充官方隐藏测试结果）。

适用边界与局限：离线文本匹配基于双语词元/复合词拆解与结构化字段对齐，对无可用本地 PDF 解析器或损坏/扫描版 PDF 无法自动读取正文，此时脚本会显式标记 `extraction_unavailable`、诚实设置 `status="partial"` 并在 `uncertainty.corpus_gaps` 中报告，绝不虚构文献内容或宣称离线联网检索。

## 好效果

全部核心能力与对抗边界均已通过 12 项离线及 Harbor 模拟自测脚本 `tests/run_self_tests.py`（使用 `python -B -X utf8` 执行）验证通过：

1. **新颖选题含冲突文献场景（`test_1_novel_proposal_with_conflict`）**：在 `examples/sample_case_novel.json` 与 `examples/sample_corpus.json` 上运行 `score_topic.py` 与 `validate_output.py`，输出 `status="complete"`、`decision_gate="CONDITIONAL_GO"`（`Conditional-Go`）、`weighted_score_100=88.4`、`feasibility_verdict="feasible_as_scoped"`，C1 精准命中反例文献 `LIT-2025-CONF-NEG`（`Section 3.3, Figure 4 (p. 5)`），保留被排除文献年份（`2023`），生成五维新颖性分解、风险缓解计划与可执行转向建议，且 `global_novelty_claimed=false`。
2. **完备语料通过与阈值拦截（`test_2_comprehensive_verified_go_and_threshold`）**：完备语料且无冲突时正确晋级 `GO`（`weighted_score_100 >= 75.0`）；仅部分覆盖（无 `novel_gap`）即使在完备语料下也不会误判为 `GO`。
3. **已被覆盖与场景迁移识别（`test_3_incremental_already_covered_and_transfer`）**：中英文混合已覆盖方法准确判定 `already_covered` 并回链 `PRIOR-1`；LoRA 跨领域迁移准确触发 `scenario_transfer_detected`、`REFRAME_NEEDED` 及 `scenario_transfer_reframe` 转向选项。
4. **不可行与欠定义选题拦截（`test_4_infeasible_and_underspecified`）**：硬资源冲突输出 `status="complete"`、`NO_GO` 与资源降规模 Pivot；缺少基线与可证伪条件输出 `REFRAME_NEEDED` 与实验可证伪性 Pivot。
5. **畸形 JSON 与空输入/空语料处理（`test_5_malformed_input`、`test_6_empty_input_and_empty_corpus`）**：畸形 JSON 诚实输出 `status="failed"` 与解析错误；空输入或 0 篇文献输出 `INSUFFICIENT_EVIDENCE`、`novelty <= 2.5`、`global_novelty_claimed=false`。
6. **校验器反向拦截与包卫生审计（`test_7_validator_rejects_violations`、`test_8_package_hygiene`）**：校验器成功拒绝 `case_id` 不匹配、缺失顶层及嵌套 JSON Schema 必需字段、悬空虚构引用、虚构在线联网检索声明、低分强行 `GO`、非完备语料宣称全局创新与占位符；包内共 16 个 UTF-8 文本文件（全部在白名单后缀内、无 `__pycache__`、无 `.pyc`、无二进制、无软链接、无密钥）。
7. **Harbor CWD 无关 2 命令闭环、多格式接入、动态 JSON Schema、Overrides、伦理触发与损坏 PDF 诚实降级（`test_9`–`test_12`）**：从独立 `/app/work` 目录调用绝对路径脚本，成功解析嵌套 `case.json` + Crossref + EuropePMC + CSV + BibTeX + Markdown + `task.md`，自动满足嵌套 JSON Schema 与子目录交付物（`reports/summary.md`、`tables/evidence.csv`），验证临床提案伦理前提触发与 `--overrides` 审批合并、损坏 PDF 诚实降级为 `status="partial"` 以及示例输出同步一致。
8. **未测说明**：公开题目仅包含任务说明而无隐藏测试集，因此本 Skill 尚未在官方 3 个隐藏正式案例上实测，也未宣称与官方基线模型之间的隐藏案例对比分数。
