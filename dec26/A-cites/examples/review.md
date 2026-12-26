# 引用与事实核验演练

以下均为自编的合成材料和**示意输出**。脚本负责取段、对照和提示差异。下面的支持判定、影响与改句由审查者核读后给出。命令从作品根目录执行。

## 1　数字相同，指标对吗

[river.json](river.json) 的原记录包含稿件两节、三条来源及输出字段。先找候选，将稿句与两条来源并排，再分别故意改坏数字、偷换指标。

```sh
python -B -X utf8 audit.py examples/river.json --links 2,4,5
python -B -X utf8 audit.py examples/river.json --pair 2 6 7 --edit "[A]" "[B]"
python -B -X utf8 audit.py examples/river.json --pair 2 7 --edit "8% [A]" "48% [B]"
python -B -X utf8 audit.py examples/river.json --pair 2 6 --edit "Flow" "Yield"
```

第一处比对会显示 `[["flow","yield"]]`，两边数字却都是 8%。第 7 行的 B 才写 flow。第三条命令把 48% 列为未匹配数字。第四条把 flow 改成 yield，改句虽和 A 完全吻合，原稿与改句的词项对照却暴露了指标偷换。两种改法都不应采用。还要看 B 所述研究能否对应稿件。下面保留原案例的四个顶层字段，位置是原 JSON 路径和字符区间。

```json
{
  "case_id": "river",
  "issues": [
    {
      "location": "F1#/draft/0/sentence L1@0:25",
      "quote": "Flow increased by 8% [A].",
      "claim": "流量增加 8%",
      "type": "引用错位",
      "status": "问题",
      "source_location": "F1#/sources/A/summary L1@0:31",
      "source_quote": "Table 4. Yield increased by 8%.",
      "alternative": {
        "location": "F1#/sources/B/excerpt L1@0:30",
        "quote": "Table 2. Flow increased by 8%."
      },
      "support": "不支持",
      "assessment": "引用不支持，指标错位。A 的 8% 指产量。B 的表 2 明说流量增加 8%，不能据 A 断言事实为假。",
      "severity": "中，读者会查错表",
      "replacement": "Flow increased by 8% [B].",
      "review": "B 的摘录支持改句，只改编号。采用前确认 B 指本文所述对象与时段。"
    },
    {
      "location": "F1#/draft/1/sentence L1@0:40",
      "quote": "The trial proved no change in yield [B].",
      "claim": "试验证明产量没有变化",
      "type": "统计推断越界",
      "status": "问题",
      "source_location": "F1#/sources/B/excerpt L1@31:83",
      "source_quote": "The yield difference was not significant (p = 0.23).",
      "support": "不支持",
      "assessment": "不支持，证据不足。未显著不能证明差为零；材料也未给等效界值与区间。",
      "severity": "高，改变对效应的判断",
      "replacement": "The yield difference was not significant [B].",
      "review": "B 直接支持，保留终点和引文，删除证明无变化的断言。"
    },
    {
      "location": "F1#/draft/1/sentence L1@41:91",
      "quote": "The original trial reported a 30% cost saving [C].",
      "atoms": [
        {
          "claim": "成本可能降低",
          "support": "部分支持",
          "limit": "C 的 @13:50 仅转述一份现场报告的方向，不能直接归给原试验。"
        },
        {
          "claim": "节省 30%",
          "support": "不支持",
          "limit": "C 的综述摘录没有金额或比例，不能推断数字必然错误。"
        },
        {
          "claim": "来自原始试验",
          "support": "无法判定",
          "limit": "C 的 @0:12 与 @51:89 明确这里只是综述，且未取得原报告。"
        }
      ],
      "type": "转引与缺证",
      "status": "问题，原始事实待复核",
      "source_location": "F1#/sources/C/note L1@13:50",
      "source_quote": "A field report suggested lower costs.",
      "context": [
        {
          "location": "F1#/sources/C/note L1@0:12",
          "quote": "Review only."
        },
        {
          "location": "F1#/sources/C/note L1@51:89",
          "quote": "The original report was not available."
        }
      ],
      "assessment": "区分二手转述和未取得的原报告。撤去准确百分比和一手归属。",
      "severity": "高，精确幅度和一手归属均影响可信度",
      "replacement": "A review noted that a field report suggested lower costs [C].",
      "review": "保留方向与 C，明确转引层级。须补原报告的比较组、基数、期间及表值才能恢复 30%。"
    }
  ],
  "coverage": {
    "scope": "已核稿件 3 句及 A 摘要、B 摘录、C 转述。F1 是 river.json，版本及出版状态未给。",
    "checks": "已查三句事实与引用。方法和统计查了无差异推断，论证查了结论强度，规范查了转引归属。设计全文、伦理及利益声明未提供，未检查。",
    "pending": "确认 B 的适用范围，补 C 的原报告。"
  },
  "state": "partial"
}
```

