# literature-screen-rank (`challenge-2dd1f64c`)

面向科研文献初筛与优先级排序的可复用 Agent Skill：支持显式纳排条款台账、原文逐字证据定位、预印本与正式版智能归并、审稿/导出观点冲突裁定、边界文献分流、精确 100 分加权排序、7 级确定性平局处理与动态 `output_contract` 绑定。

## 环境与依赖
- 仅使用 Python 3 标准库（零第三方依赖、无需联网、无需 API Key）。
- 推荐始终使用 `python -B -X utf8` 运行（禁止生成 `__pycache__`，确保跨平台 UTF-8 一致性）。

## 目录结构
- `SKILL.md`：Skill 主入口、适用条件、双模式执行流程、判定与降级规则。
- `scripts/screen.py`：核心引擎，提供 `inspect` 与 `run` 子命令，支持内嵌 JSON 及外部 JSON/JSONL/CSV/TSV/BibTeX 候选清单导入与 `--plan` 语义条款原文机械核验。
- `validate_output.py`：独立严格校验器（覆盖率守恒、分数精确加和、7 级排序单调性、原文偏移逐字复核、动态 `output_contract` 检查）。
- `references/criteria_and_scoring_spec.md`：标签体系、多维度加权评分公式、去重规则、冲突裁定与 `screening_plan.json` 规范。
- `examples/minimal_case.json` & `examples/minimal_expected_summary.md`：最小调用示例（明确标明为合成示意输入，非正式考题）。
- `tests/run_self_tests.py`：10 组单元/集成/对抗自测套件。
- `tests/run_ablation.py`：本地可控 3 领域合成基线-消融对照脚本（B0/B1/A1 vs Full Skill v2）。
- `SUBMISSION.md` & `GITHUB_URL.txt`：提交说明与公开仓库链接。

## 快速开始
```bash
# 1. 检查输入结构与 output_contract
python -B -X utf8 scripts/screen.py inspect --case examples/minimal_case.json

# 2. 执行筛选、归并、冲突裁定与排序
python -B -X utf8 scripts/screen.py run --case examples/minimal_case.json --out out_example

# 3. 严格校验产物
python -B -X utf8 validate_output.py --dir out_example --case examples/minimal_case.json

# 4. 运行完整自测与本地可控消融基准
python -B -X utf8 tests/run_self_tests.py
python -B -X utf8 tests/run_ablation.py
```

## 输出产物
运行 `scripts/screen.py run` 后在 `--out` 目录生成：
- `result.json`：含 `case_id`、`status`、`status_reason`、`result`、`claims`、`uncertainties`、`sources`、`errors`、`change_records` 以及动态绑定的全部 `output_contract` 字段。
- `screened.json`：核心筛选、排序、归并、冲突与分流结果。
- `screening_report.md`：面向人工复核的 Markdown 审计报告。

## 限制说明
- 仅在给定有限文献快照上离线运行，不访问在线文献数据库，不补造缺失元数据或未提供的全文证据。
- 纯规则模式下对高度改写的隐式同义表述敏感，复杂真实论文案例推荐配合 `SKILL.md` 中的模式 B（Agent 生成 `screening_plan.json` + 引擎机械核验原文引文）。
