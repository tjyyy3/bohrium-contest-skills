# 合成示例（非官方案例）

`example_input/` 是本地人为构造的小型合成数据，仅用于演示调用方式与离线自检；不是官方隐藏案例，也不是任何真实研究的数据。

## 运行

在包根目录执行：

```bash
python3 -B -X utf8 scripts/run_viz.py --input examples/example_input --output /tmp/viz-example
```

安装到 `/skills/weekly-skill` 后：

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_viz.py --input /input --output /app/output
```

## 输入

- `case.json`：任务说明、`target` 与 `output_contract.result_json_fields`；
- `data.csv`：12 行合成观测（`sample_id`、`group`、`batch`、`temperature`、`yield`、`value2`、`note`）。未在题面中给出显式图件列表时，启用数据驱动 `auto_plan`（含分组比较、分布、小提琴图、散点+OLS 回归、数值相关热图及多面板综合出版图 A–D），并自动生成图表选型与排除理由。

## 示意输出（示例说明，非正式案例结果）

运行后在输出目录生成：
- `result.json`：包含 `status="ok"`、14 项 `validation` 全通过、动态绑定的 9 个契约字段、`chart_selection`、`accessibility`、`data_consistency` 等；
- `figures/fig*.{png,pdf,svg}` 与 `figures/manifest.json`：每幅图同步导出 PNG（300 dpi）、PDF（TrueType 嵌入）、SVG，并附独立图注、编码映射、误差线定义、布局/色盲灰度/源数据一致性审计；
- `report.md`、`tables/inventory.csv`、`tables/data_dictionary.csv`、`tables/cleaned_00.csv`、`tables/audit_00.csv`、`trace.jsonl`、`trace.md`；
- `code/reproduce_figures.py`、`code/*.py`、`inputs/`、`reproduce_manifest.json`。

## 完整离线自检

```bash
python3 -B -X utf8 scripts/validate_package.py --run-example
```
