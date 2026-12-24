# 提交说明：科研数据清洗与处理（challenge-a0e888fa）

## 好任务

- 任务（题面 revision2）聚焦科研汇总表转写数据的规则驱动清洗：输入包含数据字典、单位/QC 规则、清洗工单及注入的存储/编码/格式故障；必须做到**只清洗、可追溯、可复跑**，**严禁插补缺失/无效值，严禁捏造区间中点，也不得据汇总表推算总体统计量**。
- 核心难点在于“多约束叠加 + 逐值审计一致”：同一列可能同时存在单位换算、区间范围、缺失/检出限标记、硬物理上下限、离群值标记与主键重复；同时必须保证 `result.json`、清洗后 CSV、行级审计表、质量报告、代码环境快照与原始输入快照逐单元格严格一致，并在空表/0行/损坏文件场景下诚实失败而不产生矛盾状态。
- 本 Skill 将规则加载、编码/乱码修复、单位与区间处理、上下文安全去重、IQR+MAD 离群标记、逐单元格原始快照核验、可逆性反算与写后严格自检固化为可复跑流水线。

## 好作品

- **单入口调用**：`python3 -B scripts/run_cleaning.py --input /input --output /app/output`；`SKILL.md` 明确适用边界、输入读取顺序、规则口径、动态 `output_contract` 绑定与失败处置；`scripts/sci_core.py` 与 `scripts/run_cleaning.py` 实现全流程清洗与核验。
- **规则与工单驱动**：支持 JSON/CSV/XLSX 数据字典（自动排除已被加载为规则的字典 CSV，避免误当数据表清洗）、`fields`/`field_rules`/`rules`/`qc_rules`、`workorder.md`（支持单列与组合主键提取）及 `case.json` 中的动态 `output_contract`（含 `result_json_fields`、`required`、`properties` 与文档推断）。
- **核心清洗口径**：
  - **不插补**：`<LOD`、`BDL`、`未检测`、`-999`/空白等统一置空并按原因分类计数，真值 `0` 保留，`imputation="none"`。
  - **区间保留不捏造中点**：识别 `10-20`、`[10, 20]`、`68-77 °F` 等区间表达，保留上下界及区间语义（`midpoint_fabricated=false`），单位换算时同步换算区间上下界并通过反算校验。
  - **单位换算与可逆性**：支持温度（°C/°F/K）、质量/体积/面积/浓度（mg/L、μg/mL、g/m2、mg·L-1 等）、压力/能量/分数等线性换算，修复并验证 `offset = (pf[2] - pt[2]) / pt[1]`，记录 `factor`/`offset` 并在写后核验中复算写出的 CSV 与审计表。
  - **上下文安全去重**：声明主键时严格按声明主键（含组合主键）去重；未声明主键时自动结合批次/时间/站点/分组/指标等上下文字段构成复合键，且对存在测量冲突的自动键组保留行供复核而非静默删行。
  - **离群值标记不删除**：采用 IQR（`[Q1-1.5*IQR, Q3+1.5*IQR]`）与正确修正 Z 分数 MAD（`0.6745*|x-median|/MAD > 3.5`），仅标记并写入 `outliers` 与 `audit`（`action=outlier_flagged`），不删行、不置空。
  - **逐单元格快照核验与严格写后校验**：无占位 `True` 检查；真实复读 `source_snapshot/`、`cleaned_*.csv` 与 `audit_*.csv` 核对每个单元格与原值/修改记录的一致性；`strict_post_write_validation` 检查 JSON 合法性、全部 `files` 存在性与字节数、质量报告一致性和 `status` 与 `validation` 零矛盾（0 行/损坏 CSV 绝不会出现 `status="ok"` + `validation.passed=False`）。
- **可复现与合规**：输出 `code/*.py`、`environment.json`（含 Python/库版本与代码 sha256）、`config.json`、`source_snapshot/` + `snapshot_manifest.json`；提交物全为 UTF-8 纯文本（无二进制/缓存/密钥/预制答案），根目录附 `GITHUB_URL.txt`。

## 好效果

- 在本地使用 `python -B -X utf8 scripts/validate_package.py --run-example` 对全部静态约束、打包示例与合成对抗用例进行端到端实测（注：以下均为本地合成用例自测结果，未运行官方隐藏案例，不代表官方评分）：
  - **静态与打包规范**：UTF-8 纯文本检查、零 `__pycache__`/`.pyc`/二进制文件/软链接、零敏感凭据、文件数与总大小满足约束，全部通过。
  - **合成打包示例 (`examples/example_input`)**：`status="ok"`，`validation.passed=true`（`n_fail=0`），`post_write.passed=true`；7 → 6 行，主键 `sample_id` 去重 1 行，°F→°C 换算反算校验通过，逐单元格原始快照核验通过，`output_contract` 14 个字段全量合规。
  - **对抗与边界实测套件**：覆盖 0 行空表 CSV（`status="failed"`，零矛盾）、损坏/二进制 CSV（`status="failed"` 或部分成功时 `status="partial"`，诚实报错）、区间保留与 °F→°C 区间端点转换（无中点捏造且两端点反算通过）、K→°F 线性偏移反算、上下文字段安全去重（不同 `batch` 不误删，冲突行保留复核，组合主键正确去重）、IQR + MAD 修正 Z 分数阈值核验、动态 `output_contract`（JSON Schema `required`/`properties`）与 SQLite 整数 ID 防浮点化保留，全部通过。

## 文件清单

- `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`、`requirements.txt`；
- `scripts/run_cleaning.py`：唯一命令行入口与严格写后核验；
- `scripts/sci_core.py`、`scripts/stats_core.py`、`scripts/viz_core.py`：规则加载、清洗、区间/单位/去重/离群核心与共享工具；
- `scripts/validate_package.py`：静态规范、示例端到端与多场景对抗测试套件；
- `examples/example_input/`：`case.json`、合成 `measurements.csv`、`data_dictionary.json`、`qc_rules.json`、`workorder.md`；
- `examples/README.md`：调用方式与示意输出（非正式答案）。

## 自检与复现

```bash
python -B -X utf8 scripts/validate_package.py --run-example
python -B -X utf8 scripts/run_cleaning.py --input examples/example_input --output /tmp/cleaning-example
```
