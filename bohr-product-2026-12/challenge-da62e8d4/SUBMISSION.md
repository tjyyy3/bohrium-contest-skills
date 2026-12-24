# 论文数值方法的运行与验算 Skill（`challenge-da62e8d4`）

本作品面向 Bohrium Playground `challenge-da62e8d4`（论文数值方法的运行与验算 / Running and Validating Numerical Methods from Research Papers），聚焦“参数/代码/指标验算与差异归因”子场景，提供全流程结构化、可离线验证、带来源定位与诚实不确定性边界控制的 Agent Skill。

## 好任务

在论文复现与数值方法验证场景中，即使实测数值表面接近论文表格，如果论文正文/附录、代码仓库默认值与实际运行环境存在隐蔽不一致，仍无法确认方法真正复现。科研人员与评审者需要同时回答四个紧耦合的问题：
1. **找得齐**：论文声明的代码、数据、参数、依赖与许可证是否已定位到具体来源，缺失的原始数据集或上游仓库是否显式登记而非跳过；
2. **跑得对**：各候选数值方法实际使用的参数与环境，究竟是论文明确给出（`paper_explicit`）、从代码推断（`inferred_from_code`）还是自行设定（`self_set`），与代码默认值之间是否存在冲突；
3. **对得上**：实际运行候选方法得到的指标，按事前声明的绝对/相对容差（`abs_tol` / `rel_tol`）比较后属于精确一致、容差内一致、显著偏离还是不可复现；
4. **讲得清**：偏差由参数不一致、环境漂移、数值实现差异、合成代理试验范围限制还是缺失材料引起，并保留可重算的命令、种子、SHA-256 与日志边界，绝不把合成试验误报为原作者代码、物理实验或全量基准（如全量 PMLB）的复现。

## 好作品

本 Skill（`paper-reproduction-and-method-verification`）全部采用 Python 标准库实现，零外部强依赖，兼容 Harbor 运行约定（`/input` -> `/app/work` -> `/app/output/result.json` 与 `output_contract`）及离线 CLI 独立运行：

- **`SKILL.md` 与 `references/`**：定义 8 条非妥协核心原则、6 步 CLI 工作流、4 级差异分类法（`exact` / `within_tolerance` / `divergent` / `unreproducible`）、6 类可核验归因口径与 Harbor 边界约定。
- **`scripts/inspect_case.py`**：读取 `case.json` 与 `task.md`，解析 `case_id` 与 `output_contract`，递归盘点输入文件并计算 SHA-256，使用 AST 静态提取候选 `.py` 脚本结构，并探测离线 PDF 文本提取工具（缺失时不猜测或伪造内容）。
- **`scripts/extract_claims.py`**：构建带 `source_locator` 和事前容差的指标清单（`claims`），审计参数来源三分法（`paper_explicit` / `inferred_from_code` / `self_set`）与跨来源冲突，登记 `artifact_inventory`、`missing_artifacts` 及 `trial_scope`（如 `synthetic_proxy`）。
- **`scripts/check_environment.py`**：真实采集运行环境快照（Python 版本、OS/架构、CPU 核数、已安装科学库版本、确定性环境变量与输入文件哈希），并与声明环境逐项比对。
- **`scripts/run_candidates.py`**：在隔离超时子进程中真实执行候选数值方法，解析有限数值指标（拒绝 `NaN`/`Inf`），缺失代码或数据时诚实标记 `missing_artifact` 而不虚构运行结果；同时对可运行候选执行同种子可重复性检查、跨种子敏感度检查与候选参数差异对比。
- **`scripts/compare_reproduction.py`**：完成候选指标与论文目标的事前容差比较、双候选两两差值对比、面向单候选的证据化差异归因、分级结论判定（`reproducible` / `partially_reproducible` / `not_reproducible` / `insufficient_evidence` / `failed`），并输出 `result.json`、`reproducibility_report.md` 及 `output_contract` 声明的全部交付文件（如 `.csv`/`.md`/`.json`）。
- **`scripts/validate_output.py`**：动态校验 `output_contract` 交付文件存在性与非空性、`case_id` 一致性、有限浮点约束、禁用占位符检查、`candidate_runs` 与 `metric_comparisons` 一致性，以及 `synthetic_proxy`/`missing_artifacts` 下的防越界检查（禁止 `full_original_reproduction_claimed=true`）。
- **`examples/sample_case/`**：提供可独立复跑的阻尼谐振子合成对照示例（Paper-Faithful RK4 vs Repo-Default Forward Euler）与离线示意输出 `examples/sample_output_result.json`。

