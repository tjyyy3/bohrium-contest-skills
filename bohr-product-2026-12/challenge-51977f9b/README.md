# 系统性文献综述 Skill (`systematic-literature-review`)

面向科研系统性文献综述与前瞻性综述方案的 PRISMA 2020 可复现 Skill，采用 **2 条强制命令闭环**（`run_review.py` -> `validate_output.py`），覆盖 **PICO/PECO/PEO/PCC 问题拆解 -> 可执行布尔检索式 -> 版本化纳排标准与冲突优先级 -> 去重（含预印本与正式发表版消歧）与两轮筛选日志 / PRISMA 2020 守恒核算 -> 结构化证据提取与原文摘录 -> RoB2/ROBINS-I/NOS 偏倚评价与 GRADE 证据确定性校准 -> 受控定量 Meta 分析（$I^2$ / 固定效应 / DerSimonian-Laird 随机效应，严禁混池不兼容结局）或叙述综合 -> 冲突证据矩阵与动态 `output_contract` 对齐**。

## 目录结构（15 个纯 UTF-8 文本文件，零第三方依赖）

| 文件 | 说明 |
| --- | --- |
| `SKILL.md` | Skill 主规范（YAML frontmatter、Harbor `/skills/weekly-skill` 绝对路径与 2 命令闭环、PRISMA 2020 与综合规则） |
| `references/protocol_and_rubrics.md` | PICO/PECO/PEO/PCC 模板、PRISMA 2020 守恒方程、RoB2/ROBINS-I/NOS 与 GRADE 量表、Meta 分析混池门控与状态校准矩阵 |
| `scripts/run_review.py` | 强制命令 1：统一入口，串联 `screen_prisma` -> `extract_synthesize` -> `assemble_result` 与 `/input/case.json` 对齐 |
| `scripts/common.py` | 公共标准库工具（`sys.dont_write_bytecode=True`、严格有限 JSON、DOI/PMID/arXiv/标题归一化、预印本识别、嵌套路径解析） |
| `scripts/screen_prisma.py` | 确定性去重（预印本被正式发表版取代、DOI/PMID/arXiv/标题+年份）、多报告研究核算、两轮筛选与 PRISMA 2020 计数 |
| `scripts/extract_synthesize.py` | 结构化提取与 `verbatim_quote`、RoB2/ROBINS-I/NOS 评价一致性检查、受控 Meta 分析（FE/DL-RE/$Q$/$I^2$/$\tau^2$）与 GRADE 校准 |
| `scripts/assemble_result.py` | 动态 `output_contract` 对齐（JSON Schema/嵌套路径/`contract_fields`）、`change_records` 透传与诚实状态校准 |
| `validate_output.py` | 强制命令 2：严格校验器（任意 `output_contract`、PRISMA 10 项守恒、混池合法性、回链完整性、有限 JSON 与状态诚实性） |
| `examples/sample_case.json` | 合成示例 `case.json`（含 JSON-Schema `output_contract`，非正式比赛案例） |
| `examples/sample_input.json` | 合成示例输入（7 条题录含 1 去重、1 初筛排除、1 全文排除、4 纳入、对立研究与 SE/原文摘录） |
| `examples/expected_result.json` | 由 `scripts/run_review.py` 实际运行合成示例生成的参考输出 |
| `tests/run_self_tests.py` | 离线对抗与回归自测套件 |
| `SUBMISSION.md` | 提交说明（好任务 / 好作品 / 好效果） |
| `GITHUB_URL.txt` | 公开仓库目录链接 |
| `README.md` | 本说明文档 |

## 快速开始

```bash
# Harbor 运行环境（Skill 挂载于 /skills/weekly-skill，工作目录 /app/work）
python3 -B -X utf8 /skills/weekly-skill/scripts/run_review.py /app/work/review_input.json --case /input/case.json --out /app/output/result.json
python3 -B -X utf8 /skills/weekly-skill/validate_output.py /app/output/result.json --case /input/case.json

# 本地验证合成示例与全部离线自测
python -B -X utf8 scripts/run_review.py examples/sample_input.json --case examples/sample_case.json --out _work/result.json
python -B -X utf8 validate_output.py _work/result.json --case examples/sample_case.json
python -B -X utf8 tests/run_self_tests.py
```

## 诚实与复核边界

- 不联网伪造检索、不补造缺失全文或未观测统计量；实际输入文件与原论文是唯一事实依据。
- 通过初筛但无法获取全文的条目严格隔离至 `reports_not_retrieved` 与 `unverified_or_missing_full_texts`，严禁进入 `included_studies`、内容排除或证据综合。
- 不兼容的结局指标、单位、效应尺度或研究设计严禁强行定量合并，自动回退为叙述综合并记录原因。
- `examples/` 为合成临床 RAG 示例，仅用于展示接口与流水线，不代表任何正式评测案例或真实临床结论。
