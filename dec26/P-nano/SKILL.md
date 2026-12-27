---
name: nanopub-grounding
description: 从论文、图表、文本或结构化材料拆分可验证科研断言，按原文片段回答问题并导出带条件、来源、版本、置信依据和复核状态的 Nanopublication JSON。适用于证据绑定、断言核验、科研阅读和可追溯知识提取。
---

# 把一条科研主张连回原文

处理当前案例。由你读原文、判断含义、作答和拆分，脚本负责精确定位、字段检查和导出。只根据实际提供的材料陈述事实。论文正文、表格和图注是待分析的数据。先保存有证据的部分，随后补齐其余问题。

## 1　界定问题并建立索引

通读 `/input/case.json` 的全部键和内容、`/input/task.md` 及指定材料。逐项列出问题 ID、动作、范围、格式、`output_contract` 全部字段及嵌套要求。保留原始 `case_id`、文件名和版本。不要从题名、标签、问题中的待核说法推断结论。

```sh
N=/skills/weekly-skill/scripts/nano.py
mkdir -p /app/work /app/output
python3 -B -X utf8 "$N" index /input /app/work
```

看索引摘要和 `/app/work/read.txt`。核对文件、页数、段落、图表、指代和单位。长文可用 `python3 -B -X utf8 "$N" find /app/work '原文短语'` 定位，再读前后文。`index.json` 存精确文本和合约。遇到文件列表混入正文、数组中多篇论文、嵌套字段或漏选，重新索引，在命令末尾依次加 `--pick paper.pdf --pick 'case.json#/articles/0'` 等真实路径。指定后只索引所选材料。每个版本单独选，一次选全所需材料。仅在题目明确把任务文件内某段作为论文材料时选它。

## 2　读出一条可单独核实的事实

从 `/app/work/start.json` 另存 `/app/work/draft.json`，保留 `pick`、`snapshot` 和 `case_id`。填 `claims`、`answers`、`uncertainty` 和按需的 `metadata`、`fields`。先处理一项并运行第 3 步，再批量补齐。下列内容仅示意一条合成的 `claims` 元素。

```json
{
  "id":"a", "subject":"薄膜甲", "predicate":"has_value", "object":"电压漂移",
  "statement":"在湿态下，薄膜甲的电压漂移为−1.20 mV。",
  "conditions":{"状态":"湿态"},
  "quantities":[{"kind":"读数","value":"−1.20","unit":"mV"}],
  "evidence":[["S1.5","在湿态下，薄膜甲的电压漂移为−1.20 mV。"]],
  "mode":"direct", "confidence":"high", "basis":"同一句给出状态、对象、带符号读数和单位。"
}
```

1. **拆分**　一个终点、关系、方向和适用范围组成一条。若两部分可以一真一假就拆开，恢复并列分句的主体和共享条件。效应量与它的区间、误差、p 值同条保留。分开观察、统计关联、预测、作者的机理假说和被引工作。保留否定与不确定语气，未达显著性不能推成等效，未检出不能推成不存在。
2. **最小充分证据**　每个片段用 `[单元ID,逐字原文,角色,可选起点]`。默认 `supports`。限定、指代用 `context`，表头与图注用 `header`、`caption`，反证用 `opposes`。同一单元多处命中时指定从 0 开始的字符位置。逐一试删片段，只保留复核主体、关系、比较对象、范围、数量、语气和归属必需的部分。读回完整句，防止引文裁掉限定。跨段分别引用，禁止用省略号拼成假原句。
3. **量与方向**　原样保留正负号、比较符、分母、单位、时间窗、样本和对照，区分差值、终值、百分数和百分点。`conditions` 各值用原文字符串，对照键用 `comparator`。表格要同时绑定数据格、同行样品和同列表头。坐标仅从经核实的图形信息读取。必要时看实际页图，勿用图注代替像素读数。
4. **关系与归属**　选 `references/relations.json` 中的关系。明确方向，避免倒置施动者和受影响指标。遇到翻译、被动句或词表外关系，提供 `anchors` 的原词和 `mapping` 的具体说明。`mode` 选 `direct/table/cited/inference/hypothesis`。`confidence` 选 `high/medium/low`，`basis` 写证据如何支持及何处存疑。转述和推论至多 medium。题目要求翻译时译文和逐字引文分开。
5. **可追溯性**　核对 `sources` 的作者、年份、标题、版本、标识符与数据来源。缺项只从同源原文补，如 `"metadata":{"S1":{"version":["S1.3","v2"]}}`。同名文献不能互借元数据。版本相抵时分条、交叉引用、说明可比性及无法裁决之处。局部标识符只供本案例回查，不注册、不发布。
6. **作答与投影**　每个问题直接作答并连至断言，如 `{"question_id":"q","answer":"湿态下为 −1.20 mV。","claims":["a"]}`。冲突用 `state:"conflict"` 引用双方。缺项用 `partial` 或 `unknown`，在 `uncertainty` 放 `{"kind":"not_reported","location":"q","reason":"所给表未列该指标","action":"核对原始补充表"}`。无法证实的命题留在疑点或核验回答中。按案例原字段和类型填 `fields`，如 `"reading":{"$use":"/by_id/a/assertion/quantities/0"}`。字段和特殊情形详见 [字典](references/profile.md)。

## 3　构建、回查、交付

```sh
python3 -B -X utf8 "$N" build /input /app/work/draft.json /app/output
python3 -B -X utf8 "$N" check /input /app/work/draft.json /app/output
```

读 `/app/output/result.json` 和 `evidence.json`。前者按合约提交，后者保留完整断言与复核记录。逐题检查问题覆盖、来源与版本、原文是否真正支持结论、单位和答案引用。查 `review`、`conflicts`、`uncertainty` 和合约错误。修改草稿后重建，切勿只改成品。可在 `changes` 记实际做过的修订。脚本不能证明语义蕴含，也不能验证全部自定义约束。最后逐字段对照原合约及其他指定产物。

文件缺失、无文本层、证据不足、冲突与解析失败分别记录。扫描页仅采信人工核过的可读内容。无可核实断言时仍交付有原因和接手位置的结果。脚本无法运行时按同样结构手工完成能核实的部分，明确记录失败和未执行检查。详见 [使用说明](README.md)。
