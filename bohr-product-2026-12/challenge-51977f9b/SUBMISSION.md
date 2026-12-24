# SUBMISSION

## 好任务

系统性文献综述的核心难点在于流程可复核性与证据边界约束，而非单次检索或生成一段流畅总结。通用 Agent 在实际综述中反复出现的问题包括：检索式退化为简单关键词串且缺少字段、时间窗与语言限制；纳排标准在筛选中途被悄悄放宽或缺失排除理由；未能区分预印本与正式发表版或同一研究的多篇报告；将无法获取全文的条目误算作纳入或内容排除；质量评价流于空泛、与领域风险判断矛盾；强行定量合并指标/单位/尺度/设计不兼容的结局；以及综合论断无法回链到原文位置或未记录方案修订。本任务要求交付可被 Agent 直接加载调用、且产出可被他人独立重算与复核的系统性文献综述 Skill，具有明确的科研工程价值。

## 好作品

本作品交付 `systematic-literature-review` Skill 包（共 15 个纯 UTF-8 文本与 Python 标准库文件，零第三方依赖，所有脚本启用 `sys.dont_write_bytecode = True`），面向 Harbor 运行环境采用 CWD 无关的绝对路径（`/skills/weekly-skill/...`）与 **2 命令强制闭环**：

1. **`SKILL.md` 与 `references/protocol_and_rubrics.md`**：定义 PRISMA 2020 对齐的端到端与前瞻性方案规范——覆盖 PICO/PECO/PEO/PCC 拆解、可执行多库布尔检索式、带版本号与优先级的 `IC-*`/`EC-*` 条款、预印本与正式版消歧及多报告研究核算、原文摘录（`verbatim_quote`）与精确来源定位、RoB 2 / ROBINS-I / NOS 偏倚评价与 GRADE 确定性校准、受控定量 Meta 分析与叙述综合门控，以及诚实状态边界。
2. **强制命令 1 — `scripts/run_review.py`**（内部编排 `screen_prisma.py` -> `extract_synthesize.py` -> `assemble_result.py` 及 `common.py`，零闲置脚本）：
   - `screen_prisma.py`：确定性去重（预印本被正式发表版自动取代 `preprint_superseded_by_published` -> 归一化 DOI -> PMID -> arXiv ID -> 归一化标题+年份；近重复冲突保留入 `ambiguous_duplicates`）、多报告单研究归并（区分 `studies_included` 与 `reports_of_included_studies`）、两轮筛选留痕与未裁决双人分歧标记，并严格隔离无法获取全文条目至 `reports_not_retrieved` / `unverified_or_missing_full_texts`（禁止作为纳入或内容排除）。
   - `extract_synthesize.py`：构建含 `verbatim_quote` 的 `extraction_matrix` 与 `quality_appraisal`（支持 RoB 2 / ROBINS-I `serious_risk`/`critical_risk` / NOS 评分及最差领域一致性检查）；按 `(outcome_domain, comparison_axis)` 严格门控定量合并（仅当 `k >= 2` 独立研究且指标、单位、效应尺度与研究设计族兼容且具备有效方差/SE/95% CI 时，方计算逆方差固定效应、Cochran $Q$、$I^2$、DerSimonian-Laird $\tau^2$ 与随机效应模型；比值类指标 `OR`/`RR`/`HR` 严格在对数尺度合并后 `exp` 反变换；不兼容结局强制回退 `narrative_synthesis`）；自动检测对立效应方向生成 `conflict_matrix` 并审计 GRADE 确定性与回链完整性。
   - `assemble_result.py`：支持 JSON Schema（`required`/`properties`）、包装字典与嵌套点分路径（`contract_fields`）的动态 `output_contract` 对齐，完整透传 `change_records` 与原文摘录，并执行诚实状态校准（不将含少数已隔离未获全文的完整综述或完整前瞻性协议误降级为 `partial`，同时对零评估/多数未获全文/未决分歧/待筛/缺提取/回链错误严格降级）。
3. **强制命令 2 — `validate_output.py`**：执行任意 `output_contract`（含嵌套点分路径）、PRISMA 2020 全链路 10 项守恒（含空 `screening_log` 绕过拦截、按库与按排除理由加总守恒）、Meta 分析合并合法性、回链完整性、有限 JSON（拒绝 `NaN`/`Inf`）及状态诚实性校验。

## 好效果

- **合成示例 2 命令端到端闭环**：在合成临床 RAG 示例（`examples/sample_input.json` + `examples/sample_case.json`，非正式比赛案例）上执行：
  - 命令 1 输出：`REVIEW_OK: case_id=example-slr-rag-clinical-001 status=success identified=7 dup=1 screened=6 not_retrieved=0 included=4 extracted=4 appraised=4 pooled=1 conflicts=1 claims=3`；
  - 命令 2 输出：`RESULT: VALID (0 errors, 0 warnings)`，自动识别 `factual_accuracy` 轴上 `S01/S04`（正向）与 `S02`（负向）对立并给出高异质性随机效应提示（$I^2 > 90\%$），同时对单研究结局 `citation_grounding` 自动回退叙述综合。
- **离线自测与对抗验证全通过**：运行 `python -B -X utf8 tests/run_self_tests.py` → **14/14 项测试通过（0 失败）**，覆盖：CWD 无关 2 命令闭环、矛盾证据强制核算、未获全文隔离与状态诚实校准（少数未获全文不误降级 vs 全量/严格模式/误内容排除拦截）、未裁决分歧与规则优先级、空检索/缺失语料/前瞻性协议区分、畸形 JSON/`NaN`/占位符拦截、JSON Schema 与嵌套点分 `output_contract`、PRISMA 10 项守恒与空 `screening_log` 绕过拦截、预印本与正式发表版消歧、多报告单研究守恒、对数比值与加性 Meta 分析解析验证、不兼容指标/单位/尺度/设计严禁混池、PECO/ROBINS-I/NOS/GRADE 一致性审计，以及 `change_records` 与 `verbatim_quote` 透传。
- **诚实说明**：本地未接入平台内部正式 3 案例评测及基础 Agent 实跑环境，以上实测仅覆盖合成示例与离线自测夹具；正式三案例及与基础 Agent 的对照结果以平台 Harbor 评测为准。
