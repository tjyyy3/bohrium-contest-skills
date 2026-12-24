# SUBMISSION

## 好任务

系统性文献综述的核心难点在于流程可复核性，而非单次检索或生成一段流畅总结。通用 Agent 在实际综述中常见问题包括：检索式退化为简单关键词串且缺少字段/时间窗/语言限制；纳排标准在筛选中途被悄悄放宽或未记录排除理由；将无法获取全文的条目误算作纳入或内容排除；质量评价流于空泛而未限定结论边界；综合论断无法回链到纳入研究的具体来源位置，或忽略研究间相互矛盾的证据。本任务要求交付可被 Agent 直接加载调用、且产出可被他人独立重算与复核的系统性文献综述 Skill，具有明确的科研工程价值。

## 好作品

本作品交付 `systematic-literature-review` Skill 包（纯 UTF-8 文本与 Python 标准库脚本，无第三方依赖）：

- **`SKILL.md` 与 `references/protocol_and_rubrics.md`**：规定 PRISMA 2020 对齐的七步流程——PICO/PEO/PCC 问题拆解、多库布尔检索式与检索元数据记录、带版本号与优先级的条款化纳排标准（`IC-*`/`EC-*`）、两轮筛选留痕、结构化提取、领域风险偏倚评价、矛盾核算与诚实边界。
- **`scripts/screen_prisma.py`**：执行确定性去重（DOI → PMID → 归一化标题+年份；作者/年份冲突的近重复保留入 `ambiguous_duplicates`）、题录与全文两轮筛选核算、双人筛选分歧标记，将通过初筛但全文不可得条目严格隔离至 `reports_not_retrieved` 与 `unverified_or_missing_full_texts`，并计算 PRISMA 2020 各节点计数与 5 条平衡方程。
- **`scripts/extract_synthesize.py`**：构建 `extraction_matrix` 与 `quality_appraisal`（支持 `high/moderate/low/unclear` 与 `synthesis_impact`），按 `(outcome_domain, comparison_axis)` 自动识别对立效应方向并生成 `conflict_matrix`，审计每条 `synthesis.claims` 是否仅引用已纳入研究并附带 `evidence_locators`，同时显式分离 `material_facts`、`reasonable_inferences` 与 `undetermined` / `research_gaps`。
- **`scripts/assemble_result.py` 与 `validate_output.py`**：组装保留 `case_id`、`output_contract` 字段及诚实 `status`（`success` / `partial` / `unable_to_determine`）的 `result.json`；`validate_output.py` 支持任意 JSON-Schema/列表/字典形态的 `output_contract` 校验，并强制检查 PRISMA 算术平衡、排除理由、回链完整性、矛盾核算、`NaN`/`Inf` 禁用与状态诚实性。

## 好效果

- **合成示例端到端运行**：在合成临床 RAG 示例（`examples/sample_case.json` + `examples/sample_input.json`，非正式比赛案例）上执行完整流水线：`SCREENING_OK: identified=7 dup=1 screened=6 ta_in=5 not_retrieved=0 ft_assessed=5 included=4`、`SYNTHESIS_OK: extracted=4 appraised=4 conflicts=1 claims=3 backlink_errors=0`、`ASSEMBLE_OK: case_id=example-slr-rag-clinical-001 status=success`，`validate_output.py` 输出 `RESULT: VALID (0 errors, 0 warnings)`，并自动捕获 `S01/S04`（正向）与 `S02`（负向）在 `factual_accuracy` 上的冲突进入 `conflict_matrix`。
- **离线自测全通过**：运行 `python -B -X utf8 tests/run_self_tests.py` → **8/8 项测试通过**（正常端到端与 CLI 闭环、对立研究自动检测与强制校验、缺失全文隔离与 `partial` 降级、未裁决双人分歧与规则优先级冲突、空检索 vs 缺失语料区分、畸形 JSON/`NaN` 非法值退出码 `2`、多种 `output_contract` Schema 形态、以及 PRISMA 算术/回链/排除理由对抗篡改拦截）。
- **诚实说明**：本地未接入平台内部正式 3 案例评测及基础 Agent 实跑环境，以上实测仅覆盖合成示例与离线自测夹具；正式三案例及与基础 Agent 的对照结果以平台 Harbor 评测为准。