## 2　一句有三种判定

[orchard.json](orchard.json) 中 `F1` 指该文件。先拆第一句再查版本。每处来源都回到原记录，不能只看行号。

```sh
python -B -X utf8 audit.py examples/orchard.json --pair 1 6 10 11 --span 0:22
python -B -X utf8 audit.py examples/orchard.json --pair 2 14 --edit "面积增加了5个百分点" "面积占比由20%降至15%"
```

| 原子主张与稿件位置 | 证据与范围 | 判定和动作 |
|---|---|---|
| `/manuscript@0:22` 第 6 周遮网组 12/60 株出现叶斑 | 同号同题名的 `/references/0/text` 预印本写 15/60，`/references/1/text@0:32` 表 2 更正为 12/60，对照 18/60 | 更正版本完整支持，保留这部分并把 [1] 明确指向更正版本 |
| `/manuscript@24:41` 风险减半 | 同上，12/60 = 20%，18/60 = 30%，相对减少 (30−20)/30 ≈ 33.3% | 同口径幅度冲突，高。保留两组分子和分母，去掉减半 |
| 同一分句中的“使”“所有果园” | `/references/1/text@32:47` 写“单个果园观察研究，未随机分组。” | 仅支持该果园内的观察比较，因果和普遍性越界，高 |
| `/manuscript@42:58` 病斑面积增加了 5 个百分点 | `/references/2/text@0:20` 图 3 给的是面积占比 20% 到 15%，差值为 −5 个百分点 | 指标口径、方向有误，中。只把增加改成下降仍遗漏占比 |

**可替换文本**　“在该果园的观察中，第6周遮网组12/60株、露天组18/60株出现叶斑[1]。病斑面积占比由20%降至15%[2]。”

**回查**　前句保留对象、时间和原本正确的计数，补入有据的对照，未声称因果。后句保留 [2]，给出图中两个端点。由端点可复算差值。工具只比数字字面，单写“下降 5 个百分点”仍会出现未匹配提示，须验算。

## 3　方法冲突、撤稿与缺材料

```sh
python -B -X utf8 audit.py examples/kiln.json --show 1-7
```

[kiln.json](kiln.json) 给出一项方法冲突、一个撤稿来源和一个只有标题的条目。

- `/paper/results@0:15` 的“12个独立批次”和 `/paper/methods@0:14` 的“每批测量3次，共4批”冲突，高影响。4 × 3 是测量次数。先写“方法段记录4批，每批测量3次。结果段报告未开裂。”再核对批次表，暂不确认独立样本量或每批结果。
- `/paper/discussion@0:13` 把结论扩至所有配方。`/bibliography/9/content` 仅谈配方甲、室温，且 `/bibliography/9/state` 标撤稿。原文范围受限，依据失效，高影响。删除推广结论，补可靠来源后再写。不能从撤稿推出配方一定开裂。
- `/paper/discussion@13:26` 写数据与代码已公开。`/bibliography/10/title` 只有“实验存档”。分别待核数据和代码，补存档标识、版本和访问条件，再按权限检查内容。暂缓公开声明，不能断定未公开。伦理与利益冲突声明未提供，未检查。
