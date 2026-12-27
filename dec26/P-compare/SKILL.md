---
name: evidence-matrix
description: Compare multiple scientific papers against a common research question. Use for cross-paper extraction, method matrices, comparability checks, conflicting results and evidence synthesis. 多文献对照、条件对齐、逐格溯源与冲突核查。
---

# 先确定比较口径，再读数

用于多份科研材料回答同一问题。每个案例独立处理。交付按案例原字段组织的比较矩阵、条件判定和有定位的结论。材料不足时保留可核实部分。

## 1　读任务和全部原件

先读 `/input/case.json`、`/input/task.md`、`/input/comparison-workorder.json`，逐条列出指定论文、问题、字段、证据范围、单位、输出类型与文件。核对实际目录。对照每份正文、补充材料、表头脚注和更正声明。事实依据为原件，领域标签不作证据。

从安装目录调用。先留下可修订的部分结果。下列命令均在同一案例内运行。

```bash
python -B /skills/weekly-skill/scripts/run.py --input /input --work /app/work --out /app/output
```

首轮通常返回 1。查看 `/app/work/inspect.md` 中的来源清单、候选值与缺口，再查 `index.md` 和原文件。脚本只把明确的标注和简单表格自动入列。名单遗漏、文件错配、解析错误须先解决。扫描页、跨栏、图中数值回到页面核实，能用本地渲染或 OCR 时复看标题、坐标、倍率、误差线、图例。无法读清则标页码及待核位置。没有可读论文时返回无法判断和原因。

## 2　逐格核实，分开独立证据和重复记录

将 `/app/work/review-start.json` 另存为 `/app/work/review.json`。沿用原字段名。`roles` 用内部角色指向案内字段，如 `{"conditions":"dose","result":"yield"}`。`scope` 写目标总体与适用范围，`where` 写固定取值，`vary` 列要比较的因素，`match` 加入版本、划分、基线、剂量、时间点等额外控制项。

- 每篇先定身份。核对 DOI、版本、样本来源及重复图表。重复研究用 `family` 和 `family_reason` 关联。更正覆盖的旧版或无关论文给 `exclude` 写出原因和位置，仍保留原行。版本未决时隔离，同研究多组不得充作多篇独立证据。
- 每行对应一个研究条件。分开队列、方法、数据集、时点与对照。用 `arms` 覆盖组别特有值。核对人、罐、图像、重复测量等观测单位，分别记录独立样本数和技术重复。写清指标公式、原单位、优劣方向、平均方式和实际分母。
- 每格绑定本篇精确 `source_document_id` 和 `paragraph_id`，原编号优先。`cells` 只补缺或纠错，如 `{"result":["p7","81%"]}`。同段多值可用 `pick`。按原文复核自动值，尤其检查数值所属行列、旧值、范围、置信水平与限定词。未检索到先记 `not_located`。核遍材料仍未报告才写 `unreported` 和检索范围。区分不适用、读不清、资料缺失和矛盾。逐篇核实后才设 `reviewed` 为真。
- 将结论写入 `findings`。每条含 `relation`、`text`、`basis` 和 `limits`。`basis` 按行号列出两边的支撑字段。写法与边界见 [GUIDE.md](GUIDE.md)。

## 3　逐对比较，回查结论

对每一对先查任务、指标、单位、材料、污染物和预算，再查数据集及版本、划分、基线、条件、观测单位、共同分母、汇总统计量与问题限定。未报告不等于相同。保留所有不相容和缺失项。不同数据集或染料不合并。只在组内每对都可比时排序。`difference` 为真时脚本可计算原尺度点差，百分数相减用百分点。绝不由点差或区间重叠推断显著性。

先给共同范围内的回答和强度，再给会改变判断的条件差异。区分一致、部分一致、不可比、同口径相反和证据不足。对比双方原话与参照方向，说明哪项差异有证据，哪些原因仅为假设。同口径仍冲突则并列保留，不强行归因。限制外推到未测人群、环境、剂量和时段。

```bash
python -B /skills/weekly-skill/scripts/run.py --input /input --work /app/work --out /app/output --review /app/work/review.json
```

## 4　交付

按上条命令加 `--check` 重读比对。查矩阵是否覆盖每篇每组、每个指定字段和全部成对判定，逐项复算关键差值并追溯两侧原文。错误码 2 查看 `errors` 与 `audit`，错误码 1 仍有待核或材料限制。

按本案 `output_contract` 完成 `/app/output/result.json`，保留 `case_id`、原字段、原类型、主结果、状态及原因、来源、不确定性和变更。脚本是辅助工具。若字段、嵌套、证据格式或图表超出支持范围，直接从原文补齐，按合约重排；将中间稿留在 `/app/work`，保留实际要求的报告和附件。最后执行以下只读核验并人工逐条检查文字约束。已重排的结果不要用生成命令覆盖。

```bash
python -B /skills/weekly-skill/scripts/contract.py --input /input --result /app/output/result.json
```
