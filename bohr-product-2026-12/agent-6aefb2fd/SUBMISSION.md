# 提交说明：多步骤数据分析 Agent（agent-6aefb2fd）

## 好任务

- 任务是端到端多步骤科研数据分析：清点输入（含表格/SQLite 数据库）→ 清洗 → 统计推断 → 制图 → 报告与问题回答，并要求保留输入、规则、中间结果、代码/流程、检查与失败处理，输出与 `output_contract` 对齐的 `result.json`。
- 难点是跨步骤一致性和诚实性：每一步结果必须能回溯到清洗后数据与证据路径；问题中既可能有可支持的分析，也可能有缺数据/缺模型的问题；还需要处理多表/数据库与异常输入。
- 本 Skill 用统一流水线 + 逐步骤记录 + 问题可支持性判定（`supported`/`unsupported`）应对；对不可支持的问题不编造。

## 好作品

- 单入口 Skill：`python3 -B scripts/run_pipeline.py --input /input --output /app/output`（可选 `--alpha 0.05`、`--no-figures`）；`SKILL.md` 说明输入/调用/流程/输出/失败与限制。
- 能力：自动清点 CSV/TSV/JSON、可读 XLSX 与 SQLite 表；规则/工单驱动的无插补清洗（逐值审计）；描述统计、组间/配对比较、假设检查、效应量、Pearson/Spearman、OLS、BH 校正、情景/反事实预测；出版级图件（PNG 300 dpi/PDF/SVG，图注/编码/布局检查）；中文报告与逐问题回答。
- 可追溯：`trace.jsonl`/`trace.md` 记录真实步骤、输入清点、清洗、统计、制图、验证与限制（不编造工具调用）；每条回答带证据路径；每幅图有 manifest 与可复算元数据。
- 诚实性：缺失不插补、异常值只标记；情景/回归注明观察性关联、非因果；无法映射的问题标 `unsupported` 并说明（例如“请预测明年的市场行情”）；空输入或损坏输入时诚实输出 `status="failed"`、保留 `errors` 并照常写入 `reproduce_manifest.json` 与通过写后契约审计；不读取隐藏答案/他人方案。
- 复现与契约绑定：输出目录附带 `reproduce_manifest.json`、`inputs/` 原始快照与 `code/` 脚本快照（SHA-256 校验）；`build_result` 动态绑定 `output_contract` 字段并执行写盘后回读审计（`validation.passed=true`、`n_fail=0`），轨迹 `trace.jsonl` 行数与 `pipeline` 严格一致。
- 提交物为纯文本（无二进制、无 `__pycache__`、无凭据/密钥、无预制正式答案），`GITHUB_URL.txt` 提供公开 GitHub 目录链接。

## 好效果

以下为本地合成测试与打包校验器实测结果（`python -B -X utf8 scripts/validate_package.py --run-example`，共 117/117 项通过，0 失败；非官方评测分数）：

- 打包示例（合成数据 `examples/example_input`）：`status="ok"`，写后契约/复现包审计 `validation.passed=true`（`n_fail=0`），产出 30 个登记文件（含 4 幅图 PNG/PDF/SVG、`reproduce_manifest.json`、`inputs/`、`code/` 与 18 步 `trace.jsonl`）；Q1 情景与 Q2 相关为 `supported`，Q3 “请预测明年的市场行情。”为 `unsupported`，不编造。
- 多表 SQLite 对抗测试（合成 `lab.sqlite`，含 `experiments` 与次表 `batch_log`、单位混用 `mg`/`g` 与 `K`→`C`、重复主键去重、`NA`/`<LOD`、离群值、分组柱状图与 19 个动态 `output_contract` 字段）：`status="ok"`、`validation.passed=true`（`n_fail=0`）、28 个登记文件、19 个契约字段全部直接/别名绑定（0 个 fallback）；Q1 回归方向（`response ~ dose`）、Q2 组间比较、Q3 数据质量/缺失/重复/离群问答、Q4 次表 `batch_log` 相关性为 `supported`，Q5 未实现生存分析/市场预测为 `unsupported`。
- 纯数值表测试（无分类分组列，`inference=[]`）：`status="ok"`、`validation.passed=true`（`n_fail=0`）、26 个登记文件、6 个契约字段齐备。
- 空输入与损坏输入（坏 JSON + 非法 SQLite）烟雾测试：退出码均为 0，`status="failed"` 且保留完整 `errors`、`reproduce_manifest.json`、`trace.jsonl` 与 `validation.passed=true`（`n_fail=0`），不崩溃、不编造。
- 未运行官方隐藏案例/查看他人提交，故不声称官方分数；以上均为本地可复现自测。

## 文件清单

- `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`、`requirements.txt`；
- `scripts/run_pipeline.py`：唯一命令行入口；
- `scripts/sci_core.py`、`scripts/stats_core.py`、`scripts/viz_core.py`：清点/清洗/契约、统计、图件；
- `scripts/validate_package.py`：静态规范、示例端到端与空输入自测；
- `examples/example_input/`：`case.json`、`data.csv`（含 1 个不可回答的问题）；
- `examples/README.md`：调用方式与示意输出（非正式答案）。

## 自检与复现

```bash
python3 -B scripts/validate_package.py --run-example
python3 -B scripts/run_pipeline.py --input examples/example_input --output /tmp/agent-example
```

## 风险与边界

- 隐藏案例若要求当前未实现的模型/图型（如生存分析、混合效应、因果识别、复杂时间序列、专门领域图），会在报告/限制中说明，不会伪装成已完成；可能需要针对题面扩展 `run_pipeline.py`。
- SQLite 读取会自动清点所有可读表，但多表关联/跨表主外键推断若超出自动策略，需要题面规则补充；当前未读取官方数据库，需在真实案例中验证。
- 隐藏 `output_contract` 字段名未知时，`build_result` 保留字段并附摘要占位，可能无法达到评分器对特定字段结构的期望；需要真实案例时再对齐。
- 官方隐藏输入/评分器未在本地运行；不声称隐藏案例通过。
