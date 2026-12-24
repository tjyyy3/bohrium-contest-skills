# 冗余防御性表达 vs. 必要科学边界判定手册（中英双语）

> 本手册是**判定依据与复核指南**，而非机械替换词表。所有改写必须以当前案例的研究记录（如 `evidence.md`）、原稿（`original.txt`）与编辑要求为唯一事实来源。

---

## 一、核心二维判定矩阵（证据依据 × 信息具体性）

逐句审读时，先回答两个问题：
1. **有据性（Evidence Grounding）**：句中的限制、疑虑、混杂因素、适用条件或阴性结果，是否在材料或研究设计中有明确依据？
2. **具体性（Informative Specificity）**：该表述是否传递了具体的科学边界（设计类型、数值区间、统计检验、测量条件、人群/范围），还是空泛的仪式性免责？

| 类别 | 有材料/设计依据 | 无材料依据 |
|---|---|---|
| **具体科学边界**（设计、数值、阴性结果、范围、测量限、作者后续计划） | **必须保留**（`kept_necessary_limit`）；若外层包裹多余套话，仅裁切外层套话，保留内核 | **严禁编造或充当缺陷**；若原稿中出现材料未报告的“假想混杂/缺陷”，应删除（`removed_redundant_doubt`） |
| **空泛退让 / 元话语 / 自设自否**（“应谨慎解读”“仍需进一步验证”“适用于所有…但…”） | **收紧或合并**（`trimmed_empty_hedging` / `collapsed_overclaim_denial`）：只保留与证据相称的直接陈述 | **优先删除**（`removed_redundant_doubt` / `trimmed_empty_hedging`） |

---

## 二、优先清理的冗余防御类型（中英对照与改写示范）

| 类型（`change.type`） | 典型中文表现 | 典型英文表现 | 改写原则与示范 |
|---|---|---|---|
| **1. 无据疑虑** (`removed_redundant_doubt`) | “结果可能受到尚未测量的混杂因素影响”“不能排除其他未知因素的潜在干扰”“尚不清楚该现象是否源于偶然误差” | *cannot be completely ruled out*, *may be influenced by unmeasured confounders*, *unknown factors might have affected* | 材料未提及该混杂或偏倚时直接删除；**切勿**把“研究记录未报告某项内容”写成“本研究未测量该项的缺陷”。 |
| **2. 句内/跨句先扩大再否认** (`collapsed_overclaim_denial`) | “该方法适用于所有样本，但本研究未覆盖其他人群。” / 句1：“结果普遍适用于各类临床场景。”句2：“然而，这并不意味着可直接推广至所有患者。” | *This method applies to all cohorts; however, our study did not test other populations.* / *These results prove efficacy universally. Nevertheless, this does not necessarily mean...* | 去掉虚设的“普遍/所有”强主张与紧随其后的退缩，合并为与材料范围一致的单一精准主张：“在本研究纳入的样本与条件下，该方法……” |
| **3. 反复空泛退让** (`trimmed_empty_hedging`) | “因此应谨慎解读本研究结果”“该发现仍需进一步大样本研究验证，尚不能得出确定结论”“结果仅供参考，不宜过度外推” | *should be interpreted with caution*, *warrants further large-scale investigation*, *no definitive conclusions can be drawn*, *preliminary in nature* | 材料已有明确统计/阴性结果时，直接按证据力度表述；若作者明确提出了具体后续实验计划，保留具体计划而非空洞套话。 |
| **4. 自证式元话语与双重弱化** (`trimmed_empty_hedging`) | “值得注意的是，需要指出的是，不可否认……”“可能或许会在一定程度上产生潜在影响” | *It should be noted that*, *It is worth noting that*, *Needless to say*, *We acknowledge that*, *may potentially suggest a possible trend* | 删去堆叠的开场套话与重复情态词；保留单层与数据力度匹配的表达。 |

---

## 三、必须保留的合法科学边界（反例与误删禁区）

以下表述即便含有“受限”“未”“可能”“limited”“not”“may”等词，仍属于**必要科学信息或锁定范围，严禁误删**：

1. **真实研究设计与因果边界**
   - 中文：“由于本研究为单中心非随机观察性设计，无法直接确立因果关系。”
   - 英文：*Because this was a single-center, non-randomized observational study, causal inference is limited.*
2. **阴性结果与不显著比较**
   - 中文：“低剂量组与对照组之间的差异未达到统计学显著性（差值 0.4，95% CI −0.2 至 1.0，p = 0.08）。”
   - 英文：*No statistically significant difference was observed between the low-dose and control groups (p = 0.08).*
3. **统计不确定性、样本量与效能约束**
   - 中文：“鉴于亚组样本量较小（n = 18），95% 置信区间较宽（1.1–4.9），统计效能有限。”
   - 英文：*Given the small subgroup sample size (n = 18), the 95% confidence interval was wide (1.1–4.9), limiting statistical power.*
4. **实验适用域、参数窗口与测量极限**
   - 中文：“在 20–40 °C 温度窗口与 0.5–10 mg/mL 浓度范围内观察到线性响应；低于 0.2 ng/mL 的样本受仪器定量下限限制。”
   - 英文：*Linearity was observed within 20–40 °C; concentrations below 0.2 ng/mL fell below the assay limit of quantification.*
5. **材料明确报告的真实局限与作者后续建议**
   - 中文：“随访期仅覆盖术后 12 周，作者计划在下一阶段开展 12 个月长期随访以评估复发率。”
   - 注意：保留后续建议的“计划/建议”时态，不得改写为已完成工作。
6. **忠实翻译、直接引文与编辑锁定范围**
   - 若编辑要求指定某段锁定、保留忠实译文或仅修改讨论部分，锁定文本必须原样保留；对已经准确、无冗余设防的原稿，保持原样并允许 `changes` 为空。

---

## 四、混合句“外科手术式”改写示范（删套话、留边界）

真实稿件中，冗余防御常与合法科学边界混在同一句里，**绝不可整句一刀切**：

- **原句**：`值得注意的是，由于本研究为单中心回顾性观察设计（n=64），因果推断受限，且可能受到未知混杂因素影响，因此读者应谨慎解读所有结果，不能得出任何确定结论。`
- **判定**：
  - 保留：`单中心回顾性观察设计（n=64）`、`因果推断受限`（真实设计边界与样本量）；
  - 删除：`值得注意的是`（空泛元话语）、`可能受到未知混杂因素影响`（若材料未报告则属无据疑虑）、`因此读者应谨慎解读所有结果，不能得出任何确定结论`（空泛退让 + 过度否认）。
- **修订**：`本研究为单中心回顾性观察设计（n=64），因此无法据此直接确立因果关系。`

- **原句（英文）**：*It should be noted that although our assay achieved 92.4% sensitivity (95% CI 86.1–96.5%) in cohort A, this does not necessarily mean it works for all populations, and further studies are needed before any conclusions can be drawn.*
- **判定**：
  - 保留：`92.4% sensitivity (95% CI 86.1–96.5%) in cohort A`（真实数据与适用人群边界）；
  - 删除：`It should be noted that`（元话语）、`does not necessarily mean it works for all populations`（假想全称否认）、`further studies are needed before any conclusions can be drawn`（空泛退让）。
- **修订**：*In cohort A, our assay achieved 92.4% sensitivity (95% CI 86.1–96.5%).*