适用限制：离线脚本通过子进程执行可运行候选脚本并解析 JSON 或 `key=value` 输出；若正式输入为仅含扫描版 PDF 而无本地 PDF 解析工具的案例，脚本会如实报告 `extraction_unavailable` 与 `missing_artifacts`，需结合可用文本或上游材料进一步人工补充。

## 好效果

全部功能已通过 `python -B -X utf8 tests/run_self_tests.py`（7 项自测全部通过）及 CLI 端到端示例验证：

1. **双候选正常复现与差异归因（`test_1_normal_reproduction_and_candidate_divergence` + CLI 端到端实测）**：在 `examples/sample_case` 上实跑两个候选方法，`cand_paper_rk4`（`dt=0.01, gamma=0.15, rk4`）实测 `trajectory_rmse=3.9e-09`、`final_position=0.1172907417`、`final_energy=0.1065699252`，三项均 `within_tolerance`；`cand_repo_euler`（`dt=0.05, gamma=0.25, forward_euler`）三项均 `divergent`，归因准确识别 `parameter_mismatch`（仅针对实际存在参数偏离的候选，不误伤 `cand_paper_rk4`），`verdict="partially_reproducible"`，`full_original_reproduction_claimed=false`，并生成 `result.json`、`reproducibility_report.md`、`comparisons.csv` 通过 `validate_output.py`（`ok=true`）。
2. **数值偏离判定（`test_2_exact_and_divergent_not_reproducible`）**：参数与论文一致但核心指标超出事前容差时，正确分类为 `divergent` 并给出 `verdict="not_reproducible"`，且动态生成自定义契约文件 `custom_report.md`。
3. **缺代码/缺数据诚实拒答（`test_3_missing_data_and_code_honest_refusal`）**：缺少候选脚本或数据集时，不编造任何指标，`run_status="missing_artifact"`、`discrepancy_class="unreproducible"`、`status="insufficient_evidence"`、`verdict="insufficient_evidence"`，并在 `missing_artifacts` 与 `cannot_determine_items` 中如实列出缺口。
4. **畸形 JSON 与非有限值（`NaN`）拦截（`test_4_malformed_json_and_nonfinite`）**：畸形 `case.json` 不崩溃并输出 `status="failed"`、`verdict="failed"` 诊断文件；候选输出 `loss=nan` 时标记 `non_finite_output` 与 `unreproducible`，保证输出 JSON 严格有限。
5. **空输入稳健处理（`test_5_empty_input`）**：空对象 `{}` 输出 `status="insufficient_evidence"`、`verdict="insufficient_evidence"`，不伪造声明或指标。
6. **校验器反向拦截与包卫生（`test_6_validator_rejects_violations`、`test_7_package_hygiene`）**：`validate_output.py` 成功拦截 `case_id` 不匹配、缺失契约文件、占位符（`TODO`）、失败候选伪造 `within_tolerance` 及合成试验下越界宣称 `full_original_reproduction_claimed=true`；包内全部为 UTF-8 文本文件，无 `__pycache__`/`.pyc`/二进制文件/软链接，文件数与总大小均满足限制。
7. **未测说明**：公开题目未包含官方 3 个隐藏正式测评案例及白板，因此本 Skill 尚未在官方隐藏案例上实测，也未宣称与基础 Agent 在隐藏案例上的实测对比分数。
