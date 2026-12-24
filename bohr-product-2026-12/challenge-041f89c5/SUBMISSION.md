# 科研选题与创新性评估 Skill（`challenge-041f89c5`）

本作品面向 Bohrium Playground `challenge-041f89c5`（科研选题与创新性评估：文献综述：综合证据，也说明边界），提供可离线验证、全流程结构化、带来源锚点与不确定性边界控制的科研选题与创新性评估 Skill。

## 好任务

科研人员在立项、开题、投稿或基金申报前，必须同时回答四个紧耦合的问题：
1. 研究问题如何表述才具有可检验性与可证伪条件；
2. 已有相关工作究竟做到哪一步、哪些指标因数据集或条件不同而不可直接比较；
3. 拟提出的新点究竟属于方法创新、数据创新、场景迁移还是结论修正，是否已被最近工作覆盖；
4. 在当前数据、算力、实验条件、时间窗口与人员能力下是否真正可行，哪些前提尚属未验证假设。

现有通用 AI 在该场景下常出现四类失真：将“本地或有限检索未命中”直接宣称为“全球首次提出”；把常规场景迁移包装为方法创新；只罗列支持性摘要而忽略反例与失败边界；以及脱离资源约束给出空泛的“技术可行”结论。因此，将问题拆解、有界文献对照、创新边界划分、可行性前提审计与冲突证据登记固化为可复跑、可校验的 Skill 工程流程具有明确的科研决策价值。

## 好作品

本 Skill（`research-topic-novelty-assessment`）采用纯 Python 标准库实现，零外部依赖，支持 Harbor 运行约定（`/input/case.json` + `/input/task.md` -> `/app/work` -> `/app/output/result.json` 与 `output_contract` 指定产物）及离线本地 CLI 调用：

- **`SKILL.md`**：定义完整评估协议、6 条硬性认识论规则、四步 CLI 调用流程、输入/输出契约与异常降级规则。
- **`scripts/inspect_case.py`**：检查输入目录、`case.json` 的 `case_id`/`output_contract`、`task.md` 及附件文件（含本地 PDF 文本提取能力探测，不猜测未读取的文件内容）。
- **`scripts/prior_art_analyzer.py`**：将模糊设想规范化为 8 项问题要素（研究对象、自变量/因变量/混杂控制、比较基线、预期结论、可证伪条件等）；支持中英文双语分词，按 `task` / `method` / `data` / `metric` 五维构建可比矩阵与不可比说明（`comparability_caveat`）；识别“方法高度重合而仅数据/场景变化”的假性方法创新并提示降级为 `domain_or_scenario_transfer`；登记 `conflicts` 冲突证据与精确 `source_id + locator` 锚点；并输出语料完备度边界（`corpus_completeness` 与 `absence_is_not_novelty_warning`）。
- **`scripts/score_topic.py`**：执行五维评分（`novelty` 25%、`significance` 20%、`technical_feasibility` 20%、`risk_and_falsifiability` 15%、`resource_fit` 20%，各 0–5 分及加权 0–100 分）、五项前提审计（区分 `verified_from_input` / `explicit_assumption` / `blocker`）与确定性决策门（`GO` / `CONDITIONAL_GO` / `REFRAME_NEEDED` / `NO_GO` / `INSUFFICIENT_EVIDENCE`），避免将 `output_contract` 中的同名键覆盖结构化 `uncertainty` 对象，并生成 `result.json`、`topic_assessment.md` 及契约映射文件。
- **`scripts/validate_output.py`**：严格校验输出包（`case_id` 一致性、`status` 与决策门合法性、`output_contract` 文件齐备、无 `NaN`/`Inf`/占位符、已覆盖判定必带证据锚点、非完备语料严禁输出 `global_novelty_claimed=true` 或 `GO`）。
- **`references/`、`templates/`、`examples/`**：提供评分细则、Harbor 运行契约、报告模板及 1 组带冲突文献的离线示意案例（`EXAMPLE-NOVEL-001`，明确标注为离线示例，不冒充官方隐藏测试结果）。

适用边界与局限：离线文本匹配基于词元/双字词重叠与结构化字段对齐，对未提供结构化抽取或无本地 PDF 解析器的扫描版 PDF 无法自动读取正文字段，此时脚本会显式标记提取受限并在 `uncertainty.corpus_gaps` 中诚实报告，而不虚构文献内容。

## 好效果

所有功能已通过离线自测脚本 `tests/run_self_tests.py`（使用 `python -B -X utf8` 执行）验证：

1. **新颖选题含冲突文献场景（`test_1_novel_proposal_with_conflict`）**：在 `examples/sample_case_novel.json` 与 `examples/sample_corpus.json` 上运行 `score_topic.py` 与 `validate_output.py`，输出 `status="complete"`、`decision_gate="CONDITIONAL_GO"`、`weighted_score_100=88.4`、`feasibility_verdict="feasible_as_scoped"`、准确登记反例文献 `LIT-2025-CONF-NEG`（`Section 3.3, Figure 4 (p. 5)`）、`global_novelty_claimed=false`，并全部通过契约校验（`ok=true`）。
2. **完备语料通过场景（`test_2_comprehensive_verified_go`）**：将 `corpus_completeness` 设为 `comprehensive_verified` 并移除冲突记录后，决策门正确晋级为 `GO`（`weighted_score_100 >= 75.0`）。
3. **已被覆盖与场景迁移识别（`test_3_incremental_already_covered_and_transfer`）**：对已有文献覆盖的中英文混合方法选题判定 `coverage_status="already_covered"` 并回链 `PRIOR-1`；对仅替换数据集/应用领域的 LoRA 迁移选题触发 `transfer_warning`、重分类为 `domain_or_scenario_transfer` 并输出 `REFRAME_NEEDED`。
4. **不可行与欠定义选题拦截（`test_4_infeasible_and_underspecified`）**：算力/数据/时间硬约束冲突时判定 `infeasible_under_constraints` 与 `NO_GO`；缺少比较基线和可证伪条件时识别缺失字段并判定 `REFRAME_NEEDED`。
5. **畸形 JSON 与空输入/空语料处理（`test_5_malformed_input`、`test_6_empty_input_and_empty_corpus`）**：畸形 JSON 不崩溃并诚实输出 `status="failed"` 与解析错误；空输入或 0 篇文献语料均输出 `INSUFFICIENT_EVIDENCE`，创新度受限且 `global_novelty_claimed=false`，绝不把“未检索到”当成“首创”。
6. **校验器反向拦截与包卫生检查（`test_7_validator_rejects_violations`、`test_8_package_hygiene`）**：`validate_output.py` 成功拒绝 `case_id` 不匹配、缺少契约文件、空语料强行 `GO`、非完备语料宣称全局创新、无锚点覆盖判定和占位符；包内全部为 UTF-8 文本文件（无 `__pycache__`、无 `.pyc`、无二进制文件、无软链接，文件数与总字节数远低于 Harbor 限制）。
7. **未测说明**：公开题目仅包含任务说明而无隐藏测试集，因此本 Skill 尚未在官方 3 个隐藏正式案例上实测，也未宣称与官方基线模型之间的隐藏案例对比分数。
