# 检索覆盖率与遗漏分析 Skill

给检索/综述工作用的可复用 Skill：以**冻结的参考集合**为分母，计算命中矩阵、覆盖率与遗漏率，给**每一条未命中的参考条目**可审计的漏检归因，并说明**补检新增查询式**的边际收益与残余遗漏。不编造检索、不把"未命中"写成"不相关"，也不允许用结果反推分母。

## 文件

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | Skill 入口说明（frontmatter + 工作流程与诚实边界） |
| `scripts/coverage.py` | 确定性计算：命中规则、覆盖分母/分子、漏检分类、按轮次计算补检收益（与记录顺序无关），输出 analysis JSON |
| `scripts/assemble_result.py` | 把 analysis + case 元信息组装成 `result.json`（保留 output_contract 字段 + case_id） |
| `validate_output.py` | 校验 result.json 的结构与算术一致性，`RESULT: VALID/INVALID` |
| `references/method.md` | 口径与分类规则说明 |
| `examples/minimal_config.json` | 合成示例输入（4 条参考项、3 条查询、4 条记录） |
| `examples/case.json`、`examples/expected_result.json` | 示例 case 与预期输出 |
| `tests/run_self_tests.py` | 54 项自测（示例 + Crossref/EuropePMC/中文/Schema 对抗夹具） |

## 快速开始

```powershell
python -B scripts\coverage.py examples\minimal_config.json --out analysis.json
python -B scripts\assemble_result.py --case examples\case.json --analysis analysis.json --out result.json
python -B validate_output.py result.json --case examples\case.json
python -B tests\run_self_tests.py
```

## 输入约定

`minimal_config.json`（或题面给定的 case 材料）中需含：

- `reference_set.items`：冻结参考条目；`id / doi / title / authors / year`，可选 `indexed_by`、`reason`（如 `retracted`、`not_available_metadata_only`）。
- `records`：检索记录；`id / title / authors / year / source / query_id`，可选 `doi`、`pmid`、`round`。
- `queries`：`id / expression / field / time_window / source`，可选 `round`（> 1 为补检；查询未标 round 时以该查询记录中最大的 `round` 为准）。
- `case_id`、`research_question`、`frozen_version`。

输出字段：`coverage{denominator,numerator,coverage,omission_rate}`、`coverage_before_supplementary`、`supplementary`（每条补检查询的 `covered_reference_items` / `already_covered` / `newly_covered` / `newly_covered_ids` / `marginal_gain` / `coverage_after`）、`coverage_after_supplementary`、`per_query`、`hit_matrix`（含 `query_id` / `round` / `all_matches`）、`missed_classification`、`residual_omissions`、`candidates`、`limits`、`evidence`；`result.json` 再保留 `case_id`、`result`、`evidence`、`status`、`uncertainties`。

## 诚实边界

- 缺参考集时 `coverage` 为 `null`、`status=unable_to_determine`，不编造分母或数字。
- 仅有参考集、未提供检索记录（`records` 缺失或无查询无记录）时：计算参考集统计，`coverage` 标为 `null`（`status=unable_to_determine`），不填 0 或 100；若已提供查询且检索返回 0 条记录（`queries` 非空且 `records=[]`），则 `coverage=0.0`（`status=partial`）并在 `limits` 标注零命中待复核，不代表文献不存在。
- 未命中仅说明"当前检索未覆盖"，不代表文献不相关。
- 漏检原因无完整记录或存在近似标题作者/年份冲突（`ambiguous`）时归 `inconclusive`，并进入 `uncertainties`。
- 补检收益按新增覆盖数/分母计算；新增覆盖只统计此前各轮查询都未返回的条目，与记录列表顺序无关；空转查询如实给 0。
- 匹配支持 DOI、PMID、PMCID、arXiv（含 `10.48550/arXiv.*`）精确匹配，清除 HTML/JATS 标签并支持中文 2-gram 近似匹配；作者支持 `Smith, J.`、`John Smith`、Crossref `{"family","given"}`、EuropePMC `authorString`/`authorList` 与机构作者；标题相同但有效 DOI/PMID 或作者/年份冲突时标 `ambiguous` 人工裁决；年份取前四位数字（如 `2018a` 视为 2018）。
- 撤稿/不可用条目从分母剔除并写明原因，不计作命中。
- 示例数据为合成数据，非真实文献结论。
