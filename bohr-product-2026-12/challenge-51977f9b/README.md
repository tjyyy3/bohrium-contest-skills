# 系统性文献综述 Skill (`systematic-literature-review`)

面向科研系统性文献综述的可复现 Skill，覆盖 **研究问题拆解 (PICO/PEO/PCC) → 可执行检索式记录 → 版本化纳排标准与冲突优先级 → 去重与两轮筛选日志 / PRISMA 2020 流量核算 → 结构化证据提取矩阵 → 偏倚与质量评价 → 冲突证据矩阵与带原文回链的综合结论** 全链路。

## 目录结构

| 文件 | 说明 |
| --- | --- |
| `SKILL.md` | Skill 主规范（YAML frontmatter、Harbor 执行流程、CLI 与输出契约、异常处理） |
| `references/protocol_and_rubrics.md` | PICO/PEO/PCC 模板、PRISMA 平衡方程、质量评价量表与异常处置矩阵 |
| `scripts/common.py` | 公共标准库工具（UTF-8 JSON 读写、严格 `NaN`/`Inf` 拒绝、DOI/PMID/标题与作者归一化） |
| `scripts/screen_prisma.py` | 确定性去重、两轮筛选日志核算、双人分歧与缺失全文隔离、PRISMA 2020 计数 |
| `scripts/extract_synthesize.py` | 提取矩阵、质量评价汇总、按结局轴自动检测矛盾研究的 `conflict_matrix`、证据回链审计 |
| `scripts/assemble_result.py` | 组装 `result.json`（保留 `case_id`、`output_contract` 字段、诚实 `status` 与 `uncertainties`） |
| `validate_output.py` | 严格校验器（支持任意 `output_contract` Schema、PRISMA 算术、回链、矛盾核算与状态诚实性） |
| `examples/sample_case.json` | 合成示例 `case.json`（含 JSON-Schema `output_contract`，非真实比赛数据） |
| `examples/sample_input.json` | 合成示例完整输入（7 条题录含 1 去重、1 初筛排除、1 全文排除、4 纳入且含对立研究） |
| `examples/expected_result.json` | 由本目录脚本实际运行合成示例生成的参考输出 |
| `tests/run_self_tests.py` | 离线自测套件（正常流程、矛盾证据、缺失全文、未裁决分歧、空检索/空输入、畸形输入、任意契约 Schema 与对抗测试） |
| `SUBMISSION.md` | 提交说明（好任务 / 好作品 / 好效果） |
| `GITHUB_URL.txt` | 公开仓库目录链接 |

## 运行依赖

- Python 3.8+（仅使用标准库，零第三方依赖，离线可运行）
- 推荐以 `python -B -X utf8` 运行，避免生成 `__pycache__`/`.pyc` 并确保 UTF-8 编码。

## 快速开始

```powershell
python -B -X utf8 scripts\screen_prisma.py examples\sample_input.json --out _work\screen.json
python -B -X utf8 scripts\extract_synthesize.py examples\sample_input.json --screen _work\screen.json --out _work\synthesis.json
python -B -X utf8 scripts\assemble_result.py --screen _work\screen.json --synthesis _work\synthesis.json --case examples\sample_case.json --out _work\result.json
python -B -X utf8 validate_output.py _work\result.json --case examples\sample_case.json
python -B -X utf8 tests\run_self_tests.py
```

## 诚实与复核边界

- 不联网伪造检索、不补造缺失全文或未观测结果。
- 通过初筛但无法获取全文的文献进入 `reports_not_retrieved` 与 `unverified_or_missing_full_texts`，不得算作纳入或内容排除，且会阻止 `status.code = "success"`。
- `examples/` 为合成临床 RAG 示例，仅用于展示接口与流水线，不代表任何正式评测案例或真实临床结论。
