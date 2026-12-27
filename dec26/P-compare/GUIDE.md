# 复核指南

先看 `inspect.md` 的来源、行号与候选字段。定位提示按关键词取少量片段，须回查 `index.md` 及原件。下面只需使用本案涉及的选项。完整合成示例见 [review.example.json](review.example.json)。

## 工单与字段

`documents` 可列 `{"source_document_id":"S","path":"corpus/s.md"}`。JSON 文集可用 `documents[] → source_document_id + paragraphs[] → paragraph_id + text`，也可将每段写成含两个 ID 与 `text` 的一条 JSONL。纯文本支持 `[p7] 正文`。无编号会生成 `@L行号`、`@p页码.L行号` 或 JSON 路径，`sources` 标明来源，必须与原始编号区分。已有 ID 被漏读时回到原件修复映射，保留大小写和前导零。输入清单重复 ID 用 `@d1`、`@d2` 分别复核。

`fields` 可列字符串或 `{"name":"dose","definition":"单位体积用量","aliases":["投加量"]}`。`common_fields`、`field_dictionary` 和 `comparability_dimensions` 中的字段也会纳入。别名只识别标签，不自动认定两个取值相同。`roles` 将下列角色映射到原字段，`fields` 可在复核中增加列。

| 角色 | 取值规则 |
|---|---|
| task、study_object | 提取论文实际问题、对象、独立样本量和纳排范围。区分重复读数。 |
| data_source、method、conditions | 数据集版本与划分、干预或方法和基线、控制条件。拆为多列时把额外控制项列入 match。 |
| metric、units、result | 定义、方向、时点及原尺度，估计值与误差分列。数值须连回表头、方法和脚注。 |
| material、pollutant、budget | 材料身份、目标物或染料、时间或资源总额及单位。预算为裸数时补引单位出处。 |
| observation_unit、denominator、statistic | 一次独立观测是什么，除以谁，按何种方式汇总。区分宏微平均、每人和每事件。 |
| conclusion、limitations | 引结论及不确定性，保留限制和作者未验证的范围。 |

## 最小改动

用生成的 `review-start.json` 另存副本，保留 `input_id`。下列为**语法示例**，文献 ID、引句与行号均须取自当前输入。自动值无误时只确认，不重复抄录。同一字段只在 pick 或 cells 中指定一次。

```json
{
  "scope": "同一测试集、相同预算，以独立样本为单位",
  "vary": ["method"],
  "match": ["split", "baseline"],
  "where": {"budget": "60 min"},
  "difference": true,
  "documents": {
    "S": {
      "reviewed": true,
      "pick": {"p4": {"statistic": "mean", "observation_unit": "jar"}},
      "cells": {"result": ["p7", "81%"], "conclusion": "p7"}
    },
    "T": {"reviewed": true}
  },
  "findings": [{
    "relation": "partial",
    "text": "两份报告的变化方向一致，区间依据不同。",
    "basis": {"d1/all": ["conclusion"], "d2/all": ["conclusion"]},
    "limits": "仅讨论方向，未检验组间差异。"
  }]
}
```

| 情况 | 对应单元格或文献设置 |
|---|---|
| 整段 / 短语 | `"p7"` 或 `["p7","原文片段"]`。重复编号用 `{"at":"p7","locator":"L19","text":"原文片段"}`。 |
| 合并证据或术语对齐 | `{"refs":[["p1","原称"],"p4"],"value":"规范名称","why":"原文明确说明两者同义"}`。原句仍保留。不能把异义术语归一。 |
| 材料未报 | `{"state":"unreported","why":"已核方法、结果、附表，未见预算"}`。明确说未记录时加 `"refs":["p8"]`。 |
| 不适用 / 模糊 / 无法识读 | `state` 分别用 `not_applicable`、`uncertain`、`unreadable`，给 `why` 和可用定位。不适用必须有证据，不能代替缺失。 |
| 同篇前后相反 | `{"state":"conflict","refs":["p3","p9"],"why":"摘要与正文对方向的陈述相反"}`。保留双方，查版本和勘误。 |
| 共同研究 | 在每份文献下写相同 `family` 和具体 `family_reason`，旧版写 `exclude` 指明替代版本、页段及依据。脚本检查相同正文的哈希、DOI、ID、研究标识和显式 version_of / supersedes 链。标题近似或共享队列须人工核对。 |
| 多组别 | 文献下用 `"arms":{"low":{"result":["p1","31%"]},"high":{"result":["p2","47%"]}}`，同时覆盖各自的条件。共同 `cells` 自动继承。可识别的简单 Markdown 表使用 `t1r1`、`t1r2` 等行号，多表或复杂表设置 `"ignore_tables":true` 后按原表逐组取证。 |

## 解释与自查

- `comparison_matrix` 给出每行的来源、状态、取值和原文。`comparability_pairs` 的 `left` / `right` 指向两行，`tests` 对应同名字段的两侧证据。`where` 只限制目标范围，不提供观测事实。`different`、`unresolved`、`blockers` 和 `scope_exceptions` 逐对保留。原始单位、量级和统计分母必须相容。当前脚本不自动换算。相同数字不保证口径相同。
- `findings` 可写 `consistent`、`partial`、`different_design`、`conflict`、`uncertain` 等。定量排序用 `conditional_order`，定量比较用 `quantitative`，工具逐对核对资格。未校正的原始点差用十进制计算，百分数取百分点。校验器检查引句和行号，不能证明自然语言解释正确。每条关系应同时引用双方，注明条件、方向、强度和未排除的解释。
- `changes` 列实际修订。若需同义输出名，`"export":{"matrix":"comparison_matrix"}` 可附加副本。嵌套类型、严格字段白名单、图表人工摘录等按案例另行组织。用 `scripts/contract.py --input 案例目录 --result 结果文件`（通过 Python 运行）重读，仍需检查未识别的书面条款。
- 抽核记录可按下表填写。增加一篇时重点复核新增行、同源簇、受影响文献对和结论。原件变化需重新核查指纹与行号。

| 检查项 | 核验方式 | 记录 |
|---|---|---|
| 来源覆盖 | 清单逐一对行，列出未读页、排除项和多版本关系 | 已核份数 / 应核份数 |
| 字段保真 | 抽回原段、表头、脚注，逐格检查对象、数值、单位和分母 | 正确格 / 抽核格及错误 ID |
| 比较资格 | 对每个允许定量比较的文献对检查全部条件，反查最大被排除值 | 不支持的比较对及原因 |
| 结论强度 | 复算点差，检验方向、参照组和外推边界，记录未决冲突 | 有双侧证据的结论 / 全部结论 |
